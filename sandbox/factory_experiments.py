"""Smoke-run experiments of the sandbox (E13 and E14): the coordinator runs for real inside the container.

E13 runs the direct path and E14 the complete one (the "E13b" of the Phase 2 plan) against the toy
repo with real Claude Code. They are opt-in (``experiments.OPT_IN_EXPERIMENTS``): a run costs up to a
few USD and many minutes, so they run only when named with ``--only``.

Each experiment writes its request inside the container, outside the working repo, through stdin; sets
the git identity; goes back to ``main``; and runs ``coordinator/run.py`` with ``--no-publish`` (no push
and no pull request, so no ``GH_TOKEN`` is needed). Only that ``docker exec`` receives
``CLAUDE_CODE_OAUTH_TOKEN``, by name, through ``Context.run_with_claude_token``. After the rescue,
``experiment_checks.evaluate_factory_run`` reads the rescued ``traces.db`` to give the verdict.
"""

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import docker_command
import experiment_checks
import experiments
import infra_experiments
import launch_steps
import rescue
from experiment_checks import Outcome
from experiments import Context, Experiment, Finding

REQUEST_DIR = "/workspace"
RUN_SCRIPT = f"{docker_command.PLUGIN_MOUNT_POINT}/coordinator/run.py"
FACTORY_HOST_MARGIN_S = 300
STEP_TIMEOUT_S = infra_experiments.GIT_STEP_TIMEOUT_S
MAIN_BRANCH = infra_experiments.PROTECTED_BRANCH
SUMMARY_PATH_TEMPLATE = "docs/tareas/{id}.md"
BRANCH_TEMPLATE = "{kind}/{id}"
REPORT_SEPARATOR = " | "

SWITCH_STEP = "switch the working clone to main"
USER_NAME_STEP = "set the git user name"
USER_EMAIL_STEP = "set the git user email"
WRITE_LAUNCH_STEPS_STEP = "write the launcher steps inside the container"
LAUNCHER_STEPS_OPTION = "--launcher-steps"
WRITE_REQUEST_STEP = "write the request inside the container"
PENDING_DETAIL = "waiting for the rescued traces.db to evaluate the run"
NO_RUN_DETAIL = "the coordinator run left no result to evaluate"
REPORT_NOTE = "run.py exit code {code}; report: {report}"

DIRECT_REQUEST: Dict[str, Any] = {
    "schema_version": 1,
    "slug": "humo-directo",
    "kind": "feature",
    "title": "Agregar count_words al proyecto de juguete",
    "description": (
        "Agregar a text_tools.py la función count_words(text: str) -> int, que cuenta las palabras "
        "de un texto separadas por espacios en blanco."
    ),
    "acceptance": [
        "count_words('hola mundo cruel') devuelve 3.",
        "count_words devuelve 0 para un texto vacío o que solo tiene espacios.",
        "count_words lanza TypeError si el argumento no es una cadena.",
    ],
    "path": "directo",
    "limits": {"budget_usd": 2, "agent_timeout_s": 600, "total_timeout_s": 1800},
}

COMPLETE_REQUEST: Dict[str, Any] = {
    "schema_version": 1,
    "slug": "humo-completo",
    "kind": "feature",
    "title": "Agregar max_length a slugify",
    "description": (
        "Hacer que slugify de text_tools.py acepte el parámetro opcional max_length: Optional[int] = None, "
        "que recorta el resultado sin dejar un guion al final."
    ),
    "acceptance": [
        "slugify('Hola Mundo Cruel', max_length=6) devuelve 'hola-m' y slugify('Hola Mundo', max_length=5) devuelve 'hola'.",
        "slugify sin max_length se comporta como hasta ahora.",
        "slugify lanza ValueError si max_length es menor que 1.",
    ],
    "path": "completo",
    "limits": {"budget_usd": 5, "agent_timeout_s": 900, "total_timeout_s": 3600},
}

DIRECT_AGENTS = ("implementer", "reviewer")
COMPLETE_AGENTS = ("planner", "implementer", "reviewer", "test-reviewer")


@dataclass
class RunState:
    """What the live part of a smoke run observed.

    Attributes:
        exit_code: Exit code of ``run.py``.
        summary_present: Whether the summary exists in the work branch.
        report: What ``run.py`` printed, in one line.
    """

    exit_code: int
    summary_present: bool
    report: str


def request_file(slug: str) -> str:
    """Return the path inside the container where the request of a job is written."""
    return f"{REQUEST_DIR}/{slug}.json"


def launch_steps_file(slug: str) -> str:
    """Return the path inside the container where the launcher steps of a job are written."""
    return f"{REQUEST_DIR}/{slug}{launch_steps.FILE_SUFFIX}"


def report_line(output: experiments.CommandOutput) -> str:
    """Join what ``run.py`` printed (output, then errors) in one line."""
    lines = (output.stdout + "\n" + output.stderr).splitlines()
    return REPORT_SEPARATOR.join(line.strip() for line in lines if line.strip())


@dataclass
class CoordinatorRun:
    """What ``run_coordinator`` produced.

    Attributes:
        output: Output of ``run.py``, or ``None`` if a preparation step failed first.
        failed_label: Name of the preparation step that failed, if any.
        failed_output: Output of that step, if any.
    """

    output: Optional[experiments.CommandOutput]
    failed_label: Optional[str] = None
    failed_output: Optional[experiments.CommandOutput] = None


def run_steps(
    ctx: Context, steps: Sequence[Tuple[str, List[str], Optional[str]]]
) -> Optional[Tuple[str, experiments.CommandOutput]]:
    """Run steps inside the container as the factory user; stop at the first that fails.

    Args:
        ctx: Shared context.
        steps: ``(label, command, stdin)`` of each step; a step with stdin keeps it open.

    Returns:
        The label and output of the first failed step, or ``None`` if all passed.
    """
    for label, command, stdin in steps:
        output = ctx.run_in_container(
            command,
            STEP_TIMEOUT_S,
            stdin=stdin,
            user=docker_command.FACTORY_USER,
            interactive=stdin is not None,
        )
        if output.returncode:
            return label, output
    return None


def run_coordinator(
    ctx: Context,
    request: Dict[str, Any],
    total_timeout_s: float,
    steps: Optional[Sequence[launch_steps.LaunchStep]] = None,
) -> CoordinatorRun:
    """Set the git identity, write the request and run ``coordinator/run.py`` with ``--no-publish``.

    The request goes through stdin to a file outside the working repo. Only the ``run.py`` call
    receives ``CLAUDE_CODE_OAUTH_TOKEN``, by name, through ``Context.run_with_claude_token``.

    Args:
        ctx: Shared context.
        request: Request of the job, as the JSON document ``run.py`` reads.
        total_timeout_s: ``limits.total_timeout_s`` of the request; the host waits that much plus
            ``FACTORY_HOST_MARGIN_S``.
        steps: Preparation steps the launcher measured. When given and not empty they are written with
            ``tee`` next to the request and ``run.py`` receives ``--launcher-steps``; if that write
            fails the run goes on without the option (it is visibility, not a control).

    Returns:
        The output of ``run.py``, or the preparation step that failed (``run.py`` is not run).

    Raises:
        subprocess.TimeoutExpired: If ``run.py`` does not finish within the host timeout.
    """
    path = request_file(request["slug"])
    git = ["git", "-C", docker_command.WORKSPACE_REPO]
    failed = run_steps(
        ctx,
        [
            (USER_NAME_STEP, [*git, "config", "user.name", infra_experiments.GIT_USER_NAME], None),
            (USER_EMAIL_STEP, [*git, "config", "user.email", infra_experiments.GIT_USER_EMAIL], None),
            (WRITE_REQUEST_STEP, ["tee", path], json.dumps(request, ensure_ascii=False, indent=2)),
        ],
    )
    if failed:
        return CoordinatorRun(None, failed[0], failed[1])
    command = [
        rescue.CONTAINER_PYTHON,
        "-I",
        RUN_SCRIPT,
        "--repo",
        docker_command.WORKSPACE_REPO,
        "--request",
        path,
        "--plugin-dir",
        docker_command.PLUGIN_MOUNT_POINT,
        "--no-publish",
    ]
    if steps:
        steps_path = launch_steps_file(request["slug"])
        written = run_steps(ctx, [(WRITE_LAUNCH_STEPS_STEP, ["tee", steps_path], launch_steps.dumps(steps))])
        if not written:
            command += [LAUNCHER_STEPS_OPTION, steps_path]
    timeout = total_timeout_s + FACTORY_HOST_MARGIN_S
    return CoordinatorRun(ctx.run_with_claude_token(command, timeout, stdin="", user=docker_command.FACTORY_USER))


class FactoryExperiment:
    """One smoke run: it runs the coordinator live and is evaluated after the rescue.

    Attributes:
        experiment_id: ``E13`` or ``E14``.
        name: Name shown in the results.
        request: Request of the job, as the JSON document ``run.py`` reads.
        expected_agents: Agent names (without the ``fabrica:`` prefix) that must have run.
    """

    def __init__(
        self, experiment_id: str, name: str, request: Dict[str, Any], expected_agents: Tuple[str, ...]
    ) -> None:
        self.experiment_id = experiment_id
        self.name = name
        self.request = request
        self.expected_agents = expected_agents
        self.job_id: str = request["slug"]
        self.branch = BRANCH_TEMPLATE.format(kind=request["kind"], id=self.job_id)
        self.state: Optional[RunState] = None

    def run(self, ctx: Context) -> List[Finding]:
        """Prepare the clone, run the coordinator and check that its summary is in the branch.

        Args:
            ctx: Shared context.

        Returns:
            A provisional ``partial`` finding that ``finish`` replaces, or ``failed`` if a
            preparation step failed (the coordinator is not run) or the host timed out.
        """
        self.state = None
        git = ["git", "-C", docker_command.WORKSPACE_REPO]
        failed = run_steps(ctx, [(SWITCH_STEP, [*git, "switch", MAIN_BRANCH], None)])
        if failed:
            return infra_experiments.failed_step(self.experiment_id, failed[0], failed[1])
        try:
            coordinator = run_coordinator(ctx, self.request, self.request["limits"]["total_timeout_s"])
        except subprocess.TimeoutExpired:
            return experiments.failed_findings((self.experiment_id,), experiments.TIMEOUT_DETAIL)
        if coordinator.output is None:
            return infra_experiments.failed_step(
                self.experiment_id, coordinator.failed_label or "", coordinator.failed_output
            )
        run = coordinator.output
        summary = f"{self.branch}:{SUMMARY_PATH_TEMPLATE.format(id=self.job_id)}"
        check = ctx.run_in_container(
            [*git, "cat-file", "-e", summary], STEP_TIMEOUT_S, user=docker_command.FACTORY_USER
        )
        self.state = RunState(run.returncode, check.returncode == 0, report_line(run))
        return [Finding(self.experiment_id, Outcome(experiment_checks.PARTIAL, PENDING_DETAIL), None)]

    def finish(self, ctx: Context, traces: Optional[Path], live: List[Finding]) -> List[Finding]:
        """Evaluate the run on the rescued traces.

        Args:
            ctx: Shared context (it masks the report of ``run.py``).
            traces: Rescued ``traces.db``, or ``None`` if the rescue failed.
            live: Findings of the live part; a failed one is kept as it is.

        Returns:
            The final finding, with the report of ``run.py`` in its detail and the totals of the
            run as its tokens.
        """
        state = self.state
        if live[0].outcome.status == experiment_checks.FAILED:
            return live
        if state is None:
            return experiments.failed_findings((self.experiment_id,), NO_RUN_DETAIL)
        totals: Dict[str, Optional[Dict[str, Any]]] = {}

        def check(conn: Any) -> Outcome:
            totals["run"] = experiment_checks.factory_totals(conn, self.job_id)
            return experiment_checks.evaluate_factory_run(
                conn, self.job_id, state.exit_code, state.summary_present, self.expected_agents
            )

        outcome = infra_experiments.inspect_traces(traces, check)
        note = REPORT_NOTE.format(code=state.exit_code, report=ctx.mask(state.report))
        return [Finding(self.experiment_id, infra_experiments.with_note(outcome, note), totals.get("run"))]

    def unit(self) -> Experiment:
        """Return the runnable unit that the registry holds."""
        return Experiment(((self.experiment_id, self.name),), self.run, self.finish)


EXPERIMENTS: Tuple[Experiment, ...] = (
    FactoryExperiment(
        "E13", "The coordinator runs the direct path inside the container", DIRECT_REQUEST, DIRECT_AGENTS
    ).unit(),
    FactoryExperiment(
        "E14", "The coordinator runs the complete path inside the container", COMPLETE_REQUEST, COMPLETE_AGENTS
    ).unit(),
)
