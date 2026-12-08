"""Doubles shared by the launcher tests: no ``claude``, Docker, network or ``board.py`` runs."""

import json
from typing import Any, Callable, Dict, List, Optional, Tuple

import agent_runner
import process_runner
import spending

PID = 4321
SESSION_ID = "sess-1"
MODEL = "claude-test"


def claude_output(
    result: str = "Done", cost: Optional[float] = 0.1, session_id: str = SESSION_ID, is_error: bool = False
) -> str:
    """Return the JSON text that ``claude -p --output-format json`` would print."""
    data: Dict[str, Any] = {
        "type": "result",
        "subtype": "success",
        "is_error": is_error,
        "result": result,
        "session_id": session_id,
        "usage": {"input_tokens": 1, "output_tokens": 2},
    }
    if cost is not None:
        data["total_cost_usd"] = cost
    return json.dumps(data)


def process_outcome(
    stdout: str = "", returncode: int = 0, timed_out: bool = False, pid: int = PID
) -> process_runner.ProcessOutcome:
    """Build a process outcome."""
    return process_runner.ProcessOutcome(
        returncode=returncode, stdout=stdout, stderr="", pid=pid, timed_out=timed_out
    )


class FakeClock:
    """Clock double that only moves when a test (or the fake runner) says so."""

    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeRunner:
    """Process runner double: records calls, advances a clock and reports the pid to ``on_start``."""

    def __init__(
        self,
        outcome: process_runner.ProcessOutcome,
        clock: Optional[FakeClock] = None,
        elapsed_s: float = 0.0,
        before: Optional[Callable[[], None]] = None,
        error: Optional[Exception] = None,
    ) -> None:
        self.outcome = outcome
        self.clock = clock
        self.elapsed_s = elapsed_s
        self.before = before
        self.error = error
        self.calls: List[Dict[str, Any]] = []

    def __call__(self, args, **kwargs) -> process_runner.ProcessOutcome:
        self.calls.append({"args": list(args), **kwargs})
        if self.error is not None:
            raise self.error
        if kwargs.get("on_start") is not None:
            kwargs["on_start"](self.outcome.pid)
        if self.before is not None:
            self.before()
        if self.clock is not None:
            self.clock.now += self.elapsed_s
        return self.outcome


class FakeControl:
    """``RunControl`` double: a stop mark the test can raise and a record of the lifecycle calls."""

    def __init__(self, stopped: bool = False) -> None:
        self.stopped = stopped
        self.started: List[Tuple[str, int]] = []
        self.on_start_agents: List[str] = []
        self.finished = 0

    def stop_requested(self) -> bool:
        return self.stopped

    def on_start(self, agent: str) -> Callable[[int], None]:
        self.on_start_agents.append(agent)
        return lambda pid: self.started.append((agent, pid))

    def agent_finished(self) -> None:
        self.finished += 1


class FakeTrace:
    """``RunTrace`` double that records each agent event."""

    def __init__(self) -> None:
        self.agents: List[Dict[str, Any]] = []

    def agent(
        self,
        run: agent_runner.AgentRun,
        charge: spending.AgentCharge,
        allowance: spending.Allowance,
        duration_s: Optional[float] = None,
        stage: Optional[int] = None,
        iteration: Optional[int] = None,
    ) -> None:
        self.agents.append(
            {"run": run, "charge": charge, "allowance": allowance, "duration_s": duration_s,
             "stage": stage, "iteration": iteration}
        )
