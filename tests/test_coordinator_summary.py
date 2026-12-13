"""Unit tests for ``coordinator/summary.py``: the summary of a run, written for every ending."""

import dataclasses
import json
import os
import re
from pathlib import Path

import pytest

import agent_runner
import board
import gates
import git_client
import pricing
import request
import review_cycle
import review_round
import run_control
import spending
import summary
import traces_redact
import verdicts
from claude_command import AgentResult

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
PRICES = ROOT / "tests" / "fixtures" / "prices_valid.json"
BASE_SHA = "a" * 40
HEAD_SHA = "b" * 40
SECRET = "ghp_" + "a" * 36
HOSTILE = "uno\n## Falso encabezado\n- [x](http://evil.example/x) ![](http://evil.example/p.png) <img src=x> `código` # no"
OWN_HEADINGS_APPROVED = ["# campo-telefono", "## Qué se pidió", "## Qué se hizo", "## Archivos", "## Cómo verificarlo", "## Costo"]


def make_request(**overrides):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data.update(overrides)
    return request.parse_request(data)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make_meter(costs=(), budget=5.0, elapsed=0.0):
    clock = Clock()
    limits = request.Limits(budget_usd=budget, agent_timeout_s=600, total_timeout_s=3600)
    meter = spending.RunMeter(limits, pricing.load_price_table(str(PRICES)), clock=clock)
    allowance = spending.Allowance(budget_usd=budget, timeout_s=600)
    for cost in costs:
        result = AgentResult(
            session_id="s", is_error=False, subtype=None, result="ok", input_tokens=1, output_tokens=1,
            cache_read_tokens=0, cache_write_tokens=0, total_cost_usd=cost, structured_output=None, model_usage=(),
        )
        run = agent_runner.AgentRun(agent="implementer", result=result, pid=1, returncode=0, timed_out=False, error=None)
        meter.charge(run, allowance)
    clock.now = elapsed
    return meter


def ending(result=board.RESULT_APPROVED, reason=None, detail=(), rounds=1, returns=0, observations=(), **extra):
    return summary.RunEnding(result, reason, tuple(detail), rounds, returns, HEAD_SHA, tuple(observations), **extra)


def commit(subject, sha="c" * 40):
    return git_client.Commit(sha=sha, subject=subject, files=("a.py",))


def change(path, deleted=False):
    return git_client.ChangedPath(path=path, mode="000000" if deleted else "100644", deleted=deleted)


def render(end=None, req=None, commits=None, changes=None, verification=("Corra pytest",), meter=None):
    return summary.render_summary(
        req or make_request(), end or ending(), BASE_SHA,
        [commit("feat: algo")] if commits is None else commits,
        [change("src/a.py")] if changes is None else changes,
        verification, meter or make_meter([0.37], elapsed=12),
    )


def headings(text):
    return [line for line in text.split("\n") if line.startswith("#")]


def lines(text):
    return text.split("\n")


# ---------------------------------------------------------------- inline_code


def test_inline_code_wraps_simple_text_in_single_backticks():
    assert summary.inline_code("texto", 100) == "`texto`"


def test_inline_code_uses_a_fence_longer_than_any_run_of_the_text():
    assert summary.inline_code("a `` b", 100) == "```a `` b```"


@pytest.mark.parametrize("text", ["`abre", "cierra`", "`ambos`"])
def test_inline_code_pads_with_spaces_when_the_text_starts_or_ends_with_a_backtick(text):
    result = summary.inline_code(text, 100)

    assert result == "`` " + text + " ``"


@pytest.mark.parametrize(
    "text",
    ["[x](http://evil.example)", "![](http://evil.example/p.png)", "<script>alert(1)</script>", "# Título", "- viñeta"],
)
def test_inline_code_keeps_links_images_html_and_headings_inside_the_code(text):
    result = summary.inline_code(text, 100)

    assert result == f"`{text}`"
    assert not result.startswith("#")


def test_inline_code_turns_line_breaks_into_spaces():
    assert summary.inline_code("a\nb\r\n## c", 100) == "`a b ## c`"


@pytest.mark.parametrize("value", [None, "", "   ", "\n\t"])
def test_inline_code_marks_an_empty_value(value):
    assert summary.inline_code(value, 100) == summary.EMPTY_VALUE


def test_inline_code_masks_secrets():
    result = summary.inline_code(f"clave {SECRET}", 100)

    assert SECRET not in result
    assert "[REDACTADO]" in result


def test_inline_code_cuts_to_the_limit():
    result = summary.inline_code("x" * 500, 20)

    assert result.startswith("`" + "x" * 20)
    assert len(result) < 80


def test_inline_code_survives_a_lone_surrogate():
    result = summary.inline_code("a\udc80b", 100)

    assert result.startswith("`a") and result.endswith("b`")


# ---------------------------------------------------------------- render_summary


def test_an_approved_run_says_so_and_has_no_section_about_why_not():
    minor = ("reviewer", verdicts.Observation(verdicts.TAG_MINOR, "mejorar nombre"))

    text = render(ending(observations=[minor]))

    assert headings(text) == OWN_HEADINGS_APPROVED[:5] + ["## Observaciones menores", "## Costo"]
    assert "- Resultado: aceptada" in lines(text)
    assert "## Por qué no se aceptó" not in text
    assert "- `reviewer`: `mejorar nombre`" in lines(text)


def test_the_header_has_the_facts_of_the_run():
    req = make_request()

    text = render(ending(rounds=2, returns=1), req=req)

    assert lines(text)[0] == "# campo-telefono"
    assert f"- Rama: `{req.branch}`" in lines(text)
    assert "- Camino: `completo`" in lines(text)
    assert f"- SHA base: `{BASE_SHA}`" in lines(text)
    assert f"- HEAD: `{HEAD_SHA}`" in lines(text)
    assert "- Rondas de revisión: 2" in lines(text)
    assert "- Devoluciones: 1" in lines(text)


def test_an_approved_run_has_no_reason_line():
    assert not [line for line in lines(render()) if line.startswith("- Motivo:")]


def test_the_request_section_has_title_description_and_criteria():
    req = make_request()

    text = render(req=req)

    assert f"- Título: `{req.title}`" in lines(text)
    assert f"- Descripción: `{req.description}`" in lines(text)
    assert f"- Criterio 1: `{req.acceptance[0]}`" in lines(text)
    assert f"- Criterio 2: `{req.acceptance[1]}`" in lines(text)


def test_the_description_is_cut_to_a_thousand_characters():
    text = render(req=make_request(description="d" * 3000))

    line = [item for item in lines(text) if item.startswith("- Descripción:")][0]
    assert line == "- Descripción: `" + "d" * 1000 + traces_redact.TRUNCATION_MARKER.format(count=2000) + "`"


def test_commits_files_and_verification_are_listed_one_per_bullet():
    text = render(
        commits=[commit("test: rojo"), commit("feat: verde")],
        changes=[change("src/a.py"), change("src/b.py", deleted=True)],
        verification=("Corra pytest", "Revise el formulario"),
    )

    assert "- `test: rojo`" in lines(text)
    assert "- `feat: verde`" in lines(text)
    assert lines(text).index("- `test: rojo`") < lines(text).index("- `feat: verde`")
    assert "- cambiado: `src/a.py`" in lines(text)
    assert "- borrado: `src/b.py`" in lines(text)
    assert "- `Corra pytest`" in lines(text)
    assert "- `Revise el formulario`" in lines(text)


def test_without_commits_it_says_so():
    assert "- Sin commits." in lines(render(commits=[]))


def test_without_files_it_says_so():
    assert "- Sin archivos cambiados." in lines(render(changes=[]))


def test_without_verification_steps_it_says_so():
    assert "- Sin pasos de verificación." in lines(render(verification=()))


def test_unreadable_git_data_is_said_and_the_summary_goes_on():
    text = summary.render_summary(make_request(), ending(), BASE_SHA, None, None, ("v",), make_meter())

    assert "- No se pudo leer el historial de git." in lines(text)
    assert "- No se pudo leer la lista de archivos." in lines(text)
    assert "## Costo" in lines(text)


def test_sixty_commits_list_fifty_and_count_the_rest():
    text = render(commits=[commit(f"feat: n{index}") for index in range(60)])

    listed = [line for line in lines(text) if line.startswith("- `feat: n")]
    assert len(listed) == 50
    assert "- `feat: n49`" in listed
    assert "- y 10 más" in lines(text)


def test_exactly_fifty_commits_have_no_remainder_line():
    text = render(commits=[commit(f"feat: n{index}") for index in range(50)])

    assert not [line for line in lines(text) if line.startswith("- y ")]


def test_a_hundred_and_fifty_files_list_a_hundred_and_count_the_rest():
    text = render(changes=[change(f"src/f{index}.py") for index in range(150)])

    listed = [line for line in lines(text) if line.startswith("- cambiado: ")]
    assert len(listed) == 100
    assert "- y 50 más" in lines(text)


def test_exactly_a_hundred_files_have_no_remainder_line():
    text = render(changes=[change(f"src/f{index}.py") for index in range(100)])

    assert not [line for line in lines(text) if line.startswith("- y ")]


@pytest.mark.parametrize(
    ("reason", "phrase"),
    [
        (board.REASON_THREE_REJECTIONS, "Tres devoluciones al implementer sin llegar a la aprobación."),
        (board.REASON_MANUAL_REVIEW, "Un revisor pidió revisión manual."),
        (board.REASON_LOW_CONFIDENCE, "Un revisor dudó (confianza menor que 0.7) o no respondió."),
        (review_cycle.REASON_GATE_FAILED, "Una compuerta del coordinador falló."),
        (review_cycle.REASON_REVIEW_FAILED, "La ronda de revisión no pudo completarse."),
        (review_cycle.REASON_IMPLEMENTER_FAILED, "El implementer no entregó un resultado legible."),
        (spending.STOP_BUDGET, "Se superó el tope de gasto de la corrida."),
        (spending.STOP_TIME, "Se superó el tope de tiempo de la corrida."),
    ],
)
def test_a_not_accepted_run_says_why_in_spanish_with_the_detail_and_the_blocking_observations(reason, phrase):
    end = ending(
        review_cycle.RESULT_NOT_ACCEPTED, reason, detail=("Falló la suite",),
        observations=[("reviewer", verdicts.Observation(verdicts.TAG_BLOCKING, "arreglar esto"))],
    )

    text = render(end)

    assert "- Resultado: no aceptada" in lines(text)
    assert f"- Motivo: {phrase}" in lines(text)
    assert "## Por qué no se aceptó" in lines(text)
    assert "- Detalle: `Falló la suite`" in lines(text)
    assert "- `reviewer`: `arreglar esto`" in lines(text)
    assert "## Observaciones menores" not in lines(text)


def test_a_run_cut_from_outside_says_cut():
    text = render(ending(board.RESULT_STOPPED, run_control.STOP_EXTERNAL))

    assert "- Resultado: cortada" in lines(text)
    assert "- Motivo: Una persona cortó la corrida." in lines(text)


def test_an_unknown_reason_is_shown_as_inline_code():
    text = render(ending(review_cycle.RESULT_NOT_ACCEPTED, "razón\nrara"))

    assert "- Motivo: `razón rara`" in lines(text)


def test_not_accepted_without_reason_has_no_reason_line():
    text = render(ending(review_cycle.RESULT_NOT_ACCEPTED, None))

    assert not [line for line in lines(text) if line.startswith("- Motivo:")]


def test_minor_observations_are_listed_in_an_approved_run_and_blocking_ones_are_not():
    text = render(ending(observations=[
        ("reviewer", verdicts.Observation(verdicts.TAG_BLOCKING, "bloqueante x")),
        ("test-reviewer", verdicts.Observation(verdicts.TAG_MINOR, "menor y")),
    ]))

    assert "- `test-reviewer`: `menor y`" in lines(text)
    assert "bloqueante x" not in text


def test_cost_shows_spent_budget_time_and_agents():
    text = render(meter=make_meter([0.37, 0.5], budget=5.0, elapsed=75))

    assert "- Gasto: 0.87 USD de 20.00 USD" in lines(text)
    assert "- Tiempo: 75 s" in lines(text)
    assert "- Agentes: 2" in lines(text)


def run_named(name, result=None, error=None):
    return agent_runner.AgentRun(agent=name, result=result, pid=1, returncode=0, timed_out=False, error=error)


def test_cost_says_how_each_cost_that_claude_did_not_report_was_calculated():
    import session_usage

    meter = make_meter([0.37])
    allowance = spending.Allowance(budget_usd=5.0, timeout_s=600)
    tokens = session_usage.SessionUsage(0, 1000, 0, 0, None)
    usage_only = AgentResult(
        session_id="s", is_error=False, subtype=None, result="ok", input_tokens=1, output_tokens=1,
        cache_read_tokens=0, cache_write_tokens=0, total_cost_usd=None, structured_output=None, model_usage=(),
    )
    meter.charge(run_named("fabrica:planner", usage_only), allowance)
    meter.charge(run_named("fabrica:implementer", error=agent_runner.ERROR_TIMEOUT), allowance, session_usage=tokens)
    meter.charge(run_named("fabrica:reviewer", error=agent_runner.ERROR_TIMEOUT), allowance)

    text = render(meter=meter)

    assert "- `fabrica:planner`: costo estimado con los tokens que informó Claude Code" in lines(text)
    assert "- `fabrica:implementer`: costo estimado con el uso de su sesión" in lines(text)
    assert "- `fabrica:reviewer`: costo asumido igual al tope entregado" in lines(text)
    assert text.count("costo") == 3


def test_cost_without_estimated_charges_adds_no_calculation_lines():
    text = render(meter=make_meter([0.37, 0.5]))

    assert "costo" not in text


def test_hostile_text_never_starts_a_heading_or_a_bullet_of_its_own():
    req = make_request(title=HOSTILE, description=HOSTILE, acceptance=[HOSTILE])
    end = ending(
        review_cycle.RESULT_NOT_ACCEPTED, board.REASON_THREE_REJECTIONS, detail=(HOSTILE,),
        observations=[(HOSTILE, verdicts.Observation(verdicts.TAG_BLOCKING, HOSTILE)),
                      (HOSTILE, verdicts.Observation(verdicts.TAG_MINOR, HOSTILE))],
    )

    text = render(end, req=req, commits=[commit("# x\n## y"), commit(HOSTILE)], changes=[change(HOSTILE)], verification=(HOSTILE,))

    assert headings(text) == [
        "# campo-telefono", "## Qué se pidió", "## Qué se hizo", "## Archivos", "## Cómo verificarlo",
        "## Por qué no se aceptó", "## Observaciones menores", "## Costo",
    ]
    for line in lines(text):
        assert line == "" or line.startswith(("#", "- "))
    assert "Falso encabezado" in text
    assert len(re.findall(r"\n## Falso", text)) == 0


def test_secrets_in_any_value_are_masked():
    req = make_request(title=f"t {SECRET}")
    end = ending(review_cycle.RESULT_NOT_ACCEPTED, board.REASON_LOW_CONFIDENCE, detail=(SECRET,))

    text = render(end, req=req, commits=[commit(SECRET)], changes=[change(SECRET)], verification=(SECRET,))

    assert SECRET not in text


def test_the_document_never_goes_over_the_limit_and_says_it_was_cut():
    observations = [("reviewer", verdicts.Observation(verdicts.TAG_MINOR, "m" * 900)) for _ in range(200)]

    text = render(ending(observations=observations))

    assert len(text) <= summary.SUMMARY_LIMIT
    assert lines(text)[-1] == summary.CUT_MESSAGE
    assert text.count("\n- `reviewer`: `") > 10


def test_a_document_within_the_limit_is_not_cut():
    assert summary.CUT_MESSAGE not in render()


# ---------------------------------------------------------------- ending_from_cycle


def cycle_outcome(result, reason=None, last_round=None):
    return review_cycle.CycleOutcome(result, reason, ("d1", "d2"), 2, 1, HEAD_SHA, last_round)


def round_with(blocking=(), minor=()):
    effective = verdicts.Verdict(
        "RECHAZADA", 0.9, "reviewer", tuple(blocking) + tuple(minor), None,
    )
    check = gates.VerdictCheck(gates.GateResult("verdict", gates.OUTCOME_PASS, (), "x"), effective)
    answer = review_round.ReviewerAnswer("reviewer", "texto", check, None)
    return review_round.RoundResult(1, HEAD_SHA, (answer,), None, (), None)


def test_ending_from_cycle_copies_the_figures_of_the_outcome():
    outcome = cycle_outcome(board.RESULT_APPROVED)

    result = summary.ending_from_cycle(outcome)

    assert result == summary.RunEnding(board.RESULT_APPROVED, None, ("d1", "d2"), 2, 1, HEAD_SHA, ())


def test_ending_from_cycle_takes_the_observations_of_the_last_round():
    blocking = verdicts.Observation(verdicts.TAG_BLOCKING, "b")
    minor = verdicts.Observation(verdicts.TAG_MINOR, "m")

    result = summary.ending_from_cycle(
        cycle_outcome(review_cycle.RESULT_NOT_ACCEPTED, board.REASON_THREE_REJECTIONS, round_with([blocking], [minor]))
    )

    assert result.observations == (("reviewer", blocking), ("reviewer", minor))


@pytest.mark.parametrize("reason", [spending.STOP_BUDGET, spending.STOP_TIME])
def test_a_spending_stop_counts_as_not_accepted_and_keeps_its_reason(reason):
    result = summary.ending_from_cycle(cycle_outcome(board.RESULT_STOPPED, reason))

    assert result.result == review_cycle.RESULT_NOT_ACCEPTED
    assert result.reason == reason


def test_a_stop_from_outside_stays_stopped():
    result = summary.ending_from_cycle(cycle_outcome(board.RESULT_STOPPED, run_control.STOP_EXTERNAL))

    assert result.result == board.RESULT_STOPPED
    assert result.reason == run_control.STOP_EXTERNAL


def test_a_stop_without_reason_stays_stopped():
    assert summary.ending_from_cycle(cycle_outcome(board.RESULT_STOPPED)).result == board.RESULT_STOPPED


# ---------------------------------------------------------------- summary_path and write_summary


def test_summary_path_is_under_docs_tareas():
    assert summary.summary_path(make_request()) == "docs/tareas/campo-telefono.md"


def local_file(root):
    return root / ".harness" / "trabajos" / "campo-telefono" / "resumen.md"


def tracked_file(root):
    return root / "docs" / "tareas" / "campo-telefono.md"


def test_write_summary_writes_the_local_copy_and_the_tracked_file_with_the_same_text(tmp_path):
    files = summary.write_summary(str(tmp_path), make_request(), "# hola ñ\n")

    assert files == summary.SummaryFiles(str(local_file(tmp_path)), str(tracked_file(tmp_path)), ())
    assert local_file(tmp_path).read_text(encoding="utf-8") == "# hola ñ\n"
    assert tracked_file(tmp_path).read_text(encoding="utf-8") == "# hola ñ\n"


def test_write_summary_replaces_a_previous_file(tmp_path):
    summary.write_summary(str(tmp_path), make_request(), "uno")
    summary.write_summary(str(tmp_path), make_request(), "dos")

    assert tracked_file(tmp_path).read_text(encoding="utf-8") == "dos"


def test_write_summary_writes_a_lone_surrogate_as_an_escape(tmp_path):
    summary.write_summary(str(tmp_path), make_request(), "a\udc80b")

    assert tracked_file(tmp_path).read_bytes() == b"a\\udc80b"


def test_a_docs_link_to_another_folder_skips_the_tracked_file_but_keeps_the_local_copy(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "repo"
    root.mkdir()
    os.symlink(outside, root / "docs")

    files = summary.write_summary(str(root), make_request(), "texto")

    assert files.tracked is None
    assert files.local == str(local_file(root))
    assert len(files.reasons) == 1 and "docs/tareas/campo-telefono.md" in files.reasons[0]
    assert list(outside.iterdir()) == []
    assert local_file(root).read_text(encoding="utf-8") == "texto"


def test_a_docs_tareas_link_skips_the_tracked_file(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    os.symlink(outside, root / "docs" / "tareas")

    files = summary.write_summary(str(root), make_request(), "texto")

    assert files.tracked is None
    assert list(outside.iterdir()) == []
    assert files.local is not None


def test_a_link_in_the_harness_folder_skips_the_local_copy_but_keeps_the_tracked_file(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "repo"
    (root / ".harness").mkdir(parents=True)
    os.symlink(outside, root / ".harness" / "trabajos")

    files = summary.write_summary(str(root), make_request(), "texto")

    assert files.local is None
    assert files.tracked == str(tracked_file(root))
    assert list(outside.iterdir()) == []
    assert len(files.reasons) == 1 and "resumen.md" in files.reasons[0]


def test_a_link_in_place_of_the_file_is_replaced_and_the_target_is_untouched(tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("intacto", encoding="utf-8")
    root = tmp_path / "repo"
    (root / "docs" / "tareas").mkdir(parents=True)
    os.symlink(outside, tracked_file(root))

    files = summary.write_summary(str(root), make_request(), "texto")

    assert files.tracked == str(tracked_file(root))
    assert not tracked_file(root).is_symlink()
    assert tracked_file(root).read_text(encoding="utf-8") == "texto"
    assert outside.read_text(encoding="utf-8") == "intacto"


def test_a_write_failure_is_a_reason_and_never_raises(tmp_path, monkeypatch):
    def fail(*_args, **_kwargs):
        raise board.BoardError("sin permiso")

    monkeypatch.setattr(board, "write_file_atomically", fail)

    files = summary.write_summary(str(tmp_path), make_request(), "texto")

    assert files.local is None and files.tracked is None
    assert len(files.reasons) == 2
    assert "resumen.md" in files.reasons[0] and "docs/tareas/campo-telefono.md" in files.reasons[1]


# ---------------------------------------------------------------- limits, cut boundary and immutability


def trimmed(length, removed):
    return "x" * length + traces_redact.TRUNCATION_MARKER.format(count=removed)


def test_the_empty_value_marker_is_spelled_in_spanish():
    assert summary.EMPTY_VALUE == "(vacío)"
    assert summary.SUMMARY_LIMIT == 60_000


@pytest.mark.parametrize(
    ("build", "prefix", "length"),
    [
        (lambda value: {"req": make_request(title=value)}, "- Título: ", 200),
        (lambda value: {"req": make_request(acceptance=[value])}, "- Criterio 1: ", 500),
        (lambda value: {"verification": (value,)}, "- ", 500),
        (lambda value: {"commits": [commit(value)]}, "- ", 300),
        (lambda value: {"changes": [change(value)]}, "- cambiado: ", 300),
        (lambda value: {"end": ending(review_cycle.RESULT_NOT_ACCEPTED, "r", detail=(value,))}, "- Detalle: ", 1000),
        (lambda value: {"end": ending(observations=[("r", verdicts.Observation(verdicts.TAG_MINOR, value))])}, "- `r`: ", 1000),
        (lambda value: {"end": ending(review_cycle.RESULT_NOT_ACCEPTED, value)}, "- Motivo: ", 300),
    ],
)
def test_each_foreign_value_is_cut_to_its_own_limit(build, prefix, length):
    text = render(**build("x" * (length + 40)))

    assert prefix + "`" + trimmed(length, 40) + "`" in lines(text)


def test_the_reviewer_name_is_cut_to_the_field_limit():
    text = render(ending(observations=[("x" * 340, verdicts.Observation(verdicts.TAG_MINOR, "t"))]))

    assert "- `" + trimmed(300, 40) + "`: `t`" in lines(text)


def test_the_head_is_cut_to_the_field_limit():
    long_head = "h" * 340
    end = summary.RunEnding(review_cycle.RESULT_NOT_ACCEPTED, None, (), 1, 0, long_head, ())

    text = render(end)

    assert "- HEAD: `" + "h" * 300 + traces_redact.TRUNCATION_MARKER.format(count=40) + "`" in lines(text)


def test_a_document_of_exactly_the_limit_is_not_cut(monkeypatch):
    full = render()
    monkeypatch.setattr(summary, "SUMMARY_LIMIT", len(full))

    assert render() == full
    monkeypatch.setattr(summary, "SUMMARY_LIMIT", len(full) - 1)
    assert lines(render())[-1] == summary.CUT_MESSAGE


@pytest.mark.parametrize("marker", ["- SHA base:", "## Qué se pidió"])
def test_the_cut_keeps_whole_lines_up_to_the_limit_and_stops_at_the_first_that_does_not_fit(monkeypatch, marker):
    full = lines(render())
    count = next(index for index, line in enumerate(full) if line.startswith(marker)) - (marker == "## Qué se pidió")
    tight = len("\n".join(full[:count] + [summary.CUT_MESSAGE]))

    for slack in (0, 5) if marker.startswith("-") else (0,):
        monkeypatch.setattr(summary, "SUMMARY_LIMIT", tight + slack)
        assert lines(render()) == full[:count] + [summary.CUT_MESSAGE]


def test_the_messages_for_a_person_are_in_spanish():
    assert summary.CUT_MESSAGE == "(Resumen recortado: superó el tamaño máximo.)"
    assert summary.OUTSIDE_FOLDER_MESSAGE.format(path="p") == "No se escribió p: la carpeta no es la esperada (¿hay un enlace simbólico?)."
    assert summary.WRITE_FAILED_MESSAGE.format(path="p") == "No se pudo escribir p."


@pytest.mark.parametrize("value", [ending(), summary.SummaryFiles(None, None, ())])
def test_the_values_of_the_summary_are_immutable(value):
    with pytest.raises(dataclasses.FrozenInstanceError):
        value.result = "x" if hasattr(value, "result") else None
        value.local = "x"


# ---------------------------------------------------------------- planning reasons


@pytest.mark.parametrize(
    "reason",
    [
        "planner_failed",
        "plan_invalid",
        "plan_blocked",
        "board_failed",
        "setup_failed",
        "flow_error",
        "interrumpida",
    ],
)
def test_reason_texts_has_the_planning_and_flow_reasons(reason):
    assert summary.REASON_TEXTS[reason]
    assert summary.REASON_TEXTS[reason].endswith(".")


def test_reason_constants_match_the_texts():
    assert summary.REASON_PLANNER_FAILED == "planner_failed"
    assert summary.REASON_PLAN_INVALID == "plan_invalid"
    assert summary.REASON_PLAN_BLOCKED == "plan_blocked"
    assert summary.REASON_BOARD_FAILED == "board_failed"
    assert summary.REASON_SETUP_FAILED == "setup_failed"
    assert summary.REASON_FLOW_ERROR == "flow_error"
    assert summary.INTERRUPTED == "interrumpida"


# ---------------------------------------------------------------- early_ending


def test_early_ending_of_a_not_accepted_run_keeps_its_reason_and_has_no_rounds():
    ending = summary.early_ending(summary.RESULT_NOT_ACCEPTED, summary.REASON_PLAN_INVALID, ("uno", "dos"), BASE_SHA)

    assert ending == summary.RunEnding(
        result=summary.RESULT_NOT_ACCEPTED, reason="plan_invalid", detail=("uno", "dos"),
        review_rounds=0, returns=0, head_sha=BASE_SHA, observations=(),
    )


@pytest.mark.parametrize("reason", [spending.STOP_BUDGET, spending.STOP_TIME])
def test_early_ending_turns_a_spending_stop_into_not_accepted(reason):
    ending = summary.early_ending(board.RESULT_STOPPED, reason, (), BASE_SHA)

    assert ending.result == summary.RESULT_NOT_ACCEPTED
    assert ending.reason == reason


def test_early_ending_keeps_a_cut_from_outside_as_stopped():
    ending = summary.early_ending(board.RESULT_STOPPED, run_control.STOP_EXTERNAL, (), BASE_SHA)

    assert ending.result == board.RESULT_STOPPED
    assert ending.reason == run_control.STOP_EXTERNAL


def test_early_ending_keeps_a_stop_with_the_interrupted_reason_as_stopped():
    ending = summary.early_ending(board.RESULT_STOPPED, summary.INTERRUPTED, (), BASE_SHA)

    assert ending.result == board.RESULT_STOPPED


def test_early_ending_makes_the_detail_a_tuple():
    assert summary.early_ending(summary.RESULT_NOT_ACCEPTED, "x", ["a"], BASE_SHA).detail == ("a",)


def test_ending_from_cycle_still_maps_a_spending_stop_to_not_accepted():
    outcome = review_cycle.CycleOutcome(board.RESULT_STOPPED, spending.STOP_BUDGET, ("x",), 2, 1, HEAD_SHA, None)

    ending = summary.ending_from_cycle(outcome)

    assert ending.result == summary.RESULT_NOT_ACCEPTED
    assert ending.review_rounds == 2
    assert ending.returns == 1
    assert ending.head_sha == HEAD_SHA


# ---------------------------------------------------------------- closing problems


def render_with_problems(problems):
    ending = summary.RunEnding(board.RESULT_APPROVED, None, (), 1, 0, HEAD_SHA, ())
    return summary.render_summary(
        make_request(), ending, BASE_SHA, [], [], ("pytest",), make_meter(), closing_problems=problems,
    )


def test_render_summary_has_no_closing_problems_section_without_problems():
    assert "Problemas del cierre" not in render_with_problems(())
    assert "Problemas del cierre" not in summary.render_summary(
        make_request(), summary.RunEnding(board.RESULT_APPROVED, None, (), 1, 0, HEAD_SHA, ()), BASE_SHA, [], [],
        ("pytest",), make_meter(),
    )


def test_render_summary_lists_each_closing_problem_before_the_cost():
    text = render_with_problems(("No se subió la versión: a", "otro"))

    lines = text.splitlines()
    start = lines.index("## Problemas del cierre")
    assert lines[start + 1 : start + 3] == ["- `No se subió la versión: a`", "- `otro`"]
    assert start < lines.index("## Costo")


def test_render_summary_masks_and_fences_a_hostile_closing_problem():
    text = render_with_problems((HOSTILE + SECRET,))

    section = text.split("## Problemas del cierre")[1].split("## Costo")[0]
    assert SECRET not in text
    assert "\n## Falso encabezado" not in section
    assert len([line for line in section.splitlines() if line.startswith("- ")]) == 1


# ---------------------------------------------------------------- previous failures

PREVIOUS_HEADING = "## Fallas previas, no atribuibles a la etapa"


def test_previous_failures_have_their_own_section_with_one_bullet_each():
    text = render(ending(previous_failures=("tests.t::test_a", "tests.t::test_b")))

    assert PREVIOUS_HEADING in headings(text)
    assert "- `tests.t::test_a`" in lines(text)
    assert "- `tests.t::test_b`" in lines(text)


def test_the_section_of_previous_failures_goes_before_the_cost():
    text = render(ending(previous_failures=("tests.t::test_a",)))

    assert headings(text).index(PREVIOUS_HEADING) == headings(text).index("## Costo") - 1


def test_without_previous_failures_there_is_no_section():
    assert PREVIOUS_HEADING not in headings(render(ending()))


def test_previous_failures_with_hostile_text_stay_inside_their_bullet():
    text = render(ending(previous_failures=("a`b\n## Falso\n- x",)))

    assert "## Falso" not in headings(text)
    assert [line for line in lines(text) if line.startswith("- x")] == []


def test_previous_failures_are_capped_and_the_cut_is_said():
    many = tuple(f"tests.t::test_{index}" for index in range(summary.MAX_PREVIOUS_FAILURES + 3))

    text = render(ending(previous_failures=many))

    assert f"- `tests.t::test_{summary.MAX_PREVIOUS_FAILURES - 1}`" in lines(text)
    assert f"- `tests.t::test_{summary.MAX_PREVIOUS_FAILURES}`" not in lines(text)
    assert summary.MORE_FORMAT.format(count=3) in lines(text)


def test_ending_from_cycle_copies_the_previous_failures():
    outcome = review_cycle.CycleOutcome(
        board.RESULT_APPROVED, None, (), 1, 0, HEAD_SHA, None, previous_failures=("tests.t::test_a",),
    )

    assert summary.ending_from_cycle(outcome).previous_failures == ("tests.t::test_a",)


def test_early_ending_has_no_previous_failures():
    assert summary.early_ending(board.RESULT_STOPPED, "x", (), HEAD_SHA).previous_failures == ()


# ---------------------------------------------------------------- issue

def test_the_request_section_names_the_issue_when_there_is_one():
    text = render(req=make_request(issue=123))

    assert "- Issue: #123" in lines(text)
    assert "Closes" not in text


def test_the_summary_has_no_issue_line_without_issue():
    assert not [line for line in lines(render()) if line.startswith("- Issue")]


# ---------------------------------------------------------------- modified existing tests


def render_modified(modified):
    return summary.render_summary(
        make_request(), ending(), BASE_SHA, [], [], ("pytest",), make_meter(), modified_tests=modified,
    )


def test_render_summary_lists_each_modified_existing_test_before_the_cost():
    text = render_modified(("tests/test_a.py", "tests/test_b.py"))

    rows = text.splitlines()
    start = rows.index("## " + summary.HEADING_MODIFIED_TESTS)
    assert rows[start + 1:start + 3] == ["- `tests/test_a.py`", "- `tests/test_b.py`"]
    assert start < rows.index("## Costo")
    assert summary.HEADING_MODIFIED_TESTS == "Pruebas existentes modificadas o borradas"


@pytest.mark.parametrize("modified", [None, ()])
def test_render_summary_has_no_modified_tests_section_without_them(modified):
    assert summary.HEADING_MODIFIED_TESTS not in render_modified(modified)
    assert summary.HEADING_MODIFIED_TESTS not in render()
