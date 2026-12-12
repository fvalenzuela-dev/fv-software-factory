"""Tests of the smoke-run experiments E13 and E14: the coordinator runs inside the container.

Docker, git and Claude are simulated at the process border; nothing here runs ``claude``.
"""

import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Sequence

import pytest

import claude_command
import experiment_checks
import experiments
import factory_experiments
import infra_experiments
import launch_steps
import launcher
import request
import run_flow
import sandbox_config
import summary
from sandbox_support import (
    ENVIRON,
    CLAUDE_TOKEN,
    CLAUDE_VALUE,
    GITHUB_TOKEN,
    GITHUB_VALUE,
    Call,
    FakeRunner,
    is_backup,
    is_exec,
    read_results,
    results_by_id,
    run_main,
    seed_factory_events,
)

DIRECT_ID = "humo-directo"
COMPLETE_ID = "humo-completo"
DIRECT_AGENTS = ("implementer", "reviewer")
COMPLETE_AGENTS = ("planner", "implementer", "reviewer", "test-reviewer")
RUN_SCRIPT = "/factory/coordinator/run.py"
WORKSPACE_REPO = "/workspace/repo"
REPORT = "Resultado: aceptada\nRama: feature/humo-directo"
STEP_FAILURE_CODE = 5


def is_run_script(args: List[str]) -> bool:
    return is_exec(args) and RUN_SCRIPT in args


def is_summary_check(args: List[str]) -> bool:
    return is_exec(args) and "cat-file" in args


def container_command(call: Call) -> List[str]:
    """Return what a ``docker exec`` call runs inside the container."""
    return call.args[call.args.index(sandbox_config.DEFAULT_CONTAINER_NAME) + 1 :]


class FactoryRunner(FakeRunner):
    """A fake process border that also answers the coordinator run and the summary check."""

    def __init__(
        self,
        run_code: int = 0,
        run_stdout: str = REPORT,
        summary_code: int = 0,
        job_id: str = DIRECT_ID,
        agents: Sequence[str] = DIRECT_AGENTS,
        **overrides: Any,
    ) -> None:
        def seed(conn: Any) -> None:
            seed_factory_events(conn, job_id, agents)

        overrides.setdefault("traces_seed", seed)
        super().__init__(**overrides)
        self.run_code = run_code
        self.run_stdout = run_stdout
        self.summary_code = summary_code

    def answer_other(self, arguments: List[str]) -> experiments.CommandOutput:
        """Answer the run of ``run.py`` and the summary check; leave the rest to the base class."""
        if is_run_script(arguments):
            return experiments.CommandOutput(self.run_code, self.run_stdout, "")
        if is_summary_check(arguments):
            return experiments.CommandOutput(self.summary_code, "", "")
        return super().answer_other(arguments)


def after_preparation(runner: FakeRunner) -> List[Call]:
    """Return every call after the working clone was prepared."""
    return runner.calls[runner.find(lambda args: "mkdir" in args and "-p" in args) + 1 :]


def run_factory(tmp_path: Path, runner: FakeRunner, ids: str = "E13") -> Dict[str, Dict[str, Any]]:
    """Run ``main`` for the smoke-run ids and return the entries of ``results.json``."""
    run_main(tmp_path, runner, ["--only", ids])
    return results_by_id(tmp_path)


@pytest.mark.parametrize(
    "data,job_id,path,budget,agent_timeout,total_timeout",
    [
        (factory_experiments.DIRECT_REQUEST, DIRECT_ID, "directo", 2, 600, 1800),
        (factory_experiments.COMPLETE_REQUEST, COMPLETE_ID, "completo", 5, 900, 3600),
    ],
)
def test_each_request_is_valid_and_carries_its_path_and_caps(
    data: Dict[str, Any],
    job_id: str,
    path: str,
    budget: float,
    agent_timeout: float,
    total_timeout: float,
):
    parsed = request.parse_request(data)

    assert parsed.id == job_id
    assert parsed.branch == f"feature/{job_id}"
    assert parsed.path == path
    assert (parsed.limits.budget_usd, parsed.limits.agent_timeout_s, parsed.limits.total_timeout_s) == (
        budget,
        agent_timeout,
        total_timeout,
    )
    assert len(parsed.acceptance) >= 2


def test_e13_runs_the_documented_steps_in_order(tmp_path: Path):
    runner = FactoryRunner()

    run_factory(tmp_path, runner)

    commands = [container_command(call) for call in after_preparation(runner) if is_exec(call.args)]
    assert commands[:6] == [
        ["git", "-C", WORKSPACE_REPO, "switch", "main"],
        ["git", "-C", WORKSPACE_REPO, "config", "user.name", infra_experiments.GIT_USER_NAME],
        ["git", "-C", WORKSPACE_REPO, "config", "user.email", infra_experiments.GIT_USER_EMAIL],
        ["tee", f"/workspace/{DIRECT_ID}.json"],
        [
            "python3",
            "-I",
            RUN_SCRIPT,
            "--repo",
            WORKSPACE_REPO,
            "--request",
            f"/workspace/{DIRECT_ID}.json",
            "--plugin-dir",
            "/factory",
            "--no-publish",
        ],
        [
            "git",
            "-C",
            WORKSPACE_REPO,
            "cat-file",
            "-e",
            f"feature/{DIRECT_ID}:docs/tareas/{DIRECT_ID}.md",
        ],
    ]


def test_the_request_goes_through_stdin_and_outside_the_working_repo(tmp_path: Path):
    runner = FactoryRunner()

    run_factory(tmp_path, runner)

    write = runner.matching(lambda args: is_exec(args) and "tee" in args)[0]
    assert json.loads(write.stdin or "") == factory_experiments.DIRECT_REQUEST
    assert "-i" in write.args
    assert not container_command(write)[1].startswith(WORKSPACE_REPO + "/")


def test_the_coordinator_run_is_a_factory_user_exec_that_forwards_only_the_claude_token(tmp_path: Path):
    runner = FactoryRunner()

    run_factory(tmp_path, runner)

    call = runner.matching(is_run_script)[0]
    assert call.args[:6] == ["docker", "exec", "-i", "-u", "factory", "-e"]
    assert call.forwarded == [CLAUDE_TOKEN]
    assert call.env[CLAUDE_TOKEN] == CLAUDE_VALUE
    assert GITHUB_TOKEN not in call.env


def test_no_other_step_receives_a_token_and_no_argument_carries_a_token_value(tmp_path: Path):
    runner = FactoryRunner()

    run_factory(tmp_path, runner)

    for call in runner.calls:
        joined = " ".join(call.args)
        assert CLAUDE_VALUE not in joined and GITHUB_VALUE not in joined
        assert GITHUB_TOKEN not in call.env and GITHUB_TOKEN not in call.forwarded
        if not is_run_script(call.args):
            assert CLAUDE_TOKEN not in call.env and CLAUDE_TOKEN not in call.forwarded


@pytest.mark.parametrize(
    "experiment_id,job_id,agents,timeout",
    [
        ("E13", DIRECT_ID, DIRECT_AGENTS, 1800 + factory_experiments.FACTORY_HOST_MARGIN_S),
        ("E14", COMPLETE_ID, COMPLETE_AGENTS, 3600 + factory_experiments.FACTORY_HOST_MARGIN_S),
    ],
)
def test_the_host_timeout_adds_the_margin_to_the_total_timeout_of_the_request(
    tmp_path: Path, experiment_id: str, job_id: str, agents: Sequence[str], timeout: float
):
    runner = FactoryRunner(job_id=job_id, agents=agents)

    run_factory(tmp_path, runner, experiment_id)

    assert runner.matching(is_run_script)[0].timeout == timeout


@pytest.mark.parametrize(
    "marker,step",
    [
        ("switch", factory_experiments.SWITCH_STEP),
        ("user.name", factory_experiments.USER_NAME_STEP),
        ("user.email", factory_experiments.USER_EMAIL_STEP),
        ("tee", factory_experiments.WRITE_REQUEST_STEP),
    ],
)
def test_a_failing_preparation_step_fails_the_experiment_and_never_runs_the_coordinator(
    tmp_path: Path, marker: str, step: str
):
    runner = FactoryRunner(fail_when=lambda args: is_exec(args) and marker in args)

    entry = run_factory(tmp_path, runner)["E13"]

    assert entry["status"] == "failed"
    assert step in entry["detail"] and f"exit code {STEP_FAILURE_CODE}" in entry["detail"]
    assert infra_experiments.NO_COPY_DETAIL not in entry["detail"]
    assert not runner.has(is_run_script)


def test_a_host_timeout_of_the_coordinator_fails_the_experiment(tmp_path: Path):
    runner = FactoryRunner(raise_when=lambda args, stdin: is_run_script(args))

    entry = run_factory(tmp_path, runner)["E13"]

    assert entry["status"] == "failed"
    assert "timeout" in entry["detail"]


def test_the_report_of_the_coordinator_is_masked_in_the_detail(tmp_path: Path):
    runner = FactoryRunner(run_code=1, run_stdout=f"Resultado: no aceptada\nToken filtrado: {CLAUDE_VALUE}")

    entry = run_factory(tmp_path, runner)["E13"]

    assert entry["status"] == "partial"
    assert "Resultado: no aceptada" in entry["detail"]
    assert CLAUDE_VALUE not in json.dumps(read_results(tmp_path))
    assert experiments.SECRET_MASK in entry["detail"]


def test_a_missing_rescued_copy_fails_the_experiment(tmp_path: Path):
    runner = FactoryRunner(fail_when=is_backup)

    entry = run_factory(tmp_path, runner)["E13"]

    assert entry["status"] == "failed"
    assert infra_experiments.NO_COPY_DETAIL in entry["detail"]


def test_an_accepted_run_with_its_summary_and_events_passes_with_the_run_totals(tmp_path: Path):
    runner = FactoryRunner()

    entry = run_factory(tmp_path, runner)["E13"]

    assert entry["status"] == "passed"
    assert entry["tokens"]["spent_usd"] == 0.42
    assert entry["tokens"]["usage"] == {"input_tokens": 100}
    assert "0.42" in entry["detail"]


def test_the_complete_path_expects_the_planner_and_the_test_reviewer_too(tmp_path: Path):
    runner = FactoryRunner(job_id=COMPLETE_ID, agents=COMPLETE_AGENTS)

    entry = run_factory(tmp_path, runner, "E14")["E14"]

    assert entry["status"] == "passed"
    assert f"/workspace/{COMPLETE_ID}.json" in container_command(runner.matching(is_run_script)[0])


def test_a_complete_run_without_the_planner_event_fails(tmp_path: Path):
    runner = FactoryRunner(job_id=COMPLETE_ID, agents=("implementer", "reviewer", "test-reviewer"))

    entry = run_factory(tmp_path, runner, "E14")["E14"]

    assert entry["status"] == "failed"
    assert "planner" in entry["detail"]


def test_a_not_accepted_run_with_everything_recorded_is_partial(tmp_path: Path):
    runner = FactoryRunner(run_code=1)

    assert run_factory(tmp_path, runner)["E13"]["status"] == "partial"


@pytest.mark.parametrize("code", [2, 3, 4])
def test_any_other_exit_code_fails_and_names_the_code(tmp_path: Path, code: int):
    runner = FactoryRunner(run_code=code)

    entry = run_factory(tmp_path, runner)["E13"]

    assert entry["status"] == "failed"
    assert str(code) in entry["detail"]


def test_a_missing_summary_fails(tmp_path: Path):
    runner = FactoryRunner(summary_code=1)

    assert run_factory(tmp_path, runner)["E13"]["status"] == "failed"


def test_a_full_run_leaves_out_the_opt_in_experiments(tmp_path: Path):
    runner = FactoryRunner()

    run_main(tmp_path, runner)

    assert not runner.has(is_run_script)
    assert "E13" not in results_by_id(tmp_path) and "E14" not in results_by_id(tmp_path)


def test_running_both_opt_in_experiments_reports_each_once(tmp_path: Path):
    def seed(conn: Any) -> None:
        seed_factory_events(conn, DIRECT_ID, DIRECT_AGENTS)
        seed_factory_events(conn, COMPLETE_ID, COMPLETE_AGENTS)

    runner = FactoryRunner(traces_seed=seed)

    entries = run_factory(tmp_path, runner, "E13,E14")

    assert sorted(entries) == ["E13", "E14"]
    assert len(runner.matching(is_run_script)) == 2


def test_the_experiments_are_registered_after_the_cheap_ones():
    registered = experiments.all_experiments()

    assert registered[-len(factory_experiments.EXPERIMENTS) :] == factory_experiments.EXPERIMENTS
    assert [key for unit in factory_experiments.EXPERIMENTS for key, _ in unit.names] == ["E13", "E14"]


def test_the_summary_path_matches_the_one_the_coordinator_writes():
    parsed = request.parse_request(factory_experiments.DIRECT_REQUEST)

    assert factory_experiments.SUMMARY_PATH_TEMPLATE.format(id=parsed.id) == summary.summary_path(parsed)


@pytest.mark.parametrize(
    "data", [factory_experiments.DIRECT_REQUEST, factory_experiments.COMPLETE_REQUEST]
)
def test_the_job_id_and_the_branch_match_the_ones_the_coordinator_derives(data: Dict[str, Any]):
    parsed = request.parse_request(data)
    experiment = factory_experiments.FactoryExperiment("E0", "name", data, ())

    assert experiment.job_id == parsed.id
    assert experiment.branch == parsed.branch


def test_the_exit_codes_and_the_agent_prefix_match_the_coordinator():
    assert experiment_checks.EXIT_ACCEPTED == run_flow.EXIT_OK
    assert experiment_checks.EXIT_NOT_ACCEPTED == run_flow.EXIT_NOT_ACCEPTED
    assert claude_command.plugin_agent("x") == launcher.agent_id("x")


def make_context(tmp_path: Path, runner: FakeRunner) -> experiments.Context:
    """Build a context whose container has the default name that ``container_command`` expects."""
    tmp_path.mkdir(exist_ok=True)
    config = sandbox_config.SandboxConfig(repo_path=tmp_path, plugin_snapshot=tmp_path)
    return experiments.Context(config, runner, ENVIRON, lambda: 0.0)


def test_run_coordinator_runs_identity_request_and_run_script_in_order(tmp_path: Path):
    runner = FactoryRunner()

    result = factory_experiments.run_coordinator(
        make_context(tmp_path, runner), factory_experiments.DIRECT_REQUEST, 1800
    )

    commands = [container_command(call) for call in runner.calls if is_exec(call.args)]
    assert commands == [
        ["git", "-C", WORKSPACE_REPO, "config", "user.name", infra_experiments.GIT_USER_NAME],
        ["git", "-C", WORKSPACE_REPO, "config", "user.email", infra_experiments.GIT_USER_EMAIL],
        ["tee", f"/workspace/{DIRECT_ID}.json"],
        [
            "python3",
            "-I",
            RUN_SCRIPT,
            "--repo",
            WORKSPACE_REPO,
            "--request",
            f"/workspace/{DIRECT_ID}.json",
            "--plugin-dir",
            "/factory",
            "--no-publish",
        ],
    ]
    assert result.failed_label is None
    assert result.output is not None and result.output.stdout == REPORT


def test_run_coordinator_gives_the_run_the_host_timeout_with_its_margin(tmp_path: Path):
    runner = FactoryRunner()

    factory_experiments.run_coordinator(make_context(tmp_path, runner), factory_experiments.DIRECT_REQUEST, 1800)

    assert runner.matching(is_run_script)[0].timeout == 1800 + factory_experiments.FACTORY_HOST_MARGIN_S


def test_run_coordinator_returns_the_failed_step_without_running_the_script(tmp_path: Path):
    runner = FactoryRunner(fail_when=lambda args: "user.email" in args)

    result = factory_experiments.run_coordinator(
        make_context(tmp_path, runner), factory_experiments.DIRECT_REQUEST, 1800
    )

    assert result.output is None
    assert result.failed_label == factory_experiments.USER_EMAIL_STEP
    assert result.failed_output is not None and result.failed_output.returncode == STEP_FAILURE_CODE
    assert not runner.has(is_run_script)


def test_run_coordinator_lets_the_host_timeout_pass(tmp_path: Path):
    runner = FactoryRunner(raise_when=lambda args, stdin: RUN_SCRIPT in args)

    with pytest.raises(subprocess.TimeoutExpired):
        factory_experiments.run_coordinator(
            make_context(tmp_path, runner), factory_experiments.DIRECT_REQUEST, 1800
        )


# ---------------------------------------------------------------- steps of the launcher for run.py

STEPS_PATH = f"/workspace/{DIRECT_ID}.launch-steps.json"
STEPS = [
    launch_steps.LaunchStep("snapshot", "2026-12-12T10:00:00.000Z", "2026-12-12T10:00:01.000Z", 1.0, "ok"),
    launch_steps.LaunchStep("docker_run", "2026-12-12T10:00:01.000Z", "2026-12-12T10:00:03.000Z", 2.0, "ok"),
]


def is_steps_tee(args: List[str]) -> bool:
    return is_exec(args) and "tee" in args and STEPS_PATH in args


def test_run_coordinator_writes_the_steps_with_tee_before_run_and_passes_the_option(tmp_path: Path):
    runner = FactoryRunner()

    factory_experiments.run_coordinator(
        make_context(tmp_path, runner), factory_experiments.DIRECT_REQUEST, 1800, STEPS
    )

    tee = runner.matching(is_steps_tee)[0]
    run_call = runner.matching(is_run_script)[0]
    assert container_command(tee) == ["tee", STEPS_PATH]
    assert launch_steps.parse_steps(tee.stdin) == STEPS
    assert runner.calls.index(tee) < runner.calls.index(run_call)
    command = container_command(run_call)
    assert command[command.index("--launcher-steps") + 1] == STEPS_PATH
    assert CLAUDE_TOKEN not in tee.forwarded


def test_run_coordinator_runs_the_script_without_the_option_when_the_steps_tee_fails(tmp_path: Path):
    runner = FactoryRunner(fail_when=is_steps_tee)

    result = factory_experiments.run_coordinator(
        make_context(tmp_path, runner), factory_experiments.DIRECT_REQUEST, 1800, STEPS
    )

    assert result.output is not None and result.failed_label is None
    assert "--launcher-steps" not in container_command(runner.matching(is_run_script)[0])


def test_run_coordinator_without_steps_writes_no_extra_file_and_adds_no_option(tmp_path: Path):
    runner = FactoryRunner()

    factory_experiments.run_coordinator(make_context(tmp_path, runner), factory_experiments.DIRECT_REQUEST, 1800)

    assert not runner.has(is_steps_tee)
    assert "--launcher-steps" not in container_command(runner.matching(is_run_script)[0])


def test_run_coordinator_with_an_empty_list_of_steps_behaves_like_without_them(tmp_path: Path):
    runner = FactoryRunner()

    factory_experiments.run_coordinator(
        make_context(tmp_path, runner), factory_experiments.DIRECT_REQUEST, 1800, []
    )

    assert not runner.has(is_steps_tee)
