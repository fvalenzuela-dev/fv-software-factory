"""Launch one agent of the run with what is left to spend, charge it and leave a trace.

``Launcher.launch`` is the only place that turns an agent name into the ``--agent`` argument,
asks ``RunMeter`` what the agent may spend, registers its process with ``RunControl`` and,
once it ends, charges it, traces it and notes it in the log. It never launches an agent when
the stop mark is up or no allowance is left, and it never copies the prompt or the raw output
anywhere (``RunTrace.agent`` trims and masks what it keeps). The reasons a person reads are in
Spanish; internal ``ValueError`` messages stay in English.
"""

import os
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Optional

import agent_runner
import claude_command
import process_runner
import run_control
import run_log
import run_trace
import session_usage
import spending
import traces_store

FAILURE_LIMIT = 300
NOT_LAUNCHED_TEXT = "no se lanzó: {reason}"
LAUNCH_FAILED_TEXT = "no se lanzó, argumento inválido: {reason}"
AGENTS_FOLDER = "agents"
AGENT_FILE_SUFFIX = ".md"
FRONTMATTER_FENCE = "---"
MODEL_KEY_PREFIX = "model:"


def agent_id(name: str) -> str:
    """Return the name that ``--agent`` takes for an agent of the plugin.

    Args:
        name: Agent name without the plugin prefix, for example ``reviewer``.

    Returns:
        The name with the plugin prefix, for example ``fabrica:reviewer``.
    """
    return claude_command.plugin_agent(name)


def agent_model(plugin_dir: str, name: str) -> Optional[str]:
    """Return the model an agent declares in the frontmatter of its definition, or ``None``.

    Args:
        plugin_dir: Plugin folder that holds ``agents/<name>.md``.
        name: Agent name without the plugin prefix.

    Returns:
        The value of the ``model`` line of the frontmatter, or ``None`` if the file is missing or
        unreadable, has no closed frontmatter, or declares no model.
    """
    path = os.path.join(plugin_dir, AGENTS_FOLDER, name + AGENT_FILE_SUFFIX)
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    if not lines or lines[0].strip() != FRONTMATTER_FENCE:
        return None
    model = None
    for line in lines[1:]:
        if line.strip() == FRONTMATTER_FENCE:
            return model
        if line.startswith(MODEL_KEY_PREFIX):
            model = line[len(MODEL_KEY_PREFIX):].strip() or None
    return None


@dataclass(frozen=True)
class Launch:
    """Outcome of ``Launcher.launch``.

    Attributes:
        run: What the agent returned, or ``None`` if it was not launched.
        allowance: What the agent received, or ``None`` if it was not launched.
        stop: ``spending.STOP_BUDGET``, ``spending.STOP_TIME`` or ``run_control.STOP_EXTERNAL``
            when the run must stop (the agent may have run and been charged), otherwise ``None``.
        failure: Clean, trimmed text of the argument that ``claude_args`` rejected, or ``None``.
    """

    run: Optional[agent_runner.AgentRun]
    allowance: Optional[spending.Allowance]
    stop: Optional[str]
    failure: Optional[str]


class Launcher:
    """Launches the agents of one run.

    Args:
        meter: Money and time of the run.
        control: Registry of the running agent and the stop mark.
        trace: Writer of the events of the run.
        log: Short log that goes into the briefs.
        plugin_dir: Plugin folder passed to ``--plugin-dir``.
        cwd: Directory where the agents run.
        runner: Process runner, injected so tests can fake it.
        clock: Monotonic clock in seconds, used to time each agent.
        wall_clock: UTC time as ISO 8601 text, taken before each agent to find its session in the traces.
        read_usage: Reader of the tokens of a session (``session_usage.read_session_usage``), used
            only for an agent that left no readable output.
        new_session_id: Factory of the UUID of a new session, so ``agent_start`` can name it
            before the agent ends.
    """

    def __init__(
        self,
        meter: spending.RunMeter,
        control: run_control.RunControl,
        trace: run_trace.RunTrace,
        log: run_log.RunLog,
        plugin_dir: str,
        cwd: str,
        runner: process_runner.ProcessRunner = process_runner.run_process,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], str] = traces_store.utc_now_iso,
        read_usage: Callable[
            [str, Optional[str], str], Optional[session_usage.SessionUsage]
        ] = session_usage.read_session_usage,
        new_session_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self._meter = meter
        self._control = control
        self._trace = trace
        self._log = log
        self._plugin_dir = plugin_dir
        self._cwd = cwd
        self._runner = runner
        self._clock = clock
        self._wall_clock = wall_clock
        self._read_usage = read_usage
        self._new_session_id = new_session_id

    def _not_launched(self, agent: str, reason: str) -> Launch:
        """Note that ``agent`` was not launched and return the stop."""
        self._log.add(agent, NOT_LAUNCHED_TEXT.format(reason=reason))
        return Launch(None, None, reason, None)

    def _launch_failed(self, agent: str, error: ValueError) -> Launch:
        """Note that ``claude_args`` rejected an argument and return the failure."""
        failure = run_log.clean_text(str(error), FAILURE_LIMIT)
        self._log.add(agent, LAUNCH_FAILED_TEXT.format(reason=failure))
        return Launch(None, None, None, failure)

    def _lost_usage(
        self, run: agent_runner.AgentRun, resume: Optional[str], started_at: str
    ) -> Optional[session_usage.SessionUsage]:
        """Return the tokens of the session of an agent that left no result, or ``None``.

        A process that never started has no session, and an agent with a result has its own cost.
        """
        if run.result is not None or run.error == agent_runner.ERROR_BINARY_MISSING:
            return None
        return self._read_usage(self._cwd, resume, started_at)

    def launch(
        self,
        name: str,
        prompt: str,
        resume: Optional[str] = None,
        stage: Optional[int] = None,
        iteration: Optional[int] = None,
    ) -> Launch:
        """Launch an agent if the run may go on, then charge, trace and log it.

        Args:
            name: Agent name without the plugin prefix.
            prompt: Brief sent through stdin.
            resume: Session id to resume, if any.
            stage: Stage number for the trace, if any.
            iteration: Round number for the trace, if any.

        Returns:
            The outcome; ``stop`` is set if the run must stop, ``failure`` if ``claude_args``
            rejected an argument (the process did not start, so nothing is charged).
        """
        agent = agent_id(name)
        if self._control.stop_requested():
            return self._not_launched(agent, run_control.STOP_EXTERNAL)
        decision = self._meter.next_allowance()
        allowance = decision.allowance
        if allowance is None:
            return self._not_launched(agent, str(decision.stop_reason))
        started = self._clock()
        started_at = self._wall_clock()
        session_id = resume if resume is not None else self._new_session_id()
        self._trace.agent_start(
            agent, session_id, stage=stage, iteration=iteration, model=agent_model(self._plugin_dir, name)
        )
        try:
            run = agent_runner.run_agent(
                agent=agent,
                prompt=prompt,
                cwd=self._cwd,
                plugin_dir=self._plugin_dir,
                budget_usd=allowance.budget_usd,
                timeout_s=allowance.timeout_s,
                resume=resume,
                session_id=None if resume is not None else session_id,
                runner=self._runner,
                on_start=self._control.on_start(agent),
            )
        except ValueError as error:
            return self._launch_failed(agent, error)
        finally:
            self._control.agent_finished()
        stop = self._meter.charge(run, allowance, self._lost_usage(run, resume, started_at))
        self._trace.agent(
            run,
            self._meter.charges[-1],
            allowance,
            duration_s=self._clock() - started,
            stage=stage,
            iteration=iteration,
        )
        self._log.add_agent(run)
        if stop is None and self._control.stop_requested():
            stop = run_control.STOP_EXTERNAL
        return Launch(run, allowance, stop, None)
