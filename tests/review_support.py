"""Doubles shared by the launcher and review round tests: no ``claude``, Docker, network, git or ``board.py`` runs."""

import json
import os
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

import agent_runner
import board
import board_client
import git_client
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
    """Process runner double: records calls, advances a clock and reports the pid to ``on_start``.

    ``outcome`` is one outcome (returned by every launch) or a list (one per launch, in order);
    ``before`` is one hook (run at every launch) or a list (one hook or ``None`` per launch).
    """

    def __init__(
        self,
        outcome: Union[process_runner.ProcessOutcome, Sequence[process_runner.ProcessOutcome]],
        clock: Optional[FakeClock] = None,
        elapsed_s: float = 0.0,
        before: Union[None, Callable[[], None], Sequence[Optional[Callable[[], None]]]] = None,
        error: Optional[Exception] = None,
    ) -> None:
        self.outcome = outcome
        self.clock = clock
        self.elapsed_s = elapsed_s
        self.before = before
        self.error = error
        self.calls: List[Dict[str, Any]] = []

    def _pick(self, options: Any) -> Any:
        """Return the option for the current launch: the item at its index if a list, else the value."""
        if isinstance(options, (list, tuple)):
            return options[len(self.calls) - 1]
        return options

    def __call__(self, args, **kwargs) -> process_runner.ProcessOutcome:
        self.calls.append({"args": list(args), **kwargs})
        if self.error is not None:
            raise self.error
        outcome = self._pick(self.outcome)
        if kwargs.get("on_start") is not None:
            kwargs["on_start"](outcome.pid)
        hook = self._pick(self.before)
        if hook is not None:
            hook()
        if self.clock is not None:
            self.clock.now += self.elapsed_s
        return outcome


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
        self.phases: List[Tuple[str, Optional[int], Optional[int]]] = []
        self.gates: List[Dict[str, Any]] = []
        self.board_errors: List[board_client.BoardCallError] = []

    def phase(self, name: str, stage: Optional[int] = None, iteration: Optional[int] = None) -> None:
        self.phases.append((name, stage, iteration))

    def gate(self, **kwargs: Any) -> None:
        self.gates.append(kwargs)

    def board_error(self, error: board_client.BoardCallError) -> None:
        self.board_errors.append(error)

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


def board_error(subcommand: str) -> board_client.BoardCallError:
    """Build the error a failed ``board.py`` call raises."""
    return board_client.BoardCallError(subcommand, 2, False, "fake failure")


class FakeBoard:
    """``BoardClient`` double: records each call, hands out verdict paths under ``root`` and fails on demand.

    Attributes:
        calls: ``(method, arguments)`` in call order.
        errors: ``BoardCallError`` to raise, by method name.
        path_overrides: Path that ``verdict_path`` returns instead of the real one, by reviewer.
        combine_result: What ``combine`` returns.
    """

    def __init__(self, root: str, combine_result: Optional[Dict[str, Any]] = None) -> None:
        self.root = root
        self.calls: List[Tuple[str, Dict[str, Any]]] = []
        self.errors: Dict[str, board_client.BoardCallError] = {}
        self.path_overrides: Dict[str, str] = {}
        self.combine_result = combine_result or {"action": "approve", "reasons": [], "reject": None}

    def _record(self, method: str, **arguments: Any) -> None:
        self.calls.append((method, arguments))
        if method in self.errors:
            raise self.errors[method]

    def named(self, method: str) -> List[Dict[str, Any]]:
        """Return the arguments of every call to ``method``."""
        return [arguments for name, arguments in self.calls if name == method]

    def review_start(self, job_id, iteration, base_sha, reviewers, stage=None) -> None:
        self._record("review_start", job_id=job_id, iteration=iteration, base_sha=base_sha,
                     reviewers=list(reviewers), stage=stage)

    def stage_set(self, job_id, stage, status) -> None:
        self._record("stage_set", job_id=job_id, stage=stage, status=status)

    def verdict_path(self, job_id, iteration, reviewer, stage=None) -> str:
        self._record("verdict_path", job_id=job_id, iteration=iteration, reviewer=reviewer, stage=stage)
        if reviewer in self.path_overrides:
            return self.path_overrides[reviewer]
        prefix = "directo" if stage is None else "e{}".format(stage)
        name = "{}-i{}-{}.md".format(prefix, iteration, reviewer)
        return os.path.join(board.verdicts_dir(self.root, job_id), name)

    def verdict(self, job_id, reviewer, result, confidence, file, reviewed_sha, stage=None) -> None:
        self._record("verdict", job_id=job_id, reviewer=reviewer, result=result, confidence=confidence,
                     file=file, reviewed_sha=reviewed_sha, stage=stage)

    def combine(self, job_id) -> Dict[str, Any]:
        self._record("combine", job_id=job_id)
        return self.combine_result


class FakeGit:
    """``git_client`` double: one mutable photo and dirty list that a test (or a runner hook) can change.

    Attributes:
        current: What ``snapshot`` returns.
        dirty: What ``dirty_paths`` returns.
        fail_snapshot_at: Index (from 0) of the ``snapshot`` call that raises ``GitError``, if any.
        snapshots: Number of ``snapshot`` calls so far.
    """

    def __init__(self, current: git_client.RepoSnapshot) -> None:
        self.current = current
        self.dirty: List[str] = []
        self.fail_snapshot_at: Optional[int] = None
        self.snapshots = 0

    def snapshot(self, root: str) -> git_client.RepoSnapshot:
        index = self.snapshots
        self.snapshots += 1
        if index == self.fail_snapshot_at:
            raise git_client.GitError("fake git failure")
        return self.current

    def dirty_paths(self, root: str) -> List[str]:
        return list(self.dirty)
