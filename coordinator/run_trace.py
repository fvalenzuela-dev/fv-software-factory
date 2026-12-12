"""What the coordinator decides and what it costs, recorded in ``.harness/traces.db``.

``RunTrace`` writes five kinds of event (``phase``, ``gate``, ``agent_run``, ``run_totals`` and
``board_error``) with the actor ``orchestrator``. It is visibility, not a control: a missing,
corrupt or busy database loses the event and never raises. The database is created when
``.harness/`` exists. Every ``detail`` goes through ``traces_redact.redact_detail`` (rule
``S-01``); the prompt and the ``structured_output`` of an agent are never stored, only its final
text, masked and trimmed, and its tokens go nested in ``usage`` because ``traces_redact`` masks
the value of any key that contains ``token``.
"""

from typing import Any, Dict, Optional

import agent_runner
import board
import board_client
import spending
import traces_redact
import traces_store

KIND_PHASE = board.TRACE_KIND_PHASE
KIND_GATE = board.TRACE_KIND_GATE
KIND_AGENT_RUN = board.TRACE_KIND_AGENT_RUN
KIND_RUN_TOTALS = board.TRACE_KIND_RUN_TOTALS
KIND_BOARD_ERROR = "board_error"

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


class RunTrace:
    """Event writer of one run.

    Args:
        root: Project root (the folder that holds ``.harness/``).
        job_id: Job the events belong to.
    """

    def __init__(self, root: str, job_id: str) -> None:
        self._root = root
        self._job_id = job_id
        self._usage_total: Dict[str, float] = {key: 0 for key in USAGE_KEYS}

    def _record(
        self,
        kind: str,
        detail: Dict[str, Any],
        stage: Optional[int],
        iteration: Optional[int],
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
    ) -> None:
        """Store one event; a failure of the database is ignored."""
        board.record_trace_event(
            self._root,
            kind,
            create_store=True,
            job_id=self._job_id,
            actor=board.TRACE_ACTOR_ORCHESTRATOR,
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
