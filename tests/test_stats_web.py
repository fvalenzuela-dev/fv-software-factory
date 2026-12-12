"""Structural tests for the "Estadísticas" tab of the board: ``board/stats.js`` and its panel in ``dashboard.html``.

There is no JavaScript runner in the project, so the sources are read as text (same approach and
helpers as ``test_traces_web``). The numeric keys that need a Spanish label are taken from the real
output of ``traces_stats`` over a seeded database, so a new key breaks the test until it is labelled.
"""

import re

import pytest
import trace_server
import traces_stats
import traces_store
from test_dashboard_html import function_body, label_map_keys
from test_traces_web import (
    ABSOLUTE_URL,
    BOARD_DIR,
    DASHBOARD_PATH,
    DECLARATION_KEYWORDS,
    DYNAMIC_IMPORT,
    ENGLISH_UI_WORDS,
    HTML_INJECTION_APIS,
    IIFE_CLOSING,
    IIFE_OPENING,
    PAGE_HELPERS,
    SVG_NAMESPACE,
    TRACES_PATH,
    read_source,
)
from traces_support import JOB, SESSION, add_agent, add_event, add_tool, add_verdict, at

STATS_PATH = BOARD_DIR / "stats.js"
SHARED_NAMES = ("svg", "getJson", "formatDuration", "formatCount")
STRING_CONSTANT = re.compile(r'^const ([A-Z][A-Z_0-9]+) = "([^"]*)";', re.MULTILINE)
SHARED_CONSTANTS = (
    "EVENT_TAB_SHOWN", "API_JOBS", "API_JOB_PREFIX", "TEXT_NO_TRACES", "TEXT_NO_JOBS", "TEXT_SHARED_NOTE",
)
PAGE_CONSTANTS = ("TEXT_STATUS_ONLINE", "PERCENT")
PARAM_MARK = "*"
QUERY_MARK = "?"
EXPECTED_FORMATS = (
    ("seconds", "FORMAT_SECONDS"), ("percent", "FORMAT_PERCENT"), ("error_rate", "FORMAT_FRACTION"),
    ("avg_rejections_per_stage", "FORMAT_DECIMAL"), ("stage", "FORMAT_DECIMAL"),
    ("usd", "FORMAT_USD"), ("iteration", "FORMAT_DECIMAL"), ("model", "FORMAT_TEXT"),
    ("cost_source", "FORMAT_TEXT"), ("error", "FORMAT_TEXT"),
)
FORMAT_ENTRY = re.compile(r'"([a-z0-9_]+)": (FORMAT_[A-Z]+)')
NO_DATA_CONSTANT = re.compile(r'const TEXT_NO_DATA = "Sin datos";')


def read_stats() -> str:
    return read_source(STATS_PATH)


def numeric_keys(value, found=None):
    """Collect every key whose value is a number or ``None`` in a nested stats payload."""
    found = set() if found is None else found
    if isinstance(value, dict):
        for key, item in value.items():
            if item is None or (isinstance(item, (int, float)) and not isinstance(item, bool)):
                found.add(key)
            numeric_keys(item, found)
    elif isinstance(value, list):
        for item in value:
            numeric_keys(item, found)
    return found


@pytest.fixture
def seeded_payloads(tmp_path):
    (tmp_path / ".harness").mkdir()
    conn = traces_store.open_store(str(tmp_path))
    add_event(conn, "job_start", 0, JOB, detail={"title": "T", "branch": "b"})
    traces_store.upsert_session(conn, SESSION, started_at=at(0))
    add_agent(conn, "main:" + SESSION, "orchestrator", 0, None, None, (1, 1, 1, 1, 1, 1))
    add_agent(conn, "impl", "implementer", 10, 50, JOB, (1, 1, 1, 1, 1, 1))
    add_tool(conn, "t1", "impl", JOB, "Bash", 11, 12, "ok")
    add_tool(conn, "t2", "impl", JOB, "Bash", 13, 14, "error")
    add_event(conn, "review_start", 60, JOB, batch=1, iteration=1, detail={"stages": [1]})
    add_verdict(conn, 70, JOB, 1, "RECHAZADA")
    add_event(conn, "pause", 80, JOB, detail={"reason": "x"})
    add_event(conn, "resume", 90, JOB, actor="human", detail={"decision": "approve"})
    add_event(conn, "turn_end", 100, JOB)
    add_event(conn, "prompt", 120, JOB, detail={"prompt": "go"})
    add_event(
        conn, "agent_run", 130, JOB, stage=1, iteration=1,
        detail={
            "agent": "harness:implementer", "model": "m", "error": None, "cost_source": "reported",
            "usage": {"input": 1, "output": 2, "cache_read": 3, "cache_write": 4},
            "cost_usd": 0.25, "duration_s": 5.0,
        },
    )
    add_event(conn, "run_totals", 140, JOB, detail={"spent_usd": 0.25, "remaining_usd": 4.75, "elapsed_s": 9})
    payloads = (traces_stats.job_stats(conn, JOB, now=at(200)), traces_stats.overall_stats(conn, now=at(200)))
    conn.close()
    return payloads


def test_stats_file_exists_and_is_not_empty():
    assert read_stats().strip() != ""


def test_never_injects_html():
    text = read_stats()

    assert text != ""
    assert [api for api in HTML_INJECTION_APIS if api in text] == []


def test_references_no_external_resources_besides_the_svg_namespace():
    text = read_stats().replace(SVG_NAMESPACE, "")

    assert text != ""
    assert ABSOLUTE_URL.search(text) is None
    assert DYNAMIC_IMPORT.search(text) is None


def test_asks_only_relative_api_routes():
    text = read_stats()
    routes = re.findall(r"^const API_[A-Z_]+ = (.+?);$", text, re.MULTILINE)

    assert routes != []
    assert all(route.startswith('"/api/') for route in routes)
    assert "fetch(" not in text


def test_is_one_iife_that_declares_nothing_global():
    text = read_stats()
    before_iife = text.partition(IIFE_OPENING)[0]

    assert text != ""
    assert IIFE_OPENING in text
    assert IIFE_CLOSING.search(text) is not None
    assert DECLARATION_KEYWORDS.search(re.sub(r"/\*.*?\*/", "", before_iife, flags=re.DOTALL)) is None


def test_reuses_page_and_traces_helpers_instead_of_redefining_them():
    text = read_stats()

    redefined = [name for name in PAGE_HELPERS + SHARED_NAMES if re.search(rf"function {name}\(", text)]

    assert text != ""
    assert redefined == []
    assert "window.harnessShared" in text


def test_traces_js_shares_its_helpers_and_announces_the_tab():
    traces = read_source(TRACES_PATH)
    shared = re.search(r"window\.harnessShared = \{(.*?)\};", traces, re.DOTALL)

    assert shared is not None
    assert all(re.search(rf"\b{name}\b", shared.group(1)) for name in SHARED_NAMES)
    assert "AGENT_TYPE_LABELS" in shared.group(1) and "TEXT_SHARED" in shared.group(1)
    assert "dispatchEvent(" in function_body(traces, "showTab")


def string_constants(text: str) -> dict:
    return dict(STRING_CONSTANT.findall(text))


def server_route_paths() -> set:
    """Return the API routes of ``trace_server`` as ``/api/jobs/*/stats`` strings."""
    return {
        "/api/" + "/".join(PARAM_MARK if part is trace_server.PARAM else part for part in route[0])
        for route in trace_server.API_ROUTES
    }


def test_shares_constants_with_traces_js_instead_of_redeclaring_them():
    traces, stats = read_source(TRACES_PATH), read_stats()
    shared = re.search(r"window\.harnessShared = \{(.*?)\};", traces, re.DOTALL).group(1)
    destructured = re.search(r"const \{(.*?)\} = window\.harnessShared;", stats, re.DOTALL).group(1)
    page = read_source(DASHBOARD_PATH)

    assert [name for name in SHARED_CONSTANTS if f"const {name} =" not in traces] == []
    assert [name for name in SHARED_CONSTANTS if not re.search(rf"\b{name}\b", shared)] == []
    assert [name for name in SHARED_CONSTANTS if not re.search(rf"\b{name}\b", destructured)] == []
    assert [name for name in SHARED_CONSTANTS + PAGE_CONSTANTS if f"const {name} =" in stats] == []
    assert [name for name in PAGE_CONSTANTS if f"const {name} =" not in page] == []
    assert "addEventListener(EVENT_TAB_SHOWN" in stats


def test_every_api_route_used_by_the_tab_exists_in_the_server_table():
    constants = {**string_constants(read_source(TRACES_PATH)), **string_constants(read_stats())}
    used = {
        constants["API_STATS"], constants["API_JOBS"],
        constants["API_JOB_PREFIX"] + PARAM_MARK + constants["SUFFIX_STATS"],
        constants["API_JOB_PREFIX"] + PARAM_MARK + constants["SUFFIX_TIMELINE"],
        constants["API_JOB_PREFIX"] + PARAM_MARK + constants["SUFFIX_EVENTS"].split(QUERY_MARK)[0],
        constants["API_AGENT_PREFIX"] + PARAM_MARK + constants["SUFFIX_TOOLS"].split(QUERY_MARK)[0],
    }

    assert sorted(used - server_route_paths()) == []


def test_tab_id_and_every_looked_up_element_exist_in_the_dashboard():
    text, page = read_stats(), read_source(DASHBOARD_PATH)
    tab_id = string_constants(text)["TAB_STATS"]

    assert f'id="{tab_id}"' in page
    assert re.search(rf'id="{tab_id}"[^>]*role="tab"|role="tab"[^>]*id="{tab_id}"', page)
    assert [name for name in re.findall(r'getElementById\("([\w-]+)"\)', text) if f'id="{name}"' not in page] == []


def test_refresh_button_and_tab_event_trigger_the_refresh():
    text = read_stats()

    assert 'refresh: document.getElementById("stats-refresh")' in text
    assert re.search(r'statsElements\.refresh\.addEventListener\("click", \(\) => refreshStats\(\)', text)
    assert re.search(r"event\.detail === TAB_STATS\) \{\s*refreshStats\(\)", text)


def test_every_format_matches_the_type_of_the_key():
    formats = dict(FORMAT_ENTRY.findall(map_block(read_stats(), "STAT_FORMATS")))

    def expected(key):
        return next((fmt for part, fmt in EXPECTED_FORMATS if key.endswith(part) or key == part), "FORMAT_COUNT")

    assert formats != {}
    assert {key: fmt for key, fmt in formats.items() if fmt != expected(key)} == {}


def map_block(text: str, map_name: str) -> str:
    block = re.search(rf"const {map_name} = \{{(.*?)\n\}};", text, re.DOTALL)
    return block.group(1) if block else ""


def test_shared_label_has_no_nested_parentheses():
    label = string_constants(read_stats())["TEXT_SHARED_LABEL"]

    assert "(" not in label


def test_a_failed_paint_of_a_job_shows_the_render_message_and_success_clears_the_failure():
    text = read_stats()
    body = function_body(text, "refreshJobStats")

    assert "try {" in body and "TEXT_RENDER_FAILED" in function_body(text, "showRenderFailure") + body
    assert body.index("try {") < body.index("paintJob(")
    assert "showOnline()" in body
    assert "TEXT_STATUS_ONLINE" in function_body(text, "showOnline")


def test_empty_lists_show_no_data_instead_of_an_empty_chart_or_table():
    text = read_stats()

    for name in ("buildBarChart", "buildTable"):
        body = function_body(text, name)
        assert re.search(r"rows\.length|!rows", body) is not None
        assert "TEXT_NO_DATA" in body


def test_dashboard_loads_stats_js_after_traces_js_and_drops_the_placeholder():
    text = read_source(DASHBOARD_PATH)
    panel = re.search(r'id="panel-stats".*?\n</div>', text, re.DOTALL).group(0)
    ids = re.findall(r'getElementById\("([\w-]+)"\)', read_stats())

    assert re.search(r'<script src="traces\.js"></script>\s*<script src="stats\.js"></script>', text)
    assert "próximamente" not in panel
    assert ids != []
    assert [name for name in ids if f'id="{name}"' not in panel] == []


def test_every_numeric_key_of_the_api_has_a_spanish_label_and_a_format(seeded_payloads):
    text = read_stats()
    keys = set().union(*(numeric_keys(payload) for payload in seeded_payloads))
    labels = set(label_map_keys(text, "STAT_LABELS"))

    assert "tokens" in keys and "median_seconds" in keys and "avg_rejections_per_stage" in keys
    assert sorted(keys - labels) == []
    assert set(label_map_keys(text, "STAT_FORMATS")) == labels


def test_null_values_show_no_data_instead_of_zero():
    text = read_stats()
    body = function_body(text, "valueText")

    assert NO_DATA_CONSTANT.search(text) is not None
    assert "TEXT_NO_DATA" in body
    assert body.index("TEXT_NO_DATA") < body.index("STAT_FORMATS")
    assert re.search(r"=== null|== null", body) is not None


def test_marks_the_orchestrator_as_shared_with_the_session():
    text = read_stats()

    assert "TEXT_SHARED" in function_body(text, "agentLabel")
    assert 'ORCHESTRATOR_TYPE = "orchestrator"' in text


def test_has_no_english_interface_words():
    text = read_stats()

    assert text != ""
    assert [word for word in ENGLISH_UI_WORDS if re.search(rf"\b{word}\b", text)] == []


def test_every_declared_constant_is_used():
    text = read_stats()
    names = re.findall(r"^const ([A-Z][A-Z_]+) =", text, re.MULTILINE)

    unused = [name for name in names if len(re.findall(rf"\b{name}\b", text)) < 2]

    assert names != []
    assert unused == []


def test_server_whitelist_serves_the_real_stats_js(tmp_path):
    served = trace_server.resolve_static("/stats.js", str(tmp_path), str(BOARD_DIR))

    assert served == str(STATS_PATH.resolve())


def test_stats_script_reads_the_rounds_by_stage_the_api_returns():
    source = read_source(STATS_PATH)

    assert "rounds_by_stage" in source
    assert "rounds_by_batch" not in source


def test_stats_script_titles_rounds_by_stage_and_labels_historic_rows():
    source = read_source(STATS_PATH)

    assert 'const TEXT_ROUNDS_TITLE = "Rondas de revisión por etapa";' in source
    assert 'const TEXT_NO_STAGE_HISTORIC = "Sin etapa (histórica)";' in source
    assert 'const TEXT_STAGE_COLUMN = "Etapa";' in source


def test_stats_script_no_longer_mentions_batches():
    source = read_source(STATS_PATH)

    assert "Tanda" not in source
    assert '"batch"' not in source


def test_the_api_payloads_expose_no_person_wait_or_person_approvals(seeded_payloads):
    keys = set().union(*(numeric_keys(payload) for payload in seeded_payloads))

    assert keys.isdisjoint({"human_wait_seconds", "human_wait_percent", "human", "harness_seconds"})
    assert all(payload["approvals"] == {"reviewers": 0} for payload in seeded_payloads)


COST_SOURCES = ("reported", "estimated", "assumed", "not_started")


def test_stats_script_labels_every_cost_source():
    text = read_stats()

    assert [source for source in COST_SOURCES if f'"{source}":' not in map_block(text, "COST_SOURCE_LABELS")] == []


def test_stats_script_reuses_the_shared_usd_formatter_instead_of_redefining_it():
    text = read_stats()
    destructured = re.search(r"const \{(.*?)\} = window\.harnessShared;", text, re.DOTALL).group(1)

    assert re.search(r"\bformatUsd\b", destructured) is not None
    assert re.search(r"function formatUsd\(", text) is None
    assert 'const FORMAT_USD = "usd";' in text
    assert "[FORMAT_USD]: formatUsd" in text


def test_cost_block_reads_the_agents_of_the_costs_and_the_partial_note_depends_on_final():
    text = read_stats()
    body = function_body(text, "paintJob")

    assert "stats.costs.agents" in body
    assert "TEXT_COST_CHART" in body
    assert "final" in text and "TEXT_COST_PARTIAL" in text
    assert re.search(r"\.final\b", text) is not None


def test_overall_block_shows_the_accumulated_cost_figures():
    body = function_body(read_stats(), "paintOverall")

    assert "cost_usd" in body and "avg_job_cost_usd" in body


def test_declares_its_own_percent_factor_instead_of_reading_the_page_script():
    assert re.search(r"^const PERCENT = 100;", read_stats(), re.MULTILINE) is not None
