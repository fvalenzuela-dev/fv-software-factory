"""Tests for ``combine_round`` and the read-only ``combine`` command of ``board.py``.

``combine_round`` is pure, so most tests feed it plain job dictionaries with one
open round of one stage. Each test names the row of the "Contrato de veredicto"
table of ``AGENTS.md`` it covers. The command tests run ``board.main`` against a
temporary project folder.
"""

import json

import board
from board_support import board_path, run

SUCCESS_EXIT_CODE = 0
INVALID_USAGE_EXIT_CODE = 2
JOB_ID = "demo"
STAGE = 2
REVIEWER = "reviewer"
TEST_REVIEWER = "test-reviewer"
APPROVED = "APROBADA"
REJECTED = "RECHAZADA"
MANUAL = "REVISIÓN MANUAL"
NO_REVIEW_FRAGMENT = "no tiene una ronda de revisión"
UNKNOWN_JOB_FRAGMENT = "No existe el trabajo"
OMITTED_FRAGMENT = "omitió"
OUTPUT_KEYS = {"id", "path", "stage", "iteration", "action", "reasons", "rejections_so_far", "reject"}


def make_job(stage=STAGE, verdicts=(), reviewers=(REVIEWER,), rejections=0, base=0, iteration=1):
    """Build a job with an open round of one stage; ``stage=None`` means the direct path."""
    review = {
        "stage": stage,
        "iteration": iteration,
        "expected_reviewers": list(reviewers),
        "verdicts": list(verdicts),
    }
    job_stages = []
    if stage is not None:
        job_stages = [{"number": stage, "status": "reviewing", "rejections": rejections, "rejection_base": base}]
    return {"id": JOB_ID, "path": "completo", "stages": job_stages, "review": review}


def verdict(result=APPROVED, confidence=0.9, reviewer=REVIEWER, stage=STAGE):
    return {"reviewer": reviewer, "stage": stage, "result": result, "confidence": confidence,
            "file": "x.md", "reviewed_sha": "abc1234"}


def combine(job):
    """Run ``combine_round`` and check the output has exactly the keys of the one-stage contract."""
    outcome = board.combine_round(job)
    assert set(outcome) == OUTPUT_KEYS
    return outcome


def test_all_approved_with_high_confidence_approves():
    """Row: every verdict APROBADA with confidence >= 0.7 approves the stage."""
    job = make_job(reviewers=(REVIEWER, TEST_REVIEWER), verdicts=[
        verdict(confidence=0.9), verdict(confidence=0.8, reviewer=TEST_REVIEWER),
    ])

    outcome = combine(job)

    assert outcome["action"] == "approve"
    assert outcome["reject"] is None
    assert outcome["reasons"] == []


def test_output_has_exactly_the_one_stage_keys_and_the_round_identity():
    """The output has no batch, return, approved or stages keys."""
    job = make_job(verdicts=[verdict()], iteration=3)

    outcome = combine(job)

    assert (outcome["id"], outcome["path"], outcome["stage"], outcome["iteration"]) == (JOB_ID, "completo", STAGE, 3)
    assert outcome["rejections_so_far"] == 0


def test_confidence_exactly_at_threshold_approves():
    """Row: confidence >= 0.7 approves; 0.7 exactly is not low."""
    job = make_job(verdicts=[verdict(confidence=0.7)])

    outcome = combine(job)

    assert outcome["action"] == "approve"


def test_confidence_just_below_threshold_rejects_for_low_confidence():
    """Row: a reviewer with confidence < 0.7 rejects the stage."""
    job = make_job(verdicts=[verdict(confidence=0.69)])

    outcome = combine(job)

    assert outcome["action"] == "reject"
    assert outcome["reject"]["reason"] == "low_confidence"
    assert any("0.69" in reason and REVIEWER in reason for reason in outcome["reasons"])


def test_manual_review_rejects_even_with_high_confidence():
    """Row: REVISIÓN MANUAL rejects the stage."""
    job = make_job(verdicts=[verdict(result=MANUAL, confidence=0.95)])

    outcome = combine(job)

    assert outcome["action"] == "reject"
    assert outcome["reject"]["reason"] == "manual_review"


def test_manual_review_outranks_low_confidence_and_detail_names_both():
    """Precedence manual_review > low_confidence; the detail lists every reason."""
    job = make_job(
        reviewers=(REVIEWER, TEST_REVIEWER),
        verdicts=[verdict(result=MANUAL, confidence=0.9), verdict(confidence=0.5, reviewer=TEST_REVIEWER)],
    )

    outcome = combine(job)

    assert outcome["reject"]["reason"] == "manual_review"
    assert outcome["reject"]["detail"] == "etapa 2: manual_review, low_confidence"


def test_omitted_reviewer_rejects_for_low_confidence_and_is_named():
    """Row: a reviewer that did not answer counts as low confidence."""
    job = make_job(reviewers=(REVIEWER, TEST_REVIEWER), verdicts=[verdict()])

    outcome = combine(job)

    assert outcome["action"] == "reject"
    assert outcome["reject"]["reason"] == "low_confidence"
    assert outcome["reject"]["detail"] == "etapa 2: low_confidence"
    assert any(OMITTED_FRAGMENT in reason and TEST_REVIEWER in reason for reason in outcome["reasons"])


def test_verdict_of_another_stage_does_not_answer_the_round():
    """A verdict recorded for a different stage is ignored, so the reviewer counts as omitted."""
    job = make_job(verdicts=[verdict(stage=STAGE + 1)])

    outcome = combine(job)

    assert outcome["action"] == "reject"
    assert any(OMITTED_FRAGMENT in reason for reason in outcome["reasons"])


def test_round_without_expected_reviewers_rejects():
    """A stage nobody has to review can never be approved automatically."""
    job = make_job(reviewers=())

    outcome = combine(job)

    assert outcome["action"] == "reject"
    assert outcome["reject"]["reason"] == "low_confidence"
    assert len(outcome["reasons"]) == 1


def test_rejection_returns_and_keeps_the_doubts_of_the_other_reviewer_as_context():
    """Row: any RECHAZADA returns the stage and never rejects for another reviewer's doubt."""
    job = make_job(
        reviewers=(REVIEWER, TEST_REVIEWER),
        verdicts=[verdict(result=REJECTED), verdict(confidence=0.5, reviewer=TEST_REVIEWER)],
    )

    outcome = combine(job)

    assert outcome["action"] == "return"
    assert outcome["reject"] is None
    assert any(TEST_REVIEWER in reason and "0.5" in reason for reason in outcome["reasons"])
    assert any(REVIEWER in reason and "rechazó" in reason for reason in outcome["reasons"])


def test_rejection_wins_over_manual_review_of_another_reviewer():
    """Row: RECHAZADA and REVISIÓN MANUAL in the same stage, first rejection: it returns."""
    job = make_job(
        reviewers=(REVIEWER, TEST_REVIEWER),
        verdicts=[verdict(result=REJECTED), verdict(result=MANUAL, reviewer=TEST_REVIEWER)],
    )

    outcome = combine(job)

    assert outcome["action"] == "return"
    assert outcome["reject"] is None


def test_rejection_with_an_omission_returns_and_names_the_omission():
    job = make_job(reviewers=(REVIEWER, TEST_REVIEWER), verdicts=[verdict(result=REJECTED)])

    outcome = combine(job)

    assert outcome["action"] == "return"
    assert any(OMITTED_FRAGMENT in reason for reason in outcome["reasons"])


def test_omission_of_the_first_reviewer_does_not_hide_a_later_rejection():
    job = make_job(reviewers=(TEST_REVIEWER, REVIEWER), verdicts=[verdict(result=REJECTED)])

    outcome = combine(job)

    assert outcome["action"] == "return"
    assert outcome["reject"] is None


def test_rejection_with_its_own_low_confidence_still_returns():
    """Row: a stage with any RECHAZADA returns even when its own confidence is below 0.7."""
    job = make_job(verdicts=[verdict(result=REJECTED, confidence=0.5)])

    outcome = combine(job)

    assert outcome["action"] == "return"
    assert outcome["reject"] is None


def test_first_rejection_returns_with_zero_rejections_so_far():
    job = make_job(verdicts=[verdict(result=REJECTED)], rejections=0)

    outcome = combine(job)

    assert outcome["action"] == "return"
    assert outcome["rejections_so_far"] == 0


def test_second_rejection_returns_with_one_rejection_so_far():
    job = make_job(verdicts=[verdict(result=REJECTED)], rejections=1)

    outcome = combine(job)

    assert outcome["action"] == "return"
    assert outcome["rejections_so_far"] == 1


def test_third_rejection_rejects_with_three_rejections():
    """Row: the third rejection since ``rejection_base`` stops the stage and asks a person."""
    job = make_job(verdicts=[verdict(result=REJECTED)], rejections=2)

    outcome = combine(job)

    assert outcome["action"] == "reject"
    assert outcome["reject"]["reason"] == "three_rejections"
    assert outcome["reject"]["detail"] == "etapa 2: three_rejections"
    assert outcome["rejections_so_far"] == 2
    assert any("número 3" in reason for reason in outcome["reasons"])


def test_rejections_count_from_the_rejection_base():
    """Row: 4 rejections with base 3 is only the second since the decision of a person."""
    job = make_job(verdicts=[verdict(result=REJECTED)], rejections=4, base=3)

    outcome = combine(job)

    assert outcome["action"] == "return"
    assert outcome["rejections_so_far"] == 1


def test_third_rejection_since_the_rejection_base_rejects():
    job = make_job(verdicts=[verdict(result=REJECTED)], rejections=5, base=3)

    outcome = combine(job)

    assert outcome["reject"]["reason"] == "three_rejections"
    assert outcome["rejections_so_far"] == 2


def test_more_rejections_than_the_limit_still_reject():
    job = make_job(verdicts=[verdict(result=REJECTED)], rejections=7)

    outcome = combine(job)

    assert outcome["reject"]["reason"] == "three_rejections"


def test_third_rejection_rejects_even_when_another_reviewer_doubts():
    """The reason is three_rejections and the doubt travels in ``reasons``."""
    job = make_job(
        reviewers=(REVIEWER, TEST_REVIEWER),
        verdicts=[verdict(result=REJECTED), verdict(confidence=0.5, reviewer=TEST_REVIEWER)],
        rejections=2,
    )

    outcome = combine(job)

    assert outcome["action"] == "reject"
    assert outcome["reject"]["reason"] == "three_rejections"
    assert any(TEST_REVIEWER in reason for reason in outcome["reasons"])


def test_past_rejections_do_not_block_an_approval():
    job = make_job(verdicts=[verdict()], rejections=2)

    outcome = combine(job)

    assert outcome["action"] == "approve"
    assert outcome["rejections_so_far"] == 2


def test_missing_rejection_base_counts_from_zero():
    """Characterization: a stage without ``rejection_base`` counts every rejection."""
    job = make_job(verdicts=[verdict(result=REJECTED)], rejections=2)
    del job["stages"][0]["rejection_base"]

    outcome = combine(job)

    assert outcome["reject"]["reason"] == "three_rejections"
    assert outcome["rejections_so_far"] == 2


def test_reviewer_after_an_omission_is_still_evaluated():
    """Characterization: an omitted reviewer does not hide the next reviewer's manual review."""
    job = make_job(reviewers=(TEST_REVIEWER, REVIEWER), verdicts=[verdict(result=MANUAL)])

    outcome = combine(job)

    assert outcome["reject"]["reason"] == "manual_review"
    assert len(outcome["reasons"]) == 2


def test_direct_path_approved_uses_null_stage():
    """Direct path: the round has no stage, so ``stage`` is null and nothing is counted."""
    job = make_job(stage=None, verdicts=[verdict(stage=None)])

    outcome = combine(job)

    assert outcome == {
        "id": JOB_ID, "path": "completo", "stage": None, "iteration": 1, "action": "approve",
        "reasons": [], "rejections_so_far": 0, "reject": None,
    }


def test_direct_path_rejection_returns_and_never_counts_rejections():
    """Characterization: without stages there is no counter, so a rejection only returns."""
    job = make_job(stage=None, verdicts=[verdict(result=REJECTED, stage=None)])
    job["stages"] = [{"number": 1, "status": "reviewing", "rejections": 5, "rejection_base": 0}]

    outcome = combine(job)

    assert outcome["action"] == "return"
    assert outcome["stage"] is None
    assert outcome["rejections_so_far"] == 0
    assert outcome["reject"] is None


def test_direct_path_low_confidence_rejects_with_round_detail():
    job = make_job(stage=None, verdicts=[verdict(confidence=0.5, stage=None)])

    outcome = combine(job)

    assert outcome["action"] == "reject"
    assert outcome["reject"]["detail"] == "ronda directa: low_confidence"


def test_outcome_never_uses_the_pause_action_or_key():
    """The run ends as not accepted: ``pause`` is gone from every outcome."""
    doubtful = make_job(verdicts=[verdict(confidence=0.5)])
    third = make_job(verdicts=[verdict(result=REJECTED)], rejections=2)

    outcomes = [combine(doubtful), combine(third), combine(make_job(verdicts=[verdict()]))]

    assert all("pause" not in outcome and outcome["action"] != "pause" for outcome in outcomes)


def test_reject_carries_only_reason_and_detail():
    job = make_job(verdicts=[verdict(confidence=0.5)])

    outcome = combine(job)

    assert set(outcome["reject"]) == {"reason", "detail"}


def test_combine_does_not_mutate_the_job():
    job = make_job(verdicts=[verdict(result=REJECTED)])
    snapshot = json.dumps(job, sort_keys=True)

    combine(job)

    assert json.dumps(job, sort_keys=True) == snapshot


def start_round_in(root, stages=("1", "2"), round_stage="1"):
    stage_options = [option for number in stages for option in ("--stage", "%s|S%s" % (number, number))]
    started = run(root, "job-start", "--id", JOB_ID, "--title", "Demo", "--path", "completo",
                  "--branch", "feature/demo", *stage_options)
    assert started == SUCCESS_EXIT_CODE
    run(root, "review-start", "--id", JOB_ID, "--iteration", "1", "--base-sha", "24257cd",
        "--reviewer", REVIEWER, "--stage", round_stage)


def record(root, stage, result="APROBADA", confidence="0.9"):
    verdict_file = root / ".harness" / "trabajos" / JOB_ID / "veredictos" / ("v%s.md" % stage)
    verdict_file.parent.mkdir(parents=True, exist_ok=True)
    verdict_file.write_text("answer", encoding="utf-8")
    run(root, "verdict", "--id", JOB_ID, "--reviewer", REVIEWER, "--result", result,
        "--confidence", confidence, "--file", str(verdict_file), "--reviewed-sha", "abc1234",
        "--stage", str(stage))


def run_combine(root, *extra):
    """Run ``combine`` and return its exit code; an unknown command counts as a usage failure."""
    try:
        return run(root, "combine", *extra)
    except SystemExit as error:
        return error.code


def test_combine_command_prints_one_json_line_and_leaves_board_untouched(tmp_path, capsys):
    start_round_in(tmp_path)
    record(tmp_path, 1, result="RECHAZADA")
    before = board_path(tmp_path).read_bytes()
    capsys.readouterr()

    exit_code = run_combine(tmp_path, "--id", JOB_ID)

    output = capsys.readouterr().out
    assert exit_code == SUCCESS_EXIT_CODE
    assert len(output.strip().splitlines()) == 1
    outcome = json.loads(output)
    assert outcome["action"] == "return"
    assert set(outcome) == OUTPUT_KEYS
    assert outcome["stage"] == 1
    assert board_path(tmp_path).read_bytes() == before


def test_combine_command_reads_the_single_stage_of_the_round(tmp_path, capsys):
    start_round_in(tmp_path, round_stage="2")
    record(tmp_path, 2)
    capsys.readouterr()

    exit_code = run_combine(tmp_path, "--id", JOB_ID)

    outcome = json.loads(capsys.readouterr().out)
    assert exit_code == SUCCESS_EXIT_CODE
    assert set(outcome) == OUTPUT_KEYS
    assert outcome["stage"] == 2
    assert outcome["action"] == "approve"


def test_combine_command_adds_no_trace_events_and_creates_no_database(tmp_path, capsys):
    start_round_in(tmp_path)
    record(tmp_path, 1)
    traces = tmp_path / ".harness" / "traces.db"
    existed = traces.exists()
    size = traces.stat().st_size if existed else None
    capsys.readouterr()

    exit_code = run_combine(tmp_path, "--id", JOB_ID)

    assert exit_code == SUCCESS_EXIT_CODE
    assert traces.exists() == existed
    assert (traces.stat().st_size if existed else None) == size


def test_combine_without_round_fails_with_message(tmp_path, capsys):
    run(tmp_path, "job-start", "--id", JOB_ID, "--title", "Demo", "--path", "completo", "--branch", "feature/demo")
    before = board_path(tmp_path).read_bytes()
    capsys.readouterr()

    exit_code = run_combine(tmp_path, "--id", JOB_ID)

    captured = capsys.readouterr()
    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert NO_REVIEW_FRAGMENT in captured.err
    assert captured.out == ""
    assert board_path(tmp_path).read_bytes() == before


def test_combine_unknown_job_fails_with_message(tmp_path, capsys):
    run(tmp_path, "job-start", "--id", JOB_ID, "--title", "Demo", "--path", "completo", "--branch", "feature/demo")
    capsys.readouterr()

    exit_code = run_combine(tmp_path, "--id", "other")

    captured = capsys.readouterr()
    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert UNKNOWN_JOB_FRAGMENT in captured.err
