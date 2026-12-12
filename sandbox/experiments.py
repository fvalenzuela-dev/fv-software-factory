"""Runner of the sandbox experiments (E1 to E14).

``python3 sandbox/experiments.py --toy-repo ~/dev/fabrica-juguete [--only E1,E7]`` is run
by a person in their own terminal, with ``CLAUDE_CODE_OAUTH_TOKEN`` (and ``GH_TOKEN`` for
E9) exported there. It snapshots the plugin with ``git archive HEAD``, starts the container,
applies the firewall as root, clones the toy repo, runs the chosen experiments, rescues
``traces.db`` (which also stops and removes the container), evaluates what needs the rescued
copy and writes ``results.json``. This module holds the shared machinery and the experiments
that call Claude; the security and infrastructure ones live in ``infra_experiments`` and the
smoke run of the coordinator (E13 and E14, only when asked with ``--only``) in
``factory_experiments``.

Every process (git, tar, docker) goes through one ``CommandRunner`` that tests replace, and
every HTTP request through one ``HttpFetcher``. Only the ``claude`` calls receive
``CLAUDE_CODE_OAUTH_TOKEN`` and only the E9 steps that talk to GitHub receive ``GH_TOKEN``,
always by name (``-e NAME``); the prompt travels through stdin. No preparation or rescue
step receives a token, and ``results.json`` never stores token values nor the environment.
"""

import argparse
import dataclasses
import functools
import http.client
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
from urllib.parse import urlsplit

import claude_command
import docker_command
import experiment_checks
import launch_steps
import plugin_snapshot
import rescue
import sandbox_config
import trace_server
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
CLAUDE_TOKEN_ALIAS_NAME = "FABRICA_CLAUDE_TOKEN"
GITHUB_TOKEN_NAME = "GH_TOKEN"
GITHUB_TOKEN_ALIAS_NAME = "FABRICA_GH_TOKEN"
TOKEN_ALIASES: Mapping[str, str] = {
    CLAUDE_TOKEN_NAME: CLAUDE_TOKEN_ALIAS_NAME,
    GITHUB_TOKEN_NAME: GITHUB_TOKEN_ALIAS_NAME,
}
GITHUB_EXPERIMENT_ID = "E9"
OPT_IN_EXPERIMENTS = ("E13", "E14")
VIEWER_EXPERIMENT_ID = "E10"
DEFAULT_VIEWER_PORT = trace_server.DEFAULT_PORT
HTTP_TIMEOUT_S = 10.0
FIREWALL_SCRIPT = f"{docker_command.PLUGIN_MOUNT_POINT}/sandbox/firewall.py"
ROOT_USER = "root"

COMMAND_NOT_FOUND_CODE = 127
COMMAND_TIMEOUT_CODE = 124
PREPARATION_TIMEOUT_S = 300.0
RESCUE_TIMEOUT_S = 120.0
UID_TIMEOUT_S = 30.0
DETAIL_LIMIT = 500
SECRET_MASK = "[masked]"
USAGE_ERROR_CODE = 2

IMPLEMENTER_ROLE = "implementer"
EXPLORER_AGENT = claude_command.plugin_agent("explorer")
PLANNER_AGENT = claude_command.plugin_agent("planner")
IMPLEMENTER_AGENT = claude_command.plugin_agent(IMPLEMENTER_ROLE)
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
JOINED_DETAIL_SEPARATOR = experiment_checks.DETAIL_SEPARATOR
UNKNOWN_EXPERIMENT_MESSAGE = "unknown experiment '{name}'; valid ids: {valid}"
MISSING_TOKEN_MESSAGE = "{name} is not set; export it in this terminal before running the experiments"
RESCUE_OK_STATUS = "ok"
RESCUE_FAILED_STATUS = "failed"
INVALID_CONFIG_MESSAGE = "invalid settings: {detail}"
SNAPSHOT_FAILED_MESSAGE = "error: the plugin snapshot could not be built ({detail}); no agent was launched"
STEP_BY_LABEL = {
    "docker run": launch_steps.STEP_DOCKER_RUN,
    "firewall": launch_steps.STEP_FIREWALL,
    "clone": launch_steps.STEP_CLONE,
    "mkdir": launch_steps.STEP_MKDIR,
}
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


@dataclass(frozen=True)
class HttpResponse:
    """Result of one HTTP request.

    Attributes:
        status: HTTP status code, or ``0`` if the server could not be reached.
        body: Response body as text (empty if unreachable).
    """

    status: int
    body: str


HttpFetcher = Callable[[str, Optional[str]], HttpResponse]


def system_http_fetch(url: str, host_header: Optional[str] = None) -> HttpResponse:
    """Run a ``GET`` request with ``http.client``.

    Args:
        url: ``http://host:port/path`` to request.
        host_header: Value to send as ``Host`` instead of the one derived from the URL.

    Returns:
        The status and the body; status ``0`` if the connection fails.
    """
    parts = urlsplit(url)
    headers = {} if host_header is None else {"Host": host_header}
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=HTTP_TIMEOUT_S)
    try:
        connection.request("GET", parts.path or "/", headers=headers)
        response = connection.getresponse()
        return HttpResponse(response.status, response.read().decode("utf-8", errors="replace"))
    except (OSError, http.client.HTTPException):
        return HttpResponse(0, "")
    finally:
        connection.close()


def make_secret_word(seed: int = WORD_SEED) -> str:
    """Return the word E7 asks Claude to remember; the same seed gives the same word.

    Args:
        seed: Seed of the generator.

    Returns:
        A word such as ``kiwi-123456``.
    """
    digits = random.Random(seed).randrange(10**WORD_DIGITS)
    return f"{WORD_PREFIX}{digits:0{WORD_DIGITS}d}"


def with_token_aliases(environ: Mapping[str, str]) -> Dict[str, str]:
    """Return a copy of ``environ`` where each token alias backs up its standard name.

    Claude Code removes the Claude token variable from the environment of the commands of its Bash
    tool, so a launch started from a Claude Code session never sees it; its alias is a second name
    that Claude Code leaves alone. The GitHub alias exists so that ``GH_TOKEN`` is not exported
    globally, which would change the everyday ``gh`` of the person. An alias only fills its standard
    name when that one is missing or empty, and every alias key is always dropped from the copy so it
    never reaches a process started with this environment.

    Args:
        environ: Environment of the terminal; it is never modified.

    Returns:
        A new mapping without any alias key and with each standard name set from its alias when needed.
    """
    resolved = {key: value for key, value in environ.items() if key not in TOKEN_ALIASES.values()}
    for name, alias in TOKEN_ALIASES.items():
        alias_value = environ.get(alias)
        if not resolved.get(name) and alias_value:
            resolved[name] = alias_value
    return resolved


@dataclass
class Context:
    """What the experiments share: settings, the process border and the environment.

    Attributes:
        config: Validated sandbox settings.
        runner: Executes one process.
        environ: Environment of this terminal (never written anywhere).
        clock: Monotonic clock used to time each experiment.
        fetch: Executes one HTTP request.
        sleep: Waits for some seconds (between the polls of a service that is starting).
    """

    config: sandbox_config.SandboxConfig
    runner: CommandRunner
    environ: Mapping[str, str]
    clock: Callable[[], float]
    fetch: HttpFetcher = system_http_fetch
    sleep: Callable[[float], None] = time.sleep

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

    def github_env(self) -> Dict[str, str]:
        """Return the environment with only the GitHub token, for the E9 steps that need it."""
        env = self.plain_env()
        env[GITHUB_TOKEN_NAME] = self.environ[GITHUB_TOKEN_NAME]
        return env

    def secret_values(self) -> List[str]:
        """Return the values of the allowed secrets, only to mask them in the results."""
        return [self.environ[name] for name in docker_command.ALLOWED_SECRET_NAMES if self.environ.get(name)]

    def run_guarded(
        self, args: Sequence[str], stdin: Optional[str], timeout: Optional[float], env: Mapping[str, str]
    ) -> CommandOutput:
        """Run a process; a timeout becomes an exit code.

        Args:
            args: Argument list.
            stdin: Text for the standard input, or ``None``.
            timeout: Seconds to wait.
            env: Exact environment of the process.

        Returns:
            The output, or ``COMMAND_TIMEOUT_CODE`` if it timed out.
        """
        try:
            return self.runner(args, stdin, timeout, env)
        except subprocess.TimeoutExpired:
            return CommandOutput(COMMAND_TIMEOUT_CODE, "", TIMEOUT_DETAIL)

    def run_plain(
        self, args: Sequence[str], timeout: Optional[float], stdin: Optional[str] = None
    ) -> CommandOutput:
        """Run a process that receives no token.

        Args:
            args: Argument list.
            timeout: Seconds to wait.
            stdin: Text for the standard input, or ``None``.

        Returns:
            The output, or ``COMMAND_TIMEOUT_CODE`` if it timed out.
        """
        return self.run_guarded(args, stdin, timeout, self.plain_env())

    def run_in_container(
        self,
        command: Sequence[str],
        timeout: Optional[float],
        stdin: Optional[str] = None,
        user: Optional[str] = None,
        interactive: bool = False,
        detach: bool = False,
    ) -> CommandOutput:
        """Run a command inside the container with no token.

        Args:
            command: Command and arguments to run inside the container.
            timeout: Seconds to wait.
            stdin: Text for the standard input (needs ``interactive``), or ``None``.
            user: Optional user for ``docker exec -u``.
            interactive: Keep stdin open.
            detach: Return as soon as the command starts.

        Returns:
            The output, or ``COMMAND_TIMEOUT_CODE`` if it timed out.
        """
        args = docker_command.exec_args(
            self.config, command, user=user, interactive=interactive, detach=detach
        )
        return self.run_plain(args, timeout, stdin)

    def run_with_claude_token(
        self,
        command: Sequence[str],
        timeout: Optional[float],
        stdin: Optional[str] = None,
        user: Optional[str] = None,
    ) -> CommandOutput:
        """Run a command inside the container that receives only the Claude token, by name.

        The one place that builds a token-carrying ``docker exec``: stdin stays open for the
        prompt (or nothing) and the token value travels only in the environment of the call.

        Args:
            command: Command and arguments to run inside the container.
            timeout: Seconds to wait.
            stdin: Text for the standard input, or ``None``.
            user: Optional user for ``docker exec -u``.

        Returns:
            The output of the process.

        Raises:
            subprocess.TimeoutExpired: If the process does not finish in time.
        """
        args = docker_command.exec_args(
            self.config, command, user=user, secret_names=(CLAUDE_TOKEN_NAME,), interactive=True
        )
        return self.runner(args, stdin, timeout, self.claude_env())

    def run_github(
        self, command: Sequence[str], timeout: Optional[float], user: Optional[str] = None, stdin: Optional[str] = None
    ) -> CommandOutput:
        """Run a command inside the container that receives only ``GH_TOKEN``, by name.

        The one place that builds a ``docker exec`` with ``GH_TOKEN``: the value travels only in the
        environment of the call. With ``stdin`` the standard input stays open (``-i``) for the text.

        Args:
            command: Command and arguments to run inside the container.
            timeout: Seconds to wait.
            user: Optional user for ``docker exec -u`` (the publication step runs as ``root``).
            stdin: Text for the standard input, or ``None``.

        Returns:
            The output, or ``COMMAND_TIMEOUT_CODE`` if it timed out.
        """
        args = docker_command.exec_args(
            self.config, command, user=user, secret_names=(GITHUB_TOKEN_NAME,), interactive=stdin is not None
        )
        return self.run_guarded(args, stdin, timeout, self.github_env())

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


excerpt = experiment_checks.excerpt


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
    try:
        output = ctx.run_with_claude_token(
            command, claude_command.host_timeout(config.timeout_s), stdin=prompt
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
    call = call_claude(ctx, SCHEMA_PROMPT, PLANNER_AGENT, json_schema=E6_SCHEMA)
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
        run: Function that runs the unit and returns one finding per id (or none, for a
            unit that is evaluated only after the rescue).
        finish: Optional function that completes the unit once ``traces.db`` was rescued. It
            receives the context, the path of the rescued copy (``None`` if the rescue
            failed) and the findings of ``run``, and returns the final findings.
    """

    names: Tuple[Tuple[str, str], ...]
    run: Callable[[Context], List[Finding]]
    finish: Optional[Callable[[Context, Optional[Path], List[Finding]], List[Finding]]] = None


CLAUDE_EXPERIMENTS: Tuple[Experiment, ...] = (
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


def all_experiments() -> Tuple[Experiment, ...]:
    """Return every experiment in the order they run.

    ``infra_experiments`` imports this module for the shared machinery, so it is imported
    here, when called, to avoid an import cycle.

    Returns:
        The experiments that call Claude, the security and infrastructure ones and, last,
        the smoke run of the coordinator.
    """
    import factory_experiments
    import infra_experiments

    return CLAUDE_EXPERIMENTS + infra_experiments.EXPERIMENTS + factory_experiments.EXPERIMENTS


def experiment_names() -> Dict[str, str]:
    """Return the name of each experiment id."""
    return {key: name for unit in all_experiments() for key, name in unit.names}


def experiment_ids() -> Tuple[str, ...]:
    """Return every experiment id in natural order (``E2`` before ``E10``)."""
    return tuple(sorted(experiment_names(), key=lambda key: int(key[1:])))


def parse_only(text: Optional[str]) -> List[str]:
    """Turn the ``--only`` value into a list of experiment ids.

    Args:
        text: Comma-separated ids such as ``E1,E7``, or ``None`` for all but the opt-in ones.

    Returns:
        The selected ids; ``OPT_IN_EXPERIMENTS`` are included only when named.

    Raises:
        ValueError: If an id is not one of the experiments of this runner.
    """
    valid = experiment_ids()
    if text is None:
        return [key for key in valid if key not in OPT_IN_EXPERIMENTS]
    selected = [part.strip() for part in text.split(",")]
    for name in selected:
        if name not in valid:
            raise ValueError(UNKNOWN_EXPERIMENT_MESSAGE.format(name=name, valid=", ".join(valid)))
    return selected


def snapshot_tarball(snapshot: Path) -> Path:
    """Return the path of the tar file that ``git archive`` writes next to the snapshot.

    Args:
        snapshot: Folder where the plugin snapshot is extracted.

    Returns:
        A sibling path named like the folder plus ``.tar``.
    """
    return snapshot.with_name(snapshot.name + TARBALL_SUFFIX)


def discard_snapshot(snapshot: Path) -> None:
    """Delete the plugin snapshot folder and its tarball once the container is gone.

    Args:
        snapshot: Folder where the plugin snapshot was extracted.
    """
    shutil.rmtree(snapshot, ignore_errors=True)
    snapshot_tarball(snapshot).unlink(missing_ok=True)


def snapshot_plugin(
    ctx: Context,
    factory_root: Path,
    source: str = plugin_snapshot.SOURCE_GIT,
    collector: Optional[launch_steps.StepCollector] = None,
) -> Optional[str]:
    """Take the snapshot of the plugin into the snapshot folder; nothing of Docker exists yet.

    Args:
        ctx: Shared context; the plugin snapshot folder must already exist.
        factory_root: Absolute path of this repository (never the current directory).
        source: ``git`` takes the snapshot with ``git archive HEAD`` (the default, the one the
            experiments use); ``copy`` builds the same tar from the folder itself, for a plugin that
            is not a git repo (``plugin_snapshot``).
        collector: Receives the ``snapshot`` step (archive and untar together), if given.

    Returns:
        An error message, or ``None`` if the snapshot is ready (no container was created either way).
    """
    mark = collector.begin() if collector else None
    failure = take_snapshot(ctx, factory_root, source)
    if collector:
        collector.end(launch_steps.STEP_SNAPSHOT, mark, failure is None)
    return failure


def take_snapshot(ctx: Context, factory_root: Path, source: str) -> Optional[str]:
    """Archive the plugin and extract it into the snapshot folder (the work of ``snapshot_plugin``).

    Args:
        ctx: Shared context.
        factory_root: Absolute path of this repository.
        source: ``git`` or ``copy`` (see ``snapshot_plugin``).

    Returns:
        An error message, or ``None`` if the snapshot is ready.
    """
    snapshot = ctx.config.plugin_snapshot
    tarball = snapshot_tarball(snapshot)
    steps: List[Tuple[str, List[str]]] = []
    if source == plugin_snapshot.SOURCE_GIT:
        steps.append(
            ("git archive", ["git", "-C", str(factory_root), "archive", "--format=tar", "-o", str(tarball), "HEAD"])
        )
    else:
        try:
            plugin_snapshot.write_tarball(factory_root, tarball)
        except (plugin_snapshot.SnapshotError, OSError) as error:
            return SNAPSHOT_FAILED_MESSAGE.format(detail=error)
    steps.append(("tar", ["tar", "-x", "-f", str(tarball), "-C", str(snapshot)]))
    return run_preparation_steps(ctx, steps)


def run_preparation_steps(
    ctx: Context,
    steps: List[Tuple[str, List[str]]],
    collector: Optional[launch_steps.StepCollector] = None,
) -> Optional[str]:
    """Run the preparation steps in order; the first one that fails stops them.

    Args:
        ctx: Shared context.
        steps: ``(label, command)`` pairs.
        collector: Receives one measured step per command, named by ``STEP_BY_LABEL``, if given.

    Returns:
        The failure message of the first step that failed, or ``None``.
    """
    for label, args in steps:
        mark = collector.begin() if collector else None
        code = ctx.run_plain(args, PREPARATION_TIMEOUT_S).returncode
        if collector:
            collector.end(STEP_BY_LABEL.get(label, label), mark, not code)
        if code:
            return PREPARATION_FAILED_MESSAGE.format(step=label, code=code)
    return None


def start_container(ctx: Context, collector: Optional[launch_steps.StepCollector] = None) -> Optional[str]:
    """Start the container, apply the firewall and clone the repo (none of them receives a token).

    The first step that fails stops the preparation; the container is left as it is for inspection
    and no agent is launched.

    Args:
        ctx: Shared context whose plugin snapshot is ready.
        collector: Receives one measured step per command, if given.

    Returns:
        An error message, or ``None`` if the container is ready.
    """
    config = ctx.config
    clone, make_harness = docker_command.clone_args(config)
    return run_preparation_steps(
        ctx,
        [
            ("docker run", docker_command.run_args(config)),
            (
                "firewall",
                docker_command.exec_args(config, [rescue.CONTAINER_PYTHON, FIREWALL_SCRIPT], user=ROOT_USER),
            ),
            ("clone", clone),
            ("mkdir", make_harness),
        ],
        collector,
    )


def prepare_container(
    ctx: Context, factory_root: Path, source: str = plugin_snapshot.SOURCE_GIT
) -> Optional[str]:
    """Snapshot the plugin, start the container, apply the firewall and clone the repo.

    Args:
        ctx: Shared context; the plugin snapshot folder must already exist.
        factory_root: Absolute path of this repository (never the current directory).
        source: Where the snapshot comes from (see ``snapshot_plugin``).

    Returns:
        An error message, or ``None`` if the container is ready.
    """
    return snapshot_plugin(ctx, factory_root, source) or start_container(ctx)


@dataclass(frozen=True)
class UnitResult:
    """What one experiment unit produced.

    Attributes:
        unit: The unit that ran.
        findings: One finding per id of the unit (may be empty before ``finish``).
        duration: Seconds spent in the unit, in all its phases.
    """

    unit: Experiment
    findings: List[Finding]
    duration: float


def guarded_unit(ctx: Context, unit: Experiment, action: Callable[[], List[Finding]]) -> UnitResult:
    """Run one phase of a unit; an unexpected exception fails only that unit.

    Args:
        ctx: Shared context (only its clock is used).
        unit: The unit being run.
        action: The phase to run.

    Returns:
        The findings of the phase and its duration; ``failed`` for every id of the unit if
        the phase raised.
    """
    started = ctx.clock()
    try:
        findings = action()
    except Exception as error:  # noqa: BLE001 - one broken experiment must not stop the run
        detail = UNEXPECTED_ERROR_DETAIL.format(kind=type(error).__name__, detail=error)
        findings = failed_findings([key for key, _ in unit.names], detail)
    return UnitResult(unit, findings, round(ctx.clock() - started, 3))


def run_live(ctx: Context, selected: Sequence[str]) -> List[UnitResult]:
    """Run the live phase of every unit that contains a selected id.

    Args:
        ctx: Shared context.
        selected: Experiment ids to report.

    Returns:
        One result per unit, in running order.
    """
    return [
        guarded_unit(ctx, unit, functools.partial(unit.run, ctx))
        for unit in all_experiments()
        if any(key in selected for key, _ in unit.names)
    ]


def run_finish(ctx: Context, results: Sequence[UnitResult], traces: Optional[Path]) -> List[UnitResult]:
    """Complete the units that need the rescued ``traces.db``.

    Args:
        ctx: Shared context.
        results: Results of the live phase.
        traces: Path of the rescued copy, or ``None`` if the rescue failed.

    Returns:
        The results, with the findings and the time of each ``finish`` added.
    """
    finished: List[UnitResult] = []
    for result in results:
        if result.unit.finish is None:
            finished.append(result)
            continue
        action = functools.partial(result.unit.finish, ctx, traces, result.findings)
        later = guarded_unit(ctx, result.unit, action)
        finished.append(
            UnitResult(result.unit, later.findings, round(result.duration + later.duration, 3))
        )
    return finished


def build_entries(ctx: Context, results: Sequence[UnitResult], selected: Sequence[str]) -> List[Dict[str, Any]]:
    """Build the ``results.json`` entries of the selected ids, with masked details.

    Args:
        ctx: Shared context (it knows the secret values to mask).
        results: Final results of the units.
        selected: Experiment ids to report.

    Returns:
        One entry per selected id, in report order.
    """
    names = experiment_names()
    return [
        {
            "id": finding.id,
            "name": names[finding.id],
            "status": finding.outcome.status,
            "detail": ctx.mask(finding.outcome.detail),
            "duration_s": result.duration,
            "tokens": finding.tokens,
        }
        for result in results
        for finding in result.findings
        if finding.id in selected
    ]


def parse_arguments(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    """Parse the command line.

    Args:
        argv: Arguments without the program name, or ``None`` for ``sys.argv``.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(description="Run the sandbox experiments.")
    parser.add_argument("--toy-repo", type=Path, required=True, help="host clone of the toy repo (mounted read-only)")
    parser.add_argument("--only", help="comma-separated experiment ids, for example E1,E7 (E13 and E14 run only when named)")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="folder for the results")
    parser.add_argument("--image", default=sandbox_config.DEFAULT_IMAGE, help="sandbox image name")
    parser.add_argument("--timeout", type=float, default=sandbox_config.DEFAULT_TIMEOUT_S, help="seconds per agent call")
    parser.add_argument("--budget", type=float, default=sandbox_config.DEFAULT_BUDGET_USD, help="USD cap per Claude call")
    parser.add_argument(
        "--viewer-port",
        type=int,
        default=DEFAULT_VIEWER_PORT,
        help="port of the viewer of E10, published on 127.0.0.1 only when E10 runs",
    )
    return parser.parse_args(argv)


def run_and_rescue(
    ctx: Context, selected: Sequence[str], run_id: str, started_at: datetime, run_folder: Path
) -> int:
    """Run the experiments, rescue ``traces.db``, evaluate what needs it and save the results.

    The rescue runs even if an experiment failed; if it fails the container stays alive and
    ``results.json`` says so.

    Args:
        ctx: Shared context with the validated settings.
        selected: Experiment ids to report.
        run_id: Name of the run (its folder under the output directory).
        started_at: Wall-clock start of the run.
        run_folder: Folder of the run, where ``results.json`` is saved.

    Returns:
        ``0`` if the rescue succeeded (a failed experiment is a finding, not an error),
        ``1`` if it failed.
    """
    config = ctx.config
    snapshot = config.plugin_snapshot
    live = run_live(ctx, selected)
    rescue.discard_copy(run_folder / (traces_store.DB_FILE_NAME + rescue.PARTIAL_SUFFIX))
    outcome = rescue.rescue_container(
        config, run_id, lambda args: ctx.run_plain(args, RESCUE_TIMEOUT_S).returncode
    )
    entries = build_entries(ctx, run_finish(ctx, live, outcome.path), selected)
    payload = {
        "run_id": run_id,
        "started_at": started_at.isoformat(),
        "image": config.image,
        "rescue": {
            "status": RESCUE_FAILED_STATUS if outcome.returncode else RESCUE_OK_STATUS,
            "detail": ctx.mask(outcome.message),
        },
        "experiments": entries,
    }
    results_path = run_folder / RESULTS_FILE_NAME
    results_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for entry in entries:
        print(SUMMARY_LINE.format(**entry))
    print(SAVED_MESSAGE.format(path=results_path))
    if outcome.returncode:
        print(rescue.ERROR_MESSAGE.format(detail=outcome.message), file=sys.stderr)
        return rescue.FAILURE_CODE
    print(outcome.message)
    discard_snapshot(snapshot)
    return 0


def main(
    argv: Optional[Sequence[str]] = None,
    runner: Optional[CommandRunner] = None,
    environ: Optional[Mapping[str, str]] = None,
    now: Optional[Callable[[], datetime]] = None,
    clock: Optional[Callable[[], float]] = None,
    fetch: Optional[HttpFetcher] = None,
    sleep: Optional[Callable[[float], None]] = None,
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
        fetch: HTTP executor; defaults to ``system_http_fetch``.
        sleep: Waiting function; defaults to ``time.sleep``.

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
    required = [CLAUDE_TOKEN_NAME] + ([GITHUB_TOKEN_NAME] if GITHUB_EXPERIMENT_ID in selected else [])
    for name in required:
        if not environ.get(name):
            print(MISSING_TOKEN_MESSAGE.format(name=name), file=sys.stderr)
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
            viewer_port=options.viewer_port,
            rescue_dir=options.output_dir,
        )
    except ValueError as error:
        print(INVALID_CONFIG_MESSAGE.format(detail=error), file=sys.stderr)
        return USAGE_ERROR_CODE
    if VIEWER_EXPERIMENT_ID not in selected:
        validated = dataclasses.replace(validated, viewer_port=None)
    snapshot.mkdir(parents=True, exist_ok=True)
    config = dataclasses.replace(validated, plugin_snapshot=snapshot)
    ctx = Context(
        config,
        runner or system_command_runner,
        environ,
        clock or time.monotonic,
        fetch or system_http_fetch,
        sleep or time.sleep,
    )

    failure = prepare_container(ctx, FACTORY_ROOT)
    if failure:
        print(failure, file=sys.stderr)
        return rescue.FAILURE_CODE
    return run_and_rescue(ctx, selected, run_id, started_at, run_folder)


if __name__ == "__main__":
    import experiments as entry_point  # run as the ``experiments`` module so infra_experiments shares its classes

    sys.exit(entry_point.main())
