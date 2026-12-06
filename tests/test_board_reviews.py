"""Unit tests for the review round and verdict commands of ``board.py``.

Every test runs ``board.main`` against a temporary project folder and reads
the resulting ``.harness/board.json``. Error cases assert a specific Spanish
message so they cannot pass because of a generic usage error.
"""

import json
import os

import pytest

from board_support import board_path, load, run

INVALID_USAGE_EXIT_CODE = 2
SUCCESS_EXIT_CODE = 0
JOB_ID = "demo"
REVIEWER = "reviewer"
TEST_REVIEWER = "test-reviewer"
BASE_SHA = "24257cd"
REVIEWED_SHA = "abc1234"


def get_job(root):
    return next(job for job in load(root)["jobs"] if job["id"] == JOB_ID)


def start_staged_job(root, path="completo"):
    exit_code = run(
        root, "job-start", "--id", JOB_ID, "--title", "Demo", "--path", path,
        "--branch", "feature/demo", "--stage", "1|First", "--stage", "2|Second",
    )
    assert exit_code == SUCCESS_EXIT_CODE
    return exit_code


def start_round(root, iteration=1, reviewers=(REVIEWER, TEST_REVIEWER), stage=1):
    reviewer_options = [option for name in reviewers for option in ("--reviewer", name)]
    return run(
        root, "review-start", "--id", JOB_ID, "--iteration", str(iteration),
        "--base-sha", BASE_SHA, *reviewer_options, "--stage", str(stage),
    )


def verdict_file(root, name="e1-i1-reviewer.md"):
    path = root / ".harness" / "trabajos" / JOB_ID / "veredictos" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("full reviewer answer", encoding="utf-8")
    return path


def record_verdict(root, *extra, reviewer=REVIEWER, result="APROBADA", confidence="0.9", stage="1"):
    file_path = verdict_file(root, "e1-i1-%s.md" % reviewer)
    options = ["--stage", stage] if stage is not None else []
    return run(
        root, "verdict", "--id", JOB_ID, "--reviewer", reviewer, "--result", result,
        "--confidence", confidence, "--file", str(file_path), "--reviewed-sha", REVIEWED_SHA,
        *options, *extra,
    )


def assert_rejected(root, capsys, before, fragment, exit_code):
    """Check a failed command: code 2, the expected Spanish message and no changes."""
    error = capsys.readouterr().err
    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert fragment in error
    assert board_path(root).read_bytes() == before


def test_review_start_records_round_with_reviewers_and_empty_verdicts(tmp_path):
    start_staged_job(tmp_path)

    exit_code = start_round(tmp_path)

    job = get_job(tmp_path)
    assert exit_code == SUCCESS_EXIT_CODE
    assert job["review"] == {
        "stage": 1, "iteration": 1,
        "expected_reviewers": [REVIEWER, TEST_REVIEWER], "verdicts": [],
    }
    assert job["base_sha"] == BASE_SHA
    assert "current_batch" not in job


def test_review_start_replaces_previous_round(tmp_path):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    record_verdict(tmp_path)

    start_round(tmp_path, iteration=2, reviewers=(REVIEWER,))

    review = get_job(tmp_path)["review"]
    assert review["iteration"] == 2
    assert review["expected_reviewers"] == [REVIEWER]
    assert review["verdicts"] == []


def test_review_start_for_direct_job_leaves_stage_null(tmp_path):
    start_staged_job(tmp_path, path="directo")

    exit_code = run(
        tmp_path, "review-start", "--id", JOB_ID, "--iteration", "1", "--base-sha", BASE_SHA,
        "--reviewer", REVIEWER,
    )

    review = get_job(tmp_path)["review"]
    assert exit_code == SUCCESS_EXIT_CODE
    assert review["stage"] is None
    assert set(review) == {"stage", "iteration", "expected_reviewers", "verdicts"}
    assert "current_batch" not in get_job(tmp_path)


def test_verdict_path_prints_stage_file_and_creates_folder(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(
        tmp_path, "verdict-path", "--id", JOB_ID, "--iteration", "1", "--reviewer", REVIEWER,
        "--stage", "2",
    )

    folder = tmp_path / ".harness" / "trabajos" / JOB_ID / "veredictos"
    assert exit_code == SUCCESS_EXIT_CODE
    assert capsys.readouterr().out.strip() == str(folder / "e2-i1-reviewer.md")
    assert folder.is_dir()
    assert board_path(tmp_path).read_bytes() == before


def test_verdict_path_without_stage_uses_direct_name(tmp_path, capsys):
    start_staged_job(tmp_path, path="directo")

    run(tmp_path, "verdict-path", "--id", JOB_ID, "--iteration", "3", "--reviewer", TEST_REVIEWER)

    printed = capsys.readouterr().out.strip()
    assert printed.endswith("veredictos/directo-i3-test-reviewer.md")


def test_verdict_path_with_unknown_job_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(tmp_path, "verdict-path", "--id", "other", "--iteration", "1", "--reviewer", REVIEWER)

    assert_rejected(tmp_path, capsys, before, "No existe el trabajo", exit_code)


def test_verdict_path_with_reviewer_name_that_escapes_the_folder_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(tmp_path, "verdict-path", "--id", JOB_ID, "--iteration", "1", "--reviewer", "../evil")

    assert_rejected(tmp_path, capsys, before, "revisor", exit_code)


def test_verdict_records_entry_with_relative_file_and_reviewed_sha(tmp_path):
    start_staged_job(tmp_path)
    start_round(tmp_path)

    exit_code = record_verdict(tmp_path)

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["review"]["verdicts"] == [
        {"reviewer": REVIEWER, "stage": 1, "result": "APROBADA", "confidence": 0.9,
         "file": "trabajos/demo/veredictos/e1-i1-reviewer.md", "reviewed_sha": REVIEWED_SHA},
    ]


def test_verdict_accepts_manual_review_result_as_is(tmp_path):
    start_staged_job(tmp_path)
    start_round(tmp_path)

    exit_code = record_verdict(tmp_path, result="REVISIÓN MANUAL")

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["review"]["verdicts"][0]["result"] == "REVISIÓN MANUAL"


def test_verdict_for_direct_job_stores_null_stage(tmp_path):
    start_staged_job(tmp_path, path="directo")
    run(
        tmp_path, "review-start", "--id", JOB_ID, "--iteration", "1", "--base-sha", BASE_SHA,
        "--reviewer", REVIEWER,
    )

    exit_code = record_verdict(tmp_path, stage=None)

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["review"]["verdicts"][0]["stage"] is None


@pytest.mark.parametrize(
    "result,confidence,fragment",
    [
        ("APPROVED", "0.9", "resultado"),
        ("aprobada", "0.9", "resultado"),
        ("APROBADA", "1.5", "confianza"),
        ("APROBADA", "-0.1", "confianza"),
        ("APROBADA", "alta", "confianza"),
        ("APROBADA", "nan", "confianza"),
    ],
)
def test_verdict_with_invalid_result_or_confidence_fails_and_keeps_board(
    tmp_path, capsys, result, confidence, fragment
):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = record_verdict(tmp_path, result=result, confidence=confidence)

    assert_rejected(tmp_path, capsys, before, fragment, exit_code)


def test_verdict_accepts_confidence_limits(tmp_path):
    start_staged_job(tmp_path)
    start_round(tmp_path)

    low = record_verdict(tmp_path, confidence="0", stage="1")
    high = record_verdict(tmp_path, confidence="1", stage="1")

    assert (low, high) == (SUCCESS_EXIT_CODE, SUCCESS_EXIT_CODE)


def test_verdict_from_reviewer_not_expected_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    start_round(tmp_path, reviewers=(REVIEWER,))
    before = board_path(tmp_path).read_bytes()

    exit_code = record_verdict(tmp_path, reviewer=TEST_REVIEWER)

    assert_rejected(tmp_path, capsys, before, "no está entre los revisores", exit_code)


def test_verdict_without_review_start_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = record_verdict(tmp_path)

    assert_rejected(tmp_path, capsys, before, "ronda de revisión", exit_code)


def test_verdict_for_stage_outside_the_round_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = record_verdict(tmp_path, stage="9")

    assert_rejected(tmp_path, capsys, before, "no forma parte de la ronda", exit_code)


def test_repeated_verdict_for_same_reviewer_and_stage_replaces_previous(tmp_path):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    record_verdict(tmp_path, result="RECHAZADA", confidence="0.8")

    record_verdict(tmp_path, result="APROBADA", confidence="0.95")

    verdicts = get_job(tmp_path)["review"]["verdicts"]
    assert len(verdicts) == 1
    assert (verdicts[0]["result"], verdicts[0]["confidence"]) == ("APROBADA", 0.95)


def test_verdicts_for_other_reviewer_are_kept(tmp_path):
    start_staged_job(tmp_path)
    start_round(tmp_path)

    record_verdict(tmp_path, stage="1")
    record_verdict(tmp_path, reviewer=TEST_REVIEWER, stage="1")

    assert len(get_job(tmp_path)["review"]["verdicts"]) == 2


def test_verdict_with_missing_file_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(
        tmp_path, "verdict", "--id", JOB_ID, "--reviewer", REVIEWER, "--result", "APROBADA",
        "--confidence", "0.9", "--file", "trabajos/demo/veredictos/missing.md",
        "--reviewed-sha", REVIEWED_SHA, "--stage", "1",
    )

    assert_rejected(tmp_path, capsys, before, "No existe el archivo de veredicto", exit_code)


def test_verdict_with_file_outside_harness_folder_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text("x", encoding="utf-8")
    before = board_path(tmp_path).read_bytes()

    exit_code = run(
        tmp_path, "verdict", "--id", JOB_ID, "--reviewer", REVIEWER, "--result", "APROBADA",
        "--confidence", "0.9", "--file", str(outside), "--reviewed-sha", REVIEWED_SHA, "--stage", "1",
    )

    assert_rejected(tmp_path, capsys, before, "No existe el archivo de veredicto", exit_code)


def test_verdict_with_a_symlink_to_a_file_outside_the_verdicts_folder_fails(tmp_path, capsys):
    root = tmp_path.resolve()
    start_staged_job(root)
    start_round(root)
    outside = root / "outside.md"
    outside.write_text("x", encoding="utf-8")
    link = root / ".harness" / "trabajos" / JOB_ID / "veredictos" / "link.md"
    link.parent.mkdir(parents=True)
    os.symlink(outside, link)
    before = board_path(root).read_bytes()

    exit_code = run(
        root, "verdict", "--id", JOB_ID, "--reviewer", REVIEWER, "--result", "APROBADA",
        "--confidence", "0.9", "--file", str(link), "--reviewed-sha", REVIEWED_SHA, "--stage", "1",
    )

    assert_rejected(root, capsys, before, "No existe el archivo de veredicto", exit_code)


OTHER_JOB_ID = "other"


def verdict_with_file(root, file_option):
    return run(
        root, "verdict", "--id", JOB_ID, "--reviewer", REVIEWER, "--result", "APROBADA",
        "--confidence", "0.9", "--file", file_option, "--reviewed-sha", REVIEWED_SHA, "--stage", "1",
    )


def harness_file(root, relative):
    path = root / ".harness" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("content", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "relative",
    ["board.json", "trabajos/demo/notas/nota.md", "trabajos/other/veredictos/e1-i1-reviewer.md", "index.html"],
)
def test_verdict_rejects_a_file_inside_harness_but_outside_the_verdicts_folder_of_the_job(
    tmp_path, capsys, relative
):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    harness_file(tmp_path, relative)
    before = board_path(tmp_path).read_bytes()

    exit_code = verdict_with_file(tmp_path, relative)

    assert_rejected(tmp_path, capsys, before, "No existe el archivo de veredicto", exit_code)


def test_verdict_rejects_an_absolute_path_to_the_board_file(tmp_path, capsys):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = verdict_with_file(tmp_path, str(board_path(tmp_path)))

    assert_rejected(tmp_path, capsys, before, "No existe el archivo de veredicto", exit_code)


def test_verdict_rejects_a_link_in_the_verdicts_folder_that_points_inside_harness_but_outside_it(
    tmp_path, capsys
):
    root = tmp_path.resolve()
    start_staged_job(root)
    start_round(root)
    link = root / ".harness" / "trabajos" / JOB_ID / "veredictos" / "link.md"
    link.parent.mkdir(parents=True)
    os.symlink(board_path(root), link)
    before = board_path(root).read_bytes()

    exit_code = verdict_with_file(root, str(link))

    assert_rejected(root, capsys, before, "No existe el archivo de veredicto", exit_code)


def test_verdict_accepts_a_file_when_the_project_root_is_reached_through_a_symlink(tmp_path):
    real_root = tmp_path.resolve() / "real"
    real_root.mkdir()
    linked_root = tmp_path.resolve() / "linked"
    os.symlink(real_root, linked_root)
    start_staged_job(linked_root)
    start_round(linked_root)
    answer = harness_file(linked_root, "trabajos/demo/veredictos/answer.md")

    exit_code = verdict_with_file(linked_root, str(answer))

    stored = get_job(linked_root)["review"]["verdicts"][0]["file"]
    assert exit_code == SUCCESS_EXIT_CODE
    assert stored == "trabajos/demo/veredictos/answer.md"


def test_verdict_names_the_verdicts_folder_of_the_job_in_the_error(tmp_path, capsys):
    start_staged_job(tmp_path)
    start_round(tmp_path)

    verdict_with_file(tmp_path, "board.json")

    folder = tmp_path / ".harness" / "trabajos" / JOB_ID / "veredictos"
    assert str(folder) in capsys.readouterr().err


def test_verdict_stores_the_path_relative_to_harness_for_a_file_in_a_subfolder_of_the_verdicts_folder(tmp_path):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    nested = harness_file(tmp_path, "trabajos/demo/veredictos/round1/answer.md")

    exit_code = verdict_with_file(tmp_path, str(nested))

    stored = get_job(tmp_path)["review"]["verdicts"][0]["file"]
    assert exit_code == SUCCESS_EXIT_CODE
    assert stored == "trabajos/demo/veredictos/round1/answer.md"


def test_verdict_accepts_a_path_relative_to_the_harness_folder_and_stores_it_unchanged(tmp_path):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    harness_file(tmp_path, "trabajos/demo/veredictos/answer.md")

    exit_code = verdict_with_file(tmp_path, "trabajos/demo/veredictos/answer.md")

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["review"]["verdicts"][0]["file"] == "trabajos/demo/veredictos/answer.md"


def start_direct_job(root):
    return run(
        root, "job-start", "--id", JOB_ID, "--title", "Demo", "--path", "directo", "--branch", "feature/demo",
    )


def start_direct_round(root, reviewers=(REVIEWER,)):
    reviewer_options = [option for name in reviewers for option in ("--reviewer", name)]
    return run(
        root, "review-start", "--id", JOB_ID, "--iteration", "1", "--base-sha", BASE_SHA, *reviewer_options,
    )


def test_direct_job_without_a_round_stays_in_planning(tmp_path):
    start_direct_job(tmp_path)

    assert get_job(tmp_path)["phase"] == "planning"


def test_direct_job_with_an_open_round_is_reviewing(tmp_path):
    start_direct_job(tmp_path)

    exit_code = start_direct_round(tmp_path)

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["phase"] == "reviewing"


def test_direct_job_stays_reviewing_while_an_expected_reviewer_has_no_verdict(tmp_path):
    start_direct_job(tmp_path)
    start_direct_round(tmp_path, reviewers=(REVIEWER, TEST_REVIEWER))

    record_verdict(tmp_path, stage=None)

    job = get_job(tmp_path)
    assert len(job["review"]["verdicts"]) == 1
    assert job["phase"] == "reviewing"


def test_direct_job_leaves_reviewing_when_every_expected_reviewer_has_a_verdict(tmp_path):
    start_direct_job(tmp_path)
    start_direct_round(tmp_path, reviewers=(REVIEWER, TEST_REVIEWER))

    record_verdict(tmp_path, stage=None)
    record_verdict(tmp_path, reviewer=TEST_REVIEWER, stage=None)

    assert get_job(tmp_path)["phase"] == "implementing"


def test_direct_job_is_reviewing_again_when_a_new_round_starts(tmp_path):
    start_direct_job(tmp_path)
    start_direct_round(tmp_path)
    record_verdict(tmp_path, stage=None, result="RECHAZADA")

    start_direct_round(tmp_path)

    assert get_job(tmp_path)["phase"] == "reviewing"


@pytest.mark.parametrize(
    "result, expected_phase", [("approved", "done"), ("stopped", "stopped"), ("escalated", "stopped")]
)
def test_direct_job_with_an_open_round_and_a_close_result_takes_the_closed_phase(tmp_path, result, expected_phase):
    start_direct_job(tmp_path)
    start_direct_round(tmp_path)

    run(tmp_path, "close", "--id", JOB_ID, "--result", result)

    assert get_job(tmp_path)["phase"] == expected_phase


def test_staged_job_phase_does_not_depend_on_the_open_round(tmp_path):
    start_staged_job(tmp_path)

    start_round(tmp_path)

    assert get_job(tmp_path)["phase"] == "implementing"


def test_review_start_without_stage_fails_on_a_complete_job(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(
        tmp_path, "review-start", "--id", JOB_ID, "--iteration", "1", "--base-sha", BASE_SHA,
        "--reviewer", REVIEWER,
    )

    assert_rejected(tmp_path, capsys, before, "requiere --stage", exit_code)


def test_review_start_with_stage_fails_on_a_direct_job(tmp_path, capsys):
    start_staged_job(tmp_path, path="directo")
    before = board_path(tmp_path).read_bytes()

    exit_code = start_round(tmp_path)

    assert_rejected(tmp_path, capsys, before, "no usa --stage", exit_code)


def test_review_start_with_two_stages_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(
        tmp_path, "review-start", "--id", JOB_ID, "--iteration", "1", "--base-sha", BASE_SHA,
        "--reviewer", REVIEWER, "--stage", "1", "--stage", "2",
    )

    assert_rejected(tmp_path, capsys, before, "una sola etapa", exit_code)


@pytest.mark.parametrize("old_option", [("--batch", "1"), ("--scope", "reviewer=1")])
def test_review_start_rejects_the_removed_options(tmp_path, capsys, old_option):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(
        tmp_path, "review-start", "--id", JOB_ID, "--iteration", "1", "--base-sha", BASE_SHA,
        "--reviewer", REVIEWER, "--stage", "1", *old_option,
    )

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert board_path(tmp_path).read_bytes() == before


def test_review_start_with_unknown_stage_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = start_round(tmp_path, stage=9)

    assert_rejected(tmp_path, capsys, before, "no tiene la etapa 9", exit_code)


def test_verdict_for_a_stage_other_than_the_round_stage_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    start_round(tmp_path, stage=2)
    before = board_path(tmp_path).read_bytes()

    exit_code = record_verdict(tmp_path, stage="1")

    assert_rejected(tmp_path, capsys, before, "no forma parte de la ronda", exit_code)


def test_verdict_for_the_round_stage_is_recorded(tmp_path):
    start_staged_job(tmp_path)
    start_round(tmp_path, stage=2)

    exit_code = record_verdict(tmp_path, stage="2")

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["review"]["verdicts"][0]["stage"] == 2


LEGACY_STAGES = [
    {"number": 1, "name": "First", "batch": 1, "status": "approved", "rejections": 0,
     "rejection_base": 0, "approved_by": None},
    {"number": 2, "name": "Second", "batch": 1, "status": "reviewing", "rejections": 1,
     "rejection_base": 0, "approved_by": None},
]


def write_legacy_board(root, review, pause=None):
    """Write a version 1 ``board.json`` with batch keys and the given review round."""
    job = {
        "id": JOB_ID, "title": "Demo", "path": "completo", "branch": "feature/demo", "plan": None,
        "phase": "reviewing", "base_sha": BASE_SHA, "current_batch": 1,
        "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z", "result": None,
        "stages": [dict(stage) for stage in LEGACY_STAGES], "review": review, "pause": pause, "notes": [],
    }
    board = {"schema_version": 1, "updated_at": "2026-01-01T00:00:00Z", "jobs": [job]}
    path = board_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(board), encoding="utf-8")


def touch_board(root):
    """Run a subcommand that writes ``board.json`` without changing the round."""
    return run(root, "stage-set", "--id", JOB_ID, "--stage", "1", "--status", "approved")


def test_version_one_round_of_one_stage_is_normalized_on_write(tmp_path):
    review = {"batch": 1, "iteration": 2, "stages": [2], "scopes": {REVIEWER: [2]},
              "expected_reviewers": [REVIEWER], "verdicts": []}
    write_legacy_board(tmp_path, review)

    exit_code = touch_board(tmp_path)

    board = load(tmp_path)
    job = get_job(tmp_path)
    assert exit_code == SUCCESS_EXIT_CODE
    assert board["schema_version"] == 3
    assert job["review"] == {"stage": 2, "iteration": 2, "expected_reviewers": [REVIEWER], "verdicts": []}
    assert "current_batch" not in job
    assert all("batch" not in stage for stage in job["stages"])
    assert (job["id"], job["base_sha"], job["branch"], job["created_at"]) == (
        JOB_ID, BASE_SHA, "feature/demo", "2026-01-01T00:00:00Z")


def test_version_one_round_of_several_stages_is_discarded(tmp_path, capsys):
    review = {"batch": 1, "iteration": 1, "stages": [1, 2],
              "expected_reviewers": [REVIEWER], "verdicts": []}
    write_legacy_board(tmp_path, review)

    touch_board(tmp_path)
    exit_code = record_verdict(tmp_path, stage="1")

    assert get_job(tmp_path)["review"] is None
    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "ronda de revisión" in capsys.readouterr().err


def test_version_one_direct_round_keeps_a_null_stage(tmp_path):
    review = {"batch": None, "iteration": 1, "stages": None,
              "expected_reviewers": [REVIEWER], "verdicts": []}
    write_legacy_board(tmp_path, review)

    touch_board(tmp_path)

    review = get_job(tmp_path)["review"]
    assert review["stage"] is None
    assert set(review) == {"stage", "iteration", "expected_reviewers", "verdicts"}


def test_version_one_pause_is_dropped_on_write(tmp_path):
    pause = {"reason": "low_confidence", "stages": [2], "since": "2026-01-01T00:00:00Z", "detail": "x"}
    write_legacy_board(tmp_path, None, pause=pause)

    touch_board(tmp_path)

    job = get_job(tmp_path)
    assert "pause" not in job
    assert "notes" not in job
    assert all("rejection_base" not in stage and "approved_by" not in stage for stage in job["stages"])


def test_a_new_board_is_written_with_schema_version_three(tmp_path):
    start_staged_job(tmp_path)

    assert load(tmp_path)["schema_version"] == 3


def write_version_two_board(root, jobs):
    """Write a version 2 ``board.json`` whose jobs still carry pauses, notes and approvers."""
    board = {"schema_version": 2, "updated_at": "2026-01-01T00:00:00Z", "jobs": jobs}
    path = board_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(board), encoding="utf-8")


def version_two_job(job_id, statuses, pause):
    """Build a version 2 job with one stage per status, carrying every field removed in version 3."""
    stages = [
        {"number": number, "name": "Stage %d" % number, "status": status, "rejections": 2,
         "rejection_base": 1, "approved_by": "human" if status == "approved" else None}
        for number, status in enumerate(statuses, start=1)
    ]
    return {
        "id": job_id, "title": "Demo", "path": "completo", "branch": "feature/demo", "plan": None,
        "phase": "waiting_human" if pause else "implementing", "base_sha": BASE_SHA,
        "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z", "result": None,
        "stages": stages, "review": None, "pause": pause, "notes": ["trabajos/%s/notas/n.md" % job_id],
    }


PAUSE = {"reason": "low_confidence", "stages": [2], "since": "2026-01-01T00:00:00Z", "detail": "x"}


def test_version_two_board_with_a_pause_is_loaded_and_rewritten_as_version_three(tmp_path):
    write_version_two_board(tmp_path, [version_two_job(JOB_ID, ["pending", "waiting_human"], PAUSE)])

    exit_code = run(tmp_path, "stage-set", "--id", JOB_ID, "--stage", "1", "--status", "implementing")

    job = get_job(tmp_path)
    assert exit_code == SUCCESS_EXIT_CODE
    assert load(tmp_path)["schema_version"] == 3
    assert "pause" not in job
    assert "notes" not in job
    assert [stage["status"] for stage in job["stages"]] == ["implementing", "returned"]
    assert all(set(stage) == {"number", "name", "status", "rejections"} for stage in job["stages"])
    assert [stage["rejections"] for stage in job["stages"]] == [2, 2]
    assert job["phase"] == "implementing"


def test_version_two_job_that_was_not_touched_gets_a_phase_without_waiting_human(tmp_path):
    other = version_two_job("other", ["approved", "waiting_human"], PAUSE)
    write_version_two_board(tmp_path, [version_two_job(JOB_ID, ["pending"], None), other])

    run(tmp_path, "stage-set", "--id", JOB_ID, "--stage", "1", "--status", "implementing")

    job = next(job for job in load(tmp_path)["jobs"] if job["id"] == "other")
    assert [stage["status"] for stage in job["stages"]] == ["approved", "returned"]
    assert job["phase"] == "implementing"


@pytest.mark.parametrize(
    ("pause", "stored_phase"),
    [(PAUSE, "waiting_human"), (None, "waiting_human"), (PAUSE, "reviewing")],
    ids=["pause-and-phase", "phase-only", "pause-only"],
)
def test_version_two_job_with_a_stale_pause_or_phase_but_no_waiting_stage_is_rederived(
    tmp_path, pause, stored_phase
):
    stale = version_two_job("other", ["approved", "pending"], pause)
    stale["phase"] = stored_phase
    write_version_two_board(tmp_path, [version_two_job(JOB_ID, ["pending"], None), stale])

    run(tmp_path, "stage-set", "--id", JOB_ID, "--stage", "1", "--status", "implementing")

    job = next(job for job in load(tmp_path)["jobs"] if job["id"] == "other")
    assert "pause" not in job
    assert [stage["status"] for stage in job["stages"]] == ["approved", "pending"]
    assert job["phase"] == "implementing"


def test_version_two_direct_job_with_a_pause_loses_it_and_keeps_its_round(tmp_path):
    review = {"stage": None, "iteration": 1, "expected_reviewers": [REVIEWER], "verdicts": []}
    pause = {"reason": "decision", "stages": [], "since": "2026-01-01T00:00:00Z", "detail": "x"}
    job = version_two_job(JOB_ID, [], pause)
    job["path"] = "directo"
    job["review"] = review
    write_version_two_board(tmp_path, [job])

    run(tmp_path, "close", "--id", JOB_ID, "--result", "stopped")

    stored = get_job(tmp_path)
    assert "pause" not in stored
    assert stored["review"] == review
    assert stored["phase"] == "stopped"


def test_verdict_path_without_stage_fails_on_a_complete_job(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(tmp_path, "verdict-path", "--id", JOB_ID, "--iteration", "1", "--reviewer", REVIEWER)

    assert_rejected(tmp_path, capsys, before, "requiere --stage", exit_code)
    assert not (tmp_path / ".harness" / "trabajos" / JOB_ID / "veredictos").exists()


def test_verdict_path_with_stage_fails_on_a_direct_job(tmp_path, capsys):
    start_staged_job(tmp_path, path="directo")
    before = board_path(tmp_path).read_bytes()

    exit_code = run(
        tmp_path, "verdict-path", "--id", JOB_ID, "--iteration", "1", "--reviewer", REVIEWER, "--stage", "2"
    )

    assert_rejected(tmp_path, capsys, before, "no usa --stage", exit_code)


def test_verdict_path_with_unknown_stage_fails(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(
        tmp_path, "verdict-path", "--id", JOB_ID, "--iteration", "1", "--reviewer", REVIEWER, "--stage", "9"
    )

    assert_rejected(tmp_path, capsys, before, "no tiene la etapa 9", exit_code)


def test_verdict_without_stage_on_a_complete_round_asks_for_the_stage(tmp_path, capsys):
    start_staged_job(tmp_path)
    start_round(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = record_verdict(tmp_path, stage=None)

    assert_rejected(tmp_path, capsys, before, "requiere --stage", exit_code)


def test_version_one_round_with_an_invalid_stage_list_is_an_unreadable_board(tmp_path, capsys):
    review = {"batch": 1, "iteration": 1, "stages": "1",
              "expected_reviewers": [REVIEWER], "verdicts": []}
    write_legacy_board(tmp_path, review)
    before = board_path(tmp_path).read_bytes()

    exit_code = touch_board(tmp_path)

    assert_rejected(tmp_path, capsys, before, "No se pudo leer", exit_code)


def test_version_one_round_of_one_stage_keeps_its_verdicts(tmp_path):
    answer = {"reviewer": REVIEWER, "stage": 2, "result": "APROBADA", "confidence": 0.9,
              "file": "trabajos/demo/veredictos/t1-i1-reviewer.md", "reviewed_sha": REVIEWED_SHA}
    review = {"batch": 1, "iteration": 1, "stages": [2],
              "expected_reviewers": [REVIEWER], "verdicts": [answer]}
    write_legacy_board(tmp_path, review)

    touch_board(tmp_path)

    assert get_job(tmp_path)["review"]["verdicts"] == [answer]
