"""Unit tests for ``coordinator/verdicts.py``: pure reading of a reviewer's final text."""

import dataclasses
import os
import subprocess
import sys
import unicodedata

import pytest

import board
import verdicts

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "verdicts")

CONTRACT = """## Veredicto
- Resultado: APROBADA
- Confianza: 0.92
- Revisor: test-reviewer

## Observaciones
- [menor] Primera sugerencia — `a.py:1`
- [menor] Segunda sugerencia — `b.py:2`
"""


def block(result="APROBADA", confidence="0.9", reviewer="reviewer", extra=""):
    lines = ["## Veredicto"]
    if result is not None:
        lines.append("- Resultado: " + result)
    if confidence is not None:
        lines.append("- Confianza: " + confidence)
    if reviewer is not None:
        lines.append("- Revisor: " + reviewer)
    return "\n".join(lines) + "\n" + extra


def invalid_result(value):
    return board.INVALID_RESULT_MESSAGE.format(value=value, allowed=", ".join(board.VERDICT_RESULTS))


def read_fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return handle.read()


def tags(verdict):
    return [item.tag for item in verdict.observations]


# ---------------------------------------------------------------- happy path


def test_contract_block_is_read_with_two_minor_observations():
    reading = verdicts.parse_verdict(CONTRACT)

    verdict = reading.verdict
    assert reading.problems == ()
    assert verdict.result == board.VERDICT_APPROVED
    assert verdict.confidence == 0.92
    assert verdict.reviewer == "test-reviewer"
    assert verdict.blocking == ()
    assert len(verdict.minor) == 2
    assert verdict.minor[0].text.startswith("Primera sugerencia")
    assert verdict.doubts is None


def test_blocking_observation_keeps_its_sub_bullets():
    text = block("RECHAZADA", extra=(
        "\n## Observaciones\n- [bloqueante] Duplicado\n  - uno\n  - dos\n- [menor] Otra\n"
    ))

    verdict = verdicts.parse_verdict(text).verdict

    assert len(verdict.blocking) == 1
    assert verdict.blocking[0].text.splitlines() == ["Duplicado", "  - uno", "  - dos"]
    assert len(verdict.minor) == 1


def test_manual_review_reads_doubts_under_a_long_heading():
    text = block("REVISIÓN MANUAL", "0.4", extra="\n## Dudas (si la confianza es < 0.7 o …)\n- Algo por decidir.\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert verdict.result == board.VERDICT_MANUAL_REVIEW
    assert verdict.doubts == "- Algo por decidir."


@pytest.mark.parametrize("name, result, confidence, blocking, minor", [
    ("reviewer_rejected.md", board.VERDICT_REJECTED, 0.85, 1, 2),
    ("test_reviewer_approved.md", board.VERDICT_APPROVED, 0.92, 0, 2),
    ("reviewer_manual.md", board.VERDICT_MANUAL_REVIEW, 0.4, 0, 1),
])
def test_real_shaped_fixtures_are_read(name, result, confidence, blocking, minor):
    reading = verdicts.parse_verdict(read_fixture(name))

    verdict = reading.verdict
    assert reading.problems == ()
    assert (verdict.result, verdict.confidence) == (result, confidence)
    assert (len(verdict.blocking), len(verdict.minor)) == (blocking, minor)
    assert verdict.doubts


@pytest.mark.parametrize("line, expected", [
    ("- **Resultado:** APROBADA", board.VERDICT_APPROVED),
    ("- **Resultado**: APROBADA", board.VERDICT_APPROVED),
    ("* Resultado: APROBADA", board.VERDICT_APPROVED),
    ("- resultado: RECHAZADA", board.VERDICT_REJECTED),
    ("-   RESULTADO  :   RECHAZADA  ", board.VERDICT_REJECTED),
])
def test_field_shapes_are_tolerated(line, expected):
    text = "## Veredicto\n" + line + "\n- Confianza: 0.8\n"

    reading = verdicts.parse_verdict(text)

    assert reading.verdict.result == expected


def test_star_and_bold_confidence_and_reviewer_are_read():
    text = "## Veredicto\n- Resultado: APROBADA\n* **Confianza:** 0.8\n* **Revisor:** reviewer\n"

    verdict = verdicts.parse_verdict(text).verdict

    assert (verdict.confidence, verdict.reviewer) == (0.8, "reviewer")


def test_decomposed_accent_is_read_as_manual_review():
    text = unicodedata.normalize("NFD", block("REVISIÓN MANUAL", "0.5"))
    assert text != unicodedata.normalize("NFC", text)

    verdict = verdicts.parse_verdict(text).verdict

    assert verdict.result == board.VERDICT_MANUAL_REVIEW


def test_crlf_text_is_read_like_lf():
    text = CONTRACT.replace("\n", "\r\n")

    reading = verdicts.parse_verdict(text)

    assert reading == verdicts.parse_verdict(CONTRACT)


@pytest.mark.parametrize("label, expected", [
    ("[menor, no se toca]", "menor"),
    ("[Bloqueante]", "bloqueante"),
    ("[nota]", "nota"),
    ("[ BLOQUEANTE , x ]", "bloqueante"),
])
def test_observation_tag_is_the_first_word_in_lowercase(label, expected):
    text = block(extra="\n## Observaciones\n- " + label + " texto\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert tags(verdict) == [expected]
    assert len(verdict.blocking) == (1 if expected == "bloqueante" else 0)


def test_observation_text_excludes_the_label_and_bold_marks():
    text = block(extra="\n## Observaciones\n* **[bloqueante]** Falta algo\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert [item.text for item in verdict.blocking] == ["Falta algo"]


def test_unknown_tag_is_neither_blocking_nor_minor():
    text = block(extra="\n## Observaciones\n- [nota] algo\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert verdict.blocking == () and verdict.minor == ()
    assert verdict.observations == (verdicts.Observation("nota", "algo"),)


# ---------------------------------------------------------------- last section, outside code


def test_result_in_the_body_does_not_count():
    text = "## Verificaciones\n- Resultado: 1818 pruebas pasaron\n- Confianza: 0.1\n\n" + block("RECHAZADA", "0.6")

    verdict = verdicts.parse_verdict(text).verdict

    assert (verdict.result, verdict.confidence) == (board.VERDICT_REJECTED, 0.6)


def test_last_verdict_section_wins():
    text = block("RECHAZADA", "0.5") + "\n" + block("APROBADA", "0.9")

    verdict = verdicts.parse_verdict(text).verdict

    assert (verdict.result, verdict.confidence) == (board.VERDICT_APPROVED, 0.9)


def test_last_observations_section_wins():
    text = block(extra="\n## Observaciones\n- [bloqueante] viejo\n\n## Observaciones\n- [menor] nuevo\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert [(item.tag, item.text) for item in verdict.observations] == [("menor", "nuevo")]


def test_last_doubts_section_wins():
    text = block(extra="\n## Dudas\nuna\n\n## Dudas\ndos\n")

    assert verdicts.parse_verdict(text).verdict.doubts == "dos"


def test_verdict_heading_inside_a_code_block_is_ignored():
    quoted = "```\n" + block("RECHAZADA", "0.1") + "```\n\n"

    verdict = verdicts.parse_verdict(quoted + block("APROBADA", "0.8")).verdict

    assert (verdict.result, verdict.confidence) == (board.VERDICT_APPROVED, 0.8)


def test_only_a_quoted_verdict_inside_a_code_block_is_unreadable():
    reading = verdicts.parse_verdict("```\n" + block() + "```\n")

    assert reading.verdict is None
    assert reading.problems == (verdicts.NO_BLOCK_MESSAGE,)


def test_code_block_inside_observations_is_skipped():
    text = block(extra="\n## Observaciones\n```\n- [bloqueante] citado\n```\n- [menor] real\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert tags(verdict) == ["menor"]


def test_blocking_outside_the_observations_section_does_not_count():
    text = "## Resumen\n- [bloqueante] en el resumen\n\n" + block(extra="\n## Dudas\n- [bloqueante] en dudas\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert verdict.observations == ()
    assert verdict.blocking == ()


def test_level_three_heading_is_not_a_section():
    text = "### Veredicto\n- Resultado: APROBADA\n- Confianza: 0.9\n"

    assert verdicts.parse_verdict(text).problems == (verdicts.NO_BLOCK_MESSAGE,)


def test_observations_section_ends_at_the_next_level_two_heading():
    text = block(extra="\n## Observaciones\n- [menor] a\n### Detalle\n  mas\n## Dudas\n- [bloqueante] no\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert [item.text for item in verdict.observations] == ["a\n### Detalle\n  mas"]


# ---------------------------------------------------------------- unreadable


@pytest.mark.parametrize("text", [None, "", "   \n\n"])
def test_missing_text_is_unreadable(text):
    reading = verdicts.parse_verdict(text)

    assert reading.verdict is None
    assert reading.problems == (verdicts.NO_TEXT_MESSAGE,)


def test_text_without_a_verdict_section_is_unreadable():
    reading = verdicts.parse_verdict("## Resumen\nTodo bien.\n")

    assert reading.verdict is None
    assert reading.problems == (verdicts.NO_BLOCK_MESSAGE,)


@pytest.mark.parametrize("result", ["APROBADO", "Aprobada", "APROBADA con reparos", "", "OK"])
def test_invalid_result_is_unreadable(result):
    reading = verdicts.parse_verdict(block(result))

    assert reading.verdict is None
    assert reading.problems == (invalid_result(result),)


def test_missing_result_is_unreadable():
    reading = verdicts.parse_verdict(block(None))

    assert reading.verdict is None
    assert reading.problems == (verdicts.MISSING_FIELD_MESSAGE.format(field="Resultado"),)


def test_missing_confidence_is_unreadable():
    reading = verdicts.parse_verdict(block(confidence=None))

    assert reading.verdict is None
    assert reading.problems == (verdicts.MISSING_FIELD_MESSAGE.format(field="Confianza"),)


@pytest.mark.parametrize("confidence", ["0,85", "0.85 (alta)", "85 %", "1.5", "-0.1", "nan", "inf", "", "1e-1", ".5"])
def test_invalid_confidence_is_unreadable(confidence):
    reading = verdicts.parse_verdict(block(confidence=confidence))

    assert reading.verdict is None
    assert reading.problems == (verdicts.INVALID_CONFIDENCE_MESSAGE.format(value=confidence),)


@pytest.mark.parametrize("field, line", [
    ("Resultado", "- Resultado: RECHAZADA"),
    ("Confianza", "- Confianza: 0.2"),
    ("Revisor", "- Revisor: otro"),
])
def test_repeated_field_is_unreadable(field, line):
    text = block() + line + "\n"

    reading = verdicts.parse_verdict(text)

    assert reading.verdict is None
    assert reading.problems == (verdicts.REPEATED_FIELD_MESSAGE.format(field=field),)


def test_several_problems_are_all_reported():
    text = "## Veredicto\n- Resultado: APROBADO\n- Confianza: 2\n- Confianza: 3\n"

    reading = verdicts.parse_verdict(text)

    assert reading.verdict is None
    assert reading.problems == (
        verdicts.REPEATED_FIELD_MESSAGE.format(field="Confianza"),
        invalid_result("APROBADO"),
    )


def test_empty_verdict_section_reports_both_missing_fields():
    reading = verdicts.parse_verdict("## Veredicto\n\n## Observaciones\n- [menor] x\n")

    assert reading.verdict is None
    assert reading.problems == (
        verdicts.MISSING_FIELD_MESSAGE.format(field="Resultado"),
        verdicts.MISSING_FIELD_MESSAGE.format(field="Confianza"),
    )


def test_unknown_fields_are_ignored():
    text = block(extra="- Duración: 3 min\n")

    assert verdicts.parse_verdict(text).problems == ()


def test_missing_reviewer_is_none_not_an_error():
    reading = verdicts.parse_verdict(block(reviewer=None))

    assert reading.problems == ()
    assert reading.verdict.reviewer is None


# ---------------------------------------------------------------- borders


@pytest.mark.parametrize("confidence, expected", [("0", 0.0), ("1", 1.0), ("1.0", 1.0), ("0.7", 0.7), ("0.00", 0.0)])
def test_boundary_confidences_are_read(confidence, expected):
    verdict = verdicts.parse_verdict(block(confidence=confidence)).verdict

    assert verdict.confidence == expected


def test_observations_section_without_bullets_gives_an_empty_tuple():
    verdict = verdicts.parse_verdict(block(extra="\n## Observaciones\nTodo en orden.\n")).verdict

    assert verdict.observations == ()


def test_empty_doubts_section_is_none():
    verdict = verdicts.parse_verdict(block(extra="\n## Dudas\n\n  \n")).verdict

    assert verdict.doubts is None


def test_large_repetitive_text_is_read():
    noise = "- [" * 20000 + "\n" + "- [bloqueante" * 5000 + "\n"
    text = "\n".join(["- [menor] x"] * 20000) + "\n" + noise + block(extra="\n## Observaciones\n" + "- [menor] y\n" * 20000)

    verdict = verdicts.parse_verdict(text).verdict

    assert len(verdict.minor) == 20000


def test_verdict_types_are_frozen():
    verdict = verdicts.parse_verdict(CONTRACT).verdict

    with pytest.raises(Exception):
        verdict.result = board.VERDICT_REJECTED


# ---------------------------------------------------------------- revisión 1

COORDINATOR_DIR = os.path.join(os.path.dirname(__file__), os.pardir, "coordinator")
BOARD_DIR = os.path.join(os.path.dirname(__file__), os.pardir, "board")
PATHOLOGICAL_TIMEOUT_SECONDS = 10
PATHOLOGICAL_SIZE = 50000
PARSE_SCRIPT = (
    "import sys\n"
    "sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
    "import verdicts\n"
    "verdicts.parse_verdict(sys.stdin.read())\n"
)


def parses_quickly(text):
    """Parse ``text`` in a child process so a catastrophic pattern cannot hang the suite."""
    try:
        subprocess.run(
            [sys.executable, "-I", "-c", PARSE_SCRIPT, COORDINATOR_DIR, BOARD_DIR],
            input=text, universal_newlines=True, timeout=PATHOLOGICAL_TIMEOUT_SECONDS, check=True,
        )
    except subprocess.TimeoutExpired:
        return False
    return True


@pytest.mark.parametrize("filler", [" ", " \t"])
@pytest.mark.parametrize("prefix, section", [
    ("- ", ""),
    ("* **", ""),
    ("- [", "## Observaciones\n"),
    ("1. [", "## Observaciones\n"),
    ("## ", ""),
    ("## **", ""),
])
def test_long_lines_of_whitespace_are_read_in_linear_time(prefix, section, filler):
    line = prefix + filler * PATHOLOGICAL_SIZE
    text = block(extra="\n" + section + line + "\n") if section else block(extra=line + "\n")

    assert parses_quickly(text)


@pytest.mark.parametrize("marker", ["1.", "12)", "+", "*", "-"])
def test_observation_bullet_markers_are_accepted(marker):
    text = block(extra="\n## Observaciones\n" + marker + " [bloqueante] algo\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert [item.text for item in verdict.blocking] == ["algo"]


def test_numbered_blocking_observation_is_read_after_a_bulleted_minor_one():
    text = block(extra="\n## Observaciones\n- [menor] a\n1. [bloqueante] b\n   - detalle\n2. [menor] c\n")

    verdict = verdicts.parse_verdict(text).verdict

    assert [(item.tag, item.text) for item in verdict.observations] == [
        ("menor", "a"), ("bloqueante", "b\n   - detalle"), ("menor", "c"),
    ]


@pytest.mark.parametrize("marker", ["1.", "+", "7)"])
def test_other_markers_are_accepted_for_fields(marker):
    text = "## Veredicto\n" + marker + " Resultado: APROBADA\n" + marker + " Confianza: 0.8\n"

    assert verdicts.parse_verdict(text).verdict.result == board.VERDICT_APPROVED


@pytest.mark.parametrize("text", ["1 [bloqueante] x", "1.[bloqueante] x", "a. [bloqueante] x", "[bloqueante] x"])
def test_a_marker_that_is_not_a_bullet_does_not_open_an_observation(text):
    verdict = verdicts.parse_verdict(block(extra="\n## Observaciones\n" + text + "\n")).verdict

    assert verdict.observations == ()


def test_result_message_lists_the_allowed_results_of_board():
    reading = verdicts.parse_verdict(block("OK"))

    assert reading.problems == (invalid_result("OK"),)
    assert all(result in reading.problems[0] for result in board.VERDICT_RESULTS)


@pytest.mark.parametrize("line", ["- **Resultado:** **APROBADA**", "- Resultado: **APROBADA**", "- Resultado: APROBADA **"])
def test_bold_marks_in_the_value_are_removed(line):
    text = "## Veredicto\n" + line + "\n- Confianza: 0.8\n"

    assert verdicts.parse_verdict(text).verdict.result == board.VERDICT_APPROVED


def test_lines_that_are_not_fields_and_unknown_fields_before_the_known_ones_are_skipped():
    text = (
        "## Veredicto\nTexto suelto: sin viñeta\n- sin dos puntos\n- Duración: 3 min\n"
        "- Resultado: APROBADA\n- Nota: algo\n- Confianza: 0.8\n"
    )

    reading = verdicts.parse_verdict(text)

    assert reading.problems == ()
    assert (reading.verdict.result, reading.verdict.confidence) == (board.VERDICT_APPROVED, 0.8)


def test_a_field_repeated_three_times_is_reported_once():
    text = block() + "- Resultado: RECHAZADA\n- Resultado: APROBADA\n"

    reading = verdicts.parse_verdict(text)

    assert reading.problems == (verdicts.REPEATED_FIELD_MESSAGE.format(field="Resultado"),)


def test_value_with_colons_keeps_everything_after_the_first_one():
    text = block(extra="- Duración: 3:20\n")

    assert verdicts.parse_verdict(text).problems == ()
    assert verdicts.parse_verdict(block(reviewer="a:b")).verdict.reviewer == "a:b"


@pytest.mark.parametrize("heading", ["## **Veredicto**", "##   Veredicto", "## **Veredicto** (final)"])
def test_bold_or_spaced_verdict_headings_are_sections(heading):
    text = heading + "\n- Resultado: APROBADA\n- Confianza: 0.9\n"

    assert verdicts.parse_verdict(text).verdict.confidence == 0.9


def test_bold_observations_heading_is_a_section():
    text = block(extra="\n## **Observaciones**\n- [bloqueante] x\n")

    assert len(verdicts.parse_verdict(text).verdict.blocking) == 1


def test_tilde_fences_hide_their_content():
    quoted = "\n~~~\n" + block("RECHAZADA", "0.1") + "~~~\n"

    verdict = verdicts.parse_verdict(block("APROBADA", "0.8") + quoted).verdict

    assert verdict.result == board.VERDICT_APPROVED


def test_a_fence_of_the_other_kind_does_not_close_a_code_block():
    text = block("APROBADA", "0.8") + "\n```\n~~~\n" + block("RECHAZADA", "0.1") + "```\n"

    assert verdicts.parse_verdict(text).verdict.result == board.VERDICT_APPROVED


# ---------------------------------------------------------------- read_explorer

EXPLORER_FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "explorer")
EXPLORER_SHORT_ANSWER = "## Respuesta corta\nNo existe.\n"
EXPLORER_FINDINGS = "## Hallazgos\n- Nada en `a.py:1`\n"


def explorer_problem(title):
    return verdicts.EXPLORER_MISSING_SECTION_MESSAGE.format(title=title)


@pytest.mark.parametrize("name", sorted(os.listdir(EXPLORER_FIXTURES)))
def test_read_explorer_accepts_each_fixture_whole(name):
    with open(os.path.join(EXPLORER_FIXTURES, name), encoding="utf-8") as handle:
        text = handle.read()

    report = verdicts.read_explorer(text)

    assert report.text == text
    assert report.problems == ()


def test_read_explorer_without_findings_names_the_section():
    report = verdicts.read_explorer(EXPLORER_SHORT_ANSWER)

    assert report.text is None
    assert report.problems == (explorer_problem(verdicts.EXPLORER_SECTION_TITLES[verdicts.HEADING_FINDINGS]),)


def test_read_explorer_without_short_answer_names_the_section():
    report = verdicts.read_explorer(EXPLORER_FINDINGS)

    assert report.text is None
    assert report.problems == (explorer_problem(verdicts.EXPLORER_SECTION_TITLES[verdicts.HEADING_SHORT_ANSWER]),)


def test_read_explorer_without_any_section_reports_both_problems():
    report = verdicts.read_explorer("Solo prosa.\n")

    assert report.text is None
    assert len(report.problems) == 2


@pytest.mark.parametrize("body", ["", "   \n\t\n"])
def test_read_explorer_with_an_empty_findings_section_is_unreadable(body):
    text = EXPLORER_SHORT_ANSWER + "\n## Hallazgos\n" + body

    report = verdicts.read_explorer(text)

    assert report.text is None
    assert report.problems == (
        verdicts.EXPLORER_EMPTY_SECTION_MESSAGE.format(title=verdicts.EXPLORER_SECTION_TITLES[verdicts.HEADING_FINDINGS]),
    )


def test_read_explorer_ignores_sections_inside_code_blocks():
    text = "```\n" + EXPLORER_SHORT_ANSWER + EXPLORER_FINDINGS + "```\n"

    assert verdicts.read_explorer(text).text is None


def test_read_explorer_does_not_count_a_level_three_heading():
    text = EXPLORER_SHORT_ANSWER + "\n### Hallazgos\n- Algo\n"

    report = verdicts.read_explorer(text)

    assert report.text is None
    assert report.problems == (explorer_problem(verdicts.EXPLORER_SECTION_TITLES[verdicts.HEADING_FINDINGS]),)


@pytest.mark.parametrize("value", [None, "", "  \n"])
def test_read_explorer_without_text_says_so(value):
    report = verdicts.read_explorer(value)

    assert report.text is None
    assert report.problems == (verdicts.NO_EXPLORER_TEXT_MESSAGE,)


def test_read_explorer_reads_windows_line_breaks_and_decomposed_characters():
    text = unicodedata.normalize("NFD", "## Respuesta corta\r\nÓ\r\n\r\n## Hallazgos\r\n- Ó — `a.py:1`\r\n")

    report = verdicts.read_explorer(text)

    assert report.text == text
    assert report.problems == ()


def test_read_explorer_finishes_on_a_pathological_line():
    text = EXPLORER_SHORT_ANSWER + EXPLORER_FINDINGS + "#" * 50_000 + " " * 50_000 + "x\n"

    assert verdicts.read_explorer(text).text == text


def test_explorer_report_is_immutable():
    report = verdicts.read_explorer(EXPLORER_SHORT_ANSWER + EXPLORER_FINDINGS)

    with pytest.raises(dataclasses.FrozenInstanceError):
        report.text = "otro"
