"""Unit tests for ``coordinator/planning.py``: reading the plan, its digest and the planning phase."""

import dataclasses
import hashlib
import json
import os
from pathlib import Path

import pytest

import board
import briefs
import git_client
import launcher
import planning
import pricing
import request
import review_round
import run_log
import schema_check
import spending
import summary
from review_support import (
    FakeBoard,
    FakeClock,
    FakeControl,
    FakeGit,
    FakeRunner,
    FakeTrace,
    board_error,
    claude_output,
    process_outcome,
)

ROOT = Path(__file__).resolve().parent.parent
PLAN_FIXTURE = ROOT / "tests" / "fixtures" / "plan_valid.json"
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
JOB_ID = "campo-telefono"
BRANCH = "feature/campo-telefono"
OLD_DIGEST = "0" * 64
PRICES = ROOT / "tests" / "fixtures" / "prices_valid.json"
EXPLORER_REPORT = (ROOT / "tests" / "fixtures" / "explorer" / "full.md").read_text(encoding="utf-8")
SHORT_REPORT = (ROOT / "tests" / "fixtures" / "explorer" / "short.md").read_text(encoding="utf-8")
PLUGIN_DIR = "/factory"
BASE_SHA = "e7fed296efb88aeeaa3f3c6194033c7edf5da91b"
OTHER_SHA = "89abcdef0123456789abcdef0123456789abcdef"
OWN_REF = "refs/heads/" + BRANCH
TODAY = "20261208"
EXPLORER = "fabrica:explorer"
PLANNER = "fabrica:planner"
UNREADABLE_REPORT = "Respuesta sin las secciones obligatorias."


def make_request():
    return request.parse_request(json.loads(REQUEST_FIXTURE.read_text(encoding="utf-8")))


def plan_data(**changes):
    data = json.loads(PLAN_FIXTURE.read_text(encoding="utf-8"))
    data["id"] = JOB_ID
    data["branch"] = BRANCH
    data.update(changes)
    return data


def write_plan(tmp_path, data=None, name="plan.json"):
    path = tmp_path / name
    path.write_text(json.dumps(plan_data() if data is None else data), encoding="utf-8")
    return str(path)


def read(path, before=OLD_DIGEST, schema=None):
    return planning.read_plan(path, make_request(), before, schema)


# ---------------------------------------------------------------- constants and imports


def test_plan_schema_path_points_to_the_plan_schema():
    assert planning.PLAN_SCHEMA_PATH == str(ROOT / "schemas" / "plan.schema.json")
    assert os.path.isfile(planning.PLAN_SCHEMA_PATH)


def test_schema_check_path_points_to_the_validator():
    assert planning.SCHEMA_CHECK_PATH == str(ROOT / "board" / "schema_check.py")
    assert os.path.isfile(planning.SCHEMA_CHECK_PATH)


def test_max_plan_bytes_is_two_hundred_thousand():
    assert planning.MAX_PLAN_BYTES == 200_000


def test_gates_does_not_import_planning():
    source = (ROOT / "coordinator" / "gates.py").read_text(encoding="utf-8")

    assert "import planning" not in source


# ---------------------------------------------------------------- file_digest


def test_file_digest_is_the_sha256_of_the_bytes(tmp_path):
    path = tmp_path / "plan.json"
    path.write_bytes(b"contenido")

    assert planning.file_digest(str(path)) == hashlib.sha256(b"contenido").hexdigest()


def test_file_digest_differs_for_different_contents(tmp_path):
    first = tmp_path / "a.json"
    second = tmp_path / "b.json"
    first.write_bytes(b"uno")
    second.write_bytes(b"dos")

    assert planning.file_digest(str(first)) != planning.file_digest(str(second))


def test_file_digest_of_a_missing_file_is_none(tmp_path):
    assert planning.file_digest(str(tmp_path / "no-existe.json")) is None


def test_file_digest_of_a_link_is_none(tmp_path):
    target = tmp_path / "real.json"
    target.write_bytes(b"x")
    link = tmp_path / "link.json"
    link.symlink_to(target)

    assert planning.file_digest(str(link)) is None


def test_file_digest_of_a_folder_is_none(tmp_path):
    assert planning.file_digest(str(tmp_path)) is None


def test_file_digest_of_a_file_over_the_limit_is_none(tmp_path):
    path = tmp_path / "big.json"
    path.write_bytes(b"a" * (planning.MAX_PLAN_BYTES + 1))

    assert planning.file_digest(str(path)) is None


def test_file_digest_of_a_file_at_the_limit_is_its_hash(tmp_path):
    path = tmp_path / "limit.json"
    path.write_bytes(b"a" * planning.MAX_PLAN_BYTES)

    assert planning.file_digest(str(path)) == hashlib.sha256(b"a" * planning.MAX_PLAN_BYTES).hexdigest()


def test_file_digest_with_an_os_error_on_open_is_none(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    path.write_bytes(b"x")

    def fail(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr("builtins.open", fail)

    assert planning.file_digest(str(path)) is None


# ---------------------------------------------------------------- read_plan: happy path


def test_read_plan_returns_the_plan_of_the_stage(tmp_path):
    reading = read(write_plan(tmp_path))

    assert reading.errors == ()
    plan = reading.plan
    assert plan.path.endswith("plan.json")
    assert plan.stage_name == "Validar el correo"
    assert plan.files == ("app/validators.py", "app/forms.py")
    assert plan.tdd is True
    assert plan.critical is False
    assert plan.verification == ("python -m pytest",)
    assert plan.blockers == ()


def test_read_plan_with_a_different_previous_digest_is_valid(tmp_path):
    path = write_plan(tmp_path)

    reading = read(path, before=hashlib.sha256(b"otro").hexdigest())

    assert reading.errors == ()
    assert reading.plan is not None


def test_read_plan_without_a_previous_digest_is_valid(tmp_path):
    assert read(write_plan(tmp_path), before=None).errors == ()


def test_read_plan_with_blockers_returns_them_without_errors(tmp_path):
    reading = read(write_plan(tmp_path, plan_data(blockers=["falta X"])))

    assert reading.errors == ()
    assert reading.plan.blockers == ("falta X",)


def test_read_plan_uses_the_schema_it_is_given(tmp_path):
    schema = schema_check.read_json(planning.PLAN_SCHEMA_PATH)

    assert read(write_plan(tmp_path), schema=schema).errors == ()


# ---------------------------------------------------------------- read_plan: errors


def assert_invalid(reading, *fragments):
    assert reading.plan is None
    assert reading.errors
    joined = " | ".join(reading.errors)
    for fragment in fragments:
        assert fragment in joined


def test_read_plan_of_a_missing_file_says_so(tmp_path):
    reading = read(str(tmp_path / "no-existe.json"))

    assert_invalid(reading, planning.MISSING_PLAN_MESSAGE.format(path=str(tmp_path / "no-existe.json")))
    assert len(reading.errors) == 1


def test_read_plan_of_a_link_does_not_read_the_target(tmp_path):
    target = write_plan(tmp_path, name="real.json")
    link = tmp_path / "link.json"
    link.symlink_to(target)

    reading = read(str(link))

    assert_invalid(reading, planning.NOT_REGULAR_PLAN_MESSAGE.format(path=str(link)))
    assert len(reading.errors) == 1


def test_read_plan_of_a_folder_is_not_regular(tmp_path):
    assert_invalid(read(str(tmp_path)), planning.NOT_REGULAR_PLAN_MESSAGE.format(path=str(tmp_path)))


def test_read_plan_over_the_limit_is_too_big_and_is_not_parsed(tmp_path):
    path = tmp_path / "plan.json"
    path.write_bytes(b"a" * (planning.MAX_PLAN_BYTES + 1))

    reading = read(str(path))

    assert_invalid(reading, planning.PLAN_TOO_BIG_MESSAGE.format(path=str(path), limit=planning.MAX_PLAN_BYTES))
    assert len(reading.errors) == 1


def test_read_plan_at_the_limit_with_broken_json_only_reports_the_json(tmp_path):
    path = tmp_path / "plan.json"
    path.write_bytes(b"{" + b" " * (planning.MAX_PLAN_BYTES - 1))

    reading = read(str(path))

    assert reading.plan is None
    assert len(reading.errors) == 1
    assert "no es JSON válido" in reading.errors[0]


def test_read_plan_with_the_same_digest_says_the_planner_did_not_write_it(tmp_path):
    path = write_plan(tmp_path)

    reading = read(path, before=planning.file_digest(path))

    assert_invalid(reading, planning.NOT_REWRITTEN_MESSAGE.format(path=path))
    assert len(reading.errors) == 1


def test_read_plan_with_broken_json_is_invalid(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text("{no es json", encoding="utf-8")

    assert_invalid(read(str(path)), "no es JSON válido")


def test_read_plan_with_nan_is_invalid(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text('{"schema_version": NaN}', encoding="utf-8")

    assert_invalid(read(str(path)), "NaN no es un valor JSON válido")


def test_read_plan_without_a_stage_reports_the_field(tmp_path):
    data = plan_data()
    del data["stage"]

    assert_invalid(read(write_plan(tmp_path, data)), "stage")


def test_read_plan_critical_without_mutation_is_invalid(tmp_path):
    data = plan_data()
    data["stage"]["tests"]["critical"] = True

    assert_invalid(read(write_plan(tmp_path, data)), "mutation")


def test_read_plan_with_another_id_names_both(tmp_path):
    reading = read(write_plan(tmp_path, plan_data(id="otro-id")))

    assert_invalid(
        reading, planning.ID_MISMATCH_MESSAGE.format(found="otro-id", expected=JOB_ID),
    )
    assert len(reading.errors) == 1


def test_read_plan_with_another_branch_names_both(tmp_path):
    reading = read(write_plan(tmp_path, plan_data(branch="feature/otra")))

    assert_invalid(
        reading, planning.BRANCH_MISMATCH_MESSAGE.format(found="feature/otra", expected=BRANCH),
    )
    assert len(reading.errors) == 1


def test_read_plan_reports_every_problem_at_once(tmp_path):
    data = plan_data(id="otro-id", branch="feature/otra")
    del data["stage"]

    reading = read(write_plan(tmp_path, data))

    assert reading.plan is None
    joined = " | ".join(reading.errors)
    assert "stage" in joined
    assert "otro-id" in joined
    assert "feature/otra" in joined


def test_read_plan_with_an_id_that_is_not_text_does_not_raise(tmp_path):
    reading = read(write_plan(tmp_path, plan_data(id=7)))

    assert reading.plan is None
    assert "7" in " | ".join(reading.errors)


def test_read_plan_that_is_not_an_object_is_invalid(tmp_path):
    assert_invalid(read(write_plan(tmp_path, [1, 2])))


def test_read_plan_with_an_unreadable_schema_says_it_is_not_available(tmp_path, monkeypatch):
    path = write_plan(tmp_path)
    monkeypatch.setattr(planning, "PLAN_SCHEMA_PATH", str(tmp_path / "no-esquema.json"))

    reading = read(path)

    assert_invalid(reading, "esquema no disponible")
    assert len(reading.errors) == 1


# ---------------------------------------------------------------- run_planning


def snapshot(head=BASE_SHA, branch=BRANCH):
    return git_client.RepoSnapshot(head=head, branch=branch, refs={OWN_REF: head}, config_digest="digest")


class Phase:
    """Real launcher, meter and log around the fake runner, control, trace, board and git.

    ``steps`` has one item per launch: ``(output, hook)`` where ``output`` is the final text (or a
    ready process outcome) and ``hook`` runs while the agent "works" (for example, writes the plan).
    """

    def __init__(self, tmp_path, steps, cost=0.1):
        self.root = str(tmp_path / "repo")
        os.makedirs(self.root)
        self.clock = FakeClock()
        limits = request.Limits(budget_usd=5.0, agent_timeout_s=600, total_timeout_s=3600)
        self.meter = spending.RunMeter(limits, pricing.load_price_table(str(PRICES)), clock=self.clock)
        outcomes = []
        hooks = []
        for index, (output, hook) in enumerate(steps):
            if isinstance(output, str):
                output = process_outcome(claude_output(result=output, session_id="sess-{}".format(index), cost=cost))
            outcomes.append(output)
            hooks.append(None if hook is None else (lambda hook=hook: hook(self)))
        self.control = FakeControl()
        self.trace = FakeTrace()
        self.log = run_log.RunLog()
        self.runner = FakeRunner(outcomes, self.clock, 0.0, hooks)
        real = launcher.Launcher(self.meter, self.control, self.trace, self.log, PLUGIN_DIR, self.root,
                                 runner=self.runner, clock=self.clock)
        self.board = FakeBoard(self.root)
        os.makedirs(os.path.dirname(self.board.plan_file))
        self.git = FakeGit(snapshot())
        self.tools = review_round.RoundTools(self.board, self.trace, self.log, real, self.git, self.root)

    def run(self):
        return planning.run_planning(make_request(), BASE_SHA, self.tools, TODAY)

    def agents(self):
        return [call["args"][call["args"].index("--agent") + 1] for call in self.runner.calls]

    def resumes(self):
        return [call["args"][call["args"].index("--resume") + 1] if "--resume" in call["args"] else None
                for call in self.runner.calls]

    def prompt(self, index):
        return self.runner.calls[index]["stdin"]

    def gate_names(self):
        return [item["name"] for item in self.trace.gates]


def writes_plan(**changes):
    def hook(phase):
        Path(phase.board.plan_file).write_text(json.dumps(plan_data(**changes)), encoding="utf-8")
    return hook


def moves_head(phase):
    phase.git.move_head(OTHER_SHA)


def leaves_dirty(phase):
    phase.git.dirty = ["src/a.py"]


def stops_the_run(phase):
    phase.control.stopped = True


def happy_steps(explorer=EXPLORER_REPORT):
    return [(explorer, None), ("plan", writes_plan())]


def test_planning_returns_the_plan_when_everything_goes_well(tmp_path):
    phase = Phase(tmp_path, happy_steps())

    outcome = phase.run()

    assert outcome.ending is None
    assert outcome.plan.stage_name == "Validar el correo"
    assert outcome.plan.path == phase.board.plan_file
    assert outcome.plan_path == phase.board.plan_file
    assert phase.agents() == [EXPLORER, PLANNER]
    assert phase.resumes() == [None, None]


def test_planning_asks_board_for_the_plan_path_with_the_branch_and_the_date(tmp_path):
    phase = Phase(tmp_path, happy_steps())

    phase.run()

    assert phase.board.named("plan_path") == [{"branch": BRANCH, "date": TODAY, "job_id": "campo-telefono"}]


def test_planning_gives_the_findings_to_the_planner(tmp_path):
    phase = Phase(tmp_path, happy_steps())

    phase.run()

    assert EXPLORER_REPORT.strip().splitlines()[0] in phase.prompt(1)
    assert phase.board.plan_file in phase.prompt(1)
    assert planning.PLAN_SCHEMA_PATH in phase.prompt(1)
    assert planning.SCHEMA_CHECK_PATH in phase.prompt(1)


def test_planning_registers_the_plan_and_its_stage_in_board(tmp_path):
    phase = Phase(tmp_path, happy_steps())

    phase.run()

    req = make_request()
    assert phase.board.named("job_start") == [
        {"job_id": JOB_ID, "title": req.title, "path": "completo", "branch": BRANCH,
         "plan": phase.board.plan_file, "stages": ["1|Validar el correo"]}
    ]


def test_planning_traces_the_phase_and_the_gates_in_order(tmp_path):
    phase = Phase(tmp_path, happy_steps())

    phase.run()

    assert phase.trace.phases == [(board.PHASE_PLANNING, None, None)]
    assert phase.gate_names() == ["untouched", "explorer", "untouched", "plan"]
    assert all(item["stage"] is None and item["iteration"] is None for item in phase.trace.gates)
    assert all(item["passed"] for item in phase.trace.gates)
    assert "compuerta plan" in phase.log.render()


def test_planning_retries_an_unreadable_explorer_report_once_with_resume(tmp_path):
    steps = [(UNREADABLE_REPORT, None), (EXPLORER_REPORT, None), ("plan", writes_plan())]
    phase = Phase(tmp_path, steps)

    outcome = phase.run()

    assert phase.agents() == [EXPLORER, EXPLORER, PLANNER]
    assert phase.resumes() == [None, "sess-0", None]
    assert briefs.EXPLORER_RETRY_TITLE in phase.prompt(1)
    assert EXPLORER_REPORT.strip().splitlines()[0] in phase.prompt(2)
    assert outcome.ending is None


def test_planning_goes_on_without_findings_when_the_explorer_is_unreadable_twice(tmp_path):
    steps = [(UNREADABLE_REPORT, None), (UNREADABLE_REPORT, None), ("plan", writes_plan())]
    phase = Phase(tmp_path, steps)

    outcome = phase.run()

    assert phase.agents() == [EXPLORER, EXPLORER, PLANNER]
    assert briefs.NO_FINDINGS_MESSAGE in phase.prompt(2)
    assert outcome.ending is None
    assert outcome.plan is not None


def test_planning_goes_on_without_findings_when_the_explorer_fails_and_does_not_retry(tmp_path):
    steps = [(process_outcome(returncode=127), None), ("plan", writes_plan())]
    phase = Phase(tmp_path, steps)

    outcome = phase.run()

    assert phase.agents() == [EXPLORER, PLANNER]
    assert briefs.NO_FINDINGS_MESSAGE in phase.prompt(1)
    assert outcome.plan is not None


def test_planning_retries_an_invalid_plan_once_with_resume_and_the_errors(tmp_path):
    steps = [(EXPLORER_REPORT, None), ("plan", writes_plan(id="otro-id")), ("plan", writes_plan())]
    phase = Phase(tmp_path, steps)

    outcome = phase.run()

    assert phase.agents() == [EXPLORER, PLANNER, PLANNER]
    assert phase.resumes() == [None, None, "sess-1"]
    assert briefs.PLANNER_FIX_TITLE in phase.prompt(2)
    assert "otro-id" in phase.prompt(2)
    assert outcome.ending is None
    assert outcome.plan is not None
    assert phase.gate_names().count("plan") == 2
    assert len(phase.board.named("job_start")) == 1


def test_planning_ends_as_not_accepted_when_the_plan_is_invalid_twice(tmp_path):
    steps = [(EXPLORER_REPORT, None), ("plan", writes_plan(id="otro-id")), ("plan", writes_plan(id="otro-id"))]
    phase = Phase(tmp_path, steps)

    outcome = phase.run()

    assert phase.agents() == [EXPLORER, PLANNER, PLANNER]
    assert outcome.plan is None
    ending = outcome.ending
    assert ending.result == summary.RESULT_NOT_ACCEPTED
    assert ending.reason == summary.REASON_PLAN_INVALID
    assert "otro-id" in " ".join(ending.detail)
    assert ending.head_sha == BASE_SHA
    assert ending.review_rounds == 0
    assert ending.returns == 0
    assert ending.observations == ()
    assert phase.board.named("job_start") == []


def test_planning_ends_as_blocked_without_retry_when_the_plan_has_blockers(tmp_path):
    steps = [(EXPLORER_REPORT, None), ("plan", writes_plan(blockers=["falta X"]))]
    phase = Phase(tmp_path, steps)

    outcome = phase.run()

    assert phase.agents() == [EXPLORER, PLANNER]
    assert outcome.plan is None
    assert outcome.ending.result == summary.RESULT_NOT_ACCEPTED
    assert outcome.ending.reason == summary.REASON_PLAN_BLOCKED
    assert "falta X" in " ".join(outcome.ending.detail)
    assert phase.board.named("job_start") == []


@pytest.mark.parametrize("failed", [process_outcome(returncode=127), process_outcome("no es json")])
def test_planning_ends_when_the_planner_gives_nothing_usable(tmp_path, failed):
    phase = Phase(tmp_path, [(EXPLORER_REPORT, None), (failed, None)])

    outcome = phase.run()

    assert outcome.plan is None
    assert outcome.ending.reason == summary.REASON_PLANNER_FAILED
    assert outcome.ending.result == summary.RESULT_NOT_ACCEPTED
    assert outcome.ending.head_sha == BASE_SHA
    assert phase.agents() == [EXPLORER, PLANNER]


def test_planning_counts_an_old_plan_that_was_not_rewritten_as_invalid_and_retries(tmp_path):
    steps = [(EXPLORER_REPORT, None), ("plan", None), ("plan", writes_plan(stage={**plan_data()["stage"], "name": "Nuevo"}))]
    phase = Phase(tmp_path, steps)
    writes_plan()(phase)

    outcome = phase.run()

    assert phase.agents() == [EXPLORER, PLANNER, PLANNER]
    assert planning.NOT_REWRITTEN_MESSAGE.format(path=phase.board.plan_file) in phase.prompt(2)
    assert outcome.plan.stage_name == "Nuevo"


def test_planning_ends_as_invalid_when_the_planner_never_rewrites_an_old_plan(tmp_path):
    phase = Phase(tmp_path, [(EXPLORER_REPORT, None), ("plan", None), ("plan", None)])
    writes_plan()(phase)

    outcome = phase.run()

    assert outcome.plan is None
    assert outcome.ending.reason == summary.REASON_PLAN_INVALID


def test_planning_ends_as_board_failed_when_plan_path_fails_and_does_not_launch_the_planner(tmp_path):
    phase = Phase(tmp_path, [(EXPLORER_REPORT, None)])
    phase.board.errors["plan_path"] = board_error("plan-path")

    outcome = phase.run()

    assert outcome.ending.reason == summary.REASON_BOARD_FAILED
    assert outcome.ending.result == summary.RESULT_NOT_ACCEPTED
    assert phase.agents() == [EXPLORER]
    assert len(phase.trace.board_errors) == 1


def test_planning_ends_as_board_failed_when_the_final_job_start_fails(tmp_path):
    phase = Phase(tmp_path, happy_steps())
    phase.board.errors["job_start"] = board_error("job-start")

    outcome = phase.run()

    assert outcome.plan is None
    assert outcome.ending.reason == summary.REASON_BOARD_FAILED
    assert len(phase.trace.board_errors) == 1


@pytest.mark.parametrize("change", [moves_head, leaves_dirty])
def test_planning_fails_the_gate_when_the_explorer_touches_the_repo(tmp_path, change):
    phase = Phase(tmp_path, [(EXPLORER_REPORT, change)])

    outcome = phase.run()

    assert outcome.ending.reason == summary.review_cycle.REASON_GATE_FAILED
    assert outcome.ending.result == summary.RESULT_NOT_ACCEPTED
    assert phase.agents() == [EXPLORER]
    assert phase.trace.gates[-1]["name"] == "untouched"
    assert phase.trace.gates[-1]["passed"] is False


def test_planning_fails_the_gate_when_the_planner_touches_the_repo(tmp_path):
    phase = Phase(tmp_path, [(EXPLORER_REPORT, None), ("plan", moves_head)])

    outcome = phase.run()

    assert outcome.ending.reason == summary.review_cycle.REASON_GATE_FAILED
    assert outcome.plan is None
    assert phase.board.named("job_start") == []


def test_planning_the_plan_written_under_harness_does_not_dirty_the_repo(tmp_path):
    phase = Phase(tmp_path, happy_steps())

    phase.run()

    assert phase.trace.gates[2]["name"] == "untouched"
    assert phase.trace.gates[2]["passed"] is True


@pytest.mark.parametrize("failing_snapshot", [0, 1, 2])
def test_planning_ends_as_gate_failed_when_git_cannot_answer(tmp_path, failing_snapshot):
    phase = Phase(tmp_path, happy_steps())
    phase.git.fail_snapshot_at = failing_snapshot

    outcome = phase.run()

    assert outcome.plan is None
    assert outcome.ending.reason == summary.review_cycle.REASON_GATE_FAILED
    assert outcome.ending.result == summary.RESULT_NOT_ACCEPTED
    assert outcome.ending.head_sha == BASE_SHA
    assert review_round.GIT_FAILED_MESSAGE.format(detail="fake git failure") in outcome.ending.detail


def test_planning_stops_when_the_stop_mark_is_up_before_the_explorer(tmp_path):
    phase = Phase(tmp_path, [])
    phase.control.stopped = True

    outcome = phase.run()

    assert outcome.ending.result == "stopped"
    assert outcome.ending.reason == "cortada desde fuera"
    assert outcome.ending.head_sha == BASE_SHA
    assert phase.agents() == []


def test_planning_stops_when_the_stop_mark_appears_during_the_explorer(tmp_path):
    phase = Phase(tmp_path, [(EXPLORER_REPORT, stops_the_run)])

    outcome = phase.run()

    assert outcome.ending.result == "stopped"
    assert outcome.ending.reason == "cortada desde fuera"
    assert phase.agents() == [EXPLORER]


def test_planning_a_spending_stop_in_the_planner_is_not_accepted_with_that_reason(tmp_path):
    steps = [(process_outcome(claude_output(result=EXPLORER_REPORT, cost=0.1)), None),
             (process_outcome(claude_output(result="plan", cost=50.0)), writes_plan())]
    phase = Phase(tmp_path, steps)

    outcome = phase.run()

    assert outcome.plan is None
    assert outcome.ending.result == summary.RESULT_NOT_ACCEPTED
    assert outcome.ending.reason == spending.STOP_BUDGET
    assert outcome.ending.head_sha == BASE_SHA
    assert phase.board.named("job_start") == []


# ---------------------------------------------------------------- literal contract and details


def test_the_messages_a_person_reads_are_in_spanish():
    assert planning.MISSING_PLAN_MESSAGE == "El plan {path} no existe: el planner no lo escribió."
    assert planning.NOT_REGULAR_PLAN_MESSAGE == (
        "El plan {path} no es un archivo regular (puede ser un enlace o una carpeta)."
    )
    assert planning.PLAN_TOO_BIG_MESSAGE == "El plan {path} pesa más de {limit} bytes."
    assert planning.NOT_REWRITTEN_MESSAGE == (
        "El planner no escribió el plan: {path} es el mismo archivo que había antes."
    )
    assert planning.SCHEMA_UNAVAILABLE_MESSAGE == (
        "No se pudo validar el plan: esquema no disponible ({detail})."
    )
    assert planning.ID_MISMATCH_MESSAGE == "El id del plan es '{found}' y el del pedido es '{expected}'."
    assert planning.BRANCH_MISMATCH_MESSAGE == "La rama del plan es '{found}' y la del pedido es '{expected}'."
    assert planning.PLAN_PATH_FAILED_MESSAGE == "No se pudo pedir a board.py la ruta del plan."
    assert planning.JOB_START_FAILED_MESSAGE == "No se pudo registrar el plan y la etapa con board.py."
    assert planning.PLANNER_UNUSABLE_MESSAGE == "El planner no entregó una respuesta usable: {detail}"
    assert planning.EXPLORER_UNUSABLE_MESSAGE == "El explorer no entregó una respuesta usable: {detail}"
    assert planning.STAGE_SPEC_FORMAT == "{number}|{name}"


def test_the_agents_are_the_explorer_and_the_planner():
    assert (planning.EXPLORER_AGENT, planning.PLANNER_AGENT) == ("explorer", "planner")


def test_read_plan_cuts_the_value_of_the_id_it_quotes(tmp_path):
    reading = read(write_plan(tmp_path, plan_data(id="a" * 500)))

    joined = " | ".join(reading.errors)
    assert "a" * 100 in joined
    assert "a" * 101 not in joined


def test_the_plan_dataclasses_are_frozen(tmp_path):
    reading = read(write_plan(tmp_path))
    outcome = planning.PlanningOutcome(reading.plan, "/p", None)
    phase = planning._Phase(make_request(), BASE_SHA, None)

    for item, field in ((reading.plan, "tdd"), (reading, "errors"), (outcome, "plan"), (phase, "base_sha")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(item, field, None)


def test_the_planning_gate_of_an_invalid_plan_counts_the_errors_and_traces_them(tmp_path):
    phase = Phase(tmp_path, [(EXPLORER_REPORT, None), ("plan", writes_plan(id="x")), ("plan", writes_plan(id="x"))])

    phase.run()

    plan_gates = [item for item in phase.trace.gates if item["name"] == "plan"]
    assert [item["passed"] for item in plan_gates] == [False, False]
    assert plan_gates[0]["data"]["errors"] == 1
    assert plan_gates[0]["data"]["files"] == 0


def test_the_planning_gate_of_a_valid_plan_carries_its_figures(tmp_path):
    phase = Phase(tmp_path, happy_steps())

    phase.run()

    assert [item["data"] for item in phase.trace.gates if item["name"] == "plan"] == [
        {"errors": 0, "blockers": 0, "tdd": True, "critical": False, "files": 2}
    ]


def test_the_board_failure_details_say_what_failed(tmp_path):
    phase = Phase(tmp_path, [(EXPLORER_REPORT, None)])
    phase.board.errors["plan_path"] = board_error("plan-path")

    ending = phase.run().ending

    assert ending.detail == (planning.PLAN_PATH_FAILED_MESSAGE,)
    again = Phase(tmp_path / "otro", happy_steps())
    again.board.errors["job_start"] = board_error("job-start")
    assert again.run().ending.detail == (planning.JOB_START_FAILED_MESSAGE,)


def test_the_planner_that_gives_nothing_says_why_in_the_detail(tmp_path):
    phase = Phase(tmp_path, [(EXPLORER_REPORT, None), (process_outcome(returncode=127), None)])

    ending = phase.run().ending

    assert ending.detail == (planning.PLANNER_UNUSABLE_MESSAGE.format(detail="binary_missing"),)


def test_the_explorer_that_gives_nothing_leaves_a_friction_gate_that_says_why(tmp_path):
    phase = Phase(tmp_path, [(process_outcome(returncode=127), None), ("plan", writes_plan())])

    phase.run()

    explorer_gate = [item for item in phase.trace.gates if item["name"] == "explorer"][0]
    assert explorer_gate["passed"] is True
    assert planning.EXPLORER_UNUSABLE_MESSAGE.format(detail="binary_missing") in explorer_gate["reason"]


def test_the_plan_path_is_the_one_in_the_planner_brief_and_the_retry_brief(tmp_path):
    steps = [(EXPLORER_REPORT, None), ("plan", writes_plan(id="x")), ("plan", writes_plan())]
    phase = Phase(tmp_path, steps)

    phase.run()

    for index in (1, 2):
        assert "- Ruta del plan: " + phase.board.plan_file in phase.prompt(index)
        assert planning.PLAN_SCHEMA_PATH in phase.prompt(index)
        assert planning.SCHEMA_CHECK_PATH in phase.prompt(index)


def test_file_digest_of_a_file_that_grew_after_the_size_check_is_none(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    path.write_bytes(b"a" * (planning.MAX_PLAN_BYTES + 1))
    monkeypatch.setattr(planning, "_regular_size", lambda target: 1)

    assert planning.file_digest(str(path)) is None


def test_file_digest_of_a_file_that_grew_far_past_the_limit_is_none(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    path.write_bytes(b"a" * (planning.MAX_PLAN_BYTES + 2))
    monkeypatch.setattr(planning, "_regular_size", lambda target: 1)

    assert planning.file_digest(str(path)) is None
