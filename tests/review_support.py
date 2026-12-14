"""Doubles shared by the launcher and review round tests: no ``claude``, Docker, network, git or ``board.py`` runs."""

import contextlib
import dataclasses
import json
import os
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple, Union

import agent_runner
import board
import board_client
import evidence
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


class FakeStep:
    """Step handle of ``FakeTrace.step``: the result and detail the block gave it."""

    def __init__(self) -> None:
        self.result = "ok"
        self.detail: Optional[str] = None

    def fail(self, detail: Optional[str] = None) -> None:
        self.result = "failed"
        self.detail = detail

    def note(self, detail: str) -> None:
        self.detail = detail


class FakeTrace:
    """``RunTrace`` double that records each agent event."""

    def __init__(self) -> None:
        self.agents: List[Dict[str, Any]] = []
        self.phases: List[Tuple[str, Optional[int], Optional[int]]] = []
        self.gates: List[Dict[str, Any]] = []
        self.board_errors: List[board_client.BoardCallError] = []
        self.totals_calls: List[spending.RunMeter] = []
        self.steps: List[Dict[str, Any]] = []
        self.starts: List[Dict[str, Any]] = []

    @contextlib.contextmanager
    def step(
        self,
        name: str,
        stage: Optional[int] = None,
        iteration: Optional[int] = None,
        record_errors: bool = True,
    ) -> Iterator[FakeStep]:
        handle = FakeStep()
        try:
            yield handle
        except BaseException:
            handle.result = "failed"
            if record_errors:
                self._add_step(name, stage, iteration, handle)
            raise
        self._add_step(name, stage, iteration, handle)

    def _add_step(self, name: str, stage: Optional[int], iteration: Optional[int], handle: FakeStep) -> None:
        self.steps.append(
            {"name": name, "stage": stage, "iteration": iteration,
             "result": handle.result, "detail": handle.detail}
        )

    def agent_start(
        self,
        agent: str,
        session_id: str,
        stage: Optional[int] = None,
        iteration: Optional[int] = None,
        model: Optional[str] = None,
    ) -> None:
        start = {"agent": agent, "session_id": session_id, "stage": stage, "iteration": iteration}
        if model is not None:
            start["model"] = model
        self.starts.append(start)

    def totals(self, meter: spending.RunMeter) -> None:
        self.totals_calls.append(meter)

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
        combine_result: What ``combine`` returns when ``combine_queue`` is empty.
        combine_queue: Results of the next ``combine`` calls, one per call, in order.
        diff_result: What ``diff_check`` returns (its ``mode`` is the one that was asked).
    """

    def __init__(self, root: str, combine_result: Optional[Dict[str, Any]] = None) -> None:
        self.root = root
        self.calls: List[Tuple[str, Dict[str, Any]]] = []
        self.errors: Dict[str, board_client.BoardCallError] = {}
        self.path_overrides: Dict[str, str] = {}
        self.combine_result = combine_result or {"action": "approve", "reasons": [], "reject": None}
        self.combine_queue: List[Dict[str, Any]] = []
        self.diff_result: Dict[str, Any] = {"files": 2, "lines": 30, "limits": {"files": 8}, "exceeded": []}
        self.plan_file = os.path.join(root, ".harness", "planes", "campo-telefono-20261208.json")

    def _record(self, method: str, **arguments: Any) -> None:
        self.calls.append((method, arguments))
        if method in self.errors:
            raise self.errors[method]

    def named(self, method: str) -> List[Dict[str, Any]]:
        """Return the arguments of every call to ``method``."""
        return [arguments for name, arguments in self.calls if name == method]

    def plan_path(self, branch, date, job_id=None) -> str:
        self._record("plan_path", branch=branch, date=date, job_id=job_id)
        return self.plan_file

    def job_start(self, job_id, title, path, branch, plan=None, stages=()) -> None:
        self._record("job_start", job_id=job_id, title=title, path=path, branch=branch, plan=plan,
                     stages=list(stages))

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

    def close(self, job_id, result) -> None:
        self._record("close", job_id=job_id, result=result)

    def combine(self, job_id) -> Dict[str, Any]:
        self._record("combine", job_id=job_id)
        if self.combine_queue:
            return self.combine_queue.pop(0)
        return self.combine_result

    def diff_check(self, base, mode) -> Dict[str, Any]:
        self._record("diff_check", base=base, mode=mode)
        return dict(self.diff_result, mode=mode)


class FakeGit:
    """``git_client`` double: one mutable photo and dirty list that a test (or a runner hook) can change.

    Attributes:
        current: What ``snapshot`` returns.
        dirty: What ``dirty_paths`` returns.
        fail_snapshot_at: Index (from 0) of the ``snapshot`` call that raises ``GitError``, if any.
        snapshots: Number of ``snapshot`` calls so far.
        commit_list: What ``commits`` returns.
        changes: What ``changed_paths`` returns.
        modified_tests: What ``modified_existing_tests`` returns.
        ancestry_result: What ``ancestry`` returns.
        commit_sha: What ``commit_file`` returns; the photo moves to it, as a real commit would.
        version_sha: What ``commit_files`` returns; the photo moves to it too.
        errors: ``GitError`` to raise by method name (``commits``, ``ancestry``, ``changed_paths``, ``merges``
            or ``commit_file`` or ``commit_files``).
        calls: ``(method, arguments)`` of ``commits``, ``ancestry``, ``changed_paths``, ``merges`` and
            ``commit_file``, in order.
    """

    def __init__(self, current: git_client.RepoSnapshot) -> None:
        self.current = current
        self.dirty: List[str] = []
        self.fail_snapshot_at: Optional[int] = None
        self.snapshots = 0
        self.commit_list: List[git_client.Commit] = []
        self.changes: List[git_client.ChangedPath] = []
        self.modified_tests: List[str] = []
        self.ancestry_result = git_client.Ancestry(rewritten=(), merges=())
        self.commit_sha = "d" * 40
        self.version_sha = "e" * 40
        self.errors: Dict[str, git_client.GitError] = {}
        self.calls: List[Tuple[str, Tuple[Any, ...]]] = []

    def _record(self, method: str, *arguments: Any) -> None:
        self.calls.append((method, arguments))
        if method in self.errors:
            raise self.errors[method]

    def move_head(self, head: str) -> None:
        """Move ``HEAD`` and the working branch to ``head``, as a commit of the agent would."""
        own = git_client.HEADS_PREFIX + str(self.current.branch)
        refs = dict(self.current.refs)
        refs[own] = head
        self.current = dataclasses.replace(self.current, head=head, refs=refs)

    def snapshot(self, root: str) -> git_client.RepoSnapshot:
        index = self.snapshots
        self.snapshots += 1
        if index == self.fail_snapshot_at:
            raise git_client.GitError("fake git failure")
        return self.current

    def dirty_paths(self, root: str) -> List[str]:
        return list(self.dirty)

    def commits(self, root: str, base: str) -> List[git_client.Commit]:
        self._record("commits", root, base)
        return list(self.commit_list)

    def ancestry(self, root: str, before: str, after: str) -> git_client.Ancestry:
        self._record("ancestry", root, before, after)
        return self.ancestry_result

    def changed_paths(self, root: str, base: str) -> List[git_client.ChangedPath]:
        self._record("changed_paths", root, base)
        return list(self.changes)

    def modified_existing_tests(self, root: str, base: str) -> List[str]:
        self._record("modified_existing_tests", root, base)
        return list(self.modified_tests)

    def merges(self, root: str, before: str, after: str) -> List[str]:
        self._record("merges", root, before, after)
        return list(self.ancestry_result.merges)

    def rewritten(self, root: str, before: str, after: str) -> List[str]:
        self._record("rewritten", root, before, after)
        return list(self.ancestry_result.rewritten)

    def commit_file(self, root: str, relative_path: str, message: str) -> str:
        self._record("commit_file", root, relative_path, message)
        self.move_head(self.commit_sha)
        return self.commit_sha

    def commit_files(self, root: str, relative_paths: Sequence[str], message: str) -> str:
        self._record("commit_files", root, tuple(relative_paths), message)
        self.move_head(self.version_sha)
        return self.version_sha


class PublishRunner:
    """Process runner double for the closing: ``gh`` calls and every other call (the push) are told apart.

    Attributes:
        push: Outcome of the push.
        gh: Outcome of ``gh pr create``.
        listing: Outcome of ``gh pr list`` (empty output means there is no open pull request).
        errors: Exception to raise by kind (``push`` or ``gh``).
        journal: Shared list where ``push`` and ``gh`` are appended in call order, if given.
        calls: Every call, as ``{"args": [...], **kwargs}``.
    """

    def __init__(
        self,
        push: Optional[process_runner.ProcessOutcome] = None,
        gh: Optional[process_runner.ProcessOutcome] = None,
        errors: Optional[Dict[str, BaseException]] = None,
        journal: Optional[List[str]] = None,
        listing: Optional[process_runner.ProcessOutcome] = None,
    ) -> None:
        self.listing = listing or process_outcome()
        self.push = push or process_outcome()
        self.gh = gh or process_outcome(stdout="https://github.com/owner/repo/pull/12\n")
        self.errors = errors or {}
        self.journal = journal
        self.calls: List[Dict[str, Any]] = []

    def kind(self, args: Sequence[str]) -> str:
        """Return ``gh_list`` for ``gh pr list``, ``gh`` for other ``gh`` commands and ``push`` for anything else."""
        if list(args[:3]) == ["gh", "pr", "list"]:
            return "gh_list"
        return "gh" if args and args[0] == "gh" else "push"

    def named(self, kind: str) -> List[Dict[str, Any]]:
        """Return the calls of one kind."""
        return [call for call in self.calls if self.kind(call["args"]) == kind]

    def __call__(self, args, **kwargs) -> process_runner.ProcessOutcome:
        self.calls.append({"args": list(args), **kwargs})
        kind = self.kind(args)
        if self.journal is not None:
            self.journal.append(kind)
        if kind in self.errors:
            raise self.errors[kind]
        if kind == "gh_list":
            return self.listing
        return self.gh if kind == "gh" else self.push


def green_suite(lines_percent: float = 95.0, diff_percent: Optional[float] = 100.0) -> evidence.SuiteReport:
    """Build a green suite report with the given global line coverage and diff coverage."""
    diff = None if diff_percent is None else evidence.DiffCoverage(diff_percent, 10, ())
    return evidence.SuiteReport(evidence.STATUS_GREEN, None, evidence.Coverage(lines_percent, 90.0), diff)


class FakeMeasures:
    """Doubles of ``evidence.measure_suite`` and ``evidence.red_green_evidence`` that run nothing.

    Attributes:
        reference: Report returned when ``base`` is ``None`` (the reference measurement).
        suites: Reports of the next measurements at a commit, one per call; ``suite`` when empty.
        suite: Report returned when ``suites`` is empty.
        red_green: Report returned by ``red_green_evidence``.
        errors: ``GitError`` to raise by method name (``measure_suite`` or ``red_green_evidence``).
        suite_calls: ``(root, sha, base, timeout_s)`` of each ``measure_suite`` call.
        red_green_calls: ``(root, pairs, timeout_s)`` of each ``red_green_evidence`` call.
    """

    def __init__(self) -> None:
        self.reference = green_suite(96.5, None)
        self.suites: List[evidence.SuiteReport] = []
        self.suite = green_suite()
        self.red_green = evidence.RedGreenReport(evidence.STATUS_MEASURED, None, ())
        self.errors: Dict[str, git_client.GitError] = {}
        self.suite_calls: List[Tuple[str, str, Optional[str], float]] = []
        self.red_green_calls: List[Tuple[str, Any, float]] = []

    def measure_suite(
        self, root: str, sha: str, base: Optional[str], timeout_s: float, runner: Any = None
    ) -> evidence.SuiteReport:
        self.suite_calls.append((root, sha, base, timeout_s))
        if "measure_suite" in self.errors:
            raise self.errors["measure_suite"]
        if base is None:
            return self.reference
        return self.suites.pop(0) if self.suites else self.suite

    def red_green_evidence(self, root: str, pairs: Any, timeout_s: float) -> evidence.RedGreenReport:
        self.red_green_calls.append((root, list(pairs), timeout_s))
        if "red_green_evidence" in self.errors:
            raise self.errors["red_green_evidence"]
        return self.red_green


class FakeBackgroundSuite:
    """Double of ``base_suite.BackgroundSuite`` that records ``start``, ``wait`` and ``cancel``.

    Attributes:
        result: What ``wait`` gives: a ``SuiteReport``, a stop reason (``str``) or an ``Exception`` to raise.
        events: ``start``, ``wait`` and ``cancel`` in the order they were called.
        wait_calls: ``(limit_s, should_stop)`` of each ``wait``.
        journal: Optional shared list that also gets ``base_suite_start`` and ``base_suite_cancel``.
    """

    def __init__(self, result: Any = None, journal: Optional[List[str]] = None) -> None:
        self.result = result if result is not None else green_suite()
        self.events: List[str] = []
        self.wait_calls: List[Tuple[float, Callable[[], bool]]] = []
        self.journal = journal

    def _note(self, event: str) -> None:
        self.events.append(event)
        if self.journal is not None and event != "wait":
            self.journal.append("base_suite_" + event)

    def start(self) -> None:
        self._note("start")

    def wait(self, limit_s: float, should_stop: Callable[[], bool]) -> Any:
        self._note("wait")
        self.wait_calls.append((limit_s, should_stop))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def cancel(self) -> None:
        self._note("cancel")
