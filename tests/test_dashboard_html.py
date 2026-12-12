"""Structural tests for ``board/dashboard.html``.

The dashboard is a single self-contained file, so these tests read it as
text. The helper returns an empty string when the file does not exist, which
makes every missing-file failure an assertion failure instead of an I/O error.
Labels are checked against the constants of ``board.py`` so adding a phase,
status or verdict without a label fails here.
"""

import re
from pathlib import Path

import board

DASHBOARD_PATH = Path(__file__).resolve().parent.parent / "board" / "dashboard.html"
EXTERNAL_URL_ATTRIBUTE = re.compile(r"""\b(?:src|href)\s*=\s*["']?\s*(?:https?:)?//""", re.IGNORECASE)
EXTERNAL_CSS_IMPORT = re.compile(r"""@import|url\(\s*["']?\s*(?:https?:)?//""", re.IGNORECASE)
EXTERNAL_FETCH = re.compile(r"""fetch\(\s*["'`]\s*(?:https?:)?//""", re.IGNORECASE)
ABSOLUTE_URL = re.compile(r"""https?://|(?<![\w:])//[\w.-]""", re.IGNORECASE)
DYNAMIC_IMPORT = re.compile(r"\bimport\s*\(")
FETCH_BOARD = re.compile(r"fetch\(", re.IGNORECASE)
HTML_INJECTION_APIS = ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write")
ENGLISH_UI_WORDS = ("Loading", "Error", "Waiting")
POLL_INTERVAL_CONSTANT = re.compile(r"POLL_INTERVAL_MS\s*=\s*3000\s*;")
POLL_TIMER = re.compile(r"set(?:Interval|Timeout)\([^;]*\bPOLL_INTERVAL_MS\b")
FOCUS_FOUND_CARD = r"(\w+)\s*=\s*\w+\.find\([^;]*dataset\.jobId\s*===\s*focusedJobId[^;]*;(?:.|\n)*?\b\1\.focus\(\)"
PHASES = tuple(value for name, value in vars(board).items() if name.startswith("PHASE_"))
STATUSES = board.STAGE_STATUSES
LABEL_MAPS = {
    "PHASE_LABELS": PHASES,
    "STATUS_LABELS": STATUSES,
    "PATH_LABELS": board.JOB_PATHS,
    "VERDICT_LABELS": board.VERDICT_RESULTS,
}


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


def test_fetches_board_json_without_cache():
    text = read_dashboard()

    assert FETCH_BOARD.search(text) is not None
    assert board.BOARD_FILE_NAME in text
    assert "no-store" in text


def test_polls_every_three_seconds():
    text = read_dashboard()

    assert POLL_INTERVAL_CONSTANT.search(text) is not None
    assert POLL_TIMER.search(text) is not None


def test_every_value_of_board_py_has_a_label():
    text = read_dashboard()

    missing = {
        map_name: [value for value in values if value not in label_map_keys(text, map_name)]
        for map_name, values in LABEL_MAPS.items()
    }

    assert text != ""
    assert PHASES != ()
    assert missing == {map_name: [] for map_name in LABEL_MAPS}


def test_never_injects_html():
    text = read_dashboard()

    found = [api for api in HTML_INJECTION_APIS if api in text]

    assert text != ""
    assert found == []


def test_paints_file_contents_with_text_content():
    assert "textContent" in read_dashboard()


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


def test_cards_store_their_job_id_for_focus_restoration():
    text = read_dashboard()

    assert re.search(r"card\.dataset\.jobId\s*=\s*job\.id", text) is not None


def test_render_board_restores_keyboard_focus_after_redrawing():
    body = function_body(read_dashboard(), "renderBoard")

    assert body != ""
    assert "document.activeElement" in body
    assert "dataset.jobId" in body
    assert ".focus()" in body
    assert re.search(FOCUS_FOUND_CARD, body) is not None
    assert body.index("document.activeElement") < body.index("replaceChildren")
    assert body.index("replaceChildren") < body.index(".focus()")


def test_render_failure_shows_its_own_notice_and_keeps_polling():
    text = read_dashboard()
    body = function_body(text, "paintBoard")

    assert body != ""
    assert "TEXT_NOTICE_RENDER_FAILED" in body
    assert body.index("try") < body.index("renderBoard(") < body.index("catch")
    assert body.index("catch") < body.index("TEXT_NOTICE_RENDER_FAILED")
    assert re.search(r'const TEXT_NOTICE_RENDER_FAILED = "[^"]+";', text) is not None
    assert "paintBoard(" in function_body(text, "poll")


def test_poll_remembers_the_content_only_after_painting_it():
    body = function_body(read_dashboard(), "poll")

    assert body != ""
    assert "renderBoard(" not in body
    assert body.index("paintBoard(") < body.index("lastSignature = text")
    assert body.index("lastSignature = text") < body.index("finally")


def test_select_job_paints_with_the_same_protection_as_poll():
    body = function_body(read_dashboard(), "selectJob")

    assert body != ""
    assert "paintBoard(" in body
    assert "renderBoard(" not in body


def test_every_declared_constant_is_used():
    text = read_dashboard()
    names = re.findall(r"^const ([A-Z][A-Z_]+) =", text, re.MULTILINE)

    unused = [name for name in names if len(re.findall(rf"\b{name}\b", text)) < 2]

    assert names != []
    assert unused == []


def test_phase_order_uses_the_phase_constants():
    text = read_dashboard()
    declaration = re.search(r"const PHASE_ORDER = \[(.*?)\];", text, re.DOTALL)

    assert declaration is not None
    assert '"' not in declaration.group(1)


def test_card_shows_the_stage_of_the_round_and_marks_batches_as_historic():
    text = read_dashboard()
    body = function_body(text, "buildCard")

    assert "review.stage" in body
    assert 'const TEXT_REVIEW_STAGE = "Etapa {stage}";' in text
    assert 'const TEXT_BATCH = "Tanda {batch} (histórica)";' in text
    assert "review.batch" in body


def test_card_checks_the_stage_before_falling_back_to_the_historic_batch():
    body = function_body(read_dashboard(), "buildCard")
    stage_branch = (
        r"if \(review && review\.stage !== null && review\.stage !== undefined\) \{\s*"
        r"parts\.push\(fill\(TEXT_REVIEW_STAGE, \{ stage: review\.stage \}\)\);\s*\}\s*"
        r"else if \(review && review\.batch !== null && review\.batch !== undefined\) \{\s*"
        r"parts\.push\(fill\(TEXT_BATCH, \{ batch: review\.batch \}\)\);"
    )

    assert re.search(stage_branch, body) is not None


def test_batch_wording_only_appears_in_the_historic_template():
    lines = [line for line in read_dashboard().splitlines() if "Tanda" in line]

    assert lines == ['const TEXT_BATCH = "Tanda {batch} (histórica)";']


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
    assert "#traces-end" in read_dashboard().split("#notice, #traces-notice", 1)[-1].split("{", 1)[0]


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
