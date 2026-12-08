"""Tests of ``trace_server --traces``: a rescued ``traces.db`` served read-only, with no board and no verdicts.

Functional tests start a real server on loopback and port 0 in a thread; the validation tests go
through ``main`` and must exit before listening.
"""

import hashlib
import http.client
import json
import os
import shutil
import sqlite3
import threading
from pathlib import Path

import pytest
import trace_server
import traces_store
from traces_support import JOB, add_event

BOARD_DIR = Path(trace_server.BOARD_DIR)
POLL_INTERVAL = 0.01
OK = 200
FORBIDDEN = 403
NOT_FOUND = 404
METHOD_NOT_ALLOWED = 405
USAGE_EXIT = 2
BOARD_JSON = '{"schema_version": 1, "jobs": []}'
VERDICT_PATH = "/trabajos/%s/veredictos/x.md" % JOB


def make_copy(tmp_path: Path) -> Path:
    """Create a rescued-style ``traces.db`` (no WAL) with one job, next to a board and a verdict."""
    source = tmp_path / "source"
    (source / ".harness").mkdir(parents=True)
    conn = traces_store.open_store(str(source))
    add_event(conn, "job_start", 0, batch=None)
    conn.close()
    folder = tmp_path / "corrida"
    folder.mkdir()
    shutil.copy(source / ".harness" / "traces.db", folder / "traces.db")
    conn = sqlite3.connect(str(folder / "traces.db"))
    conn.execute("PRAGMA journal_mode = DELETE")
    conn.close()
    (folder / "board.json").write_text(BOARD_JSON, encoding="utf-8")
    verdicts = folder / "trabajos" / JOB / "veredictos"
    verdicts.mkdir(parents=True)
    (verdicts / "x.md").write_text("verdict", encoding="utf-8")
    return folder / "traces.db"


@pytest.fixture
def copy(tmp_path):
    return make_copy(tmp_path)


@pytest.fixture
def start_server(copy):
    """Return a function that starts a server on the copy (inside the test, so a failure is the test's)."""
    started = []

    def start():
        server = trace_server.create_server(None, 0, traces=str(copy))
        thread = threading.Thread(target=server.serve_forever, args=(POLL_INTERVAL,), daemon=True)
        thread.start()
        started.append(server)
        return server

    yield start
    for server in started:
        server.shutdown()
        server.server_close()


def get(server, path, method="GET", headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        connection.request(method, path, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_api_answers_with_the_data_of_the_copy(start_server):
    server = start_server()
    status, body = get(server, "/api/jobs")

    payload = json.loads(body)
    assert status == OK and payload["traces"] is True
    assert [job["id"] for job in payload["jobs"]] == [JOB]


def test_the_board_and_the_verdicts_next_to_the_copy_are_not_found(start_server):
    server = start_server()
    assert get(server, "/board.json")[0] == NOT_FOUND
    assert get(server, VERDICT_PATH)[0] == NOT_FOUND


def test_the_page_and_its_scripts_are_still_served(start_server):
    server = start_server()
    status, body = get(server, "/")

    assert status == OK
    assert body == (BOARD_DIR / "dashboard.html").read_bytes()
    assert get(server, "/traces.js")[0] == OK and get(server, "/stats.js")[0] == OK


def test_a_foreign_host_is_forbidden_and_only_get_is_allowed(start_server):
    server = start_server()
    assert get(server, "/api/jobs", headers={"Host": "evil.com"})[0] == FORBIDDEN
    assert get(server, "/api/jobs", method="POST")[0] == METHOD_NOT_ALLOWED


def test_serving_never_modifies_the_copy_nor_leaves_side_files(start_server, copy):
    server = start_server()
    before = digest(copy)

    get(server, "/api/jobs")
    get(server, "/api/stats")

    assert digest(copy) == before
    assert sorted(os.listdir(copy.parent)) == ["board.json", "traces.db", "trabajos"]


def test_a_copy_that_disappears_answers_without_traces(start_server, copy):
    server = start_server()
    copy.unlink()

    status, body = get(server, "/api/jobs")

    assert status == OK and json.loads(body) == {"traces": False, "jobs": []}


def build_invalid_paths(tmp_path: Path, copy: Path) -> dict:
    other_name = tmp_path / "other.db"
    shutil.copy(copy, other_name)
    folder_named_like_it = tmp_path / "folder" / "traces.db"
    folder_named_like_it.mkdir(parents=True)
    link_dir = tmp_path / "linked"
    link_dir.mkdir()
    (link_dir / "traces.db").symlink_to(other_name)
    return {
        "wrong name": other_name,
        "a folder": folder_named_like_it,
        "missing": tmp_path / "nowhere" / "traces.db",
        "a link to another name": link_dir / "traces.db",
    }


@pytest.mark.parametrize("case", ["wrong name", "a folder", "missing", "a link to another name"])
def test_an_invalid_traces_path_exits_2_without_listening(tmp_path, copy, case, capsys):
    path = build_invalid_paths(tmp_path, copy)[case]

    code = trace_server.main(["--traces", str(path), "--port", "0"])

    assert code == USAGE_EXIT
    assert capsys.readouterr().err


def test_create_server_rejects_an_invalid_traces_path_with_value_error(tmp_path):
    with pytest.raises(ValueError):
        trace_server.create_server(None, 0, traces=str(tmp_path / "other.db"))


def test_traces_and_root_together_exit_2(copy, tmp_path, capsys):
    code = trace_server.main(["--traces", str(copy), "--root", str(tmp_path), "--port", "0"])

    assert code == USAGE_EXIT
    assert capsys.readouterr().err


def test_traces_with_bind_all_exits_2_and_create_server_refuses_it(copy, capsys):
    code = trace_server.main(["--traces", str(copy), "--bind", "all", "--port", "0"])

    assert code == USAGE_EXIT
    assert "--traces" in capsys.readouterr().err
    with pytest.raises(ValueError):
        trace_server.create_server(None, 0, traces=str(copy), bind="all")
