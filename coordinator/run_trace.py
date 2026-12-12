"""What the coordinator decides and what it costs, recorded in ``.harness/traces.db``.

``RunTrace`` writes six kinds of event (``phase``, ``gate``, ``step``, ``agent_run``,
``run_totals`` and ``board_error``) with the actor ``orchestrator``. It is visibility, not a control: a missing,
corrupt or busy database loses the event and never raises. The database is created when
``.harness/`` exists. Every ``detail`` goes through ``traces_redact.redact_detail`` (rule
``S-01``); the prompt and the ``structured_output`` of an agent are never stored, only its final
text, masked and trimmed, and its tokens go nested in ``usage`` because ``traces_redact`` masks
the value of any key that contains ``token``.
"""

import contextlib
import time
from typing import Any, Callable, Dict, Iterator, Optional

import agent_runner
import board
import board_client
import spending
import traces_redact
import traces_store

KIND_PHASE = board.TRACE_KIND_PHASE
KIND_GATE = board.TRACE_KIND_GATE
KIND_AGENT_RUN = board.TRACE_KIND_AGENT_RUN
KIND_AGENT_START = board.TRACE_KIND_AGENT_START
KIND_RUN_TOTALS = board.TRACE_KIND_RUN_TOTALS
KIND_STEP = board.TRACE_KIND_STEP
KIND_BOARD_ERROR = "board_error"
STEP_DETAIL_LIMIT = 300
ERROR_DETAIL_TEMPLATE = "{kind}: {message}"

USAGE_KEYS = {
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_read": "cache_read_tokens",
    "cache_write": "cache_write_tokens",
}
MIN_NUMBER = 1


def _valid_number(value: Any) -> Optional[int]:
    """Return ``value`` if it is an integer of at least 1 that is not a ``bool``, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < MIN_NUMBER:
        return None
    return value


def _usage_of(run: agent_runner.AgentRun) -> Dict[str, Optional[float]]:
    """Return the four token counters of ``run``; one that cannot be trusted is ``None``."""
    return {key: spending.as_amount(getattr(run, field)) for key, field in USAGE_KEYS.items()}


def _finite_or_none(value: Any) -> Optional[float]:
    """Return ``value`` if ``spending.as_amount`` accepts it, else ``None``."""
    return spending.as_amount(value)


class StepHandle:
    """What the block of ``RunTrace.step`` uses to mark its outcome."""

    def __init__(self) -> None:
        self.result = board.STEP_RESULT_OK
        self.detail: Optional[str] = None

    def fail(self, detail: Optional[str] = None) -> None:
        """Mark the step as failed, with an optional short detail."""
        self.result = board.STEP_RESULT_FAILED
        if detail is not None:
            self.detail = detail

    def note(self, detail: str) -> None:
        """Attach a short detail without changing the result."""
        self.detail = detail


class RunTrace:
    """Event writer of one run.

    Args:
        root: Project root (the folder that holds ``.harness/``).
        job_id: Job the events belong to.
        now: Wall clock returning an ISO 8601 UTC time with milliseconds (start and end of a step).
        monotonic: Monotonic clock in seconds (duration of a step).
    """

    def __init__(
        self,
        root: str,
        job_id: str,
        now: Callable[[], str] = traces_store.utc_now_iso,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._root = root
        self._job_id = job_id
        self._now = now
        self._monotonic = monotonic
        self._usage_total: Dict[str, float] = {key: 0 for key in USAGE_KEYS}

    def _record(
        self,
        kind: str,
        detail: Dict[str, Any],
        stage: Optional[int],
        iteration: Optional[int],
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        actor: str = board.TRACE_ACTOR_ORCHESTRATOR,
    ) -> None:
        """Store one event; a failure of the database is ignored."""
        board.record_trace_event(
            self._root,
            kind,
            create_store=True,
            job_id=self._job_id,
            actor=actor,
            session_id=session_id,
            agent_id=agent_id,
            stage=_valid_number(stage),
            iteration=_valid_number(iteration),
            detail=traces_redact.redact_detail(detail),
        )

    def phase(self, name: str, stage: Optional[int] = None, iteration: Optional[int] = None) -> None:
        """Record that the run entered the phase ``name``."""
        self._record(KIND_PHASE, {"phase": name}, stage, iteration)

    def gate(
        self,
        name: str,
        passed: bool,
        checked: str,
        reason: Optional[str] = None,
        data: Optional[Dict[str, Any]] = None,
        stage: Optional[int] = None,
        iteration: Optional[int] = None,
    ) -> None:
        """Record the result of a gate and what it checked.

        Args:
            name: Gate name.
            passed: Whether the gate passed.
            checked: What it verified (a command, a range or a count), as text.
            reason: Why it failed, if it did.
            data: Extra figures, trimmed like any detail.
            stage: Stage number, if any.
            iteration: Round number, if any.
        """
        detail: Dict[str, Any] = {"gate": name, "passed": passed, "checked": checked}
        if reason is not None:
            detail["reason"] = reason
        if data is not None:
            detail["data"] = data
        self._record(KIND_GATE, detail, stage, iteration)

    @contextlib.contextmanager
    def step(
        self,
        name: str,
        stage: Optional[int] = None,
        iteration: Optional[int] = None,
        record_errors: bool = True,
    ) -> Iterator[StepHandle]:
        """Measure a step of the coordinator and record it when the block ends.

        The event ``step`` has ``step``, ``started_at``, ``ended_at``, ``duration_s``, ``result``
        (``ok`` or ``failed``) and an optional short ``detail``. An exception of the block marks the
        step as failed and is raised again; a failing database never breaks the block.

        Args:
            name: Step name.
            stage: Stage number, if any.
            iteration: Round number, if any.
            record_errors: If false, a step whose block raises leaves no event.

        Yields:
            A handle to mark the step as failed or to add a detail.
        """
        handle = StepHandle()
        started_at = self._now()
        started = self._monotonic()
        try:
            yield handle
        except BaseException as error:
            handle.fail(ERROR_DETAIL_TEMPLATE.format(kind=type(error).__name__, message=error))
            if record_errors:
                self._record_step(name, handle, started_at, started, stage, iteration)
            raise
        self._record_step(name, handle, started_at, started, stage, iteration)

    def _record_step(
        self,
        name: str,
        handle: StepHandle,
        started_at: str,
        started: float,
        stage: Optional[int],
        iteration: Optional[int],
    ) -> None:
        """Store the ``step`` event; any failure of the clocks or the database is ignored."""
        try:
            detail: Dict[str, Any] = {
                "step": name,
                "started_at": started_at,
                "ended_at": self._now(),
                "duration_s": _finite_or_none(self._monotonic() - started),
                "result": handle.result,
            }
            if handle.detail is not None:
                detail["detail"] = traces_redact.redact_text(handle.detail, STEP_DETAIL_LIMIT)
            self._record(KIND_STEP, detail, stage, iteration)
        except Exception:
            return

    def launcher_step(
        self, name: str, started_at: str, ended_at: str, duration_s: float, result: str
    ) -> None:
        """Record a step the launcher already measured (preparation of the container).

        The event is a ``step`` with the actor ``launcher`` and the same ``detail`` as ``step``; the
        times and the duration come from the launcher, not from this process.

        Args:
            name: Step name.
            started_at: Start, ISO 8601 UTC.
            ended_at: End, ISO 8601 UTC.
            duration_s: Seconds the step lasted.
            result: ``ok`` or ``failed``.
        """
        detail: Dict[str, Any] = {
            "step": name,
            "started_at": started_at,
            "ended_at": ended_at,
            "duration_s": _finite_or_none(duration_s),
            "result": result,
        }
        self._record(KIND_STEP, detail, None, None, actor=board.TRACE_ACTOR_LAUNCHER)

    def agent_start(
        self,
        agent: str,
        session_id: str,
        stage: Optional[int] = None,
        iteration: Optional[int] = None,
        model: Optional[str] = None,
    ) -> None:
        """Record that an agent is about to run, so the viewer shows it in its row while it works.

        Args:
            agent: Agent name with the plugin prefix.
            session_id: Session id the agent runs under (new or resumed).
            stage: Stage number, if any.
            iteration: Round number, if any.
            model: Model the agent declares, if known; anything that is not text is ignored.
        """
        detail: Dict[str, Any] = {"agent": agent, "session_id": session_id}
        if isinstance(model, str):
            detail["model"] = model
        self._record(
            KIND_AGENT_START, detail, stage, iteration, session_id, traces_store.main_agent_id(session_id)
        )

    def agent(
        self,
        run: agent_runner.AgentRun,
        charge: spending.AgentCharge,
        allowance: spending.Allowance,
        duration_s: Optional[float] = None,
        stage: Optional[int] = None,
        iteration: Optional[int] = None,
    ) -> None:
        """Record the summarized outcome of one agent: tokens, cost, allowance and final text.

        Args:
            run: Outcome of the agent launch.
            charge: What the agent cost.
            allowance: What the agent received.
            duration_s: Seconds the agent lasted, if the caller measured it.
            stage: Stage number, if any.
            iteration: Round number, if any.
        """
        usage = _usage_of(run)
        for key, amount in usage.items():
            if amount is not None:
                self._usage_total[key] += amount
        text = run.result.result if run.result is not None and run.result.result else ""
        session_id = run.session_id
        detail = {
            "agent": run.agent,
            "session_id": session_id,
            "model": run.model,
            "context_window": run.context_window,
            "error": run.error,
            "is_error": None if run.result is None else run.result.is_error,
            "subtype": None if run.result is None else run.result.subtype,
            "returncode": run.returncode,
            "timed_out": run.timed_out,
            "usage": usage,
            "cost_usd": charge.cost_usd,
            "cost_micro_usd": charge.cost_micro_usd,
            "cost_source": charge.source,
            "allowance_budget_usd": allowance.budget_usd,
            "allowance_timeout_s": allowance.timeout_s,
            "duration_s": _finite_or_none(duration_s),
            "result_chars": len(text),
            "result_excerpt": traces_redact.redact_text(text, traces_redact.PROMPT_LIMIT),
        }
        agent_id = None if session_id is None else traces_store.main_agent_id(session_id)
        self._record(KIND_AGENT_RUN, detail, stage, iteration, session_id, agent_id)

    def board_error(self, error: board_client.BoardCallError) -> None:
        """Record a failed call to ``board.py``."""
        detail = {
            "subcommand": error.subcommand,
            "returncode": error.returncode,
            "timed_out": error.timed_out,
            "detail": error.detail,
        }
        self._record(KIND_BOARD_ERROR, detail, None, None)

    def totals(self, meter: spending.RunMeter) -> None:
        """Record what the run spent, what is left, its time, its charges and its tokens."""
        detail = {
            "spent_usd": _finite_or_none(meter.spent_usd),
            "remaining_usd": _finite_or_none(meter.remaining_usd),
            "elapsed_s": _finite_or_none(meter.elapsed_s),
            "agents": len(meter.charges),
            "charges": [
                {"agent": item.agent, "cost_usd": item.cost_usd, "source": item.source}
                for item in meter.charges
            ],
            "usage": dict(self._usage_total),
        }
        self._record(KIND_RUN_TOTALS, detail, None, None)
