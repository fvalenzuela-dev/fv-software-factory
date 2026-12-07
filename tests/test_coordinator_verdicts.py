"""Unit tests for ``coordinator/verdicts.py``: pure reading of a reviewer's final text."""

import os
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
    assert reading.problems == (verdicts.INVALID_RESULT_MESSAGE.format(value=result),)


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
        verdicts.INVALID_RESULT_MESSAGE.format(value="APROBADO"),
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
