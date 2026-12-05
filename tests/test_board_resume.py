"""Unit tests for the ``note-path`` and ``resume`` commands of ``board.py``.

``resume`` is the only place where a person's decision changes which stages count
as approved, so every test checks the exact stored state, and every error case
asserts the exit code, a fragment of the Spanish message and that ``board.json``
stays identical byte for byte. The clock is injected through ``board.current_time``.
"""

import json
import os
from datetime import datetime, timezone

import pytest

import board
from board_support import board_path, load, run

INVALID_USAGE_EXIT_CODE = 2
SUCCESS_EXIT_CODE = 0
JOB_ID = "demo"
OTHER_JOB_ID = "other"
FIXED_TIME = datetime(2026, 11, 29, 15, 4, 5, tzinfo=timezone.utc)
LATER_TIME = datetime(2026, 11, 29, 15, 4, 6, tzinfo=timezone.utc)
FIXED_NOTE_NAME = "nota-20261129T150405Z.md"
LATER_NOTE_NAME = "nota-20261129T150406Z.md"
NOTE_TEXT = "Corrija el nombre de la función y vuelva a probar."
PAUSE_REASONS = ["manual_review", "low_confidence", "three_rejections", "decision"]


def get_job(root, job_id=JOB_ID):
    return next(job for job in load(root)["jobs"] if job["id"] == job_id)


def get_stage(root, number):
    return next(stage for stage in get_job(root)["stages"] if stage["number"] == number)


def stage_statuses(root):
    return [stage["status"] for stage in get_job(root)["stages"]]


def start_job(root, job_id=JOB_ID, stage_count=3):
    stages = [
        option for number in range(1, stage_count + 1) for option in ("--stage", "%d|Stage %d" % (number, number))
    ]
    exit_code = run(
        root, "job-start", "--id", job_id, "--title", "Demo", "--path", "completo",
        "--branch", "feature/demo", *stages,
    )
    assert exit_code == 0
    return exit_code


def set_stage(root, number, status, job_id=JOB_ID):
    return run(root, "stage-set", "--id", job_id, "--stage", str(number), "--status", status)


def reject_stage(root, number, times, job_id=JOB_ID):
    """Move a stage through ``times`` review rounds that end returned, leaving it in review."""
    for _ in range(times):
        set_stage(root, number, "reviewing", job_id)
        set_stage(root, number, "returned", job_id)
    set_stage(root, number, "reviewing", job_id)


def pause(root, reason, *stages, job_id=JOB_ID):
    stage_options = [option for number in stages for option in ("--stage", str(number))]
    return run(root, "pause", "--id", job_id, "--reason", reason, "--detail", "Detalle", *stage_options)


def notes_dir(root, job_id=JOB_ID):
    return root / ".harness" / "trabajos" / job_id / "notas"


def write_note(root, name="nota.md", job_id=JOB_ID):
    path = notes_dir(root, job_id) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(NOTE_TEXT, encoding="utf-8")
    return path


def resume(root, decision, *extra, job_id=JOB_ID):
    return run(root, "resume", "--id", job_id, "--decision", decision, *extra)


def paused_board(root, reason="low_confidence", stages=(2,)):
    start_job(root)
    pause(root, reason, *stages)


def assert_rejected(root, capsys, before, fragment, exit_code):
    """Check a failed command: code 2, the expected Spanish message and no changes."""
    error = capsys.readouterr().err
    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert fragment in error
    assert board_path(root).read_bytes() == before


@pytest.mark.parametrize("reason", PAUSE_REASONS)
def test_approve_marks_the_paused_stage_approved_by_a_human_and_clears_the_pause(tmp_path, reason):
    paused_board(tmp_path, reason)

    exit_code = resume(tmp_path, "approve")

    job = get_job(tmp_path)
    stage = get_stage(tmp_path, 2)
    assert exit_code == SUCCESS_EXIT_CODE
    assert stage["status"] == "approved"
    assert stage["approved_by"] == "human"
    assert job["pause"] is None
    assert job["phase"] == "implementing"


def test_approve_derives_the_phase_from_the_other_stages(tmp_path):
    start_job(tmp_path, stage_count=2)
    set_stage(tmp_path, 1, "approved")
    pause(tmp_path, "low_confidence", 2)

    resume(tmp_path, "approve")

    assert stage_statuses(tmp_path) == ["approved", "approved"]
    assert get_job(tmp_path)["phase"] == "reviewing"


def test_approve_only_touches_the_stages_listed_in_the_pause(tmp_path):
    start_job(tmp_path)
    set_stage(tmp_path, 1, "reviewing")
    pause(tmp_path, "manual_review", 2)

    resume(tmp_path, "approve")

    assert stage_statuses(tmp_path) == ["reviewing", "approved", "pending"]
    assert get_stage(tmp_path, 1)["approved_by"] is None
    assert get_stage(tmp_path, 3)["approved_by"] is None


def test_approve_covers_the_stage_listed_in_the_pause(tmp_path):
    start_job(tmp_path)
    pause(tmp_path, "manual_review", 3)

    resume(tmp_path, "approve")

    assert stage_statuses(tmp_path) == ["pending", "pending", "approved"]
    assert [stage["approved_by"] for stage in get_job(tmp_path)["stages"]] == [None, None, "human"]


def test_approve_without_stages_in_the_pause_only_clears_it(tmp_path):
    start_job(tmp_path)
    pause(tmp_path, "decision")

    exit_code = resume(tmp_path, "approve")

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["pause"] is None
    assert stage_statuses(tmp_path) == ["pending", "pending", "pending"]


def test_approve_does_not_add_notes(tmp_path):
    paused_board(tmp_path)
    note = write_note(tmp_path)

    exit_code = resume(tmp_path, "approve")

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["notes"] == []
    assert note.read_text(encoding="utf-8") == NOTE_TEXT


def test_approve_keeps_the_rejection_counters(tmp_path):
    start_job(tmp_path)
    reject_stage(tmp_path, 2, 3)
    pause(tmp_path, "three_rejections", 2)

    exit_code = resume(tmp_path, "approve")

    stage = get_stage(tmp_path, 2)
    assert exit_code == SUCCESS_EXIT_CODE
    assert stage["status"] == "approved"
    assert stage["rejections"] == 3
    assert stage["rejection_base"] == 0


def test_return_marks_the_stage_returned_and_records_the_note_and_the_rejection_base(tmp_path):
    start_job(tmp_path)
    reject_stage(tmp_path, 2, 2)
    pause(tmp_path, "low_confidence", 2)
    note = write_note(tmp_path)

    exit_code = resume(tmp_path, "return", "--note-file", str(note))

    job = get_job(tmp_path)
    stage = get_stage(tmp_path, 2)
    assert exit_code == SUCCESS_EXIT_CODE
    assert stage["status"] == "returned"
    assert stage["rejections"] == 2
    assert stage["rejection_base"] == 2
    assert stage["approved_by"] is None
    assert job["notes"] == ["trabajos/demo/notas/nota.md"]
    assert job["pause"] is None
    assert job["phase"] == "implementing"


@pytest.mark.parametrize("reason", PAUSE_REASONS)
def test_return_works_for_every_pause_reason(tmp_path, reason):
    paused_board(tmp_path, reason)
    note = write_note(tmp_path)

    exit_code = resume(tmp_path, "return", "--note-file", str(note))

    assert exit_code == SUCCESS_EXIT_CODE
    assert stage_statuses(tmp_path) == ["pending", "returned", "pending"]


def test_return_sets_the_rejection_base_of_the_listed_stage_to_its_own_rejections(tmp_path):
    start_job(tmp_path)
    reject_stage(tmp_path, 1, 1)
    reject_stage(tmp_path, 2, 3)
    pause(tmp_path, "three_rejections", 2)
    note = write_note(tmp_path)

    resume(tmp_path, "return", "--note-file", str(note))

    assert [(stage["rejections"], stage["rejection_base"]) for stage in get_job(tmp_path)["stages"]] == [
        (1, 0), (3, 3), (0, 0),
    ]
    assert stage_statuses(tmp_path) == ["reviewing", "returned", "pending"]


def test_return_only_touches_the_stages_listed_in_the_pause(tmp_path):
    start_job(tmp_path)
    reject_stage(tmp_path, 1, 1)
    pause(tmp_path, "manual_review", 2)
    note = write_note(tmp_path)

    resume(tmp_path, "return", "--note-file", str(note))

    first = get_stage(tmp_path, 1)
    assert stage_statuses(tmp_path) == ["reviewing", "returned", "pending"]
    assert (first["rejections"], first["rejection_base"]) == (1, 0)


def test_return_accepts_a_note_path_relative_to_the_harness_folder(tmp_path):
    paused_board(tmp_path)
    write_note(tmp_path)

    exit_code = resume(tmp_path, "return", "--note-file", "trabajos/demo/notas/nota.md")

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["notes"] == ["trabajos/demo/notas/nota.md"]


def test_return_appends_to_the_notes_of_earlier_decisions(tmp_path):
    paused_board(tmp_path)
    first_note = write_note(tmp_path, "first.md")
    resume(tmp_path, "return", "--note-file", str(first_note))
    set_stage(tmp_path, 2, "reviewing")
    pause(tmp_path, "decision", 2)
    second_note = write_note(tmp_path, "second.md")

    resume(tmp_path, "return", "--note-file", str(second_note))

    assert get_job(tmp_path)["notes"] == ["trabajos/demo/notas/first.md", "trabajos/demo/notas/second.md"]


def test_a_resumed_job_can_be_paused_again(tmp_path):
    paused_board(tmp_path)
    resume_code = resume(tmp_path, "approve")

    exit_code = pause(tmp_path, "decision", 3)

    assert resume_code == SUCCESS_EXIT_CODE
    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["pause"]["stages"] == [3]


def test_return_without_a_note_file_fails_and_changes_nothing(tmp_path, capsys):
    paused_board(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "return")

    assert_rejected(tmp_path, capsys, before, "--note-file", exit_code)


def test_return_with_a_missing_note_file_fails_and_changes_nothing(tmp_path, capsys):
    paused_board(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "return", "--note-file", str(notes_dir(tmp_path) / "nope.md"))

    assert_rejected(tmp_path, capsys, before, "No existe el archivo de nota", exit_code)


def test_return_with_a_folder_instead_of_a_note_file_fails(tmp_path, capsys):
    paused_board(tmp_path)
    (notes_dir(tmp_path) / "folder").mkdir(parents=True)
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "return", "--note-file", str(notes_dir(tmp_path) / "folder"))

    assert_rejected(tmp_path, capsys, before, "No existe el archivo de nota", exit_code)


def test_return_rejects_the_notes_folder_itself(tmp_path, capsys):
    paused_board(tmp_path)
    notes_dir(tmp_path).mkdir(parents=True)
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "return", "--note-file", str(notes_dir(tmp_path)))

    assert_rejected(tmp_path, capsys, before, "No existe el archivo de nota", exit_code)


@pytest.mark.parametrize(
    "location",
    [
        "trabajos/demo/veredictos/note.md",
        "trabajos/demo/notas-extra/note.md",
        "trabajos/demo/note.md",
        "trabajos/other/notas/note.md",
        "trabajos/demo/notas/../veredictos/note.md",
        "note.md",
    ],
)
def test_return_rejects_a_note_file_outside_the_notes_folder_of_the_job(tmp_path, capsys, location):
    paused_board(tmp_path)
    target = tmp_path / ".harness" / location
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(NOTE_TEXT, encoding="utf-8")
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "return", "--note-file", location)

    assert_rejected(tmp_path, capsys, before, "No existe el archivo de nota", exit_code)


def test_return_rejects_a_note_file_outside_the_harness_folder(tmp_path, capsys):
    paused_board(tmp_path)
    outside = tmp_path / "note.md"
    outside.write_text(NOTE_TEXT, encoding="utf-8")
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "return", "--note-file", str(outside))

    assert_rejected(tmp_path, capsys, before, "No existe el archivo de nota", exit_code)


def test_approve_rejects_a_note_file_and_changes_nothing(tmp_path, capsys):
    paused_board(tmp_path)
    note = write_note(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "approve", "--note-file", str(note))

    assert_rejected(tmp_path, capsys, before, "solo se usa con --decision return", exit_code)


def test_resume_on_a_job_without_a_pause_fails_and_changes_nothing(tmp_path, capsys):
    start_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "approve")

    assert_rejected(tmp_path, capsys, before, "no está pausado", exit_code)


def test_resume_cannot_be_applied_twice(tmp_path, capsys):
    paused_board(tmp_path)
    resume(tmp_path, "approve")
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "approve")

    assert_rejected(tmp_path, capsys, before, "no está pausado", exit_code)


def test_resume_on_an_unknown_job_fails_and_changes_nothing(tmp_path, capsys):
    paused_board(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "approve", job_id="missing")

    assert_rejected(tmp_path, capsys, before, "No existe el trabajo 'missing'", exit_code)


def test_resume_with_an_invalid_decision_fails_and_changes_nothing(tmp_path, capsys):
    paused_board(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "maybe")

    assert_rejected(tmp_path, capsys, before, "La decisión 'maybe' no es válida", exit_code)


def test_resume_with_a_pause_that_lists_an_unknown_stage_fails_and_changes_nothing(tmp_path, capsys):
    paused_board(tmp_path)
    data = load(tmp_path)
    data["jobs"][0]["pause"]["stages"] = [2, 9]
    board_path(tmp_path).write_text(json.dumps(data), encoding="utf-8")
    before = board_path(tmp_path).read_bytes()

    exit_code = resume(tmp_path, "approve")

    assert_rejected(tmp_path, capsys, before, "no tiene la etapa 9", exit_code)


def test_resume_requires_the_decision_option(tmp_path, capsys):
    paused_board(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(tmp_path, "resume", "--id", JOB_ID)

    assert_rejected(tmp_path, capsys, before, "--decision", exit_code)


def test_note_path_prints_a_timestamped_path_inside_the_notes_folder_and_creates_it(tmp_path, monkeypatch, capsys):
    start_job(tmp_path)
    monkeypatch.setattr(board, "current_time", lambda: FIXED_TIME)

    exit_code = run(tmp_path, "note-path", "--id", JOB_ID)

    printed = capsys.readouterr().out.strip()
    assert exit_code == SUCCESS_EXIT_CODE
    assert printed == str(notes_dir(tmp_path) / FIXED_NOTE_NAME)
    assert notes_dir(tmp_path).is_dir()
    assert not (notes_dir(tmp_path) / FIXED_NOTE_NAME).exists()


def test_note_path_changes_with_the_time_and_keeps_existing_notes(tmp_path, monkeypatch, capsys):
    start_job(tmp_path)
    existing = write_note(tmp_path, FIXED_NOTE_NAME)
    clock = iter([LATER_TIME, LATER_TIME])
    monkeypatch.setattr(board, "current_time", lambda: next(clock))

    run(tmp_path, "note-path", "--id", JOB_ID)
    run(tmp_path, "note-path", "--id", JOB_ID)

    printed = capsys.readouterr().out.splitlines()
    assert printed == [str(notes_dir(tmp_path) / LATER_NOTE_NAME)] * 2
    assert existing.read_text(encoding="utf-8") == NOTE_TEXT


def run_note_path_with_clock(root, monkeypatch, capsys, time=FIXED_TIME):
    monkeypatch.setattr(board, "current_time", lambda: time)
    exit_code = run(root, "note-path", "--id", JOB_ID)
    assert exit_code == SUCCESS_EXIT_CODE
    return capsys.readouterr().out.strip()


def test_note_path_returns_a_free_name_when_a_note_already_has_the_name_of_this_second(
    tmp_path, monkeypatch, capsys
):
    start_job(tmp_path)
    existing = write_note(tmp_path, FIXED_NOTE_NAME)

    printed = run_note_path_with_clock(tmp_path, monkeypatch, capsys)

    assert printed == str(notes_dir(tmp_path) / "nota-20261129T150405Z-2.md")
    assert existing.read_text(encoding="utf-8") == NOTE_TEXT


def test_note_path_takes_the_first_free_number_without_skipping_any(tmp_path, monkeypatch, capsys):
    start_job(tmp_path)
    write_note(tmp_path, FIXED_NOTE_NAME)
    write_note(tmp_path, "nota-20261129T150405Z-2.md")

    printed = run_note_path_with_clock(tmp_path, monkeypatch, capsys)

    assert printed == str(notes_dir(tmp_path) / "nota-20261129T150405Z-3.md")


def test_note_path_keeps_counting_while_the_numbered_names_are_taken(tmp_path, monkeypatch, capsys):
    start_job(tmp_path)
    write_note(tmp_path, FIXED_NOTE_NAME)
    write_note(tmp_path, "nota-20261129T150405Z-2.md")
    write_note(tmp_path, "nota-20261129T150405Z-3.md")

    printed = run_note_path_with_clock(tmp_path, monkeypatch, capsys)

    assert printed == str(notes_dir(tmp_path) / "nota-20261129T150405Z-4.md")


def test_note_path_returns_the_plain_name_when_only_numbered_names_of_other_seconds_exist(
    tmp_path, monkeypatch, capsys
):
    start_job(tmp_path)
    write_note(tmp_path, "nota-20261129T150404Z-2.md")
    write_note(tmp_path, LATER_NOTE_NAME)

    printed = run_note_path_with_clock(tmp_path, monkeypatch, capsys)

    assert printed == str(notes_dir(tmp_path) / FIXED_NOTE_NAME)


def test_note_path_skips_a_name_taken_by_a_dangling_symlink(tmp_path, monkeypatch, capsys):
    start_job(tmp_path)
    notes = notes_dir(tmp_path)
    notes.mkdir(parents=True)
    os.symlink(tmp_path / "missing-target", notes / FIXED_NOTE_NAME)

    printed = run_note_path_with_clock(tmp_path, monkeypatch, capsys)

    assert printed == str(notes / "nota-20261129T150405Z-2.md")
    assert not (tmp_path / "missing-target").exists()


def test_note_path_skips_a_name_taken_by_a_symlink_to_a_file(tmp_path, monkeypatch, capsys):
    root = tmp_path.resolve()
    start_job(root)
    target = root / "target.md"
    target.write_text(NOTE_TEXT, encoding="utf-8")
    notes = notes_dir(root)
    notes.mkdir(parents=True)
    os.symlink(target, notes / FIXED_NOTE_NAME)

    printed = run_note_path_with_clock(root, monkeypatch, capsys)

    assert printed == str(notes / "nota-20261129T150405Z-2.md")
    assert target.read_text(encoding="utf-8") == NOTE_TEXT


def test_note_path_for_one_job_does_not_touch_another(tmp_path, monkeypatch, capsys):
    start_job(tmp_path)
    start_job(tmp_path, OTHER_JOB_ID)
    monkeypatch.setattr(board, "current_time", lambda: FIXED_TIME)

    run(tmp_path, "note-path", "--id", OTHER_JOB_ID)

    assert capsys.readouterr().out.strip() == str(notes_dir(tmp_path, OTHER_JOB_ID) / FIXED_NOTE_NAME)
    assert not notes_dir(tmp_path).exists()


def test_note_path_on_an_unknown_job_fails_and_creates_nothing(tmp_path, capsys):
    start_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(tmp_path, "note-path", "--id", "missing")

    assert_rejected(tmp_path, capsys, before, "No existe el trabajo 'missing'", exit_code)
    assert not (tmp_path / ".harness" / "trabajos").exists()


def test_note_path_fails_with_a_message_when_the_folder_cannot_be_created(tmp_path, capsys):
    start_job(tmp_path)
    job_folder = tmp_path / ".harness" / "trabajos" / JOB_ID
    job_folder.mkdir(parents=True)
    (job_folder / "notas").write_text("not a folder", encoding="utf-8")

    exit_code = run(tmp_path, "note-path", "--id", JOB_ID)

    error = capsys.readouterr().err
    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "No se pudo escribir" in error
    assert str(job_folder / "notas") in error


def test_return_rejects_a_note_file_that_is_a_symlink_to_a_file_outside_the_notes_folder(tmp_path, capsys):
    root = tmp_path.resolve()
    paused_board(root)
    outside = root / "outside.md"
    outside.write_text(NOTE_TEXT, encoding="utf-8")
    link = notes_dir(root) / "link.md"
    link.parent.mkdir(parents=True)
    os.symlink(outside, link)
    before = board_path(root).read_bytes()

    exit_code = resume(root, "return", "--note-file", str(link))

    assert_rejected(root, capsys, before, "No existe el archivo de nota", exit_code)


def test_return_rejects_a_note_file_inside_a_symlinked_folder_that_points_outside(tmp_path, capsys):
    root = tmp_path.resolve()
    paused_board(root)
    outside_folder = root / "outside"
    outside_folder.mkdir()
    (outside_folder / "note.md").write_text(NOTE_TEXT, encoding="utf-8")
    notes_dir(root).mkdir(parents=True)
    os.symlink(outside_folder, notes_dir(root) / "linked")
    before = board_path(root).read_bytes()

    exit_code = resume(root, "return", "--note-file", str(notes_dir(root) / "linked" / "note.md"))

    assert_rejected(root, capsys, before, "No existe el archivo de nota", exit_code)


def test_return_accepts_a_note_file_reached_through_a_symlinked_project_root(tmp_path):
    real_root = tmp_path / "real"
    real_root.mkdir()
    root_link = tmp_path / "link"
    os.symlink(real_root, root_link)
    paused_board(root_link)
    note = write_note(root_link)

    exit_code = resume(root_link, "return", "--note-file", str(note))

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(root_link)["notes"] == ["trabajos/demo/notas/nota.md"]


def test_pause_accepts_one_stage_and_waits_for_a_human_on_it(tmp_path):
    start_job(tmp_path)

    exit_code = pause(tmp_path, "low_confidence", 2)

    job = get_job(tmp_path)
    assert exit_code == SUCCESS_EXIT_CODE
    assert job["pause"]["stages"] == [2]
    assert stage_statuses(tmp_path) == ["pending", "waiting_human", "pending"]
    assert job["phase"] == "waiting_human"


def test_pause_without_stage_keeps_an_empty_stage_list(tmp_path):
    start_job(tmp_path)

    exit_code = pause(tmp_path, "decision")

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["pause"]["stages"] == []
    assert stage_statuses(tmp_path) == ["pending", "pending", "pending"]


def test_pause_rejects_more_than_one_stage_and_changes_nothing(tmp_path, capsys):
    start_job(tmp_path)
    before = board_path(tmp_path).read_bytes()
    capsys.readouterr()

    exit_code = pause(tmp_path, "low_confidence", 2, 3)

    assert_rejected(tmp_path, capsys, before, "una sola etapa", exit_code)


def printed_pause(capsys):
    output = capsys.readouterr().out
    assert output.strip() != ""
    return json.loads(output)


def test_resume_prints_the_pause_it_removed_when_approving(tmp_path, capsys):
    start_job(tmp_path)
    pause(tmp_path, "low_confidence", 1)
    removed = get_job(tmp_path)["pause"]
    capsys.readouterr()

    exit_code = resume(tmp_path, "approve")

    assert exit_code == SUCCESS_EXIT_CODE
    assert printed_pause(capsys) == {
        "since": removed["since"],
        "reason": "low_confidence",
        "detail": "Detalle",
        "stages": [1],
        "decision": "approve",
    }


def test_resume_prints_the_pause_it_removed_when_returning(tmp_path, capsys):
    paused_board(tmp_path, "three_rejections", (2,))
    removed = get_job(tmp_path)["pause"]
    note = write_note(tmp_path)
    capsys.readouterr()

    exit_code = resume(tmp_path, "return", "--note-file", str(note))

    assert exit_code == SUCCESS_EXIT_CODE
    assert printed_pause(capsys) == {
        "since": removed["since"],
        "reason": "three_rejections",
        "detail": "Detalle",
        "stages": [2],
        "decision": "return",
    }


def test_resume_prints_an_empty_stage_list_for_a_pause_without_stages(tmp_path, capsys):
    paused_board(tmp_path, "decision", ())
    capsys.readouterr()

    resume(tmp_path, "approve")

    assert printed_pause(capsys)["stages"] == []


def test_resume_prints_nothing_when_it_fails(tmp_path, capsys):
    paused_board(tmp_path)
    capsys.readouterr()

    exit_code = resume(tmp_path, "return")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert capsys.readouterr().out == ""


def test_resume_prints_the_detail_with_its_accents_unescaped(tmp_path, capsys):
    start_job(tmp_path)
    run(tmp_path, "pause", "--id", JOB_ID, "--reason", "decision", "--detail", "Revisión pendiente", "--stage", "1")
    capsys.readouterr()

    resume(tmp_path, "approve")

    assert "Revisión pendiente" in capsys.readouterr().out
