"""Tests for ``trace_server``: the loopback HTTP server with a route whitelist and a JSON API.

Functional tests start a real server on port 0 in a thread and call it with ``http.client``.
Unit tests cover the two security decisions on their own: which files may be served
(``resolve_static``) and which ``Host`` headers are accepted (``host_allowed``).
"""

import http.client
import json
import os
import sqlite3
import threading

import pytest
import trace_server
import traces_query
import traces_store
from traces_support import JOB, SESSION, add_agent, add_event, add_tool, at

PORT = 8765
POLL_INTERVAL = 0.01
OK = 200
BAD_REQUEST = 400
FORBIDDEN = 403
NOT_FOUND = 404
METHOD_NOT_ALLOWED = 405
SERVER_ERROR = 500
BOARD_JSON = '{"schema_version": 1, "jobs": []}'
VERDICT_URL = "/trabajos/%s/veredictos/t1-i1-reviewer.md" % JOB
NOTE_URL = "/trabajos/%s/notas/20261204T100000Z.md" % JOB
AGENT_ID = "a-impl"
ALL_INTERFACES = "0.0.0.0"
LOOPBACK = "127.0.0.1"
BIND_ALL_WARNING_TEXT = (
    "warning: listening on 0.0.0.0 (every interface); use --bind all only inside the sandbox container "
    "and publish its port on 127.0.0.1 of the host; the Host check stops DNS rebinding from a browser but not "
    "a client that connects directly over the network, so never use it on the host"
)
FOREIGN_HOSTS = ["evil.com", "10.0.0.5", "0.0.0.0", "evil.com:%d", "10.0.0.5:%d", "0.0.0.0:%d", "[::1]:%d"]


NOT_FOUND_PATHS = [
    "/traces.db",
    "/traces.db-wal",
    "/traces.db-shm",
    "/planes/x.md",
    "/index.html",
    "/secret.txt",
    "/../README.md",
    "/%2e%2e/README.md",
    "/%2E%2E/README.md",
    "/trabajos/%s/veredictos/../../board.json" % JOB,
    "/trabajos/%s/veredictos/%%2e%%2e/%%2e%%2e/board.json" % JOB,
    "/trabajos/%s/veredictos/..%%2fnotas/20261204T100000Z.md" % JOB,
    "/trabajos/%s/veredictos/link.md" % JOB,
    "/trabajos/%s/veredictos/inner.md" % JOB,
    "/trabajos/%s/otro/x.md" % JOB,
    "/trabajos/%s/notas/missing.md" % JOB,
    NOTE_URL,
    "/trabajos/%s/notas" % JOB,
    "/trabajos/%s/notas/" % JOB,
    "/trabajos/..%%2fplanes/notas/x.md",
]


def build_project(tmp_path):
    """Create a project with a ``.harness`` folder, a plugin web folder and an outside secret."""
    root = tmp_path / "project"
    harness = root / ".harness"
    (harness / "trabajos" / JOB / "veredictos").mkdir(parents=True)
    (harness / "trabajos" / JOB / "notas").mkdir()
    (harness / "trabajos" / JOB / "otro").mkdir()
    (harness / "planes").mkdir()
    (harness / "board.json").write_text(BOARD_JSON, encoding="utf-8")
    (harness / "trabajos" / JOB / "veredictos" / "t1-i1-reviewer.md").write_text("verdict", encoding="utf-8")
    (harness / "trabajos" / JOB / "notas" / "20261204T100000Z.md").write_text("note", encoding="utf-8")
    (harness / "trabajos" / JOB / "otro" / "x.md").write_text("other", encoding="utf-8")
    (harness / "planes" / "x.md").write_text("secret plan", encoding="utf-8")
    (root / "README.md").write_text("readme", encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("outside secret", encoding="utf-8")
    os.symlink(str(outside), str(harness / "trabajos" / JOB / "veredictos" / "link.md"))
    os.symlink(str(harness / "board.json"), str(harness / "trabajos" / JOB / "veredictos" / "inner.md"))
    web = tmp_path / "web"
    web.mkdir()
    (web / "dashboard.html").write_text("<html>dashboard</html>", encoding="utf-8")
    (web / "traces.js").write_text("// traces", encoding="utf-8")
    (web / "stats.js").write_text("// stats", encoding="utf-8")
    (web / "secret.txt").write_text("not whitelisted", encoding="utf-8")
    return root, web


def seed_traces(root):
    conn = traces_store.open_store(str(root))
    add_event(conn, "job_start", 0, batch=None)
    for second in (10, 20, 30, 40):
        add_event(conn, "stage_set", second, batch=1, stage=1, detail={"status": "implementing"})
    add_agent(conn, AGENT_ID, "implementer", 10, 50, tokens=(1, 2, 3, 4, 5, 1))
    add_tool(conn, "t1", AGENT_ID, JOB, "Bash", 11, 12, "ok")
    add_tool(conn, "t2", AGENT_ID, JOB, "Read", 13, 14, "error")
    add_event(conn, "phase", 5, detail={"phase": "planning"})
    add_event(
        conn, "step", 6,
        detail={"step": "combine", "started_at": at(6), "ended_at": at(9), "duration_s": 3.0, "result": "ok"},
    )
    conn.close()


@pytest.fixture
def project(tmp_path):
    return build_project(tmp_path)


@pytest.fixture
def start_server(project):
    servers = []

    def start(**options):
        root, web = project
        server = trace_server.create_server(str(root), 0, str(web), **options)
        thread = threading.Thread(target=server.serve_forever, args=(POLL_INTERVAL,), daemon=True)
        thread.start()
        servers.append(server)
        return server

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def server(start_server):
    return start_server()


@pytest.fixture
def all_server(start_server):
    """Start a server bound with ``--bind all`` semantics (every interface)."""
    return start_server(bind="all")


@pytest.fixture
def seeded_server(project, start_server):
    seed_traces(project[0])
    return start_server()


def get(server, path, method="GET", headers=None):
    """Return ``(status, headers, body)`` for a request to the server."""
    port = server.server_address[1]
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, path, headers=headers or {})
        response = connection.getresponse()
        return response.status, response, response.read()
    finally:
        connection.close()


def get_json(server, path):
    status, response, body = get(server, path)
    return status, response.getheader("Content-Type"), json.loads(body.decode("utf-8"))


def test_listens_only_on_loopback(server):
    assert server.server_address[0] == "127.0.0.1"


def test_api_jobs_returns_the_job_list_as_json(seeded_server):
    status, content_type, payload = get_json(seeded_server, "/api/jobs")

    assert status == OK
    assert content_type.startswith("application/json")
    assert payload["traces"] is True
    assert [job["job_id"] for job in payload["jobs"]] == [JOB]


def test_api_events_returns_only_ids_after_the_cursor(seeded_server):
    _, _, everything = get_json(seeded_server, "/api/jobs/%s/events" % JOB)
    first_ids = [event["id"] for event in everything["events"]]

    status, _, payload = get_json(seeded_server, "/api/jobs/%s/events?after=%d" % (JOB, first_ids[1]))

    assert status == OK
    assert [event["id"] for event in payload["events"]] == first_ids[2:]
    assert len(first_ids) == 7


@pytest.mark.parametrize("after", ["abc", "-1", "", "1.5"])
def test_api_events_rejects_an_invalid_cursor(seeded_server, after):
    status, _, payload = get_json(seeded_server, "/api/jobs/%s/events?after=%s" % (JOB, after))

    assert status == BAD_REQUEST
    assert payload["error"] == trace_server.INVALID_CURSOR_MESSAGE


def test_api_events_of_an_unknown_job_is_an_empty_list(seeded_server):
    status, _, payload = get_json(seeded_server, "/api/jobs/nope/events")

    assert status == OK
    assert payload == {"traces": True, "events": []}


def test_api_timeline_returns_the_lanes(seeded_server):
    status, _, payload = get_json(seeded_server, "/api/jobs/%s/timeline" % JOB)

    assert status == OK
    assert payload["traces"] is True
    assert AGENT_ID in [lane.get("agent_id") for lane in payload["timeline"]]


def test_api_timeline_lanes_carry_the_model_key(seeded_server):
    _, _, payload = get_json(seeded_server, "/api/jobs/%s/timeline" % JOB)

    assert payload["timeline"] != []
    assert all("model" in lane for lane in payload["timeline"])


def test_api_timeline_agent_lanes_carry_the_context_keys(seeded_server):
    _, _, payload = get_json(seeded_server, "/api/jobs/%s/timeline" % JOB)

    lanes = [lane for lane in payload["timeline"] if lane["lane_kind"] == "agent"]
    assert lanes != []
    for lane in lanes:
        assert {"context_tokens", "context_window", "context_percent"} <= set(lane)


def test_static_whitelist_is_still_only_the_two_scripts():
    assert trace_server.WEB_FILES == frozenset(("traces.js", "stats.js"))


def test_api_job_stats_returns_the_statistics(seeded_server):
    status, _, payload = get_json(seeded_server, "/api/jobs/%s/stats" % JOB)

    assert status == OK
    assert payload["stats"]["tools"]
    assert payload["stats"]["tool_error_rate"] == 0.5


def test_api_agent_tools_returns_the_calls_with_a_cursor(seeded_server):
    status, _, payload = get_json(seeded_server, "/api/agents/%s/tools" % AGENT_ID)
    first_id = payload["tools"][0]["id"]
    _, _, newer = get_json(seeded_server, "/api/agents/%s/tools?after=%d" % (AGENT_ID, first_id))

    assert status == OK
    assert [tool["tool_name"] for tool in payload["tools"]] == ["Bash", "Read"]
    assert [tool["tool_name"] for tool in newer["tools"]] == ["Read"]


def test_api_agent_tools_decodes_the_agent_id(seeded_server):
    status, _, payload = get_json(seeded_server, "/api/agents/main%%3A%s/tools" % SESSION)

    assert status == OK
    assert payload["tools"] == []


def test_api_overall_stats(seeded_server):
    status, _, payload = get_json(seeded_server, "/api/stats")

    assert status == OK
    assert payload["stats"]["job_count"] == 1


def test_without_a_database_the_api_returns_empty_results_and_traces_false(server):
    expected = {
        "/api/jobs": {"traces": False, "jobs": []},
        "/api/jobs/%s/timeline" % JOB: {"traces": False, "timeline": []},
        "/api/jobs/%s/events" % JOB: {"traces": False, "events": []},
        "/api/jobs/%s/stats" % JOB: {"traces": False, "stats": {}},
        "/api/agents/%s/tools" % AGENT_ID: {"traces": False, "tools": []},
        "/api/stats": {"traces": False, "stats": {}},
    }

    results = {path: get_json(server, path)[2] for path in expected}

    assert results == expected


def test_without_a_database_the_api_never_creates_one(server, project):
    get(server, "/api/jobs")

    assert not (project[0] / ".harness" / "traces.db").exists()


def test_without_a_database_board_json_is_still_served(server):
    status, _, body = get(server, "/board.json")

    assert status == OK
    assert body.decode("utf-8") == BOARD_JSON


def test_unknown_api_routes_are_not_found(seeded_server):
    paths = ["/api", "/api/", "/api/nope", "/api/jobs/web", "/api/jobs/web/other", "/api/agents/x", "/api/jobs/web/stats/x"]

    assert [get(seeded_server, path)[0] for path in paths] == [NOT_FOUND] * len(paths)


@pytest.mark.parametrize(
    "path,body,content_type",
    [
        ("/", "<html>dashboard</html>", "text/html"),
        ("/traces.js", "// traces", "javascript"),
        ("/stats.js", "// stats", "javascript"),
        ("/board.json", BOARD_JSON, "application/json"),
        (VERDICT_URL, "verdict", "text/"),
    ],
)
def test_whitelisted_paths_are_served(server, path, body, content_type):
    status, response, content = get(server, path)

    assert status == OK
    assert content.decode("utf-8") == body
    assert content_type in response.getheader("Content-Type")
    assert response.getheader("Cache-Control") == "no-store"
    assert response.getheader("X-Content-Type-Options") == "nosniff"


@pytest.mark.parametrize("path", NOT_FOUND_PATHS)
def test_everything_else_is_not_found(server, path):
    status, _, body = get(server, path)

    assert status == NOT_FOUND
    assert b"secret" not in body


def test_a_foreign_host_header_is_forbidden(server):
    status, _, _ = get(server, "/api/jobs", headers={"Host": "evil.example"})

    assert status == FORBIDDEN


@pytest.mark.parametrize("name", ["127.0.0.1", "localhost"])
def test_loopback_host_headers_are_accepted(server, name):
    port = server.server_address[1]

    status, _, _ = get(server, "/api/jobs", headers={"Host": "%s:%d" % (name, port)})

    assert status == OK


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "HEAD"])
def test_only_get_is_allowed(server, method):
    status, response, _ = get(server, "/api/jobs", method=method)

    assert status == METHOD_NOT_ALLOWED
    assert response.getheader("Allow") == "GET"


def test_a_forbidden_host_wins_over_the_method(server):
    status, _, _ = get(server, "/api/jobs", method="POST", headers={"Host": "evil.example"})

    assert status == FORBIDDEN


def test_an_internal_error_returns_500_in_english_without_a_stack_trace(seeded_server, monkeypatch):
    def boom(conn):
        raise RuntimeError("secret internals /tmp/x.py")

    monkeypatch.setattr(traces_query, "list_jobs", boom)

    status, _, body = get(seeded_server, "/api/jobs")

    assert status == SERVER_ERROR
    assert json.loads(body.decode("utf-8")) == {"error": trace_server.INTERNAL_ERROR_MESSAGE}
    assert b"secret" not in body
    assert b"Traceback" not in body


def test_the_database_connection_is_read_only(project):
    seed_traces(project[0])

    conn = trace_server.open_readonly(str(project[0]))

    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM events")
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 7
    finally:
        conn.close()


def test_open_readonly_without_a_database_returns_none(project):
    assert trace_server.open_readonly(str(project[0])) is None


def test_open_readonly_does_not_create_the_database(project):
    trace_server.open_readonly(str(project[0]))

    assert not (project[0] / ".harness" / "traces.db").exists()


@pytest.mark.parametrize(
    "host,allowed",
    [
        ("127.0.0.1:%d" % PORT, True),
        ("localhost:%d" % PORT, True),
        ("LOCALHOST:%d" % PORT, True),
        ("evil.example", False),
        ("evil.example:%d" % PORT, False),
        ("127.0.0.1", False),
        ("127.0.0.1:%d" % (PORT + 1), False),
        ("localhost:", False),
        ("127.0.0.1.evil.example:%d" % PORT, False),
        ("evil.example:%d@127.0.0.1:%d" % (PORT, PORT), False),
        ("", False),
        (None, False),
    ],
)
def test_host_allowed(host, allowed):
    assert trace_server.host_allowed(host, PORT) is allowed


def test_resolve_static_maps_the_whitelist(project):
    root, web = project
    harness = str(root / ".harness")
    web_dir = str(web)

    resolved = {
        path: trace_server.resolve_static(path, harness, web_dir)
        for path in ("/", "/traces.js", "/stats.js", "/board.json", VERDICT_URL)
    }

    assert resolved == {
        "/": os.path.join(web_dir, "dashboard.html"),
        "/traces.js": os.path.join(web_dir, "traces.js"),
        "/stats.js": os.path.join(web_dir, "stats.js"),
        "/board.json": os.path.join(harness, "board.json"),
        VERDICT_URL: os.path.join(harness, "trabajos", JOB, "veredictos", "t1-i1-reviewer.md"),
    }


@pytest.mark.parametrize(
    "path",
    [
        "",
        "traces.js",
        "//traces.js",
        "/traces.js/",
        "/traces.js/x",
        "/./traces.js",
        "/trabajos/web/veredictos/x\x00.md",
        "/trabajos/.hidden/veredictos/t1-i1-reviewer.md",
        "/trabajos/web/veredictos/.hidden.md",
        "/trabajos/web/veredictos/t1-i1-reviewer.txt",
        "/trabajos/web/veredictos/t1-i1-reviewer.md/x",
        "/trabajos/web/veredictos",
        "/trabajos/web",
        "/trabajos",
        "/trabajos/web/veredictos/sub%2Ffile.md",
        "/trabajos/web/veredictos/sub%5Cfile.md",
        "/trabajos/we%20b/veredictos/t1-i1-reviewer.md",
    ],
)
def test_resolve_static_rejects_what_is_not_whitelisted(project, path):
    root, web = project

    assert trace_server.resolve_static(path, str(root / ".harness"), str(web)) is None


def test_resolve_static_rejects_a_missing_whitelisted_file(project):
    root, web = project
    (web / "stats.js").unlink()

    assert trace_server.resolve_static("/stats.js", str(root / ".harness"), str(web)) is None


def test_resolve_static_rejects_a_symlink_that_leaves_the_jobs_folder(project):
    root, web = project
    harness = str(root / ".harness")
    base = "/trabajos/%s/veredictos/" % JOB

    assert trace_server.resolve_static(base + "link.md", harness, str(web)) is None
    assert trace_server.resolve_static(base + "inner.md", harness, str(web)) is None


def test_resolve_static_rejects_a_jobs_folder_that_is_a_link_outside(project, tmp_path):
    root, web = project
    harness = root / ".harness"
    elsewhere = tmp_path / "elsewhere" / "veredictos"
    elsewhere.mkdir(parents=True)
    (elsewhere / "a.md").write_text("a", encoding="utf-8")
    os.symlink(str(elsewhere.parent), str(harness / "trabajos" / "linked"))

    assert trace_server.resolve_static("/trabajos/linked/veredictos/a.md", str(harness), str(web)) is None


def test_main_serves_until_interrupted(project, monkeypatch):
    root, web = project
    served = []
    monkeypatch.setattr(trace_server.ThreadingHTTPServer, "serve_forever", lambda self: served.append(self.server_address))

    exit_code = trace_server.main(["--root", str(root), "--port", "0"])

    assert exit_code == 0
    assert served[0][0] == "127.0.0.1"


def test_main_binds_to_loopback_by_default_without_a_warning(project, monkeypatch, capsys):
    root, _ = project
    served = []
    monkeypatch.setattr(trace_server.ThreadingHTTPServer, "serve_forever", lambda self: served.append(self.server_address))

    trace_server.main(["--root", str(root), "--port", "0", "--bind", "loopback"])

    assert served[0][0] == LOOPBACK
    assert capsys.readouterr().err == ""


def test_main_without_bind_listens_on_loopback_without_a_warning(project, monkeypatch, capsys):
    root, _ = project
    served = []
    monkeypatch.setattr(trace_server.ThreadingHTTPServer, "serve_forever", lambda self: served.append(self.server_address))

    trace_server.main(["--root", str(root), "--port", "0"])

    assert served[0][0] == LOOPBACK
    assert capsys.readouterr().err == ""


def test_main_bind_all_listens_on_every_interface_and_warns_on_stderr(project, monkeypatch, capsys):
    root, _ = project
    served = []
    monkeypatch.setattr(trace_server.ThreadingHTTPServer, "serve_forever", lambda self: served.append(self.server_address))

    exit_code = trace_server.main(["--root", str(root), "--port", "0", "--bind", "all"])

    assert exit_code == 0
    assert served[0][0] == ALL_INTERFACES
    captured = capsys.readouterr()
    assert captured.err == BIND_ALL_WARNING_TEXT + "\n"
    assert captured.out == ""


@pytest.mark.parametrize("value", ["10.0.0.5", "0.0.0.0", "127.0.0.1", "ALL", ""])
def test_main_rejects_any_bind_value_that_is_not_a_mode(project, value, capsys):
    root, _ = project

    with pytest.raises(SystemExit) as stop:
        trace_server.main(["--root", str(root), "--port", "0", "--bind", value])

    assert stop.value.code == 2
    assert "--bind: invalid choice" in capsys.readouterr().err


def test_create_server_rejects_an_unknown_bind_mode(project):
    root, _ = project

    with pytest.raises(ValueError) as error:
        trace_server.create_server(str(root), 0, bind="10.0.0.5")

    assert str(error.value) == "bind must be one of loopback, all, got: 10.0.0.5"


def test_create_server_binds_to_loopback_by_default(project):
    root, _ = project
    server = trace_server.create_server(str(root), 0)
    try:
        assert server.server_address[0] == LOOPBACK
    finally:
        server.server_close()


def test_main_reports_the_address_it_could_not_bind_with_bind_all(project, capsys):
    root, _ = project
    first = trace_server.create_server(str(root), 0, bind="all")
    try:
        port = first.server_address[1]

        exit_code = trace_server.main(["--root", str(root), "--port", str(port), "--bind", "all"])

        assert exit_code == 2
        assert "Cannot listen on %s:%d" % (ALL_INTERFACES, port) in capsys.readouterr().err
    finally:
        first.server_close()


def test_main_reports_a_port_in_use(project, capsys):
    root, _ = project
    first = trace_server.create_server(str(root), 0)
    try:
        port = first.server_address[1]

        exit_code = trace_server.main(["--root", str(root), "--port", str(port)])

        assert exit_code == 2
        assert trace_server.BIND_ERROR_MESSAGE.format(address=LOOPBACK, port=port, detail="").split("{")[0] in capsys.readouterr().err
    finally:
        first.server_close()


@pytest.mark.parametrize(
    "path,expected",
    [
        ("/", []),
        ("/a/b", ["a", "b"]),
        ("/a%20b/c", ["a b", "c"]),
        ("/a//b", None),
        ("/a/../b", None),
        ("/a/./b", None),
        ("/a/%2e%2e/b", None),
        ("/a/%2e/b", None),
        ("/a%2Fb", None),
        ("/a%00b", None),
        ("a/b", None),
    ],
)
def test_request_segments_decodes_and_refuses_climbing(path, expected):
    assert trace_server.request_segments(path) == expected


def test_resolve_static_checks_each_part_of_a_job_file_on_its_own(project):
    root, web = project
    harness = root / ".harness"
    (harness / "trabajos" / ".hid" / "veredictos").mkdir(parents=True)
    (harness / "trabajos" / ".hid" / "veredictos" / "a.md").write_text("a", encoding="utf-8")
    (harness / "trabajos" / JOB / "veredictos" / ".hidden.md").write_text("h", encoding="utf-8")

    paths = [
        "/trabajos/.hid/veredictos/a.md",
        "/trabajos/%s/veredictos/.hidden.md" % JOB,
        "/otra/%s/veredictos/t1-i1-reviewer.md" % JOB,
    ]

    assert [trace_server.resolve_static(path, str(harness), str(web)) for path in paths] == [None] * 3


def replace_with_link(link, target):
    """Replace ``link`` (file or folder) by a symbolic link to ``target``."""
    if link.is_dir():
        link.rename(target)
    else:
        link.unlink()
    os.symlink(str(target), str(link))


def test_board_json_linked_outside_the_harness_folder_is_not_found(project, tmp_path, server):
    outside = tmp_path / "outside.json"
    outside.write_text("outside secret", encoding="utf-8")
    replace_with_link(project[0] / ".harness" / "board.json", outside)

    status, _, body = get(server, "/board.json")

    assert status == NOT_FOUND
    assert b"secret" not in body


def test_board_json_linked_to_the_database_is_not_found(project, start_server):
    seed_traces(project[0])
    harness = project[0] / ".harness"
    replace_with_link(harness / "board.json", harness / "traces.db")

    status, _, body = get(start_server(), "/board.json")

    assert status == NOT_FOUND
    assert b"SQLite" not in body


def test_jobs_folder_linked_outside_the_harness_folder_is_not_found(project, tmp_path, server):
    elsewhere = tmp_path / "elsewhere"
    replace_with_link(project[0] / ".harness" / "trabajos", elsewhere)

    status, _, body = get(server, VERDICT_URL)

    assert status == NOT_FOUND
    assert b"verdict" not in body


def test_resolve_static_refuses_the_linked_board_and_jobs_folder(project, tmp_path):
    root, web = project
    harness = root / ".harness"
    outside = tmp_path / "outside.json"
    outside.write_text("x", encoding="utf-8")
    replace_with_link(harness / "board.json", outside)
    replace_with_link(harness / "trabajos", tmp_path / "elsewhere")

    resolved = [trace_server.resolve_static(path, str(harness), str(web)) for path in ("/board.json", VERDICT_URL)]

    assert resolved == [None, None]


@pytest.mark.parametrize("method", ["TRACE", "CONNECT"])
def test_trace_and_connect_are_refused_like_the_other_methods(server, method):
    status, response, _ = get(server, "/api/jobs", method=method)

    assert status == METHOD_NOT_ALLOWED
    assert response.getheader("Allow") == "GET"


def test_trace_with_a_foreign_host_is_forbidden(server):
    status, _, _ = get(server, "/api/jobs", method="TRACE", headers={"Host": "evil.example"})

    assert status == FORBIDDEN


def test_a_payload_that_cannot_be_serialized_returns_500(seeded_server, monkeypatch):
    monkeypatch.setattr(traces_query, "list_jobs", lambda conn: [object()])

    status, _, body = get(seeded_server, "/api/jobs")

    assert status == SERVER_ERROR
    assert json.loads(body.decode("utf-8")) == {"error": trace_server.INTERNAL_ERROR_MESSAGE}


def test_bind_all_listens_on_every_interface(all_server):
    assert all_server.server_address[0] == ALL_INTERFACES


@pytest.mark.parametrize("host", FOREIGN_HOSTS)
def test_bind_all_keeps_forbidding_a_foreign_host(all_server, host):
    port = all_server.server_address[1]

    status, _, body = get(all_server, "/board.json", headers={"Host": host.replace("%d", str(port))})

    assert status == FORBIDDEN
    assert b"schema_version" not in body


@pytest.mark.parametrize("name", ["127.0.0.1", "localhost"])
def test_bind_all_keeps_accepting_the_loopback_host_of_the_published_port(all_server, name):
    port = all_server.server_address[1]

    status, _, body = get(all_server, "/board.json", headers={"Host": "%s:%d" % (name, port)})

    assert status == OK
    assert body.decode("utf-8") == BOARD_JSON


@pytest.mark.parametrize("path", NOT_FOUND_PATHS)
def test_bind_all_keeps_the_same_whitelist(all_server, path):
    status, _, body = get(all_server, path)

    assert status == NOT_FOUND
    assert b"secret" not in body


@pytest.mark.parametrize(
    "path, content_type",
    [("/", "text/html; charset=utf-8"), ("/traces.js", "application/javascript; charset=utf-8"), (VERDICT_URL, "text/markdown; charset=utf-8")],
)
def test_bind_all_keeps_serving_the_whitelisted_files(all_server, path, content_type):
    status, response, _ = get(all_server, path)

    assert status == OK
    assert response.getheader("Content-Type") == content_type


def test_bind_all_keeps_the_api_and_the_read_only_database(project, start_server):
    seed_traces(project[0])
    server = start_server(bind="all")

    status, _, payload = get_json(server, "/api/jobs")

    assert status == OK
    assert payload["traces"] is True


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "HEAD"])
def test_bind_all_keeps_allowing_only_get(all_server, method):
    status, response, _ = get(all_server, "/api/jobs", method=method)

    assert status == METHOD_NOT_ALLOWED
    assert response.getheader("Allow") == "GET"


def test_bind_all_keeps_the_forbidden_host_ahead_of_the_method(all_server):
    status, _, _ = get(all_server, "/api/jobs", method="POST", headers={"Host": "evil.com"})

    assert status == FORBIDDEN


def test_the_apis_return_the_costs_of_the_job_the_job_list_and_the_overall_stats(project, start_server):
    seed_traces(project[0])
    conn = traces_store.open_store(str(project[0]))
    add_event(
        conn, "agent_run", 15, JOB, stage=1, iteration=1,
        detail={"agent": "harness:implementer", "cost_usd": 0.25, "cost_source": "reported", "usage": {"input": 1}},
    )
    add_event(conn, "run_totals", 16, JOB, detail={"spent_usd": 0.5, "remaining_usd": 4.5, "elapsed_s": 60})
    conn.close()
    seeded_server = start_server()
    _, _, stats = get_json(seeded_server, "/api/jobs/%s/stats" % JOB)
    _, _, jobs = get_json(seeded_server, "/api/jobs")
    _, _, overall = get_json(seeded_server, "/api/stats")

    assert [row["agent"] for row in stats["stats"]["costs"]["agents"]] == ["implementer"]
    assert stats["stats"]["costs"]["total"]["cost_usd"] == 0.5
    assert stats["stats"]["costs"]["total"]["final"] is True
    assert jobs["jobs"][0]["cost_usd"] == 0.5
    assert overall["stats"]["cost_usd"] == 0.5
    assert overall["stats"]["avg_job_cost_usd"] == 0.5


def test_api_jobs_carries_the_run_id_and_pr_url_of_the_run_end_event_and_the_whitelist_is_unchanged(
    project, start_server
):
    root = project[0]
    seed_traces(root)
    conn = traces_store.open_store(str(root))
    add_event(conn, "close", 60, detail={"result": "approved"})
    add_event(
        conn, "run_end", 61, actor="launcher",
        detail={"run_id": "web-20261212-101500", "pr_url": "https://github.com/o/r/pull/7"},
    )
    conn.close()
    server = start_server()

    status, _, payload = get_json(server, "/api/jobs")

    [job] = payload["jobs"]
    assert status == OK
    assert job["status"] == "approved"
    assert job["branch"] is None or isinstance(job["branch"], str)
    assert job["run_id"] == "web-20261212-101500"
    assert job["pr_url"] == "https://github.com/o/r/pull/7"
    assert get(server, "/traces.db")[0] == NOT_FOUND
    assert get(server, "/.harness/traces.db")[0] == NOT_FOUND


def test_api_timeline_code_lane_carries_the_steps(seeded_server):
    _, _, payload = get_json(seeded_server, "/api/jobs/%s/timeline" % JOB)

    [lane] = [item for item in payload["timeline"] if item["lane_kind"] == "code"]
    assert [(step["step"], step["duration_seconds"], step["result"]) for step in lane["steps"]] == [
        ("combine", 3.0, "ok")
    ]


def test_api_job_stats_carries_the_time_split(seeded_server):
    _, _, payload = get_json(seeded_server, "/api/jobs/%s/stats" % JOB)

    assert payload["stats"]["time_split"] == {"python_seconds": 3.0, "agents_seconds": None}


def test_there_is_no_steps_route(seeded_server):
    status, _, _ = get(seeded_server, "/api/jobs/%s/steps" % JOB)

    assert status == NOT_FOUND
