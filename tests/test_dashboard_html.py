"""Structural tests for ``board/dashboard.html``.

The dashboard is a single self-contained file, so these tests read it as
text. The helper returns an empty string when the file does not exist, which
makes every missing-file failure an assertion failure instead of an I/O error.
The page is one screen: run cards, the cascade of the chosen run and the detail of the chosen block,
with the statistics across jobs in a collapsible section. There are no tabs.
"""

import re
from pathlib import Path

DASHBOARD_PATH = Path(__file__).resolve().parent.parent / "board" / "dashboard.html"
EXTERNAL_URL_ATTRIBUTE = re.compile(r"""\b(?:src|href)\s*=\s*["']?\s*(?:https?:)?//""", re.IGNORECASE)
EXTERNAL_CSS_IMPORT = re.compile(r"""@import|url\(\s*["']?\s*(?:https?:)?//""", re.IGNORECASE)
EXTERNAL_FETCH = re.compile(r"""fetch\(\s*["'`]\s*(?:https?:)?//""", re.IGNORECASE)
ABSOLUTE_URL = re.compile(r"""https?://|(?<![\w:])//[\w.-]""", re.IGNORECASE)
DYNAMIC_IMPORT = re.compile(r"\bimport\s*\(")
HTML_INJECTION_APIS = ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write")
ENGLISH_UI_WORDS = ("Loading", "Error", "Waiting")


def read_dashboard() -> str:
    """Return the dashboard text, or an empty string if the file is missing."""
    if not DASHBOARD_PATH.is_file():
        return ""
    return DASHBOARD_PATH.read_text(encoding="utf-8")


def test_dashboard_file_exists_and_is_not_empty():
    assert read_dashboard().strip() != ""


def test_declares_spanish_language():
    assert 'lang="es"' in read_dashboard()


def label_map_keys(text: str, map_name: str) -> list[str]:
    """Return the keys declared inside the ``const <map_name> = {...};`` block.

    Args:
        text: Full text of the dashboard.
        map_name: Name of the constant holding the label map.

    Returns:
        The quoted keys of the map, or an empty list if the map is missing.
    """
    block = re.search(rf"const {map_name} = \{{(.*?)\n\}};", text, re.DOTALL)
    if block is None:
        return []
    return re.findall(r'^\s*"([^"]+)":', block.group(1), re.MULTILINE)


def test_references_no_external_resources():
    text = read_dashboard()

    assert text != ""
    assert ABSOLUTE_URL.search(text) is None
    assert DYNAMIC_IMPORT.search(text) is None
    assert EXTERNAL_URL_ATTRIBUTE.search(text) is None
    assert EXTERNAL_CSS_IMPORT.search(text) is None
    assert EXTERNAL_FETCH.search(text) is None


def test_never_injects_html():
    text = read_dashboard()

    found = [api for api in HTML_INJECTION_APIS if api in text]

    assert text != ""
    assert found == []


def test_has_no_english_interface_words():
    text = read_dashboard()

    found = [word for word in ENGLISH_UI_WORDS if re.search(rf"\b{word}\b", text)]

    assert text != ""
    assert found == []


def test_supports_light_and_dark_themes_and_small_screens():
    text = read_dashboard()

    assert "prefers-color-scheme: dark" in text
    assert "name=\"viewport\"" in text
    assert "@media" in text


def function_body(text: str, name: str) -> str:
    """Return the source of ``function <name>(...) {...}``.

    Args:
        text: Full text of the dashboard.
        name: Name of the JavaScript function to extract.

    Returns:
        The function source, or an empty string if it is missing.
    """
    block = re.search(rf"function {name}\(.*?\n\}}\n", text, re.DOTALL)
    return block.group(0) if block else ""


END_NOTICE_ELEMENT = re.compile(r"<[^>]*id=\"traces-end\"[^>]*>")


def test_traces_end_notice_is_a_hidden_status_element_separate_from_the_traces_notice():
    text = read_dashboard()

    element = END_NOTICE_ELEMENT.search(text)

    assert element is not None
    assert "hidden" in element.group(0)
    assert 'role="status"' in element.group(0)
    assert 'id="traces-notice"' in text
    assert element.group(0) != re.search(r"<[^>]*id=\"traces-notice\"[^>]*>", text).group(0)


def test_traces_end_notice_has_its_own_compact_green_and_red_styles_without_the_warning_colors():
    text = read_dashboard()
    notice = re.search(r"^(#traces-notice[^{\n]*)\{", text, re.MULTILINE)
    rules = [line for line in text.splitlines() if "#traces-end" in line]

    assert notice is not None and "#traces-end" not in notice.group(1)
    assert any("#traces-end.end-ok" in line for line in rules)
    assert any("#traces-end.end-failed" in line for line in rules)
    assert all("--warn-" not in line for line in rules)
    assert "--ok-bg" in text and "--bad-bg" in text


SCREEN_IDS = ("runs-cards", "run-cascade", "run-detail")
STATS_SECTION = re.compile(r"<details[^>]*id=\"stats-section\"[^>]*>")
REMOVED_BOARD_WORDS = ("tab-board", "panel-board", "board.json", "BOARD_URL", "renderBoard", "id=\"columns\"", "id=\"detail\"")
PAGE_DECLARATIONS = ("PERCENT", "TEXT_STATUS_ONLINE", "fill", "el", "label")


def test_has_no_board_tab_panel_or_board_json_reader():
    text = read_dashboard()

    found = [word for word in REMOVED_BOARD_WORDS if word in text]

    assert text != ""
    assert found == []


def test_has_one_screen_with_cards_cascade_and_detail_in_that_order():
    text = read_dashboard()

    positions = [text.find(f'id="{name}"') for name in SCREEN_IDS]

    assert all(position >= 0 for position in positions)
    assert positions == sorted(positions)


def test_has_no_tabs_or_tab_panels():
    text = read_dashboard()

    assert text != ""
    assert 'role="tab"' not in text
    assert 'role="tabpanel"' not in text
    assert 'role="tablist"' not in text


def test_statistics_live_in_a_collapsible_section_of_the_same_screen():
    text = read_dashboard()
    section = STATS_SECTION.search(text)

    assert section is not None
    assert "open" not in section.group(0).split()
    assert text.index("</details>") > text.index('id="stats-layout"')
    assert text.index('id="stats-section"') > text.index('id="run-detail"')


def test_keeps_the_ids_the_scripts_and_the_end_notice_use():
    text = read_dashboard()

    missing = [name for name in ("traces-status", "stats-refresh", "stats-overall", "stats-jobs", "stats-job") if f'id="{name}"' not in text]

    assert missing == []


def test_declares_the_styles_of_the_cards_tool_marks_and_model_logo():
    text = read_dashboard()

    for selector in (".run-card", ".chip", ".tool-mark", ".tool-mark-error", ".model-logo"):
        assert selector in text


def test_header_has_no_board_connection_status():
    assert 'id="status"' not in read_dashboard()


def test_inline_script_keeps_only_what_the_other_scripts_reuse():
    text = read_dashboard()

    declared = re.findall(r"^(?:function|const|let) (\w+)", text.partition("<script>")[2].partition("</script>")[0], re.MULTILINE)

    assert declared == list(PAGE_DECLARATIONS)


def test_declares_the_bars_of_every_agent_type_including_explorer_and_code():
    text = read_dashboard()

    assert ".bar-explorer" in text
    assert ".bar-code" in text


def test_the_page_has_no_notify_button_nor_phase_block_styles_and_keeps_the_status_and_end_notice():
    text = read_dashboard()

    assert "traces-notify" not in text
    assert ".phase-block" not in text
    assert 'id="traces-status"' in text
    assert 'id="traces-end"' in text


def test_the_page_still_declares_the_online_status_text_that_stats_js_uses():
    assert re.search(r"^const TEXT_STATUS_ONLINE = ", read_dashboard(), re.MULTILINE) is not None


CALENDAR_SELECTORS = (
    ".agent-row", ".round-box", ".round-error", ".round-running", ".context-bar", ".live-badge", ".axis-grid",
    ".cascade-header",
)


def test_declares_the_styles_of_the_calendar_grid():
    text = read_dashboard()

    for selector in CALENDAR_SELECTORS:
        assert selector in text, selector


def test_a_running_round_box_has_a_dashed_border():
    match = re.search(r"\.round-running[^{]*\{([^}]*)\}", read_dashboard())

    assert match is not None
    assert "stroke-dasharray" in match.group(1)


def test_the_agent_names_take_their_color_from_the_theme_variables():
    text = read_dashboard()

    for agent in ("explorer", "planner", "implementer", "reviewer", "test-reviewer"):
        match = re.search(rf"\.agent-name-{agent}\s*\{{([^}}]*)\}}", text)
        assert match is not None, agent
        assert f"var(--trace-{agent})" in match.group(1)


def test_the_calendar_styles_use_theme_variables_and_never_dim_an_empty_row():
    text = read_dashboard()
    row = re.search(r"\.agent-row[^{]*\{([^}]*)\}", text)

    assert row is not None
    assert "opacity" not in row.group(1)
    assert "var(--" in re.search(r"\.round-box[^{]*\{([^}]*)\}", text).group(1)


AGENT_TYPES_WITH_COLOR = ("explorer", "planner", "implementer", "reviewer", "test-reviewer")


def rule_body(text: str, selector: str) -> str:
    """Return the declarations of the first CSS rule whose selector list contains ``selector`` exactly."""
    for match in re.finditer(r"([^{}]+)\{([^}]*)\}", text):
        selectors = [item.strip() for item in match.group(1).split(",")]
        if selector in selectors:
            return match.group(2)
    return ""


def test_each_agent_has_a_color_class_taken_from_its_theme_variable():
    text = read_dashboard()

    for agent in AGENT_TYPES_WITH_COLOR:
        assert f"var(--trace-{agent})" in rule_body(text, f".agent-{agent}"), agent


def test_the_round_frame_is_translucent_and_outlined_with_the_color_of_the_agent():
    body = rule_body(read_dashboard(), ".round-box .round-frame")
    opacity = re.search(r"fill-opacity:\s*([0-9.]+)", body)

    assert "fill: currentColor" in body
    assert "stroke: currentColor" in body
    assert opacity is not None
    assert 0.12 <= float(opacity.group(1)) <= 0.2


def test_the_round_title_is_bold_in_the_color_of_the_agent():
    body = rule_body(read_dashboard(), ".round-box .round-title")

    assert "fill: currentColor" in body
    assert "font-weight" in body


def test_an_errored_round_keeps_the_error_outline_and_a_running_one_keeps_the_agent_outline_dashed():
    text = read_dashboard()
    error = rule_body(text, ".round-error .round-frame")
    running = rule_body(text, ".round-running .round-frame")

    assert "var(--trace-tool-error)" in error
    assert "stroke-dasharray" in running
    assert "--accent" not in running


def test_the_context_fill_and_the_agent_icon_take_the_color_of_the_agent():
    text = read_dashboard()

    assert "var(--accent)" not in rule_body(text, ".context-fill")
    assert "fill: currentColor" in rule_body(text, ".context-fill")
    assert "fill: currentColor" in rule_body(text, ".agent-icon")


def test_the_grouped_step_box_and_the_group_detail_have_their_own_styles():
    text = read_dashboard()

    assert ".step-group" in text
    assert re.search(r"\.step-group \.step-frame\s*\{[^}]*stroke-dasharray", text) is not None
    assert ".group-step-list" in text
