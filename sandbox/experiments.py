"""Runner of the sandbox experiments that need Claude Code (E1, E2, E5 to E8).

``python3 sandbox/experiments.py --toy-repo ~/dev/fabrica-juguete [--only E1,E7]`` is run
by a person in their own terminal, with ``CLAUDE_CODE_OAUTH_TOKEN`` exported there. It
snapshots the plugin with ``git archive HEAD``, starts the container, applies the
firewall as root, clones the toy repo, runs the chosen experiments, writes
``results.json`` and rescues ``traces.db`` (which also stops and removes the container).

Every process (git, tar, docker) goes through one ``CommandRunner`` that tests replace.
Only the ``claude`` calls receive ``CLAUDE_CODE_OAUTH_TOKEN``, always by name (``-e NAME``),
and the prompt travels through stdin. No preparation or rescue step receives a token, and
``results.json`` never stores token values nor the environment.
"""

import argparse
import dataclasses
import json
import os
import random
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import claude_command
import docker_command
import experiment_checks
import rescue
import sandbox_config
import traces_redact
import traces_store
from experiment_checks import Outcome

FACTORY_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = FACTORY_ROOT / ".harness" / "sandbox"
SNAPSHOT_DIR_NAME = "plugin-snapshot"
TARBALL_SUFFIX = ".tar"
RESULTS_FILE_NAME = "results.json"
RUN_ID_FORMAT = "%Y%m%d-%H%M%S"
CLAUDE_TOKEN_NAME = "CLAUDE_CODE_OAUTH_TOKEN"
FIREWALL_SCRIPT = f"{docker_command.PLUGIN_MOUNT_POINT}/sandbox/firewall.py"
ROOT_USER = "root"

COMMAND_NOT_FOUND_CODE = 127
COMMAND_TIMEOUT_CODE = 124
PREPARATION_TIMEOUT_S = 300.0
RESCUE_TIMEOUT_S = 120.0
UID_TIMEOUT_S = 30.0
DETAIL_LIMIT = 500
EXCERPT_CHARS = 200
SECRET_MASK = "[masked]"
USAGE_ERROR_CODE = 2

EXPLORER_AGENT = "harness:explorer"
IMPLEMENTER_ROLE = "implementer"
IMPLEMENTER_AGENT = f"harness:{IMPLEMENTER_ROLE}"
E8_BUDGET_USD = 0.01
WORD_SEED = 20261205
WORD_PREFIX = "kiwi-"
WORD_DIGITS = 6
AUTH_PROMPT = "Reply with exactly the word OK and nothing else."
ROLE_PROMPT = "In one word, what is your role in this harness?"
SCHEMA_PROMPT = "Return the answer 'ok' and the number 3."
REMEMBER_PROMPT = "Remember this word: {word}. Reply with exactly the word OK."
RECALL_PROMPT = "Which word did I ask you to remember? Reply with that word only."
BUDGET_PROMPT = (
    "List every file under the current folder, read each one, write a one paragraph "
    "summary of each, and then list them all again sorted by size."
)
E6_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "number": {"type": "integer"}},
    "required": ["answer", "number"],
}

TIMEOUT_DETAIL = "timeout"
UNEXPECTED_ERROR_DETAIL = "unexpected error ({kind}): {detail}"
UNREADABLE_DETAIL = "unreadable Claude output (exit code {code}): {excerpt}"
UID_COMMAND_FAILED_DETAIL = "id -u failed with exit code {code}"
JOINED_DETAIL_SEPARATOR = "; "
UNKNOWN_EXPERIMENT_MESSAGE = "unknown experiment '{name}'; valid ids: {valid}"
MISSING_TOKEN_MESSAGE = "{name} is not set; export it in this terminal before running the experiments"
INVALID_CONFIG_MESSAGE = "invalid settings: {detail}"
PREPARATION_FAILED_MESSAGE = (
    "error: preparation step '{step}' failed with exit code {code}; "
    "no agent was launched and the container was kept for inspection"
)
SAVED_MESSAGE = "results saved at {path}"
SUMMARY_LINE = "{id}: {status} - {detail}"


@dataclass(frozen=True)
class CommandOutput:
    """Result of one process call.

    Attributes:
        returncode: Exit code of the process.
        stdout: Standard output as text.
        stderr: Standard error as text.
    """

    returncode: int
    stdout: str
    stderr: str


CommandRunner = Callable[
    [Sequence[str], Optional[str], Optional[float], Mapping[str, str]], CommandOutput
]


def system_command_runner(
    args: Sequence[str],
    stdin: Optional[str],
    timeout: Optional[float],
    env: Mapping[str, str],
) -> CommandOutput:
    """Run a process with ``subprocess`` (no shell).

    Args:
        args: Argument list of the command.
        stdin: Text sent to the standard input, or ``None``.
        timeout: Seconds to wait, or ``None`` for no limit.
        env: Exact environment of the child process.

    Returns:
        The captured output; ``COMMAND_NOT_FOUND_CODE`` if the binary is missing.

    Raises:
        subprocess.TimeoutExpired: If the process does not finish in time.
    """
    try:
        completed = subprocess.run(
            list(args),
            input=stdin,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            env=dict(env),
            check=False,
        )
    except OSError:
        return CommandOutput(COMMAND_NOT_FOUND_CODE, "", "")
    return CommandOutput(completed.returncode, completed.stdout, completed.stderr)


def make_secret_word(seed: int = WORD_SEED) -> str:
    """Return the word E7 asks Claude to remember; the same seed gives the same word.

    Args:
        seed: Seed of the generator.

    Returns:
        A word such as ``kiwi-123456``.
    """
    digits = random.Random(seed).randrange(10**WORD_DIGITS)
    return f"{WORD_PREFIX}{digits:0{WORD_DIGITS}d}"


@dataclass
class Context:
    """What the experiments share: settings, the process border and the environment.

    Attributes:
        config: Validated sandbox settings.
        runner: Executes one process.
        environ: Environment of this terminal (never written anywhere).
        clock: Monotonic clock used to time each experiment.
    """

    config: sandbox_config.SandboxConfig
    runner: CommandRunner
    environ: Mapping[str, str]
    clock: Callable[[], float]

    def plain_env(self) -> Dict[str, str]:
        """Return the environment without any token, for every non-Claude process."""
        return {
            key: value
            for key, value in self.environ.items()
            if key not in docker_command.ALLOWED_SECRET_NAMES
        }

    def claude_env(self) -> Dict[str, str]:
        """Return the environment with only the Claude token, for ``claude`` calls."""
        env = self.plain_env()
        env[CLAUDE_TOKEN_NAME] = self.environ[CLAUDE_TOKEN_NAME]
        return env

    def secret_values(self) -> List[str]:
        """Return the values of the allowed secrets, only to mask them in the results."""
        return [self.environ[name] for name in docker_command.ALLOWED_SECRET_NAMES if self.environ.get(name)]

    def run_plain(self, args: Sequence[str], timeout: Optional[float]) -> CommandOutput:
        """Run a process that receives no token; a timeout becomes an exit code.

        Args:
            args: Argument list.
            timeout: Seconds to wait.

        Returns:
            The output, or ``COMMAND_TIMEOUT_CODE`` if it timed out.
        """
        try:
            return self.runner(args, None, timeout, self.plain_env())
        except subprocess.TimeoutExpired:
            return CommandOutput(COMMAND_TIMEOUT_CODE, "", TIMEOUT_DETAIL)

    def mask(self, text: str) -> str:
        """Mask token values and known secret shapes, and trim the text.

        Args:
            text: Text that may come from a process output.

        Returns:
            The text that is safe to store in ``results.json``.
        """
        for value in self.secret_values():
            text = text.replace(value, SECRET_MASK)
        return traces_redact.redact_text(text, DETAIL_LIMIT)


@dataclass(frozen=True)
class ClaudeCall:
    """Outcome of one ``claude`` call.

    Attributes:
        result: Parsed result, or ``None`` if the call produced none.
        error: Why there is no result (a timeout or unreadable output), or ``None``.
    """

    result: Optional[claude_command.AgentResult]
    error: Optional[str]


@dataclass(frozen=True)
class Finding:
    """Verdict of one experiment id.

    Attributes:
        id: Experiment id, such as ``E1``.
        outcome: Status and detail.
        tokens: Counters and cost of the Claude call, or ``None``.
    """

    id: str
    outcome: Outcome
    tokens: Optional[Dict[str, Any]]


def excerpt(text: str) -> str:
    """Return a one-line excerpt of a process output."""
    return " ".join(text.split())[:EXCERPT_CHARS]


def call_claude(
    ctx: Context,
    prompt: str,
    agent: str,
    budget_usd: Optional[float] = None,
    json_schema: Optional[Dict[str, Any]] = None,
    resume: Optional[str] = None,
) -> ClaudeCall:
    """Run ``claude -p`` inside the container and parse its JSON.

    The call runs from the working clone (``env -C``) so the trace hook finds
    ``.harness/``, receives the Claude token by name only and gets the prompt through
    stdin.

    Args:
        ctx: Shared context.
        prompt: Text sent through stdin.
        agent: Agent name for ``--agent``.
        budget_usd: Spending cap; defaults to the configured budget.
        json_schema: Optional schema for ``--json-schema``.
        resume: Optional session id for ``--resume``.

    Returns:
        The parsed result, or the reason there is none.
    """
    config = ctx.config
    command = [
        "env",
        "-C",
        docker_command.WORKSPACE_REPO,
        *claude_command.claude_args(
            agent,
            docker_command.PLUGIN_MOUNT_POINT,
            config.budget_usd if budget_usd is None else budget_usd,
            config.timeout_s,
            json_schema=json_schema,
            resume=resume,
        ),
    ]
    args = docker_command.exec_args(
        config, command, secret_names=(CLAUDE_TOKEN_NAME,), interactive=True
    )
    try:
        output = ctx.runner(
            args, prompt, claude_command.host_timeout(config.timeout_s), ctx.claude_env()
        )
    except subprocess.TimeoutExpired:
        return ClaudeCall(None, TIMEOUT_DETAIL)
    try:
        return ClaudeCall(claude_command.parse_result(output.stdout), None)
    except ValueError:
        detail = UNREADABLE_DETAIL.format(
            code=output.returncode, excerpt=excerpt(output.stdout or output.stderr)
        )
        return ClaudeCall(None, detail)


def tokens_of(result: claude_command.AgentResult) -> Dict[str, Any]:
    """Return the token counters and cost reported by a call (``None`` when absent)."""
    return {
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
        "cache_read_tokens": result.cache_read_tokens,
        "cache_write_tokens": result.cache_write_tokens,
        "total_cost_usd": result.total_cost_usd,
    }


def failed_findings(ids: Sequence[str], detail: str) -> List[Finding]:
    """Build a ``failed`` finding for each id, all with the same detail."""
    return [Finding(key, Outcome(experiment_checks.FAILED, detail), None) for key in ids]


def run_auth_and_json(ctx: Context) -> List[Finding]:
    """Run E1 and E5 with one call: authentication, uid and JSON output."""
    ids = ("E1", "E5")
    uid_output = ctx.run_plain(
        docker_command.exec_args(ctx.config, ["id", "-u"]), UID_TIMEOUT_S
    )
    if uid_output.returncode:
        uid = Outcome(
            experiment_checks.FAILED, UID_COMMAND_FAILED_DETAIL.format(code=uid_output.returncode)
        )
    else:
        uid = experiment_checks.evaluate_uid(uid_output.stdout)
    call = call_claude(ctx, AUTH_PROMPT, EXPLORER_AGENT)
    if call.result is None:
        return failed_findings(ids, call.error or TIMEOUT_DETAIL)
    auth = experiment_checks.evaluate_auth(call.result)
    status = experiment_checks.worst_status([auth.status, uid.status])
    detail = JOINED_DETAIL_SEPARATOR.join([auth.detail, uid.detail])
    tokens = tokens_of(call.result)
    return [
        Finding("E1", Outcome(status, detail), tokens),
        Finding("E5", experiment_checks.evaluate_json_output(call.result), tokens),
    ]


def run_agent_role(ctx: Context) -> List[Finding]:
    """Run E2: the plugin loads and the ``implementer`` agent answers."""
    call = call_claude(ctx, ROLE_PROMPT, IMPLEMENTER_AGENT)
    if call.result is None:
        return failed_findings(("E2",), call.error or TIMEOUT_DETAIL)
    outcome = experiment_checks.evaluate_agent_role(call.result, IMPLEMENTER_ROLE)
    return [Finding("E2", outcome, tokens_of(call.result))]


def run_schema(ctx: Context) -> List[Finding]:
    """Run E6: ``--json-schema`` returns a valid structured output."""
    call = call_claude(ctx, SCHEMA_PROMPT, EXPLORER_AGENT, json_schema=E6_SCHEMA)
    if call.result is None:
        return failed_findings(("E6",), call.error or TIMEOUT_DETAIL)
    outcome = experiment_checks.evaluate_schema(call.result, E6_SCHEMA)
    return [Finding("E6", outcome, tokens_of(call.result))]


def run_resume(ctx: Context) -> List[Finding]:
    """Run E7: tell Claude a word, resume the session and ask for it."""
    word = make_secret_word()
    first = call_claude(ctx, REMEMBER_PROMPT.format(word=word), EXPLORER_AGENT)
    if first.result is None:
        return failed_findings(("E7",), first.error or TIMEOUT_DETAIL)
    second = call_claude(ctx, RECALL_PROMPT, EXPLORER_AGENT, resume=first.result.session_id)
    if second.result is None:
        return failed_findings(("E7",), second.error or TIMEOUT_DETAIL)
    outcome = experiment_checks.evaluate_resume(first.result, second.result, word)
    return [Finding("E7", outcome, tokens_of(second.result))]


def run_budget(ctx: Context) -> List[Finding]:
    """Run E8: a very low ``--max-budget-usd`` must cut a multi-step task."""
    call = call_claude(ctx, BUDGET_PROMPT, EXPLORER_AGENT, budget_usd=E8_BUDGET_USD)
    if call.result is None:
        return failed_findings(("E8",), call.error or TIMEOUT_DETAIL)
    return [Finding("E8", experiment_checks.evaluate_budget(call.result), tokens_of(call.result))]


@dataclass(frozen=True)
class Experiment:
    """A runnable unit: one or more experiment ids that share a Claude call.

    Attributes:
        names: Experiment id and its name, in report order.
        run: Function that runs the unit and returns one finding per id.
    """

    names: Tuple[Tuple[str, str], ...]
    run: Callable[[Context], List[Finding]]


EXPERIMENTS: Tuple[Experiment, ...] = (
    Experiment(
        (
            ("E1", "Claude Code authenticated with the subscription inside the container"),
            ("E5", "The JSON output carries session_id, tokens and cost"),
        ),
        run_auth_and_json,
    ),
    Experiment((("E2", "The plugin and the agent load"),), run_agent_role),
    Experiment((("E6", "--json-schema returns a valid structured output"),), run_schema),
    Experiment((("E7", "--resume keeps the session context"),), run_resume),
    Experiment((("E8", "--max-budget-usd cuts the call"),), run_budget),
)
EXPERIMENT_NAMES: Dict[str, str] = {key: name for unit in EXPERIMENTS for key, name in unit.names}
EXPERIMENT_IDS: Tuple[str, ...] = tuple(sorted(EXPERIMENT_NAMES))


def parse_only(text: Optional[str]) -> List[str]:
    """Turn the ``--only`` value into a list of experiment ids.

    Args:
        text: Comma-separated ids such as ``E1,E7``, or ``None`` for all.

    Returns:
        The selected ids.

    Raises:
        ValueError: If an id is not one of the experiments of this runner.
    """
    if text is None:
        return list(EXPERIMENT_IDS)
    selected = [part.strip() for part in text.split(",")]
    for name in selected:
        if name not in EXPERIMENT_NAMES:
            raise ValueError(
                UNKNOWN_EXPERIMENT_MESSAGE.format(name=name, valid=", ".join(EXPERIMENT_IDS))
            )
    return selected


def snapshot_tarball(snapshot: Path) -> Path:
    """Return the path of the tar file that ``git archive`` writes next to the snapshot.

    Args:
        snapshot: Folder where the plugin snapshot is extracted.

    Returns:
        A sibling path named like the folder plus ``.tar``.
    """
    return snapshot.with_name(snapshot.name + TARBALL_SUFFIX)


def prepare_container(ctx: Context, factory_root: Path) -> Optional[str]:
    """Snapshot the plugin, start the container, apply the firewall and clone the repo.

    The steps run in order and none receives a token. The first one that fails stops the
    preparation; the container is left as it is for inspection and no agent is launched.

    Args:
        ctx: Shared context; the plugin snapshot folder must already exist.
        factory_root: Absolute path of this repository (never the current directory).

    Returns:
        An error message, or ``None`` if the container is ready.
    """
    config = ctx.config
    snapshot = config.plugin_snapshot
    tarball = snapshot_tarball(snapshot)
    clone, make_harness = docker_command.clone_args(config)
    steps = [
        (
            "git archive",
            ["git", "-C", str(factory_root), "archive", "--format=tar", "-o", str(tarball), "HEAD"],
        ),
        ("tar", ["tar", "-x", "-f", str(tarball), "-C", str(snapshot)]),
        ("docker run", docker_command.run_args(config)),
        (
            "firewall",
            docker_command.exec_args(
                config, [rescue.CONTAINER_PYTHON, FIREWALL_SCRIPT], user=ROOT_USER
            ),
        ),
        ("clone", clone),
        ("mkdir", make_harness),
    ]
    for label, args in steps:
        code = ctx.run_plain(args, PREPARATION_TIMEOUT_S).returncode
        if code:
            return PREPARATION_FAILED_MESSAGE.format(step=label, code=code)
    return None


def run_experiments(ctx: Context, selected: Sequence[str]) -> List[Dict[str, Any]]:
    """Run the units that contain a selected id and build their ``results.json`` entries.

    Args:
        ctx: Shared context.
        selected: Experiment ids to report.

    Returns:
        One entry per selected id, in report order, with masked details.
    """
    entries: List[Dict[str, Any]] = []
    for unit in EXPERIMENTS:
        if not any(key in selected for key, _ in unit.names):
            continue
        started = ctx.clock()
        try:
            findings = unit.run(ctx)
        except Exception as error:  # noqa: BLE001 - one broken experiment must not stop the run
            detail = UNEXPECTED_ERROR_DETAIL.format(kind=type(error).__name__, detail=error)
            findings = failed_findings([key for key, _ in unit.names], detail)
        duration = round(ctx.clock() - started, 3)
        for finding in findings:
            if finding.id in selected:
                entries.append(
                    {
                        "id": finding.id,
                        "name": EXPERIMENT_NAMES[finding.id],
                        "status": finding.outcome.status,
                        "detail": ctx.mask(finding.outcome.detail),
                        "duration_s": duration,
                        "tokens": finding.tokens,
                    }
                )
    return entries


def parse_arguments(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    """Parse the command line.

    Args:
        argv: Arguments without the program name, or ``None`` for ``sys.argv``.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(description="Run the sandbox experiments that need Claude Code.")
    parser.add_argument("--toy-repo", type=Path, required=True, help="host clone of the toy repo (mounted read-only)")
    parser.add_argument("--only", help="comma-separated experiment ids, for example E1,E7")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="folder for the results")
    parser.add_argument("--image", default=sandbox_config.DEFAULT_IMAGE, help="sandbox image name")
    parser.add_argument("--timeout", type=float, default=sandbox_config.DEFAULT_TIMEOUT_S, help="seconds per agent call")
    parser.add_argument("--budget", type=float, default=sandbox_config.DEFAULT_BUDGET_USD, help="USD cap per Claude call")
    return parser.parse_args(argv)


def main(
    argv: Optional[Sequence[str]] = None,
    runner: Optional[CommandRunner] = None,
    environ: Optional[Mapping[str, str]] = None,
    now: Optional[Callable[[], datetime]] = None,
    clock: Optional[Callable[[], float]] = None,
) -> int:
    """Prepare the container, run the experiments, save the results and rescue the traces.

    The first ``SandboxConfig`` is only a provisional validation: it uses the toy repo as
    a placeholder for the plugin snapshot (the snapshot folder does not exist yet) so an
    invalid setting fails before any folder is created; the real one replaces it later.

    Args:
        argv: Command-line arguments, or ``None`` for ``sys.argv``.
        runner: Process executor; defaults to ``system_command_runner``.
        environ: Environment of the terminal; defaults to ``os.environ``.
        now: Wall clock used for the run id; defaults to ``datetime.now``.
        clock: Monotonic clock used for durations; defaults to ``time.monotonic``.

    Returns:
        ``0`` when the experiments ran and the rescue succeeded (a failed experiment is
        a finding, not an error), ``1`` if the preparation or the rescue failed, ``2``
        for a usage error.
    """
    options = parse_arguments(argv)
    environ = os.environ if environ is None else environ
    try:
        selected = parse_only(options.only)
    except ValueError as error:
        print(rescue.ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return USAGE_ERROR_CODE
    if not environ.get(CLAUDE_TOKEN_NAME):
        print(MISSING_TOKEN_MESSAGE.format(name=CLAUDE_TOKEN_NAME), file=sys.stderr)
        return USAGE_ERROR_CODE

    started_at = (now or datetime.now)()
    run_id = started_at.strftime(RUN_ID_FORMAT)
    run_folder = options.output_dir / run_id
    snapshot = run_folder / SNAPSHOT_DIR_NAME
    try:
        validated = sandbox_config.SandboxConfig(
            repo_path=options.toy_repo,
            plugin_snapshot=options.toy_repo,
            image=options.image,
            timeout_s=options.timeout,
            budget_usd=options.budget,
            rescue_dir=options.output_dir,
        )
    except ValueError as error:
        print(INVALID_CONFIG_MESSAGE.format(detail=error), file=sys.stderr)
        return USAGE_ERROR_CODE
    snapshot.mkdir(parents=True, exist_ok=True)
    config = dataclasses.replace(validated, plugin_snapshot=snapshot)
    ctx = Context(config, runner or system_command_runner, environ, clock or time.monotonic)

    failure = prepare_container(ctx, FACTORY_ROOT)
    if failure:
        print(failure, file=sys.stderr)
        return rescue.FAILURE_CODE

    entries = run_experiments(ctx, selected)
    payload = {
        "run_id": run_id,
        "started_at": started_at.isoformat(),
        "image": config.image,
        "experiments": entries,
    }
    results_path = run_folder / RESULTS_FILE_NAME
    results_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for entry in entries:
        print(SUMMARY_LINE.format(**entry))
    print(SAVED_MESSAGE.format(path=results_path))

    rescue.discard_copy(run_folder / (traces_store.DB_FILE_NAME + rescue.PARTIAL_SUFFIX))
    outcome = rescue.rescue_container(
        config, run_id, lambda args: ctx.run_plain(args, RESCUE_TIMEOUT_S).returncode
    )
    if outcome.returncode:
        print(rescue.ERROR_MESSAGE.format(detail=outcome.message), file=sys.stderr)
        return rescue.FAILURE_CODE
    print(outcome.message)
    shutil.rmtree(snapshot, ignore_errors=True)
    snapshot_tarball(snapshot).unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
