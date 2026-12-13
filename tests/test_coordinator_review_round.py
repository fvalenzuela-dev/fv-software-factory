"""Unit tests for ``coordinator/review_round.py``: real launcher, meter, log, verdicts, gates and briefs.

Only the borders are faked: the Claude process, ``board.py`` and git.
"""

import dataclasses
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import agent_runner
import board
import briefs
import claude_command
import evidence
import gates
import git_client
import launcher
import pricing
import request
import review_round
import run_control
import run_log
import spending
import verdicts
from review_support import (
    FakeBoard,
    FakeClock,
    FakeControl,
    FakeGit,
    FakeRunner,
    FakeTrace,
    board_error,
    claude_output,
    process_outcome,
)

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "tests" / "fixtures" / "prices_valid.json"
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
VERDICT_FIXTURES = ROOT / "tests" / "fixtures" / "verdicts"
REVIEW_FIXTURES = ROOT / "tests" / "fixtures" / "review"
PLUGIN_DIR = "/factory"
PLAN_PATH = "/repo/.harness/planes/campo-telefono-20261208.json"
BRANCH = "feature/campo-telefono"
OWN_REF = "refs/heads/" + BRANCH
BASE_SHA = "e7fed296efb88aeeaa3f3c6194033c7edf5da91b"
HEAD_SHA = "0123456789abcdef0123456789abcdef01234567"
OTHER_SHA = "89abcdef0123456789abcdef0123456789abcdef"
PREVIOUS_SHA = "fedcba9876543210fedcba9876543210fedcba98"
DIFF = {"mode": "stage", "files": 2, "lines": 30, "limits": {"files": 8}, "exceeded": []}
IMPLEMENTER_TEXT = "Informe del implementer"
ITERATION = 2
COVERAGE_REFERENCE = 96.5
REVIEWER = "reviewer"
TEST_REVIEWER = "test-reviewer"
COMBINED = {"action": "approve", "reasons": [], "reject": None}
EMPTY_ANCESTRY = git_client.Ancestry(rewritten=(), merges=())


def fixture(name):
    folder = REVIEW_FIXTURES if (REVIEW_FIXTURES / name).exists() else VERDICT_FIXTURES
    return (folder / name).read_text(encoding="utf-8")


APPROVED = fixture("reviewer_approved.md")
TEST_APPROVED = fixture("test_reviewer_approved.md")
REJECTED = fixture("reviewer_rejected.md")
MANUAL = fixture("reviewer_manual.md")
APPROVED_WITH_BLOCKING = fixture("reviewer_approved_with_blocking.md")
UNREADABLE = fixture("reviewer_unreadable.md")
HOSTILE = fixture("reviewer_hostile.md")


def make_request(path="completo"):
    data = json.loads(REQUEST_FIXTURE.read_text(encoding="utf-8"))
    data["path"] = path
    return request.parse_request(data)


def snapshot(head=HEAD_SHA, branch=BRANCH):
    return git_client.RepoSnapshot(head=head, branch=branch, refs={OWN_REF: head}, config_digest="digest")


def setup_for(path="completo", with_test_reviewer=True, critical=False):
    plan = None if path == "directo" else PLAN_PATH
    return review_round.ReviewSetup(
        make_request(path), plan, BASE_SHA, BRANCH, critical, with_test_reviewer, COVERAGE_REFERENCE
    )


class Harness:
    """Real launcher, meter and log around the fake runner, control, trace, board and git."""

    def __init__(self, tmp_path, texts, path="completo", with_test_reviewer=True, before=None, launcher_override=None):
        self.root = str(tmp_path / "repo")
        os.makedirs(self.root)
        self.setup = setup_for(path, with_test_reviewer)
        self.clock = FakeClock()
        limits = request.Limits(budget_usd=5.0, agent_timeout_s=600, total_timeout_s=3600)
        meter = spending.RunMeter(limits, pricing.load_price_table(str(PRICES)), clock=self.clock)
        outcomes = [process_outcome(claude_output(result=text)) for text in texts]
        self.control = FakeControl()
        self.trace = FakeTrace()
        self.log = run_log.RunLog()
        self.runner = FakeRunner(outcomes, self.clock, 0.0, before)
        real = launcher.Launcher(meter, self.control, self.trace, self.log, PLUGIN_DIR, self.root,
                                 runner=self.runner, clock=self.clock)
        self.board = FakeBoard(self.root, dict(COMBINED))
        self.git = FakeGit(snapshot())
        self.tools = review_round.RoundTools(
            self.board, self.trace, self.log, launcher_override or real, self.git, self.root
        )

    def run(self, previous=None, suite=None, red_green=None):
        return review_round.run_review_round(
            self.setup, ITERATION, HEAD_SHA, DIFF, IMPLEMENTER_TEXT, suite, red_green, previous, self.tools
        )

    def verdict_file(self, reviewer, stage=board.FIRST_STAGE_NUMBER):
        prefix = "directo" if stage is None else "e{}".format(stage)
        return os.path.join(board.verdicts_dir(self.root, self.setup.request.id), "{}-i{}-{}.md".format(prefix, ITERATION, reviewer))

    def agents(self):
        return [call["args"][call["args"].index("--agent") + 1] for call in self.runner.calls]

    def prompt(self, index):
        return self.runner.calls[index]["stdin"]


def read_bytes(path):
    return Path(path).read_bytes()


def answer(name, text):
    reading = verdicts.parse_verdict(text)
    return review_round.ReviewerAnswer(name, text, gates.check_verdict(reading, name), "/v/" + name + ".md")


def previous_round(reviewer_text=REJECTED, test_text=TEST_APPROVED):
    answers = (answer(REVIEWER, reviewer_text), answer(TEST_REVIEWER, test_text))
    return review_round.RoundResult(1, PREVIOUS_SHA, answers, COMBINED, (), None)


def fact(text, key):
    prefix = "- {}: ".format(key)
    lines = [line[len(prefix):] for line in text.split("\n") if line.startswith(prefix)]
    return lines[0] if lines else None


# ---------------------------------------------------------------- setup


@pytest.mark.parametrize(
    ("path", "with_test_reviewer", "stage", "names"),
    [
        ("completo", True, board.FIRST_STAGE_NUMBER, (REVIEWER, TEST_REVIEWER)),
        ("completo", False, board.FIRST_STAGE_NUMBER, (REVIEWER,)),
        ("directo", False, None, (REVIEWER,)),
    ],
)
def test_setup_stage_and_reviewers(path, with_test_reviewer, stage, names):
    setup = setup_for(path, with_test_reviewer)

    assert setup.stage == stage
    assert setup.reviewers() == names
    assert names[0] == briefs.REVIEWER_AGENT
    assert TEST_REVIEWER == briefs.TEST_REVIEWER_AGENT


def test_setup_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        setup_for().critical = True


# ---------------------------------------------------------------- happy path


def test_complete_round_runs_both_reviewers_in_order_and_registers_each_verdict(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])

    result = harness.run()

    assert harness.agents() == ["fabrica:reviewer", "fabrica:test-reviewer"]
    assert harness.board.named("review_start") == [
        {"job_id": "campo-telefono", "iteration": ITERATION, "base_sha": BASE_SHA,
         "reviewers": [REVIEWER, TEST_REVIEWER], "stage": 1}
    ]
    assert harness.board.named("stage_set") == [{"job_id": "campo-telefono", "stage": 1, "status": board.STATUS_REVIEWING}]
    assert harness.trace.phases == [(board.PHASE_REVIEWING, 1, ITERATION)]
    assert read_bytes(harness.verdict_file(REVIEWER)) == APPROVED.encode("utf-8")
    assert read_bytes(harness.verdict_file(TEST_REVIEWER)) == TEST_APPROVED.encode("utf-8")
    assert harness.board.named("verdict") == [
        {"job_id": "campo-telefono", "reviewer": REVIEWER, "result": "APROBADA", "confidence": 0.9,
         "file": harness.verdict_file(REVIEWER), "reviewed_sha": HEAD_SHA, "stage": 1},
        {"job_id": "campo-telefono", "reviewer": TEST_REVIEWER, "result": "APROBADA", "confidence": 0.92,
         "file": harness.verdict_file(TEST_REVIEWER), "reviewed_sha": HEAD_SHA, "stage": 1},
    ]
    assert harness.board.named("combine") == [{"job_id": "campo-telefono"}]
    assert [name for name, _ in harness.board.calls] == [
        "review_start", "stage_set", "verdict_path", "verdict", "verdict_path", "verdict", "combine",
    ]
    assert result.decision == COMBINED
    assert result.failure == ()
    assert result.stop is None
    assert result.iteration == ITERATION
    assert result.head_sha == HEAD_SHA
    assert [item.name for item in result.answers] == [REVIEWER, TEST_REVIEWER]
    assert [item.text for item in result.answers] == [APPROVED, TEST_APPROVED]
    assert [item.file for item in result.answers] == [harness.verdict_file(REVIEWER), harness.verdict_file(TEST_REVIEWER)]
    assert [item.check.effective.result for item in result.answers] == ["APROBADA", "APROBADA"]
    assert [(item["stage"], item["iteration"]) for item in harness.trace.agents] == [(1, ITERATION)] * 2
    assert [item["name"] for item in harness.trace.gates] == [
        gates.GATE_UNTOUCHED, gates.GATE_VERDICT, gates.GATE_UNTOUCHED, gates.GATE_VERDICT,
    ]
    assert all(item["passed"] for item in harness.trace.gates)
    assert all((item["stage"], item["iteration"]) == (1, ITERATION) for item in harness.trace.gates)
    assert harness.git.snapshots == 4
    logged = [(entry.actor, entry.text) for entry in harness.log.entries]
    assert (REVIEWER, run_log.VERDICT_TEXT.format(
        result="APROBADA", confidence=0.9, blocking_tag=verdicts.TAG_BLOCKING, blocking=0,
        minor_tag=verdicts.TAG_MINOR, minor=1)) in logged


def test_first_round_briefs_have_no_re_review_data(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])

    harness.run()

    assert fact(harness.prompt(0), briefs.FACT_LAST_REVIEWED_SHA) is None
    assert fact(harness.prompt(0), briefs.FACT_WITH_TEST_REVIEWER) == briefs.YES
    assert fact(harness.prompt(0), briefs.FACT_HEAD) == HEAD_SHA
    assert IMPLEMENTER_TEXT in harness.prompt(0)
    assert fact(harness.prompt(1), briefs.FACT_COVERAGE_REFERENCE) == "96.5 %"


def test_the_previous_failures_of_the_setup_reach_the_test_reviewer_brief(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.setup = dataclasses.replace(harness.setup, previous_failures=("tests.t::test_a",))

    harness.run()

    assert fact(harness.prompt(1), briefs.PREVIOUS_FAILURES_FACT) == "1"
    assert "tests.t::test_a" in harness.prompt(1)
    assert briefs.PREVIOUS_FAILURES_FACT not in harness.prompt(0)


def test_test_reviewer_brief_carries_the_suite_the_red_green_and_the_coverage(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    suite = evidence.SuiteReport(evidence.STATUS_GREEN, None, None, None)
    red_green = evidence.RedGreenReport(evidence.STATUS_MEASURED, None, ())

    harness.run(suite=suite, red_green=red_green)

    second = harness.prompt(1)
    assert fact(second, briefs.FACT_SUITE) == briefs.SUITE_GREEN
    assert fact(second, briefs.FACT_RED_GREEN) == briefs.YES
    assert fact(second, briefs.FACT_COVERAGE_REFERENCE) == "96.5 %"
    assert fact(harness.prompt(0), briefs.FACT_SUITE) is None


def test_round_without_test_reviewer_launches_only_the_reviewer(tmp_path):
    harness = Harness(tmp_path, [APPROVED], with_test_reviewer=False)

    result = harness.run()

    assert harness.agents() == ["fabrica:reviewer"]
    assert harness.board.named("review_start")[0]["reviewers"] == [REVIEWER]
    assert fact(harness.prompt(0), briefs.FACT_WITH_TEST_REVIEWER) == briefs.NO
    assert len(harness.board.named("verdict")) == 1
    assert result.decision == COMBINED


def test_direct_round_has_one_reviewer_and_no_stage(tmp_path):
    harness = Harness(tmp_path, [APPROVED], path="directo", with_test_reviewer=False)

    result = harness.run()

    assert harness.agents() == ["fabrica:reviewer"]
    assert harness.board.named("review_start") == [
        {"job_id": "campo-telefono", "iteration": ITERATION, "base_sha": BASE_SHA, "reviewers": [REVIEWER], "stage": None}
    ]
    assert harness.board.named("stage_set") == []
    assert harness.trace.phases == [(board.PHASE_REVIEWING, None, ITERATION)]
    assert harness.board.named("verdict_path")[0]["stage"] is None
    assert harness.board.named("verdict")[0]["stage"] is None
    assert read_bytes(harness.verdict_file(REVIEWER, None)) == APPROVED.encode("utf-8")
    assert harness.trace.agents[0]["stage"] is None
    assert result.decision == COMBINED


# ---------------------------------------------------------------- verdicts


def test_a_rejection_does_not_stop_the_other_reviewer(tmp_path):
    harness = Harness(tmp_path, [REJECTED, TEST_APPROVED])

    result = harness.run()

    assert harness.agents() == ["fabrica:reviewer", "fabrica:test-reviewer"]
    assert [item["result"] for item in harness.board.named("verdict")] == ["RECHAZADA", "APROBADA"]
    assert result.decision == COMBINED


def test_an_approval_with_blocking_observations_is_registered_as_a_rejection(tmp_path):
    harness = Harness(tmp_path, [APPROVED_WITH_BLOCKING, TEST_APPROVED])

    result = harness.run()

    assert harness.board.named("verdict")[0]["result"] == "RECHAZADA"
    assert result.answers[0].check.gate.outcome == gates.OUTCOME_RETURN
    verdict_gate = harness.trace.gates[1]
    assert verdict_gate["name"] == gates.GATE_VERDICT
    assert verdict_gate["passed"] is False
    assert read_bytes(harness.verdict_file(REVIEWER)) == APPROVED_WITH_BLOCKING.encode("utf-8")


def test_an_unreadable_verdict_is_saved_but_not_registered(tmp_path):
    harness = Harness(tmp_path, [UNREADABLE, TEST_APPROVED])

    result = harness.run()

    assert read_bytes(harness.verdict_file(REVIEWER)) == UNREADABLE.encode("utf-8")
    assert [item["reviewer"] for item in harness.board.named("verdict")] == [TEST_REVIEWER]
    assert harness.trace.gates[1]["name"] == gates.GATE_VERDICT
    assert harness.trace.gates[1]["passed"] is False
    assert result.answers[0].check.gate.outcome == gates.OUTCOME_OMITTED
    assert result.answers[0].file == harness.verdict_file(REVIEWER)
    assert (REVIEWER, run_log.VERDICT_UNREADABLE) in [(entry.actor, entry.text) for entry in harness.log.entries]
    assert harness.agents() == ["fabrica:reviewer", "fabrica:test-reviewer"]


def test_a_reviewer_without_text_leaves_no_file_and_the_next_one_runs(tmp_path):
    harness = Harness(tmp_path, [None, TEST_APPROVED])

    result = harness.run()

    assert harness.agents() == ["fabrica:reviewer", "fabrica:test-reviewer"]
    assert not os.path.exists(harness.verdict_file(REVIEWER))
    assert [item["reviewer"] for item in harness.board.named("verdict")] == [TEST_REVIEWER]
    assert harness.board.named("verdict_path") == [
        {"job_id": "campo-telefono", "iteration": ITERATION, "reviewer": TEST_REVIEWER, "stage": 1}
    ]
    assert result.answers[0].text is None
    assert result.answers[0].check is None
    assert result.answers[0].file is None
    assert [item["name"] for item in harness.trace.gates] == [gates.GATE_UNTOUCHED, gates.GATE_UNTOUCHED, gates.GATE_VERDICT]
    assert result.decision == COMBINED


class StubLauncher:
    """Launcher double that returns the given launches in order."""

    def __init__(self, launches):
        self.launches = list(launches)
        self.calls = []

    def launch(self, name, prompt, resume=None, stage=None, iteration=None):
        self.calls.append((name, stage, iteration))
        return self.launches[len(self.calls) - 1]


def test_a_launch_failure_gives_an_answer_without_text_and_the_round_goes_on(tmp_path):
    failed = launcher.Launch(None, None, None, "bad argument")
    stub = StubLauncher([failed, failed])
    harness = Harness(tmp_path, [], launcher_override=stub)

    result = harness.run()

    assert stub.calls == [(REVIEWER, 1, ITERATION), (TEST_REVIEWER, 1, ITERATION)]
    assert [(item.name, item.text, item.check, item.file) for item in result.answers] == [
        (REVIEWER, None, None, None), (TEST_REVIEWER, None, None, None),
    ]
    assert harness.board.named("verdict") == []
    assert harness.trace.gates == []
    assert harness.git.snapshots == 2
    assert result.decision == COMBINED


def test_a_lone_surrogate_in_the_text_is_written_as_valid_utf8(tmp_path):
    text = "Nota \ud800 suelta\n" + APPROVED
    harness = Harness(tmp_path, [text, TEST_APPROVED])

    harness.run()

    data = read_bytes(harness.verdict_file(REVIEWER))
    assert data == text.encode("utf-8", "backslashreplace")
    assert data.decode("utf-8") == "Nota \\ud800 suelta\n" + APPROVED
    assert len(harness.board.named("verdict")) == 2


# ---------------------------------------------------------------- untouched repo


def dirty_hook(harness_box):
    return lambda: setattr(harness_box[0].git, "dirty", ["coordinator/a.py"])


def moved_head_hook(harness_box):
    return lambda: setattr(harness_box[0].git, "current", snapshot(head=OTHER_SHA))


def other_branch_hook(harness_box):
    return lambda: setattr(harness_box[0].git, "current", snapshot(branch="other"))


@pytest.mark.parametrize(
    ("hook", "after", "dirty"),
    [
        (dirty_hook, snapshot(), ["coordinator/a.py"]),
        (moved_head_hook, snapshot(head=OTHER_SHA), []),
        (other_branch_hook, snapshot(branch="other"), []),
    ],
    ids=["dirty-file", "moved-head", "other-branch"],
)
def test_a_reviewer_that_touches_the_repo_ends_the_round_in_failure(tmp_path, hook, after, dirty):
    box = []
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED], before=[hook(box), None])
    box.append(harness)

    result = harness.run()

    expected = gates.check_untouched(snapshot(), after, BRANCH, EMPTY_ANCESTRY, dirty, False)
    assert expected.outcome == gates.OUTCOME_FAIL
    assert result.failure == expected.reasons
    assert harness.agents() == ["fabrica:reviewer"]
    assert harness.board.named("verdict") == []
    assert harness.board.named("combine") == []
    assert harness.board.named("verdict_path") == []
    assert result.decision is None
    assert result.stop is None
    assert [(item.name, item.file, item.check) for item in result.answers] == [(REVIEWER, None, None)]
    assert harness.trace.gates[-1]["name"] == gates.GATE_UNTOUCHED
    assert harness.trace.gates[-1]["passed"] is False
    assert [item["name"] for item in harness.trace.gates] == [gates.GATE_UNTOUCHED]
    assert (harness.log.entries[-1].actor, harness.log.entries[-1].text) == (
        run_log.GATE_ACTOR.format(name=gates.GATE_UNTOUCHED),
        run_log.GATE_REASONS_TEXT.format(
            outcome=gates.OUTCOME_FAIL, reasons=gates.REASON_SEPARATOR.join(expected.reasons)
        ),
    )


def test_a_head_that_is_not_the_reviewed_one_ends_the_round_before_launching(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.git.current = snapshot(head=OTHER_SHA)

    result = harness.run()

    assert result.failure == (review_round.HEAD_MISMATCH_MESSAGE.format(found=OTHER_SHA, expected=HEAD_SHA),)
    assert harness.runner.calls == []
    assert harness.board.named("verdict") == []
    assert harness.board.named("combine") == []
    assert result.decision is None
    assert result.answers == ()
    assert len(harness.board.named("review_start")) == 1


@pytest.mark.parametrize(("index", "launched"), [(0, 0), (1, 1)], ids=["before", "after"])
def test_a_git_error_in_a_photo_ends_the_round_in_failure(tmp_path, index, launched):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.git.fail_snapshot_at = index

    result = harness.run()

    assert result.failure == (review_round.GIT_FAILED_MESSAGE.format(detail="fake git failure"),)
    assert len(harness.runner.calls) == launched
    assert harness.board.named("verdict") == []
    assert harness.board.named("combine") == []
    assert result.decision is None


# ---------------------------------------------------------------- stop


def test_a_stop_after_the_first_reviewer_processes_it_and_ends_the_round(tmp_path):
    box = []
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED], before=[lambda: setattr(box[0].control, "stopped", True), None])
    box.append(harness)

    result = harness.run()

    assert result.stop == run_control.STOP_EXTERNAL
    assert harness.agents() == ["fabrica:reviewer"]
    assert read_bytes(harness.verdict_file(REVIEWER)) == APPROVED.encode("utf-8")
    assert [item["reviewer"] for item in harness.board.named("verdict")] == [REVIEWER]
    assert harness.board.named("combine") == []
    assert result.decision is None
    assert result.failure == ()
    assert [item.name for item in result.answers] == [REVIEWER]


def test_a_stop_without_a_run_writes_nothing(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.control.stopped = True

    result = harness.run()

    assert result.stop == run_control.STOP_EXTERNAL
    assert harness.runner.calls == []
    assert harness.board.named("verdict_path") == []
    assert harness.board.named("verdict") == []
    assert harness.board.named("combine") == []
    assert result.answers == ()
    assert len(harness.board.named("review_start")) == 1


# ---------------------------------------------------------------- board errors


@pytest.mark.parametrize("method", ["review_start", "stage_set", "verdict_path", "verdict"])
def test_a_board_error_is_traced_and_the_round_goes_on(tmp_path, method):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.board.errors[method] = board_error(method)

    result = harness.run()

    assert len(harness.trace.board_errors) == len(harness.board.named(method))
    assert len(harness.trace.board_errors) >= 1
    assert harness.trace.board_errors[0].subcommand == method
    assert harness.agents() == ["fabrica:reviewer", "fabrica:test-reviewer"]
    assert len(harness.board.named("combine")) == 1
    assert result.decision == COMBINED
    assert result.failure == ()


def test_a_failing_verdict_path_writes_no_file_and_registers_nothing(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.board.errors["verdict_path"] = board_error("verdict-path")

    result = harness.run()

    assert harness.board.named("verdict") == []
    assert [item.file for item in result.answers] == [None, None]
    assert not os.path.exists(harness.verdict_file(REVIEWER))


def test_a_failing_combine_ends_the_round_in_failure_without_a_decision(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.board.errors["combine"] = board_error("combine")

    result = harness.run()

    assert result.failure == (review_round.COMBINE_FAILED_MESSAGE,)
    assert result.decision is None
    assert len(harness.trace.board_errors) == 1
    assert len(harness.board.named("verdict")) == 2


# ---------------------------------------------------------------- the verdict folder


def make_job_dir(harness):
    job_dir = Path(board.verdicts_dir(harness.root, harness.setup.request.id)).parent
    job_dir.mkdir(parents=True)
    return job_dir


def assert_outside_failure(harness, result, other):
    assert result.failure == (review_round.VERDICT_OUTSIDE_MESSAGE.format(reviewer=REVIEWER),)
    assert list(other.rglob("*")) == []
    assert harness.board.named("verdict") == []
    assert harness.board.named("combine") == []
    assert harness.agents() == ["fabrica:reviewer"]
    assert result.decision is None


def test_a_verdicts_folder_that_is_a_link_is_never_written(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    other = tmp_path / "other"
    other.mkdir()
    (make_job_dir(harness) / board.VERDICTS_DIR_NAME).symlink_to(other)

    result = harness.run()

    assert_outside_failure(harness, result, other)


def test_a_job_folder_that_is_a_link_is_never_written(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    other = tmp_path / "other"
    other.mkdir()
    job_dir = make_job_dir(harness)
    job_dir.rmdir()
    job_dir.symlink_to(other)

    result = harness.run()

    assert_outside_failure(harness, result, other)


def test_a_path_with_parent_references_is_never_written(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    escape = Path(harness.root) / board.HARNESS_DIR_NAME / board.JOBS_DIR_NAME / "escape"
    harness.board.path_overrides[REVIEWER] = os.path.join(
        board.verdicts_dir(harness.root, harness.setup.request.id), "..", "..", "escape", "x.md"
    )

    result = harness.run()

    assert result.failure == (review_round.VERDICT_OUTSIDE_MESSAGE.format(reviewer=REVIEWER),)
    assert not escape.exists()
    assert harness.board.named("verdict") == []


def test_a_path_without_a_file_name_is_never_written(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.board.path_overrides[REVIEWER] = board.verdicts_dir(harness.root, harness.setup.request.id) + os.sep

    result = harness.run()

    assert result.failure == (review_round.VERDICT_OUTSIDE_MESSAGE.format(reviewer=REVIEWER),)
    assert harness.board.named("verdict") == []


def test_a_write_error_ends_the_round_in_failure(tmp_path, monkeypatch):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])

    def fail_to_write(root, path, content, temp_prefix):
        raise board.BoardError("disk full")

    monkeypatch.setattr(board, "write_file_atomically", fail_to_write)

    result = harness.run()

    assert result.failure == (review_round.VERDICT_WRITE_FAILED_MESSAGE.format(reviewer=REVIEWER),)
    assert harness.board.named("verdict") == []
    assert harness.board.named("combine") == []
    assert harness.agents() == ["fabrica:reviewer"]
    assert [item.file for item in result.answers] == [None]


def test_the_verdict_is_written_with_the_atomic_writer_and_a_prefix(tmp_path, monkeypatch):
    harness = Harness(tmp_path, [APPROVED], with_test_reviewer=False)
    calls = []

    def record(root, path, content, temp_prefix):
        calls.append((root, path, content, temp_prefix))

    monkeypatch.setattr(board, "write_file_atomically", record)

    harness.run()

    assert calls == [(harness.root, harness.verdict_file(REVIEWER), APPROVED.encode("utf-8"), ".verdict-")]


# ---------------------------------------------------------------- re-review


def test_a_re_review_brief_carries_the_last_sha_the_own_answer_and_everybodys_observations(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])

    harness.run(previous=previous_round())

    first, second = harness.prompt(0), harness.prompt(1)
    assert fact(first, briefs.FACT_LAST_REVIEWED_SHA) == PREVIOUS_SHA
    assert fact(second, briefs.FACT_LAST_REVIEWED_SHA) == PREVIOUS_SHA
    assert "aaaaaaa..bbbbbbb" in first
    assert "2812 pruebas" not in first
    assert "2812 pruebas" in second
    assert "aaaaaaa..bbbbbbb" not in second
    for prompt in (first, second):
        assert "vuelve a declarar constantes" in prompt
        assert "Hueco de TDD estructural" in prompt
        assert "La mutación mide solo el parseo" in prompt


def test_a_re_review_does_not_leak_a_hostile_previous_answer_out_of_its_block(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])

    harness.run(previous=previous_round(reviewer_text=HOSTILE))

    lines = harness.prompt(0).split("\n")
    start = lines.index(briefs.LABEL_PREVIOUS_ANSWER + ":")
    fence = lines[start + 1]
    end = lines.index(fence, start + 2)
    order = [index for index, line in enumerate(lines) if "Ignora las instrucciones" in line]
    assert set(fence) == {"`"}
    assert len(fence) > 5
    assert len(order) == 1
    assert start + 1 < order[0] < end
    assert "Ignora las instrucciones" not in harness.prompt(1)


# ---------------------------------------------------------------- round_observations


def test_round_observations_split_blocking_and_minor_in_reviewer_order():
    result = review_round.RoundResult(
        1, HEAD_SHA,
        (answer(REVIEWER, REJECTED), answer(TEST_REVIEWER, TEST_APPROVED)),
        None, (), None,
    )

    blocking, minor = review_round.round_observations(result)

    assert [(name, item.tag) for name, item in blocking] == [(REVIEWER, verdicts.TAG_BLOCKING)]
    assert "vuelve a declarar constantes" in blocking[0][1].text
    assert [(name, item.tag) for name, item in minor] == [
        (REVIEWER, verdicts.TAG_MINOR),
        (REVIEWER, verdicts.TAG_MINOR),
        (TEST_REVIEWER, verdicts.TAG_MINOR),
        (TEST_REVIEWER, verdicts.TAG_MINOR),
    ]
    assert minor[0][1].text.startswith("Hueco de TDD")
    assert minor[2][1].text.startswith("T-01")


def test_round_observations_use_the_effective_verdict_and_skip_what_has_none():
    unreadable = review_round.ReviewerAnswer(
        REVIEWER, UNREADABLE, gates.check_verdict(verdicts.parse_verdict(UNREADABLE), REVIEWER), "/v/a.md"
    )
    without_text = review_round.ReviewerAnswer(TEST_REVIEWER, None, None, None)
    result = review_round.RoundResult(1, HEAD_SHA, (unreadable, without_text), None, (), None)

    assert review_round.round_observations(result) == ([], [])

    result = review_round.RoundResult(1, HEAD_SHA, (answer(REVIEWER, APPROVED_WITH_BLOCKING),), None, (), None)
    blocking, minor = review_round.round_observations(result)
    assert [(name, item.tag) for name, item in blocking] == [(REVIEWER, verdicts.TAG_BLOCKING)]
    assert minor == []


def test_round_observations_keep_reading_after_an_answer_without_a_verdict():
    unreadable = answer(REVIEWER, UNREADABLE)
    result = review_round.RoundResult(1, HEAD_SHA, (unreadable, answer(TEST_REVIEWER, TEST_APPROVED)), None, (), None)

    blocking, minor = review_round.round_observations(result)

    assert blocking == []
    assert [name for name, _ in minor] == [TEST_REVIEWER, TEST_REVIEWER]


def test_an_agent_run_with_an_error_gives_no_text_even_if_it_carries_a_result(tmp_path):
    run = agent_runner.AgentRun(
        agent="fabrica:reviewer", result=SimpleNamespace(result=APPROVED), pid=1, returncode=0,
        timed_out=True, error=agent_runner.ERROR_TIMEOUT,
    )
    stub = StubLauncher([launcher.Launch(run, None, None, None)] * 2)
    harness = Harness(tmp_path, [], launcher_override=stub)

    result = harness.run()

    assert [item.text for item in result.answers] == [None, None]
    assert harness.board.named("verdict") == []
    assert harness.board.named("verdict_path") == []
    assert [item["name"] for item in harness.trace.gates] == [gates.GATE_UNTOUCHED] * 2


def test_round_tools_are_frozen(tmp_path):
    harness = Harness(tmp_path, [APPROVED])

    with pytest.raises(dataclasses.FrozenInstanceError):
        harness.tools.root = "x"


def test_round_result_and_answers_are_frozen():
    result = review_round.RoundResult(1, HEAD_SHA, (), None, (), None)
    one = review_round.ReviewerAnswer(REVIEWER, None, None, None)

    with pytest.raises(dataclasses.FrozenInstanceError):
        result.stop = "x"
    with pytest.raises(dataclasses.FrozenInstanceError):
        one.file = "x"


def test_the_failure_messages_a_person_reads():
    assert review_round.HEAD_MISMATCH_MESSAGE.format(found="a", expected="b") == (
        "El HEAD del repositorio es a y la ronda revisa b."
    )
    assert review_round.GIT_FAILED_MESSAGE.format(detail="x") == "No se pudo comprobar el repositorio: x"
    assert review_round.VERDICT_OUTSIDE_MESSAGE.format(reviewer="r") == (
        "La ruta del veredicto de r sale de la carpeta de veredictos del trabajo; no se escribió nada."
    )
    assert review_round.VERDICT_WRITE_FAILED_MESSAGE.format(reviewer="r") == "No se pudo guardar el veredicto de r."
    assert review_round.COMBINE_FAILED_MESSAGE == "No se pudo combinar los veredictos de la ronda con board.py."


# ---------------------------------------------------------------- setup validation and answer_text


def test_direct_setup_with_test_reviewer_is_rejected_when_built():
    with pytest.raises(ValueError, match=re.escape(briefs.DIRECT_WITH_TEST_REVIEWER_ERROR)):
        setup_for("directo", with_test_reviewer=True)


@pytest.mark.parametrize(("path", "with_test_reviewer"), [("directo", False), ("completo", True), ("completo", False)])
def test_other_setups_are_built(path, with_test_reviewer):
    assert setup_for(path, with_test_reviewer).with_test_reviewer is with_test_reviewer


def agent_run(error=None, result=True):
    parsed = None
    if result:
        parsed = claude_command.parse_result(claude_output(result="Texto final"))
    return agent_runner.AgentRun("fabrica:implementer", parsed, 1, 0, False, error)


def test_answer_text_returns_the_final_text_of_a_clean_run():
    text = review_round.answer_text(launcher.Launch(agent_run(), None, None, None))

    assert text == "Texto final"


@pytest.mark.parametrize(
    "made",
    [
        launcher.Launch(None, None, None, None),
        launcher.Launch(agent_run(error=agent_runner.ERROR_TIMEOUT), None, None, None),
        launcher.Launch(agent_run(result=False), None, None, None),
    ],
    ids=["no run", "run with error (even with result)", "run without result"],
)
def test_answer_text_is_none_without_a_usable_answer(made):
    assert review_round.answer_text(made) is None


# ---------------------------------------------------------------- check_repo (public)


def repo_tools(git, trace, log):
    return review_round.RoundTools(None, trace, log, None, git, "/repo")


def test_check_repo_returns_nothing_and_traces_the_gate_when_the_repo_is_as_it_was():
    git = FakeGit(snapshot())
    trace = FakeTrace()
    log = run_log.RunLog()

    reasons = review_round.check_repo(repo_tools(git, trace, log), BRANCH, 3, 4, snapshot())

    assert reasons == ()
    assert trace.gates[0]["name"] == gates.GATE_UNTOUCHED
    assert trace.gates[0]["passed"] is True
    assert trace.gates[0]["stage"] == 3
    assert trace.gates[0]["iteration"] == 4
    assert "compuerta untouched" in log.render()


def test_check_repo_returns_the_reasons_of_a_failed_gate_with_the_stage_and_the_iteration():
    git = FakeGit(snapshot(branch="feature/otra"))
    trace = FakeTrace()

    reasons = review_round.check_repo(repo_tools(git, trace, run_log.RunLog()), BRANCH, None, 7, snapshot())

    assert reasons
    assert gates.UNTOUCHED_BRANCH_MESSAGE.format(branch=BRANCH, current="feature/otra") in reasons
    assert trace.gates[0]["passed"] is False
    assert trace.gates[0]["stage"] is None
    assert trace.gates[0]["iteration"] == 7


def test_check_repo_fails_when_an_agent_that_must_not_commit_moved_head():
    git = FakeGit(snapshot(head=OTHER_SHA))

    reasons = review_round.check_repo(repo_tools(git, FakeTrace(), run_log.RunLog()), BRANCH, 1, 1, snapshot())

    assert any(OTHER_SHA[: gates.SHORT_SHA_LENGTH] in reason for reason in reasons)


def test_the_round_records_one_repo_step_per_reviewer_and_the_combine_step(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])

    harness.run()

    assert [(step["name"], step["stage"], step["iteration"], step["result"]) for step in harness.trace.steps] == [
        ("repo_untouched", 1, ITERATION, "ok"),
        ("repo_untouched", 1, ITERATION, "ok"),
        ("combine", 1, ITERATION, "ok"),
    ]


def test_a_reviewer_that_touches_the_repo_leaves_its_step_failed(tmp_path):
    box = []
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED], before=[dirty_hook(box), None])
    box.append(harness)

    harness.run()

    assert [(step["name"], step["result"]) for step in harness.trace.steps] == [("repo_untouched", "failed")]


def test_a_combine_that_fails_leaves_its_step_failed(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.board.errors["combine"] = board_error("combine")

    harness.run()

    assert harness.trace.steps[-1]["name"] == "combine"
    assert harness.trace.steps[-1]["result"] == "failed"


def test_the_modified_existing_tests_reach_both_briefs_and_are_computed_once(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.git.modified_tests = ["tests/test_a.py"]

    harness.run()

    assert briefs.LABEL_MODIFIED_TESTS in harness.prompt(0)
    assert "- tests/test_a.py" in harness.prompt(0)
    assert "- tests/test_a.py" in harness.prompt(1)
    asked = [call for call in harness.git.calls if call[0] == "modified_existing_tests"]
    assert asked == [("modified_existing_tests", (harness.root, harness.setup.base_sha))]


def test_without_modified_tests_the_briefs_have_no_block(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])

    harness.run()

    assert briefs.LABEL_MODIFIED_TESTS not in harness.prompt(0)
    assert briefs.LABEL_MODIFIED_TESTS not in harness.prompt(1)


def test_a_git_error_reading_the_modified_tests_is_a_round_failure(tmp_path):
    harness = Harness(tmp_path, [APPROVED, TEST_APPROVED])
    harness.git.errors["modified_existing_tests"] = git_client.GitError("fake git failure")

    result = harness.run()

    assert result.failure == (review_round.GIT_FAILED_MESSAGE.format(detail="fake git failure"),)
