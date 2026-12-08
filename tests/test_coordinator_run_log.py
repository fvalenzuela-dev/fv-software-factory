"""Unit tests for ``coordinator/run_log.py``: cleaning of text for briefs and the in-memory run log."""

import dataclasses

import pytest

import agent_runner
import gates
import run_log
import traces_redact
import verdicts

LONG_TEXT_LENGTH = 50_000
HUGE_TEXT_LENGTH = 200_000
DECLARED_NAME = "otro-nombre"
SECRET_OBSERVATION = "SECRETO-DE-LA-OBSERVACION"
REJECTING_TEXT = f"""## Veredicto
- Resultado: APROBADA
- Confianza: 0.82
- Revisor: {DECLARED_NAME}

## Observaciones
- [bloqueante] {SECRET_OBSERVATION} uno — `a.py:1`
- [bloqueante] {SECRET_OBSERVATION} dos — `a.py:2`
- [menor] sugerencia — `b.py:3`
"""


def marker(count):
    return traces_redact.TRUNCATION_MARKER.format(count=count)


def agent_run(error=None):
    return agent_runner.AgentRun(
        agent="planner", result=None, pid=1, returncode=0, timed_out=False, error=error,
    )


# ---------------------------------------------------------------- one_line


def test_one_line_turns_line_breaks_into_spaces():
    assert run_log.one_line("a\nb\r\nc d", 300) == "a b c d"


def test_one_line_collapses_whitespace_and_strips_the_edges():
    assert run_log.one_line("  a \t\t b  \n", 300) == "a b"


def test_one_line_cuts_to_the_limit_and_keeps_the_trim_marker_on_the_line():
    result = run_log.one_line("x" * 50 + "\n" + "y" * 50, 20)

    assert result == "x" * 20 + marker(81)
    assert "\n" not in result


def test_one_line_masks_secrets():
    secret = "ghp_" + "a" * 36

    result = run_log.one_line(f"token\n{secret}", 300)

    assert secret not in result
    assert traces_redact.REDACTED in result


def test_one_line_of_nothing_is_empty():
    assert run_log.one_line(None, 300) == ""


# ---------------------------------------------------------------- clean_text


def test_clean_text_removes_control_characters_and_normalizes_line_breaks():
    text = "a\x00b\x1b[31mc\x7fd\r\ne\tf\ng\rh"

    cleaned = run_log.clean_text(text, 100)

    assert cleaned == "ab[31mcd\ne\tf\ng\nh"


def test_clean_text_cuts_to_the_limit_with_the_trim_marker():
    cleaned = run_log.clean_text("a" * 10_000, 300)

    assert cleaned == "a" * 300 + marker(9_700)


def test_clean_text_masks_secrets():
    token = "ghp_" + "a" * 36

    cleaned = run_log.clean_text(f"password=abc123 y {token}", 300)

    assert "abc123" not in cleaned
    assert token not in cleaned


def test_clean_text_masks_a_secret_split_by_control_characters():
    cleaned = run_log.clean_text("password=ab\x00c123", 300)

    assert "abc123" not in cleaned


def test_clean_text_turns_unicode_line_separators_into_line_breaks():
    assert run_log.clean_text("a\u2028b\u2029c", 100) == "a\nb\nc"


@pytest.mark.parametrize("char", ["\x0b", "\x0c", "\x80", "\x9f", "\x08", "\x0e", "\x1f"])
def test_clean_text_removes_each_edge_of_the_control_ranges(char):
    assert run_log.clean_text(f"a{char}b", 100) == "ab"


@pytest.mark.parametrize("char", ["\n", "\t", " ", "\xa0"])
def test_clean_text_keeps_the_characters_next_to_the_control_ranges(char):
    assert run_log.clean_text(f"a{char}b", 100) == f"a{char}b"


@pytest.mark.parametrize("value", [None, ""])
def test_clean_text_returns_empty_for_nothing(value):
    assert run_log.clean_text(value, 300) == ""


def test_clean_text_finishes_on_a_huge_text_of_control_characters():
    assert run_log.clean_text("\x00" * HUGE_TEXT_LENGTH, 300) == ""


def test_clean_text_finishes_on_a_huge_text_of_backticks():
    cleaned = run_log.clean_text("`" * HUGE_TEXT_LENGTH, 300)

    assert cleaned == "`" * 300 + marker(HUGE_TEXT_LENGTH - 300)


# ---------------------------------------------------------------- RunLog


def test_render_shows_one_line_per_entry():
    log = run_log.RunLog()

    log.add("planner", "plan válido")

    assert log.render() == "- planner: plan válido"


def test_render_is_empty_without_entries():
    assert run_log.RunLog().render() == ""


def test_add_keeps_a_single_line():
    log = run_log.RunLog()

    log.add("planner", "uno\ndos\r\ntres cuatro")

    assert log.render() == "- planner: uno dos tres cuatro"


def test_add_cuts_a_long_entry_to_the_prompt_limit():
    log = run_log.RunLog()

    log.add("planner", "x" * 5_000)

    assert log.entries[0].text == "x" * traces_redact.PROMPT_LIMIT + marker(4_700)


def test_add_masks_secrets_in_the_entry():
    log = run_log.RunLog()

    log.add("planner", "password=abc123")

    assert "abc123" not in log.render()


def test_render_keeps_the_last_entries_and_tells_how_many_were_omitted():
    log = run_log.RunLog()
    for number in range(25):
        log.add("agente", f"paso {number}")

    lines = log.render().split("\n")

    assert lines[0] == run_log.OMITTED_MESSAGE.format(count=5)
    assert lines[1:] == [f"- agente: paso {number}" for number in range(5, 25)]
    assert len(log.entries) == 25


def test_render_does_not_warn_with_exactly_the_maximum_entries():
    log = run_log.RunLog()
    for number in range(run_log.MAX_RENDERED_ENTRIES):
        log.add("agente", f"paso {number}")

    assert len(log.render().split("\n")) == run_log.MAX_RENDERED_ENTRIES


def test_entries_are_a_tuple_of_immutable_entries():
    log = run_log.RunLog()
    log.add("planner", "listo")

    assert isinstance(log.entries, tuple)
    with pytest.raises(dataclasses.FrozenInstanceError):
        log.entries[0].text = "otro"


def test_add_gate_shows_the_outcome_and_every_reason():
    log = run_log.RunLog()
    result = gates.GateResult("tdd", gates.OUTCOME_FRICTION, ("motivo 1", "motivo 2"), "rango")

    log.add_gate(result)

    assert log.render() == "- compuerta tdd: friction — motivo 1 | motivo 2"


def test_add_gate_without_reasons_shows_only_the_outcome():
    log = run_log.RunLog()

    log.add_gate(gates.GateResult("size", gates.OUTCOME_PASS, (), "umbrales"))

    assert log.render() == "- compuerta size: pass"


def test_add_verdict_uses_the_launched_name_and_the_effective_figures():
    log = run_log.RunLog()
    check = gates.check_verdict(verdicts.parse_verdict(REJECTING_TEXT), "reviewer")

    log.add_verdict("reviewer", check)

    rendered = log.render()
    assert rendered == (
        f"- reviewer: RECHAZADA (0.82), {verdicts.TAG_BLOCKING}: 2, {verdicts.TAG_MINOR}: 1"
    )
    assert SECRET_OBSERVATION not in rendered
    assert DECLARED_NAME not in rendered


def test_add_verdict_without_effective_verdict_says_it_is_unreadable():
    log = run_log.RunLog()
    check = gates.check_verdict(verdicts.parse_verdict("sin bloque"), "reviewer")

    log.add_verdict("reviewer", check)

    assert log.render() == "- reviewer: veredicto ilegible"


def test_add_agent_with_an_error_says_it_failed():
    log = run_log.RunLog()

    log.add_agent(agent_run(error="timeout"))

    assert log.render() == "- planner: falló (timeout)"


def test_add_agent_without_error_says_it_finished():
    log = run_log.RunLog()

    log.add_agent(agent_run())

    assert log.render() == "- planner: terminó"
