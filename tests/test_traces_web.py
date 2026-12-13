"""Structural tests for the "Trazas" tab of the board: ``board/traces.js`` and its tabs in ``dashboard.html``.

There is no JavaScript runner in the project, so the sources are read as text. The helpers
return an empty string when a file is missing, which makes every missing-file failure an
assertion failure instead of an I/O error. Labels are compared with the constants of the
Python modules that produce the values (``board.py``, ``traces_store.py``, ``capture_trace.py``).
"""

import http.client
import json
import re
import shutil
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import board
import capture_trace
import pytest
import trace_server
import traces_query
import traces_store
from test_dashboard_html import function_body, label_map_keys

BOARD_DIR = Path(__file__).resolve().parent.parent / "board"
TRACES_PATH = BOARD_DIR / "traces.js"
DASHBOARD_PATH = BOARD_DIR / "dashboard.html"
SVG_NAMESPACE = "http://www.w3.org/2000/svg"
HTML_INJECTION_APIS = ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write")
ENGLISH_UI_WORDS = ("Loading", "Error", "Waiting", "Traces", "Statistics")
ABSOLUTE_URL = re.compile(r"https?://|(?<![\w:])//[\w.-]", re.IGNORECASE)
DYNAMIC_IMPORT = re.compile(r"\bimport\s*\(")
FETCH_CALL = re.compile(r"\bfetch\(([^)]*)\)")
API_CONSTANT = re.compile(r"^const API_[A-Z_]+ = (.+?);$", re.MULTILINE)
POLL_INTERVAL_CONSTANT = re.compile(r"POLL_INTERVAL_MS\s*=\s*500\s*;")
POLL_TIMER = re.compile(r"set(?:Interval|Timeout)\([^;]*\bPOLL_INTERVAL_MS\b")
HOOK_KINDS = (
    capture_trace.KIND_SESSION_START, traces_store.KIND_PROMPT, traces_store.KIND_TURN_END,
    capture_trace.KIND_SUBAGENT_START, capture_trace.KIND_SUBAGENT_STOP, capture_trace.KIND_SESSION_END,
)
HARNESS_KINDS = tuple(value for name, value in vars(board).items() if name.startswith("TRACE_KIND_"))
RETIRED_VIEWER_WORDS = (
    "waiting_human", "human_wait", "approved_by", "pause", "paused", "resume", "architect-howard", "wait_type",
)
STATS_PATH = BOARD_DIR / "stats.js"
AGENT_TYPES = (
    traces_store.ORCHESTRATOR_TYPE, traces_query.IMPLEMENTER_TYPE, *sorted(traces_query.REVIEWER_TYPES),
    *sorted(traces_query.PLANNING_TYPES), "explorer", "code",
)
LABEL_MAPS = {
    "KIND_LABELS": HOOK_KINDS + HARNESS_KINDS,
    "AGENT_TYPE_LABELS": AGENT_TYPES,
    "JOB_STATUS_LABELS": (
        traces_query.STATE_RUNNING, board.RESULT_APPROVED, board.RESULT_STOPPED, board.RESULT_ESCALATED,
    ),
    "TOOL_STATUS_LABELS": (traces_store.STATUS_RUNNING, traces_store.STATUS_OK, traces_store.STATUS_ERROR),
}


def read_source(path: Path) -> str:
    """Return the file text, or an empty string if it is missing."""
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def read_traces() -> str:
    return read_source(TRACES_PATH)


def test_traces_file_exists_and_is_not_empty():
    assert read_traces().strip() != ""


def test_never_injects_html():
    text = read_traces()

    found = [api for api in HTML_INJECTION_APIS if api in text]

    assert text != ""
    assert found == []


def test_references_no_external_resources_besides_the_svg_namespace():
    text = read_traces().replace(SVG_NAMESPACE, "")

    assert text != ""
    assert ABSOLUTE_URL.search(text) is None
    assert DYNAMIC_IMPORT.search(text) is None


def test_fetches_only_relative_api_routes_without_cache():
    text = read_traces()
    calls = FETCH_CALL.findall(text)
    routes = API_CONSTANT.findall(text)

    assert calls != []
    assert routes != []
    assert all("FETCH_OPTIONS" in call and '"' not in call for call in calls)
    assert all(route.startswith('"/api/') for route in routes)
    assert re.search(r'const FETCH_OPTIONS = \{ cache: "no-store" \};', text) is not None


def test_polls_every_half_second_asking_only_for_what_is_new():
    text = read_traces()

    assert POLL_INTERVAL_CONSTANT.search(text) is not None
    assert POLL_TIMER.search(text) is not None
    assert "after=" in text


def test_event_cursor_advances_only_after_painting():
    body = function_body(read_traces(), "refreshRun")

    assert body != ""
    assert "paintRun(" in body
    assert "eventsCursor = " in body
    assert body.index("paintRun(") < body.index("eventsCursor = ")


def test_draws_the_cascade_with_svg_elements():
    text = read_traces()

    assert "createElementNS" in text
    assert SVG_NAMESPACE in text
    assert 'const SVG_NAMESPACE = "%s";' % SVG_NAMESPACE in text


def test_every_known_value_has_a_spanish_label():
    text = read_traces()

    missing = {
        map_name: [value for value in values if value not in label_map_keys(text, map_name)]
        for map_name, values in LABEL_MAPS.items()
    }

    assert text != ""
    assert missing == {map_name: [] for map_name in LABEL_MAPS}


def test_has_no_english_interface_words():
    text = read_traces()

    found = [word for word in ENGLISH_UI_WORDS if re.search(rf"\b{word}\b", text)]

    assert text != ""
    assert found == []


def test_warns_when_the_api_reports_no_trace_database():
    text = read_traces()

    assert re.search(r'const TEXT_NO_TRACES = "[^"]+";', text) is not None
    assert re.search(r"\.traces\s*===\s*false", text) is not None
    assert "TEXT_NO_TRACES" in function_body(text, "showTracesNotice")


def test_orchestrator_lane_is_clipped_and_marked_as_shared():
    text = read_traces()
    body = function_body(text, "clipOrchestratorLane")

    assert body != ""
    assert "eventsStart" in body and "eventsEnd" in body
    assert re.search(r'const TEXT_SHARED = "[^"]*de la sesión \(compartido\)[^"]*";', text) is not None
    assert "TEXT_SHARED" in text.replace("const TEXT_SHARED", "")


def test_job_events_and_tools_are_requested_with_a_cursor():
    text = read_traces()

    assert "/events?after=" in text
    assert "/tools?after=" in text


def test_every_declared_constant_is_used():
    text = read_traces()
    names = re.findall(r"^const ([A-Z][A-Z_]+) =", text, re.MULTILINE)

    unused = [name for name in names if len(re.findall(rf"\b{name}\b", text)) < 2]

    assert names != []
    assert unused == []


def test_theme_colors_are_variables_defined_for_light_and_dark():
    dashboard = read_source(DASHBOARD_PATH)
    variables = set(re.findall(r"var\((--trace-[\w-]+)\)", dashboard))

    defined = {name: len(re.findall(rf"{name}:", dashboard)) for name in variables}

    assert variables != set()
    assert all(count >= 2 for count in defined.values())


def test_dashboard_loads_traces_js_with_a_relative_path():
    text = read_source(DASHBOARD_PATH)

    assert re.search(r'<script src="traces\.js"></script>', text) is not None


def test_traces_js_no_longer_handles_tabs():
    text = read_traces()

    assert text != ""
    assert 'role="tab"' not in text and '[role=\"tab\"]' not in text
    assert "initTabs" not in text and "showTab" not in text
    assert "harness:tab-shown" not in text


def test_server_whitelist_serves_the_real_traces_js(tmp_path):
    served = trace_server.resolve_static("/traces.js", str(tmp_path), str(BOARD_DIR))

    assert served == str(TRACES_PATH.resolve())


PAGE_HELPERS = ("fill", "el", "label")
DECLARATION_KEYWORDS = re.compile(r"\b(?:const|let|var|function|class)\b")
IIFE_OPENING = "(() => {\n\"use strict\";"
IIFE_CLOSING = re.compile(r"\n\}\)\(\);\s*$")


def test_is_one_iife_that_declares_nothing_global():
    text = read_traces()
    before_iife = text.partition(IIFE_OPENING)[0]

    assert text != ""
    assert IIFE_OPENING in text
    assert IIFE_CLOSING.search(text) is not None
    assert DECLARATION_KEYWORDS.search(re.sub(r"/\*.*?\*/", "", before_iife, flags=re.DOTALL)) is None


def test_reuses_the_page_helpers_instead_of_redefining_them():
    text = read_traces()
    page = read_source(DASHBOARD_PATH)

    redefined = [name for name in PAGE_HELPERS if re.search(rf"function {name}\(", text)]
    missing_in_page = [name for name in PAGE_HELPERS if not re.search(rf"function {name}\(", page)]

    assert text != ""
    assert redefined == []
    assert missing_in_page == []


def test_refresh_run_asks_for_events_after_the_stored_cursor():
    body = function_body(read_traces(), "refreshRun")

    assert body != ""
    assert re.search(r"SUFFIX_EVENTS \+ entry\.eventsCursor", body) is not None


def test_place_lane_clips_the_orchestrator_with_max_and_min():
    text = read_traces()

    assert "clipOrchestratorLane(" in function_body(text, "placeLane")
    clip = function_body(text, "clipOrchestratorLane")
    assert "Math.max(" in clip and "Math.min(" in clip


def test_refresh_jobs_shows_the_notice_for_a_missing_database():
    assert "showTracesNotice(" in function_body(read_traces(), "refreshJobs")


def test_refresh_tools_uses_its_cursor_and_merges_pages_by_id():
    body = function_body(read_traces(), "refreshAgentTools")

    assert body != ""
    assert re.search(r"SUFFIX_TOOLS \+ cursor", body) is not None
    assert "slot.cursor" in body
    assert "mergeCalls(" in body
    assert "payload.tools : " not in body


def test_internal_prompts_are_not_shown_as_a_person_message():
    text = read_traces()
    body = function_body(text, "eventKindText")

    assert body != ""
    assert ".internal" in body
    assert re.search(r'const TEXT_KIND_INTERNAL_PROMPT = "[^"]+";', text) is not None
    assert "TEXT_KIND_INTERNAL_PROMPT" in body
    assert "eventKindText(" in function_body(text, "renderEvents")


def test_bar_and_tooltip_show_the_duration_of_the_drawn_span():
    text = read_traces()
    bar = function_body(text, "buildBar")
    tooltip = function_body(text, "laneTooltip")

    assert function_body(text, "laneSeconds") != ""
    assert "laneSeconds(item)" in bar
    assert "duration_seconds" not in bar
    assert "duration_seconds" not in tooltip


def test_has_no_unnamed_number_constant_or_reviewer_literal_in_actor_text():
    text = read_traces()

    assert text != ""
    assert re.search(r"\bTEN\b", text) is None
    assert '"reviewer"' not in function_body(text, "actorText")


def test_lane_label_no_longer_reads_the_removed_stages_field():
    text = read_traces()

    assert "lane.stages" not in text
    assert "TEXT_LANE_STAGES" not in text


def mentions_word(word, text):
    """Return whether ``text`` uses ``word`` alone, in capitals or glued to other camelCase words.

    ``pauseCard`` and ``showPause`` count for ``pause``; ``Resumen`` does not count for ``resume``
    because the word cannot be followed by a lowercase letter.
    """
    separated = re.search(rf"(?<![a-z]){word}(?![a-z])", text.lower())
    camel = re.search(rf"(?<![A-Za-z]){word}(?![a-z])|{word.capitalize()}(?![a-z])", text)
    return bool(separated or camel)


def test_mentions_word_detects_camel_case_without_matching_longer_words():
    assert mentions_word("pause", "const pauseCard = 1;")
    assert mentions_word("pause", "function showPause() {}")
    assert mentions_word("resume", "RESUME_BUTTON")
    assert not mentions_word("resume", "Resumen de la etapa")
    assert not mentions_word("pause", "const paused = true;")


def test_viewer_sources_know_nothing_about_pauses_people_notes_or_the_architect():
    sources = {
        "traces.js": read_traces(), "stats.js": read_source(STATS_PATH), "dashboard.html": read_source(DASHBOARD_PATH),
    }

    found = {
        name: [word for word in RETIRED_VIEWER_WORDS if mentions_word(word, text)]
        for name, text in sources.items()
    }

    assert all(text != "" for text in sources.values())
    assert found == {name: [] for name in sources}


def test_viewer_sources_have_no_notes_wording_or_wait_colors():
    sources = (read_traces(), read_source(STATS_PATH), read_source(DASHBOARD_PATH))

    assert [text for text in sources if re.search(r"\bnotas?\b|bar-wait|--wait-|trace-wait", text)] == []


def test_dashboard_never_reads_the_pause_of_a_job():
    page = read_source(DASHBOARD_PATH)

    assert page != ""
    assert "job.pause" not in page
    assert ".pause" not in page


def test_job_meta_template_carries_the_cost_and_both_views_fill_it_with_the_shared_formatter():
    text = read_traces()
    meta = re.search(r'const TEXT_JOB_META = "([^"]*)";', text).group(1)

    assert "{cost}" in meta
    assert re.search(r"cost: formatUsd\(job\.cost_usd\)", text) is not None


def test_format_usd_is_shared_and_shows_the_dash_for_a_missing_value():
    text = read_traces()
    shared = re.search(r"window\.harnessShared = \{(.*?)\};", text, re.DOTALL).group(1)
    body = function_body(text, "formatUsd")

    assert re.search(r"\bformatUsd\b", shared) is not None
    assert "TEXT_NO_VALUE" in body and re.search(r"=== null", body) is not None
    assert "toLocaleString" in body


END_RESULT_KEYS = [board.RESULT_APPROVED, board.RESULT_ESCALATED, board.RESULT_STOPPED]
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed; the behavior tests run the real JavaScript")
ENDED_STATUS_PHRASE = "La corrida terminó y el visor se apagó"
TABLERO_COMMAND = "/fabrica:tablero"
INDICATOR_COUNT = 8
INDICATOR_SOURCES = ("statusIndicator", "formatCompactCount", "formatStartedAt", "liveDuration", "fill")
INDICATOR_CONSTANTS = (
    "TEXT_NO_VALUE", "STATUS_INDICATORS", "STATUS_INDICATOR_DEFAULT", "TEXT_STARTED_AT", "COMPACT_UNITS",
    "SECOND_MS", "COMPACT_DECIMALS", "LOCALE",
)


def run_js(expression: str, sources: tuple = INDICATOR_SOURCES, constants: tuple = INDICATOR_CONSTANTS):
    """Run the given helpers of ``traces.js`` with node and return the JSON of ``expression``."""
    text = read_traces()
    declared = []
    for name in constants:
        found = re.search(rf"^const {name} = .*?;\n", text, re.MULTILINE | re.DOTALL)
        if found:
            declared.append(found.group(0))
    functions = [function_body(text, name) for name in sources]
    script = "\n".join(declared + functions + [f"console.log(JSON.stringify({expression}));"])
    env = {"TZ": "UTC", "PATH": "/usr/bin:/bin"}
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30, env=env)
    return json.loads(done.stdout)


def test_the_end_notice_is_gone_and_the_indicators_replace_it():
    text = read_traces()

    assert "paintRunEnd" not in text
    assert "tracesElements.end" not in text
    assert "traces-end" not in text
    assert "CLASS_END_" not in text and "TEXT_END_" not in text
    assert function_body(text, "paintIndicators") != ""


def test_the_ended_status_text_says_the_viewer_is_off_and_names_the_rescued_copy_command():
    text = read_traces()

    match = re.search(r'const TEXT_STATUS_ENDED = "([^"]+)";', text)

    assert match is not None
    assert ENDED_STATUS_PHRASE in match.group(1)
    assert TABLERO_COMMAND in text


def test_paint_indicators_builds_the_eight_capsules_without_injecting_html():
    text = read_traces()
    body = function_body(text, "paintIndicators")

    assert "tracesElements.indicators" in body
    assert "replaceChildren" in body and "el(" in body
    assert all(api not in text for api in HTML_INJECTION_APIS)
    assert "tokens_detail" in text and "cache_read" in text and "cache_creation" in text
    assert "svg(" in text
    assert len(re.findall(r"indicatorCapsule\(", body)) >= INDICATOR_COUNT


def test_the_status_capsule_links_the_pull_request_only_through_safe_pull_request_url():
    text = read_traces()
    body = function_body(text, "paintIndicators") + function_body(text, "statusCapsule")

    assert "pr_url" in body and "safePullRequestUrl(" in body
    assert "noopener noreferrer" in body
    assert "href" in body
    assert re.search(r'link\.target\s*=\s*"_blank"', body) is not None


def test_end_seen_is_set_when_the_selected_job_is_not_running_and_the_indicators_are_painted_on_poll_and_select():
    text = read_traces()

    assert re.search(r"endSeen:\s*false", text) is not None
    assert "state.endSeen = true" in text
    assert "paintIndicators(" in function_body(text, "refreshJobs")
    assert "paintIndicators(" in function_body(text, "selectJob")


def test_the_live_clock_uses_its_own_one_second_timer_that_is_cleared():
    text = read_traces()

    assert re.search(r"setInterval\([^;]*CLOCK_INTERVAL_MS", text) is not None
    assert re.search(r"const CLOCK_INTERVAL_MS = 1000;", text) is not None
    assert "clearInterval(" in function_body(text, "stopClock")
    assert "stopClock(" in function_body(text, "paintIndicators")


@needs_node
@pytest.mark.parametrize("status, text, variant", [
    ("approved", "aceptada", "ok"),
    ("stopped", "cortada", "bad"),
    ("escalated", "rechazada", "bad"),
    ("running", "en curso", "info"),
    ("anything-else", "rechazada", "bad"),
])
def test_status_indicator_maps_each_status_to_its_text_and_variant(status, text, variant):
    result = run_js(f"statusIndicator({json.dumps(status)})")

    assert result == {"text": text, "variant": variant}


@needs_node
@pytest.mark.parametrize("value, expected", [
    (950, "950"), (12345, "12,3 k"), (3400000, "3,4 M"), (None, "\u2014"), (0, "0"),
])
def test_format_compact_count_abbreviates_thousands_and_millions(value, expected):
    assert run_js(f"formatCompactCount({json.dumps(value)})") == expected


@needs_node
def test_format_started_at_gives_the_day_month_and_time_and_a_dash_when_missing():
    started = run_js('formatStartedAt("2026-12-12T18:23:46Z")')

    assert re.fullmatch(r"inició 12 \S+ 18:23:46", started) is not None
    assert run_js("formatStartedAt(null)") == "\u2014"


@needs_node
def test_live_duration_adds_the_time_since_the_last_poll_to_the_reported_duration():
    assert run_js("liveDuration(60, 1000, 4500)") == 63.5
    assert run_js("liveDuration(60, 1000, 500)") == 60


def test_poll_traces_says_the_viewer_is_off_only_after_seeing_the_end():
    body = function_body(read_traces(), "pollTraces")

    assert "state.endSeen" in body
    assert "TEXT_STATUS_ENDED" in body
    assert "TEXT_STATUS_RETRYING" in body
    assert body.index("state.endSeen") < body.index("TEXT_STATUS_RETRYING", body.index("state.endSeen"))


def test_run_end_events_have_a_spanish_kind_label():
    assert board.TRACE_KIND_RUN_END in label_map_keys(read_traces(), "KIND_LABELS")


def test_code_and_explorer_have_labels_and_bar_classes():
    text = read_traces()
    dashboard = read_source(DASHBOARD_PATH)

    assert re.search(r'"code": "Código"', text) is not None
    assert re.search(r'"explorer": "Explorador"', text) is not None
    known = re.search(r"const KNOWN_BAR_CLASSES = \[(.*?)\];", text).group(1)
    assert '"explorer"' in known and '"code"' in known
    assert ".bar-explorer" in dashboard and ".bar-code" in dashboard


def test_actors_are_labeled_code_and_not_orchestrator():
    text = read_traces()
    block = re.search(r"const ACTOR_LABELS = \{(.*?)\};", text, re.DOTALL).group(1)

    assert '"orchestrator": "código"' in block
    assert "orquestador" not in block


def test_coordinator_phase_and_gate_events_have_labels():
    text = read_traces()

    assert {"phase", "gate"} <= set(
        label_map_keys(text, "KIND_LABELS")
    )


def test_batch_and_group_wording_is_gone_from_the_cascade():
    text = read_traces()

    assert "Tanda" not in text
    assert "laneGroup" not in text
    assert "groupLanes" not in text
    assert "TEXT_GROUP_SESSION" not in text


def test_the_code_lane_is_not_an_extra_lane():
    text = read_traces()
    body = function_body(text, "extraLanes")

    assert body != ""
    assert "LANE_CODE" in body
    assert "AGENT_ROW_ORDER" in body
    assert "extraLanes(" in function_body(text, "renderCascade")


def test_agent_rows_are_declared_in_flow_order_with_label_phase_phrase_and_icon():
    text = read_traces()

    order = re.search(r"const AGENT_ROW_ORDER = \[(.*?)\];", text)
    assert order is not None
    assert re.findall(r'"([^"]+)"', order.group(1)) == ["explorer", "planner", "implementer", "reviewer", "test-reviewer"]
    for map_name in ("AGENT_ROW_PHASES", "AGENT_ROW_PHRASES"):
        assert label_map_keys(text, map_name) == ["explorer", "planner", "implementer", "reviewer", "test-reviewer"]


def test_render_cascade_draws_a_fixed_row_per_agent_even_without_lanes():
    text = read_traces()
    body = function_body(text, "renderCascade")

    assert "AGENT_ROW_ORDER" in body
    assert "TEXT_NO_LANES" not in text
    assert "buildAgentRow(" in body
    assert "buildCascadeHeader(" in body


def test_an_agent_row_has_the_same_style_whether_or_not_the_agent_took_part():
    body = function_body(read_traces(), "buildAgentRow")

    assert body != ""
    assert "opacity" not in body
    assert "hidden" not in body
    assert "dim" not in body.lower()
    assert 'class": "agent-row"' in body


def test_rounds_come_from_the_agent_run_events_of_the_session_of_the_lane():
    text = read_traces()
    body = function_body(text, "roundsOf")

    assert body != ""
    assert "KIND_AGENT_RUN" in body
    assert "detail.session_id" in body
    assert "duration_s" in body
    assert "lane.running" in body
    assert 'const KIND_AGENT_RUN = "agent_run";' in text


def test_a_lane_without_agent_run_events_falls_back_to_one_round_with_its_span():
    body = function_body(read_traces(), "roundsOf")

    assert "laneSpan(lane)" in body
    assert body.count("return") >= 2
    assert "runs.length === 0" in body or "runs.length < 1" in body


def test_a_round_box_shows_state_phase_phrase_duration_marks_and_the_revision_label():
    text = read_traces()
    body = function_body(text, "buildRoundBox")

    for needle in ("TEXT_ROUND_OK", "TEXT_ROUND_FAILED", "TEXT_ROUND_RUNNING", "AGENT_ROW_PHASES", "AGENT_ROW_PHRASES",
                   "formatDuration(", "TEXT_CLOCK", "callsOf(", "buildToolMark(", "TEXT_ROUND_REVISION"):
        assert needle in body, needle
    assert 'const TEXT_ROUND_REVISION = "revisión {k}";' in text
    assert "round.number - 1" in body


def test_a_round_box_takes_the_color_of_its_agent_and_has_no_accent_nor_separate_duration_line():
    text = read_traces()
    body = function_body(text, "buildRoundBox")

    assert "agentColorClass(" in body
    for retired in ("round-accent", "ACCENT_HEIGHT", "ROUND_LINE_DURATION", "round-duration"):
        assert retired not in body, retired
        assert retired not in text, retired
    assert "captionParts(" in body


def test_the_round_title_line_has_state_and_phase_on_the_left_and_the_clock_with_the_duration_on_the_right():
    body = function_body(read_traces(), "buildRoundBox")

    assert "TEXT_ROUND_TITLE" in body
    assert "TEXT_CLOCK" in body
    assert "formatDuration(" in body
    assert "text-anchor" in body
    assert "end" in body.split("text-anchor", 1)[1][:20]
    assert "AGENT_ROW_PHRASES" in body


def test_a_round_with_an_error_is_marked_with_the_error_class_and_a_running_one_is_dashed():
    text = read_traces()
    rounds = function_body(text, "roundsOf")
    box = function_body(text, "buildRoundBox")

    assert "detail.error" in rounds
    assert "is_error" in rounds
    assert "round-error" in box
    assert "round-running" in box


def test_a_round_box_is_clickable_and_opens_the_agent_detail():
    body = function_body(read_traces(), "buildRoundBox")

    assert "makeClickable(" in body
    assert "selectAgent(lane)" in body


def test_the_left_column_shows_the_model_and_the_context_percent_or_a_dash():
    text = read_traces()
    body = function_body(text, "buildRowHeader")

    assert body != ""
    assert "context_percent" in body
    assert "TEXT_NO_VALUE" in body
    assert "buildModelLogo(" in body
    assert 'const TEXT_CONTEXT_PERCENT = "CONTEXTO {percent} %";' in text


def test_the_header_names_project_run_and_phase_and_shows_live_only_while_running():
    text = read_traces()
    body = function_body(text, "buildCascadeHeader")

    assert body != ""
    assert 'const TEXT_HEADER_PATH = "{project} › {run} › {phase}";' in text
    assert "STATUS_RUNNING" in body
    assert "TEXT_LIVE" in body
    assert 'const TEXT_LIVE = "en vivo";' in text
    assert "run_id" in body and "branch" in body


def test_a_chosen_run_without_cache_shows_the_loading_text_and_no_run_the_pick_text():
    text = read_traces()
    body = function_body(text, "paintSelection")

    assert 'const TEXT_LOADING_RUN = "Cargando la corrida…";' in text
    assert "TEXT_LOADING_RUN" in body
    assert "TEXT_PICK_JOB" in body
    assert "state.jobId === null" in body
    assert body.index("state.jobId === null") < body.index("TEXT_LOADING_RUN")


def test_the_time_lines_cross_the_whole_grid():
    body = function_body(read_traces(), "buildAxis")

    assert "gridHeight" in body
    assert "axis-grid" in body


def test_extra_lanes_still_use_the_simple_bar_and_label():
    body = function_body(read_traces(), "renderCascade")

    assert "buildLaneLabel(" in body
    assert "buildBar(" in body


def test_the_code_lane_asks_for_no_tools():
    body = function_body(read_traces(), "refreshAgentTools")

    assert body != ""
    assert "LANE_CODE" in body
    assert body.index("LANE_CODE") < body.index("getJson(")


def test_main_flow_starts_polling_on_load_without_tabs():
    body = function_body(read_traces(), "init")

    assert body != ""
    assert "startPolling(" in body
    assert "applyHash(" in body


def test_polling_is_stopped_while_the_page_is_hidden_and_restarted_when_visible():
    text = read_traces()
    loop = function_body(text, "pollTraces")
    restart = function_body(text, "onVisibilityChange")

    assert "document.hidden" in loop
    assert "setTimeout(pollTraces, POLL_INTERVAL_MS)" in loop
    assert "document.hidden" in restart
    assert "startPolling(" in restart
    assert 'document.addEventListener("visibilitychange", onVisibilityChange)' in text


def test_only_runs_that_are_running_or_never_loaded_are_asked_for():
    text = read_traces()
    needs = function_body(text, "needsRefresh")
    loop = function_body(text, "refreshRuns")

    assert "STATUS_RUNNING" in needs
    assert "state.cache.has(" in needs
    assert "needsRefresh(" in loop
    assert loop.index("needsRefresh(") < loop.index("refreshRun(")


def test_closed_runs_are_cached_after_one_load():
    body = function_body(read_traces(), "refreshRun")

    assert "state.cache.set(" in body or "state.cache.get(" in body
    assert "SUFFIX_TIMELINE" in body
    assert "refreshAgentTools(" in body


HASH_CONSTANTS = ("HASH_PREFIX", "HASH_SEPARATOR")
REMOVED_VIEWER_NAMES = (
    "notifyRunEnd", "setupNotifyButton", "traces-notify", "notifiedJobs", "runningSeen", "Notification",
    "buildPhaseBlock", "selectPhase", "phaseId", "TEXT_GROUP_PHASES", "TEXT_STATUS_ONLINE", "GROUP_HEIGHT",
    "eventsInBlock", "costsOfBlock", "selectedBlock", "phaseStatus",
)
CODE_ROW_TITLE = "Código"
CODE_ROW_SUBTITLE = "orquestador"


def run_hash(expression: str, location_hash: str):
    """Evaluate an expression with ``readHash`` and ``writeHash`` loaded and a fake ``location``; return its JSON."""
    text = read_traces()
    constants = [re.search(rf"^const {name} = .*?;$", text, re.MULTILINE).group(0) for name in HASH_CONSTANTS]
    functions = [function_body(text, name) for name in ("readHash", "writeHash")]
    script = "\n".join(
        ["const location = { hash: " + json.dumps(location_hash) + " };", "const state = { jobId: 'LLT-1-algo' };"]
        + constants + functions + [f"console.log(JSON.stringify({expression}));"]
    )
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(done.stdout)


def test_the_cascade_has_no_phase_row_and_the_code_row_starts_below_the_axis():
    body = function_body(read_traces(), "renderCascade")

    assert "buildPhaseBlock" not in body
    assert "TEXT_GROUP_PHASES" not in body
    assert "GROUP_HEIGHT" not in body
    assert "phaseHeight" not in body
    assert "buildCodeRow(entry, y, scale, codeSpan)" in body
    assert "let y = AXIS_HEIGHT;" in body


def test_the_scale_no_longer_counts_phase_blocks():
    body = function_body(read_traces(), "renderCascade")

    assert "concat(stepSpans, run === null" in body


def test_traces_js_has_no_dead_notification_or_phase_row_code():
    text = read_traces()

    found = [name for name in REMOVED_VIEWER_NAMES if name in text]

    assert found == []


def test_the_header_keeps_the_phase_labels_of_the_last_phase_event():
    text = read_traces()

    assert label_map_keys(text, "PHASE_LABELS") == ["planning", "implementing", "reviewing", "returned", "closing"]
    assert "phaseBlocks(" in function_body(text, "renderCascade")
    assert "PHASE_LABELS" in function_body(text, "buildCascadeHeader")


def test_the_code_row_is_titled_code_with_the_subtitle_orchestrator():
    text = read_traces()
    body = function_body(text, "buildCodeRow")

    assert f'const TEXT_CODE_TITLE = "{CODE_ROW_TITLE}";' in text
    assert f'const TEXT_CODE_SUBTITLE = "{CODE_ROW_SUBTITLE}";' in text
    assert "TEXT_CODE_TITLE" in body and "TEXT_CODE_SUBTITLE" in body


def test_poll_traces_leaves_the_status_empty_on_an_answer_and_keeps_the_offline_text():
    body = function_body(read_traces(), "pollTraces")

    assert "toLocaleTimeString" not in body
    assert "offlineText()" in body
    assert 'reachable ? "" : offlineText()' in body


def test_read_hash_returns_only_the_run_even_for_an_old_hash_with_a_phase():
    assert run_hash("readHash()", "#LLT-1-algo/implementing-1") == {"job": "LLT-1-algo"}
    assert run_hash("readHash()", "#LLT-1-algo") == {"job": "LLT-1-algo"}


def test_read_hash_returns_null_for_an_empty_or_malformed_hash():
    assert run_hash("readHash()", "") is None
    assert run_hash("readHash()", "#%E0%A4%A") is None


def test_write_hash_writes_only_the_run():
    assert run_hash("(writeHash(), location.hash)", "") == "#LLT-1-algo"


def test_the_hash_listener_and_select_job_keep_the_selection_in_the_url():
    text = read_traces()

    assert 'addEventListener("hashchange"' in text
    assert "writeHash(" in function_body(text, "selectJob")
    assert "phase" not in function_body(text, "writeHash").lower()


def test_a_hash_with_an_unknown_run_or_odd_text_is_ignored():
    body = function_body(read_traces(), "applyHash")

    assert body != ""
    assert "state.jobs.find(" in body
    assert "return" in body
    assert "innerHTML" not in body and "eval(" not in body


def test_tool_marks_are_drawn_per_call_and_red_when_the_call_failed():
    text = read_traces()
    body = function_body(text, "buildToolMark")

    assert "tool-mark" in body
    assert "STATUS_ERROR" in body and "tool-mark-error" in body
    assert "started_at" in body
    assert "buildToolMark(" in function_body(text, "buildBar")
    assert "callsOf(entry" in function_body(text, "renderCascade")


def test_each_lane_shows_the_logo_of_its_model_with_a_generic_fallback_and_no_external_resource():
    text = read_traces()
    family = function_body(text, "modelFamily")
    logo = function_body(text, "buildModelLogo")
    label_body = function_body(text, "buildLaneLabel")

    for name in ("opus", "sonnet", "haiku"):
        assert f'"{name}"' in text
    assert "MODEL_FAMILIES" in family
    assert "MODEL_FAMILY_GENERIC" in family
    assert "svg(" in logo and "model-logo" in logo
    assert "<image" not in text and "xlink:href" not in text
    assert "buildModelLogo(" in label_body
    assert "lane.model" in label_body


def test_the_detail_lists_the_gates_of_the_step_or_the_code_lane_and_the_tools_of_an_agent():
    text = read_traces()
    body = function_body(text, "paintDetail")
    gates = function_body(text, "buildGateList")

    assert body != ""
    assert "buildGateList(" in body and "buildToolList(" in body
    assert "KIND_GATE" in body
    assert "detail.checked" in gates and "detail.passed" in gates


def test_cards_show_the_request_a_mini_timeline_state_and_chips():
    text = read_traces()
    cards = function_body(text, "paintCards")

    assert "buildMiniTimeline(" in cards
    assert "run-card" in cards and "chip" in cards
    assert "formatDuration(" in cards and "formatCount(" in cards and "formatUsd(" in cards
    assert "label(JOB_STATUS_LABELS" in cards
    assert "selectJob(" in cards


def test_the_cascade_no_longer_fetches_the_costs_of_the_job_stats():
    text = read_traces()

    assert "SUFFIX_STATS" not in text
    assert "refreshCosts" not in text
    assert "buildCostBlock" not in text


def test_stats_js_no_longer_depends_on_a_tab_and_shares_its_cost_rows():
    text = read_source(STATS_PATH)
    shared = re.search(r"Object\.assign\(window\.harnessShared, \{(.*?)\}\);", text, re.DOTALL)

    assert text != ""
    assert "TAB_STATS" not in text and "EVENT_TAB_SHOWN" not in text
    assert shared is not None and "costRows" in shared.group(1)
    assert 'getElementById("stats-section")' in text
    assert '"toggle"' in text


def test_cards_are_hidden_when_there_is_exactly_one_run():
    text = read_traces()
    cards = function_body(text, "paintCards")

    assert re.search(r"const SINGLE_JOB_COUNT = 1;", text)
    assert re.search(r"cards\.hidden\s*=\s*jobs\.length === SINGLE_JOB_COUNT", cards)
    assert cards.index("cards.hidden") < cards.index("state.cardsSignature = signature")


def test_the_hidden_cards_container_is_not_overridden_by_its_flex_display():
    text = read_source(DASHBOARD_PATH)

    assert re.search(r"#runs-cards\[hidden\]\s*\{\s*display:\s*none", text)


def test_a_single_run_is_selected_automatically_after_the_hash_is_applied():
    body = function_body(read_traces(), "refreshJobs")
    applied = body.index("applyHash();")
    auto = re.search(r"state\.jobId === null && state\.jobs\.length === SINGLE_JOB_COUNT", body)

    assert auto is not None and auto.start() > applied
    assert "selectJob(state.jobs[0])" in body[auto.start():]
    assert body.index("selectJob(state.jobs[0])") < body.index("state.jobSummary = current")


PREPARING_TEXT = "Preparando la corrida…"


def get_jobs_payload(server) -> dict:
    """Return the JSON answer of ``/api/jobs`` of a started server, asking with a loopback ``Host``."""
    port = server.server_address[1]
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/api/jobs", headers={"Host": "127.0.0.1:%d" % port})
        return json.loads(connection.getresponse().read())
    finally:
        connection.close()
        thread.join(timeout=5)
        server.server_close()


def test_live_viewer_marks_the_jobs_answer_as_live(tmp_path):
    server = trace_server.create_server(str(tmp_path), 0, bind=trace_server.BIND_ALL)

    payload = get_jobs_payload(server)

    assert payload["live"] is True
    assert payload["traces"] is False


def test_loopback_board_does_not_mark_the_jobs_answer_as_live(tmp_path):
    server = trace_server.create_server(str(tmp_path), 0)

    payload = get_jobs_payload(server)

    assert "live" not in payload


def test_preparing_text_is_spanish_and_shown_only_for_a_live_viewer_without_jobs():
    text = read_traces()
    body = function_body(text, "showTracesNotice")

    assert f'const TEXT_PREPARING = "{PREPARING_TEXT}";' in text
    assert "TEXT_PREPARING" in body
    assert re.search(r"\.live\s*===\s*true", body) is not None
    assert "TEXT_NO_TRACES" in body


def test_preparing_notice_has_an_activity_indicator_in_the_dashboard():
    dashboard = read_source(DASHBOARD_PATH)

    assert "#traces-notice.busy" in dashboard
    assert "@keyframes" in dashboard


def test_tooltip_shows_the_context_with_and_without_percent_in_spanish():
    text = read_traces()
    tooltip = function_body(text, "laneTooltip")

    assert "context_tokens" in tooltip
    assert "context_percent" in tooltip
    assert "Contexto: {tokens} tokens ({percent} %)" in text
    assert "Contexto: {tokens} tokens" in text


ROUND_SOURCES = ("laneSpan", "roundsOf")
ROUND_CONSTANTS = ("KIND_AGENT_RUN", "MAIN_AGENT_PREFIX", "SECOND_MS")
BASE_TIME = "2026-01-01T00:00:00Z"
SESSION_ID = "s1"
LANE_ID = "main:s1"
RUN_SECONDS = 30
SECOND_MS = 1000


def run_rounds(events: list[dict], lane: dict) -> list[dict]:
    """Run ``roundsOf`` from ``traces.js`` with node over the given events and lane; return its rounds."""
    text = read_traces()
    constants = [re.search(rf"^const {name} = .*?;$", text, re.MULTILINE).group(0) for name in ROUND_CONSTANTS]
    functions = [function_body(text, name) for name in ROUND_SOURCES]
    script = "\n".join(constants + functions + [
        f"console.log(JSON.stringify(roundsOf({{ events: {json.dumps(events)} }}, {json.dumps(lane)})));"
    ])
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(done.stdout)


def agent_run(at: str, seconds, **detail) -> dict:
    """Build an ``agent_run`` event of the session ``s1`` that ended at ``at``."""
    return {"kind": "agent_run", "at": at, "detail": {"session_id": SESSION_ID, "duration_s": seconds, **detail}}


def lane(**fields) -> dict:
    """Build a lane of the session ``s1`` that starts at the base time and lasts two minutes."""
    return {"agent_id": LANE_ID, "started_at": BASE_TIME, "duration_seconds": 120, **fields}


def epoch(text: str) -> int:
    """Return the milliseconds since the epoch of an ISO time."""
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * SECOND_MS)


@needs_node
def test_each_agent_run_is_a_round_that_starts_at_its_end_minus_its_duration():
    end = "2026-01-01T00:01:00Z"

    rounds = run_rounds([agent_run(end, RUN_SECONDS)], lane())

    assert rounds == [{
        "number": 1, "start": epoch(end) - RUN_SECONDS * SECOND_MS, "end": epoch(end), "running": False, "failed": False,
    }]


@needs_node
def test_rounds_are_numbered_in_time_order_even_if_the_events_arrive_shuffled():
    first, second = "2026-01-01T00:00:30Z", "2026-01-01T00:01:30Z"

    rounds = run_rounds([agent_run(second, RUN_SECONDS), agent_run(first, RUN_SECONDS)], lane())

    assert [(item["number"], item["end"]) for item in rounds] == [(1, epoch(first)), (2, epoch(second))]


@needs_node
def test_a_round_fails_with_an_error_text_or_with_is_error_but_not_with_empty_values():
    events = [
        agent_run("2026-01-01T00:00:30Z", RUN_SECONDS, error="timeout", is_error=None),
        agent_run("2026-01-01T00:01:00Z", RUN_SECONDS, error=None, is_error=True),
        agent_run("2026-01-01T00:01:30Z", RUN_SECONDS, error=None, is_error=False),
    ]

    rounds = run_rounds(events, lane())

    assert [item["failed"] for item in rounds] == [True, True, False]


@needs_node
def test_a_running_lane_adds_an_open_round_after_the_last_agent_run():
    last = "2026-01-01T00:01:00Z"

    rounds = run_rounds([agent_run(last, RUN_SECONDS)], lane(running=True))

    assert len(rounds) == 2
    assert rounds[1] == {"number": 2, "start": epoch(last), "end": epoch(BASE_TIME) + 120 * SECOND_MS, "running": True, "failed": False}


@needs_node
def test_a_finished_lane_adds_no_open_round():
    rounds = run_rounds([agent_run("2026-01-01T00:01:00Z", RUN_SECONDS)], lane(running=False))

    assert len(rounds) == 1


@needs_node
def test_a_lane_without_agent_runs_is_one_round_with_the_span_of_the_lane():
    rounds = run_rounds([], lane(running=True))

    assert rounds == [{
        "number": 1, "start": epoch(BASE_TIME), "end": epoch(BASE_TIME) + 120 * SECOND_MS, "running": True, "failed": False,
    }]


@needs_node
def test_agent_runs_of_other_sessions_are_ignored():
    other = agent_run("2026-01-01T00:01:00Z", RUN_SECONDS)
    other["detail"]["session_id"] = "other"

    rounds = run_rounds([other], lane())

    assert len(rounds) == 1
    assert rounds[0]["end"] == epoch(BASE_TIME) + 120 * SECOND_MS


@needs_node
def test_an_agent_run_without_a_measured_duration_falls_back_to_the_single_round_of_the_lane():
    broken = agent_run("2026-01-01T00:01:00Z", None)

    rounds = run_rounds([agent_run("2026-01-01T00:00:30Z", RUN_SECONDS), broken], lane())

    assert rounds == [{
        "number": 1, "start": epoch(BASE_TIME), "end": epoch(BASE_TIME) + 120 * SECOND_MS, "running": False, "failed": False,
    }]


COORDINATOR_STEP_NAMES = (
    "create_branch", "suite_base", "untouched", "tdd", "paths", "size", "suite_head", "red_green",
    "repo_untouched", "combine", "version_commit", "summary", "summary_commit", "push", "pull_request",
)


def test_step_labels_cover_every_coordinator_and_launcher_step():
    import launch_steps
    import review_cycle
    import review_round
    import run_flow
    import closing

    text = read_traces()
    table = re.search(r"const STEP_LABELS = \{(.*?)\};", text, re.S)
    assert table is not None
    keys = set(re.findall(r"^\s*(\w+):", table.group(1), re.M))
    assert set(COORDINATOR_STEP_NAMES) | set(launch_steps.STEP_NAMES) <= keys
    assert run_flow.STEP_CREATE_BRANCH in keys
    assert {review_cycle.STEP_SUITE_BASE, review_cycle.STEP_SUITE_HEAD, review_cycle.STEP_RED_GREEN} <= keys
    assert {review_round.STEP_REPO_UNTOUCHED, review_round.STEP_COMBINE} <= keys
    assert {closing.TRACE_STEP_PUSH, closing.TRACE_STEP_PULL_REQUEST, closing.TRACE_STEP_SUMMARY} <= keys


def test_the_cascade_draws_the_code_row_before_the_agent_rows_without_a_condition():
    body = function_body(read_traces(), "renderCascade")

    assert "buildCodeRow(" in body
    assert body.index("buildCodeRow(") < body.index("AGENT_ROW_ORDER.forEach")
    assert "CODE_ROW_HEIGHT" in body.split("gridHeight =")[1].split(";")[0]


def test_the_code_row_draws_each_step_with_scale_result_duration_and_click():
    text = read_traces()
    row = function_body(text, "buildCodeRow")
    box = function_body(text, "buildStepBox")

    assert "stepBoxes(" in row
    assert "buildStepBox(" in row
    assert "scale" in box
    assert "TEXT_ROUND_OK" in box and "TEXT_ROUND_FAILED" in box
    assert "formatDuration(" in box
    assert "makeClickable(" in box
    assert "textContent" in box
    assert "step-mark" in box


def test_step_boxes_turn_steps_without_valid_times_and_old_gates_into_marks():
    body = function_body(read_traces(), "stepBoxes")

    assert body != ""
    assert "Number.isFinite" in body
    assert "KIND_GATE" in body
    assert "mark" in body


def test_gaps_without_agents_or_steps_are_python_other_and_the_last_one_runs():
    text = read_traces()
    row = function_body(text, "buildCodeRow")
    gap = function_body(text, "buildGapBox")

    assert function_body(text, "uncoveredGaps") != ""
    assert "roundsOf(" in function_body(text, "agentIntervals")
    assert "agentIntervals(" in row and "uncoveredGaps(" in row
    assert "STATUS_RUNNING" in row
    assert "step-other" in gap
    assert "TEXT_CODE_OTHER" in gap
    assert "step-running" in gap
    assert re.search(r'const TEXT_CODE_OTHER = "Python \(otro\)"', text)



def test_paint_detail_shows_the_chosen_step_with_its_gates():
    body = function_body(read_traces(), "paintDetail")

    assert "selectedStep(" in body
    assert "state.stepId" in function_body(read_traces(), "selectedStep")
    assert "buildStepDetail(" in body
    detail = function_body(read_traces(), "buildStepDetail")
    assert "KIND_GATE" in function_body(read_traces(), "gatesOfStep")
    assert "gatesOfStep(" in detail
    assert "buildGateList(" in detail


def test_dashboard_styles_the_code_row_with_theme_variables():
    text = read_source(DASHBOARD_PATH)

    for name in (".step-box", ".step-other", ".step-running", ".step-error", ".step-mark"):
        assert name in text
    rules = [line for line in text.splitlines() if line.startswith((".step-", ".cascade .step-"))]
    used = set(re.findall(r"var\(--([\w-]+)\)", "\n".join(rules)))
    assert used
    assert all(text.count("--" + name + ":") >= 2 for name in used)


def test_choosing_another_run_or_a_hash_clears_the_selected_step():
    text = read_traces()

    assert "state.stepId = null" in function_body(text, "selectJob")
    assert "state.stepId = null" in function_body(text, "applyHash")


CODE_ROW_CONSTANTS = (
    "LANE_CODE", "KIND_GATE", "KIND_AGENT_RUN", "MAIN_AGENT_PREFIX", "SECOND_MS", "STEP_ID_PREFIX", "GATE_ID_PREFIX",
    "COORDINATOR_ACTOR", "STEP_RESULT_OK", "STEP_RESULT_FAILED", "TEXT_NO_VALUE", "GAP_MIN_MS", "STATUS_RUNNING", "AGENT_ROW_ORDER",
)
CODE_ROW_FUNCTIONS = (
    "laneSpan", "roundsOf", "codeLaneOf", "stepBoxes", "mergeIntervals", "uncoveredGaps", "runSpan", "agentIntervals",
    "extraLanes",
)
RUN_START = "2026-01-01T00:00:00Z"
RUN_END = "2026-01-01T00:01:40Z"
RUN_TOTAL_SECONDS = 100


def run_code_row(expression: str):
    """Evaluate a JavaScript expression with the pure code-row functions of ``traces.js`` loaded; return its JSON."""
    text = read_traces()
    constants = [re.search(rf"^const {name} = .*?;$", text, re.MULTILINE).group(0) for name in CODE_ROW_CONSTANTS]
    functions = [function_body(text, name) for name in CODE_ROW_FUNCTIONS]
    script = "\n".join(constants + functions + [f"console.log(JSON.stringify({expression}));"])
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(done.stdout)


def at(second: int) -> str:
    """Return the ISO time ``second`` seconds after the run start."""
    return datetime.fromtimestamp(epoch(RUN_START) / SECOND_MS + second, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def agent_lane(start: int, seconds: int) -> dict:
    """Build an explorer lane without agent_run events that starts ``start`` seconds into the run."""
    return {"agent_id": f"main:a{start}", "agent_type": "explorer", "started_at": at(start), "duration_seconds": seconds}


def summary(status: str = "approved", total=RUN_TOTAL_SECONDS) -> dict:
    return {"started_at": RUN_START, "ended_at": RUN_END, "status": status, "duration_seconds": total}


def gaps(intervals: list[tuple[int, int]], start: int = 0, end: int = 10) -> list[list[int]]:
    """Return the gaps of ``[start, end]`` seconds not covered by the intervals, in seconds."""
    ms = [{"start": a * SECOND_MS, "end": b * SECOND_MS} for a, b in intervals]
    found = run_code_row(f"uncoveredGaps({start * SECOND_MS}, {end * SECOND_MS}, {json.dumps(ms)})")
    return [[item["start"] // SECOND_MS, item["end"] // SECOND_MS] for item in found]


@needs_node
def test_uncovered_gaps_returns_the_whole_span_when_nothing_covers_it():
    assert gaps([]) == [[0, 10]]


@needs_node
def test_uncovered_gaps_merges_overlapping_intervals_and_keeps_the_gaps_between_them():
    assert gaps([(1, 3), (2, 5), (7, 8)]) == [[0, 1], [5, 7], [8, 10]]


@needs_node
def test_uncovered_gaps_ignores_a_gap_shorter_than_the_minimum_and_keeps_one_of_exactly_the_minimum():
    half = run_code_row("uncoveredGaps(0, 10000, [{start: 500, end: 9500}])")

    assert half == [{"start": 0, "end": 500}, {"start": 9500, "end": 10000}]
    assert run_code_row("uncoveredGaps(0, 10000, [{start: 499, end: 9501}])") == []


@needs_node
def test_uncovered_gaps_clips_intervals_that_leave_the_span():
    assert gaps([(-5, 2), (9, 20)]) == [[2, 9]]


@needs_node
def test_run_span_is_until_now_while_running_and_until_the_end_otherwise():
    done = run_code_row(f"runSpan({json.dumps(summary())})")
    live = run_code_row(f"runSpan({json.dumps(summary('running'))})")

    assert done == {"start": epoch(RUN_START), "end": epoch(RUN_END)}
    assert live["end"] > epoch(RUN_END)
    assert run_code_row("runSpan(null)") is None
    assert run_code_row('runSpan({started_at: "bad", status: "approved"})') is None


def boxes(steps=None, events=None) -> list[dict]:
    lane_code = {"lane_kind": "code", "steps": steps} if steps is not None else {"lane_kind": "code"}
    entry = {"timeline": [lane_code], "events": events or []}
    return run_code_row(f"stepBoxes({json.dumps(entry)})")


def step(name: str, start, end, result: str = "ok") -> dict:
    return {"step": name, "started_at": start, "ended_at": end, "duration_seconds": 1, "result": result, "detail": None}


@needs_node
def test_a_step_with_valid_times_is_a_box_and_one_without_them_is_a_mark_at_its_known_end():
    found = boxes([step("push", at(1), at(3)), step("tdd", None, at(5)), step("size", "bad", "worse")])

    assert [(item["id"], item["mark"]) for item in found] == [("step-0", False), ("step-1", True)]
    assert found[0]["end"] - found[0]["start"] == 2 * SECOND_MS
    assert found[1]["start"] == found[1]["end"] == epoch(at(5))


@needs_node
def test_a_step_that_ends_before_it_starts_is_a_mark():
    found = boxes([step("push", at(5), at(3))])

    assert found[0]["mark"] is True


@needs_node
def test_old_data_without_steps_turns_the_coordinator_gates_into_marks_and_nothing_else():
    gate = {"kind": "gate", "actor": "orchestrator", "at": at(4), "detail": {"gate": "tdd", "passed": False, "checked": "x"}}
    other = {"kind": "gate", "actor": "reviewer:r", "at": at(5), "detail": {"gate": "tdd", "passed": True}}
    phase = {"kind": "phase", "actor": "orchestrator", "at": at(6), "detail": {}}

    found = boxes(events=[gate, other, phase])
    with_steps = boxes([step("push", at(1), at(2))], events=[gate])

    assert [(item["id"], item["name"], item["result"], item["mark"]) for item in found] == [("gate-0", "tdd", "failed", True)]
    assert [item["id"] for item in with_steps] == ["step-0"]


@needs_node
def test_extra_lanes_leave_out_the_five_agent_rows_and_the_code_lane():
    placed = [{"lane": {"agent_type": agent, "lane_kind": "agent"}} for agent in ("explorer", "reviewer")]
    placed += [{"lane": {"agent_type": "code", "lane_kind": "code"}}, {"lane": {"agent_type": "orchestrator", "lane_kind": "orchestrator"}}]

    found = run_code_row(f"extraLanes({json.dumps(placed)})")

    assert [item["lane"]["agent_type"] for item in found] == ["orchestrator"]


def number_constants(text, names):
    """Return the integer value of each named ``const NAME = <n>;`` in the source."""
    return {name: int(re.search(rf"const {name} = (\d+);", text).group(1)) for name in names}


def test_agent_rows_are_compact_and_their_content_fits_inside_the_row():
    text = read_traces()
    names = (
        "ROW_BOX_HEIGHT", "ROUND_HEIGHT", "ROUND_PADDING", "ROUND_LINE_TITLE", "ROUND_LINE_PHRASE",
        "ROUND_MARKS_Y", "BAR_HEIGHT", "HEADER_NAME_Y", "HEADER_MODEL_Y",
        "HEADER_CONTEXT_Y", "HEADER_BAR_Y", "CONTEXT_BAR_HEIGHT", "CODE_ROW_HEIGHT", "STEP_PADDING", "STEP_BOX_HEIGHT",
    )
    c = number_constants(text, names)

    assert (c["ROW_BOX_HEIGHT"], c["ROUND_HEIGHT"]) == (67, 61)
    assert c["ROUND_PADDING"] + c["ROUND_HEIGHT"] <= c["ROW_BOX_HEIGHT"]
    assert c["ROUND_LINE_TITLE"] < c["ROUND_LINE_PHRASE"] < c["ROUND_HEIGHT"]
    assert c["ROUND_MARKS_Y"] - 2 + c["BAR_HEIGHT"] + 4 <= c["ROUND_HEIGHT"]
    assert c["HEADER_NAME_Y"] < c["HEADER_MODEL_Y"] < c["HEADER_CONTEXT_Y"] < c["HEADER_BAR_Y"]
    assert c["HEADER_BAR_Y"] + c["CONTEXT_BAR_HEIGHT"] <= c["ROW_BOX_HEIGHT"]
    assert c["CODE_ROW_HEIGHT"] == 48
    assert c["STEP_PADDING"] + c["STEP_BOX_HEIGHT"] <= c["CODE_ROW_HEIGHT"]


PREVIOUS_MEASURES = {
    "ROW_BOX_HEIGHT": 51, "ROUND_HEIGHT": 46, "CODE_ROW_HEIGHT": 36, "ROW_HEIGHT": 22, "AXIS_HEIGHT": 22,
    "LABEL_WIDTH": 189, "LOGO_SIZE": 13, "CONTEXT_BAR_WIDTH": 123, "CONTEXT_BAR_HEIGHT": 6,
}
COMPACT_MEASURES = {
    "ROW_BOX_HEIGHT": 67, "ROUND_HEIGHT": 61, "CODE_ROW_HEIGHT": 48, "ROW_HEIGHT": 29, "AXIS_HEIGHT": 29,
    "LABEL_WIDTH": 208, "LOGO_SIZE": 14, "CONTEXT_BAR_WIDTH": 135, "CONTEXT_BAR_HEIGHT": 7,
    "ROUND_LINE_TITLE": 13, "ROUND_LINE_PHRASE": 24, "ROUND_MARKS_Y": 34, "BAR_HEIGHT": 17,
    "HEADER_NAME_Y": 14, "HEADER_MODEL_Y": 28, "HEADER_CONTEXT_Y": 40, "HEADER_BAR_Y": 45,
    "STEP_PADDING": 7, "STEP_BOX_HEIGHT": 35, "STEP_TEXT_Y": 19, "ROUND_CHAR_WIDTH": 8,
}


def test_the_cascade_measures_are_about_ten_percent_bigger_than_before():
    c = number_constants(read_traces(), tuple(COMPACT_MEASURES))

    for name, expected in COMPACT_MEASURES.items():
        assert c[name] == expected, name
    for name, previous in PREVIOUS_MEASURES.items():
        if name not in GRID_BEFORE_ENLARGING:
            assert 1.05 <= c[name] / previous <= 1.2, name


GRID_BEFORE_ENLARGING = {
    "ROW_BOX_HEIGHT": 56, "ROUND_HEIGHT": 51, "CODE_ROW_HEIGHT": 40, "ROW_HEIGHT": 24, "AXIS_HEIGHT": 24,
    "BAR_HEIGHT": 14, "STEP_BOX_HEIGHT": 29,
}


def test_the_cascade_grid_is_between_15_and_30_percent_bigger_than_before_enlarging_it():
    c = number_constants(read_traces(), tuple(GRID_BEFORE_ENLARGING))

    for name, before in GRID_BEFORE_ENLARGING.items():
        assert 1.15 <= c[name] / before <= 1.30, name


def test_the_cascade_has_no_fixed_logical_width_and_draws_the_svg_in_real_pixels():
    text = read_traces()
    body = function_body(text, "renderCascade")

    assert "CHART_WIDTH" not in text
    assert "state.chartWidth" in body
    assert re.search(r'width: state\.chartWidth, height: \w+', body) is not None
    assert 'viewBox: "0 0 " + state.chartWidth + " " + ' in body


def test_the_robot_and_the_model_logo_shrink_with_the_logo_size():
    text = read_traces()

    assert "AGENT_ICON_UNITS" in text
    for name in ("buildAgentIcon", "buildModelLogo"):
        assert "scale(" in function_body(text, name), name
        assert "LOGO_SIZE / AGENT_ICON_UNITS" in function_body(text, name), name


def test_cascade_header_does_not_use_the_shared_session_note():
    body = function_body(read_traces(), "buildCascadeHeader")

    assert "TEXT_HEADER_PATH" in body
    assert "TEXT_SHARED_NOTE" not in body


def test_the_summary_block_above_the_cascade_is_gone_and_the_header_keeps_the_live_badge():
    text = read_traces()
    body = function_body(text, "buildCascadeHeader")

    assert "renderSummary" not in text
    assert "run-summary" not in text
    assert "TEXT_JOB_TITLE" not in text
    assert "TEXT_TIME_SPLIT" not in text
    assert "timeSplitOf" not in text
    assert "PERCENT_SCALE" not in text
    assert "PERCENT_DECIMALS" not in text
    assert "TEXT_JOB_META" in text
    assert "STATUS_RUNNING" in body and "TEXT_LIVE" in body
    assert "run-summary" not in (Path(__file__).resolve().parent.parent / "board" / "dashboard.html").read_text(encoding="utf-8")


SCROLL_FUNCTIONS = ("captureScroll", "restoreScroll", "paintRun")


def run_scroll_scenario(setup: str) -> dict:
    """Run ``paintRun`` from ``traces.js`` with node over fake page elements; return the JSON the scenario prints.

    The fake render empties the page and its panes (scroll back to 0), like the browser does when a poll redraws.
    """
    text = read_traces()
    constants = [re.search(rf"^const {name} = .*?;$", text, re.MULTILINE).group(0) for name in SCROLL_CONSTANTS]
    functions = [function_body(text, name) for name in SCROLL_FUNCTIONS]
    stubs = """
const state = {jobId: "job"};
const TEXT_RENDER_FAILED = "x";
function focusedKey() { return null; }
function restoreFocus() {}
function setNotice() {}
function renderCascade() { resetScroll(); }
function paintDetail() { resetScroll(); }
"""
    script = "\n".join(constants + [stubs] + functions + [setup])
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(done.stdout)


SCROLL_CONSTANTS = ("SCROLL_PANE_SELECTOR",)
SCROLL_SCENARIO = """
const panes = [{scrollTop: 40}, {scrollTop: 0}, {scrollTop: 7}];
const window = {scrollX: 0, scrollY: 300, calls: []};
window.scrollTo = (x, y) => { window.scrollY = y; };
const tracesElements = {detail: {querySelectorAll: () => panes}, chart: {querySelectorAll: () => []}};
function resetScroll() { window.scrollY = 0; panes.forEach((pane) => { pane.scrollTop = 0; }); }
paintRun("job", {});
console.log(JSON.stringify({y: window.scrollY, panes: panes.map((pane) => pane.scrollTop)}));
"""


@needs_node
def test_paint_run_keeps_the_page_scroll_and_the_scroll_of_each_pane_after_a_redraw():
    result = run_scroll_scenario(SCROLL_SCENARIO)

    assert result == {"y": 300, "panes": [40, 0, 7]}


def test_paint_run_captures_the_scroll_before_drawing_and_restores_it_after():
    body = function_body(read_traces(), "paintRun")

    assert body.index("captureScroll(") < body.index("renderCascade(")
    assert body.index("restoreScroll(") > body.index("paintDetail(")


def test_the_row_header_draws_a_robot_icon_before_the_name_and_colors_the_context_fill_with_the_agent():
    text = read_traces()
    body = function_body(text, "buildRowHeader")

    assert "buildAgentIcon(" in body
    assert body.index("buildAgentIcon(") < body.index("agent-name")
    assert "buildModelLogo(" in body
    assert "LOGO_SIZE + LOGO_GAP" in body
    assert re.search(r'"context-fill "? ?\+ ?agentColorClass\(', body) is not None
    assert "AGENT_ROW_ICONS" not in text
    assert re.search(r"^const AGENT_ICON_PATH = ", text, re.MULTILINE) is not None
    assert "agentColorClass(" in function_body(text, "buildAgentIcon")


FIT_TEXT_CONSTANTS = ("ROUND_CHAR_WIDTH", "ELLIPSIS")
AGENT_CLASS_CONSTANTS = ("AGENT_CLASS_PREFIX",)


def run_pure(expression: str, constants_names: tuple, function_names: tuple):
    """Evaluate an expression with the named top-level constants and functions of traces.js; return its JSON."""
    assert NODE is not None
    text = read_traces()
    constants = []
    for name in constants_names:
        match = re.search(rf"^const {name} = .*?;$", text, re.MULTILINE)
        assert match is not None, name
        constants.append(match.group(0))
    functions = []
    for name in function_names:
        body = function_body(text, name)
        assert body != "", name
        functions.append(body)
    script = "\n".join(constants + functions + [f"console.log(JSON.stringify({expression}));"])
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(done.stdout)


def fit_text(text: str, width: float):
    return run_pure(f"fitText({json.dumps(text)}, {width})", FIT_TEXT_CONSTANTS, ("fitText",))


def char_width() -> float:
    return run_pure("ROUND_CHAR_WIDTH", FIT_TEXT_CONSTANTS, ("fitText",))


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fit_text_keeps_a_text_that_fits():
    assert fit_text("Implementar", char_width() * 11) == "Implementar"


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fit_text_cuts_a_long_text_with_an_ellipsis_inside_the_width():
    result = fit_text("Escribe el código mínimo de la etapa", char_width() * 10)

    assert result.endswith("…")
    assert len(result) * char_width() <= char_width() * 10
    assert result.startswith("Escribe e")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("width", [0, -5, 0.5])
def test_fit_text_returns_nothing_when_not_even_the_ellipsis_fits(width):
    assert fit_text("Implementar", width * char_width()) == ""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fit_text_of_an_empty_text_is_empty():
    assert fit_text("", char_width() * 20) == ""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("agent", ["explorer", "planner", "implementer", "reviewer", "test-reviewer"])
def test_agent_color_class_names_the_class_of_each_agent_type(agent):
    result = run_pure(f"agentColorClass({json.dumps(agent)})", AGENT_CLASS_CONSTANTS, ("agentColorClass",))

    assert result == f"agent-{agent}"


BOX_CONSTANTS = ("LABEL_WIDTH", "CHART_PADDING", "CHART_MIN_WIDTH", "TEXT_EDGE_SPACE", "SECOND_MS")
CAPTION_CONSTANTS = ("ROUND_CHAR_WIDTH", "ELLIPSIS", "ROUND_TEXT_X", "CAPTION_SEPARATOR_WIDTH", "CAPTION_MIN_CUT")
GROUP_CONSTANTS = (
    "STEP_ID_PREFIX", "GROUP_ID_PREFIX", "GROUP_ID_SEPARATOR", "GROUP_MIN_STEPS", "GAP_MIN_MS", "STEP_GROUP_MIN_WIDTH",
    "STEP_RESULT_FAILED", "STEP_RESULT_OK",
)
GROUP_FUNCTIONS = ("stepIndexOf", "makeStepGroup", "isShortStep")
PX_PER_MS = 0.05
SHORT_MS = 20
LONG_MS = 20000


def box_rect(start: int, end: int, scale_start: int = 0, per_ms: float = 0.005, width: int = 1000) -> dict:
    scale = json.dumps({"start": scale_start, "perMs": per_ms, "width": width})
    return run_pure(f"boxRect({start}, {end}, {scale})", BOX_CONSTANTS, ("boxRect",))


def chart_constant(name: str) -> float:
    return run_pure(name, BOX_CONSTANTS, ("boxRect",))


@needs_node
def test_a_box_starts_at_its_real_start_and_is_as_wide_as_its_real_duration_without_a_minimum():
    rect = box_rect(10000, 11000)

    assert rect["x"] == chart_constant("LABEL_WIDTH") + 10000 * 0.005
    assert rect["width"] == 5


@needs_node
def test_a_box_near_the_right_edge_keeps_its_start_and_clips_its_width_to_the_edge():
    right = 900 - chart_constant("CHART_PADDING")
    start = int((right - 3 - chart_constant("LABEL_WIDTH")) / 0.005)

    rect = box_rect(start, start + 100000, width=900)

    assert rect["x"] == chart_constant("LABEL_WIDTH") + start * 0.005
    assert rect["width"] == pytest.approx(3)


@needs_node
def test_a_box_that_ends_before_it_starts_has_no_width_instead_of_a_negative_one():
    assert box_rect(5000, 4000)["width"] == 0


def test_no_box_position_uses_a_minimum_width_or_moves_left_of_its_start():
    text = read_traces()

    assert "ROUND_MIN_WIDTH" not in text
    assert "STEP_MIN_WIDTH" not in text
    assert "codeRowRect" not in text
    for name in ("buildRoundBox", "buildStepBox", "buildGapBox"):
        assert "boxRect(" in function_body(text, name), name
    assert "Math.min(x0" not in function_body(text, "buildRoundBox")


def caption(width_chars: float, **parts) -> dict:
    parts = {"icon": "✓", "title": "Implementar", "clock": "🕒 5 s", "description": "Escribe el código mínimo", **parts}
    width = (width_chars + 0.01) * char_width() + 2 * run_pure("ROUND_TEXT_X", CAPTION_CONSTANTS, ("fitText",))
    return run_pure(f"captionParts({width}, {json.dumps(parts)})", CAPTION_CONSTANTS, ("fitText", "captionParts"))


EMPTY_PARTS = {"icon": "", "title": "", "clock": "", "description": ""}


@needs_node
def test_caption_parts_shows_only_the_icon_when_only_the_icon_fits():
    assert caption(2) == {**EMPTY_PARTS, "icon": "✓"}


@needs_node
def test_caption_parts_shows_icon_and_title_but_no_clock_or_description_when_the_clock_does_not_fit():
    assert caption(13) == {**EMPTY_PARTS, "icon": "✓", "title": "Implementar"}


@needs_node
def test_caption_parts_shows_everything_in_order_inside_the_width_when_the_box_is_wide():
    parts = caption(200)

    assert parts == {"icon": "✓", "title": "Implementar", "clock": "🕒 5 s", "description": "Escribe el código mínimo"}


@needs_node
def test_caption_parts_never_shows_the_clock_or_the_description_without_the_title():
    for chars in range(0, 60):
        parts = caption(chars)
        if parts["title"] == "":
            assert parts["clock"] == "" and parts["description"] == "", chars
        if parts["clock"] == "":
            assert parts["description"] == "", chars


@needs_node
def test_caption_parts_never_exceeds_the_available_width():
    for chars in range(0, 60):
        parts = caption(chars)
        shown = [text for text in parts.values() if text != ""]
        assert len(" ".join(shown)) <= chars, chars


@needs_node
def test_caption_parts_without_an_icon_starts_with_the_title():
    assert caption(20, icon="")["title"] == "Implementar"


def short_box(index: int, start: int, ms: int = SHORT_MS, result: str = "ok", running: bool = False) -> dict:
    return {"id": f"step-{index}", "name": f"s{index}", "result": result, "mark": False, "start": start, "end": start + ms, "running": running}


def group_steps(items: list[dict]) -> list[dict]:
    scale = json.dumps({"start": 0, "perMs": PX_PER_MS})
    return run_pure(f"groupShortSteps({json.dumps(items)}, {scale})", GROUP_CONSTANTS, ("groupShortSteps",) + GROUP_FUNCTIONS)


@needs_node
def test_four_consecutive_short_ok_steps_become_one_ok_group_of_four():
    items = [short_box(index, index * 100) for index in range(4)]

    found = group_steps(items)

    assert len(found) == 1
    assert (found[0]["group"], found[0]["count"], found[0]["result"]) == (True, 4, "ok")
    assert (found[0]["start"], found[0]["end"]) == (0, 320)
    assert found[0]["id"] == "group-0-3"


@needs_node
def test_a_group_with_a_failed_step_fails():
    items = [short_box(0, 0), short_box(1, 100, result="failed"), short_box(2, 200)]

    found = group_steps(items)

    assert [(item["group"], item["count"], item["result"]) for item in found] == [(True, 3, "failed")]


@needs_node
def test_a_short_step_between_two_long_ones_is_not_grouped():
    items = [short_box(0, 0, LONG_MS), short_box(1, LONG_MS, SHORT_MS), short_box(2, LONG_MS + 100, LONG_MS)]

    found = group_steps(items)

    assert [item["id"] for item in found] == ["step-0", "step-1", "step-2"]
    assert not any(item.get("group") for item in found)


@needs_node
def test_a_running_short_step_is_never_grouped_and_keeps_its_own_box():
    items = [short_box(0, 0), short_box(1, 100), short_box(2, 200, running=True)]

    found = group_steps(items)

    assert [(item.get("group", False), item["id"]) for item in found] == [(True, "group-0-1"), (False, "step-2")]


@needs_node
def test_marks_are_not_grouped():
    mark = {"id": "step-1", "name": "m", "result": "ok", "mark": True, "start": 100, "end": 100}

    found = group_steps([short_box(0, 0), mark, short_box(2, 200)])

    assert [item["id"] for item in found] == ["step-0", "step-1", "step-2"]


def find_step(items: list[dict], step_id: str):
    return run_pure(f"findStepBox({json.dumps(items)}, {json.dumps(step_id)})", GROUP_CONSTANTS, ("findStepBox",) + GROUP_FUNCTIONS)


@needs_node
def test_the_group_id_resolves_to_a_group_that_lists_each_of_its_steps():
    items = [short_box(0, 0), short_box(1, 100, result="failed"), short_box(2, 200), short_box(3, LONG_MS, LONG_MS)]

    found = find_step(items, "group-0-2")

    assert (found["group"], found["count"], found["result"]) == (True, 3, "failed")
    assert [member["id"] for member in found["steps"]] == ["step-0", "step-1", "step-2"]


@needs_node
def test_an_id_that_no_longer_exists_resolves_to_nothing_and_a_step_id_to_its_step():
    items = [short_box(0, 0), short_box(1, 100)]

    assert find_step(items, "group-5-9") is None
    assert find_step(items, "step-1")["id"] == "step-1"
    assert find_step(items, "nope") is None


@needs_node
def test_a_step_that_started_and_has_not_ended_is_a_running_box_that_grows_until_now():
    found = boxes([{"step": "tdd", "started_at": at(3), "ended_at": None, "duration_seconds": None, "result": None, "detail": None}])

    assert (found[0]["mark"], found[0]["running"]) == (False, True)
    assert found[0]["start"] == epoch(at(3))
    assert found[0]["end"] > found[0]["start"]


def test_the_code_row_groups_short_steps_and_the_detail_of_a_group_lists_its_steps():
    text = read_traces()

    assert "groupShortSteps(" in function_body(text, "buildCodeRow")
    assert "findStepBox(" in function_body(text, "selectedStep")
    detail = function_body(text, "buildGroupDetail")
    assert "buildGroupDetail(" in function_body(text, "buildStepDetail")
    assert "group.steps" in detail
    assert "TEXT_GROUP_STEP_LINE" in detail
    assert re.search(r'^const TEXT_GROUP_NAME = "Compuertas \(\{count\}\)";$', text, re.MULTILINE)


def test_gap_boxes_start_at_their_real_start_and_the_gap_does_not_cover_the_previous_step():
    text = read_traces()

    assert "boxRect(gap.start, gap.end, scale)" in function_body(text, "buildGapBox")
    assert "captionParts(" in function_body(text, "buildBoxCaption")
    assert "buildBoxCaption(" in function_body(text, "buildGapBox")
    assert "buildBoxCaption(" in function_body(text, "buildStepBox")


def chart_width_of(content_width: float) -> float:
    """Return ``chartWidthOf`` of traces.js for a measured content width."""
    return run_pure(f"chartWidthOf({content_width})", BOX_CONSTANTS, ("chartWidthOf",))


@needs_node
def test_chart_width_of_uses_the_real_container_width_with_no_fixed_size():
    assert chart_width_of(1800) == 1800


@needs_node
@pytest.mark.parametrize("content_width", [0, -5, 100])
def test_chart_width_of_falls_back_to_the_minimum_width_for_a_hidden_or_tiny_container(content_width):
    assert chart_width_of(content_width) == chart_constant("CHART_MIN_WIDTH")


@needs_node
def test_build_scale_spreads_the_time_over_the_received_width_and_returns_it():
    spans = json.dumps([{"start": 0, "end": 10000}])
    narrow = run_pure(f"buildScale({spans}, 800)", BOX_CONSTANTS, ("buildScale",))
    wide = run_pure(f"buildScale({spans}, 1600)", BOX_CONSTANTS, ("buildScale",))
    fixed = chart_constant("LABEL_WIDTH") + chart_constant("CHART_PADDING") + chart_constant("TEXT_EDGE_SPACE")

    assert (narrow["width"], wide["width"]) == (800, 1600)
    assert narrow["perMs"] == pytest.approx((800 - fixed) / 10000)
    assert wide["perMs"] == pytest.approx((1600 - fixed) / 10000)


def run_resize_scenario(measured: int, last: int, job_id: Optional[str]) -> dict:
    """Run ``onResize`` with node over a fake page; return how many times the selection was repainted."""
    text = read_traces()
    stubs = f"""
const state = {{jobId: {json.dumps(job_id)}, chartWidth: {last}}};
const calls = {{paint: 0}};
function measureChartWidth() {{ return {measured}; }}
function paintSelection() {{ calls.paint += 1; }}
function requestAnimationFrame(callback) {{ callback(); }}
"""
    script = "\n".join([stubs, function_body(text, "onResize"), "onResize();",
                        "console.log(JSON.stringify({paint: calls.paint, jobId: state.jobId}));"])
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(done.stdout)


@needs_node
def test_a_resize_that_changes_the_width_repaints_the_selected_run_once():
    assert run_resize_scenario(1400, 1000, "job") == {"paint": 1, "jobId": "job"}


@needs_node
def test_a_resize_that_keeps_the_width_does_not_repaint():
    assert run_resize_scenario(1000, 1000, "job")["paint"] == 0


@needs_node
def test_a_resize_without_a_selected_run_draws_nothing_and_does_not_fail():
    assert run_resize_scenario(1400, 1000, None)["paint"] == 0


def test_init_listens_to_resize():
    assert 'addEventListener("resize", onResize)' in function_body(read_traces(), "init")
