"""Structural tests for ``board/dashboard.html``.

The dashboard is a single self-contained file, so these tests read it as
text. The helper returns an empty string when the file does not exist, which
makes every missing-file failure an assertion failure instead of an I/O error.
The page has two tabs (traces and statistics); the old board tab is gone.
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


def test_traces_end_notice_has_the_same_notice_style_as_the_others():
    selector = re.search(r"^(#traces-notice[^{\n]*)\{", read_dashboard(), re.MULTILINE)

    assert selector is not None
    assert "#traces-end" in selector.group(1)


TAB_ELEMENT = re.compile(r"<[^>]*role=\"tab\"[^>]*>")
TRACES_TAB = re.compile(r"<[^>]*id=\"tab-traces\"[^>]*>")
TRACES_PANEL = re.compile(r"<[^>]*id=\"panel-traces\"[^>]*>")
REMOVED_BOARD_WORDS = ("tab-board", "panel-board", "board.json", "BOARD_URL", "renderBoard", "id=\"columns\"", "id=\"detail\"")
PAGE_DECLARATIONS = ("PERCENT", "TEXT_STATUS_ONLINE", "fill", "el", "label")


def test_has_no_board_tab_panel_or_board_json_reader():
    text = read_dashboard()

    found = [word for word in REMOVED_BOARD_WORDS if word in text]

    assert text != ""
    assert found == []


def test_has_only_the_traces_and_statistics_tabs():
    text = read_dashboard()

    tabs = TAB_ELEMENT.findall(text)

    assert [re.search(r'id="([^"]+)"', tab).group(1) for tab in tabs] == ["tab-traces", "tab-stats"]
    assert text.count('role="tabpanel"') == 2
    assert 'id="panel-stats"' in text


def test_traces_is_the_initial_visible_tab():
    text = read_dashboard()
    tab = TRACES_TAB.search(text)
    panel = TRACES_PANEL.search(text)

    assert tab is not None and panel is not None
    assert 'aria-selected="true"' in tab.group(0)
    assert "tabindex" not in tab.group(0)
    assert "hidden" not in panel.group(0)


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


NOTIFY_BUTTON_ELEMENT = re.compile(r"<button[^>]*id=\"traces-notify\"[^>]*>([^<]*)</button>")
NOTIFY_DENIED_ELEMENT = re.compile(r"<[^>]*id=\"traces-notify-denied\"[^>]*>")


def test_traces_notify_button_is_a_hidden_button_that_activates_notices():
    match = NOTIFY_BUTTON_ELEMENT.search(read_dashboard())

    assert match is not None
    assert 'type="button"' in match.group(0)
    assert "hidden" in match.group(0)
    assert match.group(1).strip() == "Activar avisos"


def test_traces_notify_denied_text_is_hidden_and_has_no_external_resources():
    text = read_dashboard()
    element = NOTIFY_DENIED_ELEMENT.search(text)

    assert element is not None
    assert "hidden" in element.group(0)
    assert "http" not in element.group(0)
