"""Unit tests for the job and stage commands of ``board.py``.

Every test runs ``board.main`` against a temporary project folder and reads
the resulting ``.harness/board.json``.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

import board
from board_support import board_path, load, run

INVALID_USAGE_EXIT_CODE = 2
SUCCESS_EXIT_CODE = 0
JOB_ID = "demo"
BRANCH = "feature/demo"
GIT_AVAILABLE = shutil.which("git") is not None


def get_job(root, job_id=JOB_ID):
    return next(job for job in load(root)["jobs"] if job["id"] == job_id)


def start_job(root, *extra, path="completo"):
    return run(
        root, "job-start", "--id", JOB_ID, "--title", "Demo", "--path", path,
        "--branch", BRANCH, *extra,
    )


def start_staged_job(root):
    exit_code = start_job(
        root, "--plan", ".harness/planes/demo-20261129.md", "--stage", "1|First", "--stage", "2|Second"
    )
    assert exit_code == SUCCESS_EXIT_CODE
    return exit_code


def set_stage(root, number, status):
    return run(root, "stage-set", "--id", JOB_ID, "--stage", str(number), "--status", status)


def test_job_start_creates_board_with_job_in_planning(tmp_path):
    exit_code = start_job(tmp_path, path="directo")

    data = load(tmp_path)
    job = get_job(tmp_path)
    assert exit_code == SUCCESS_EXIT_CODE
    assert data["schema_version"] == 3
    assert job["phase"] == "planning"
    assert job["stages"] == []
    assert job["path"] == "directo"
    assert job["branch"] == BRANCH
    assert job["result"] is None
    assert "pause" not in job
    assert "notes" not in job


def test_job_start_with_stages_creates_pending_stages_and_implementing_phase(tmp_path):
    start_staged_job(tmp_path)

    job = get_job(tmp_path)
    assert job["phase"] == "implementing"
    assert job["plan"] == ".harness/planes/demo-20261129.md"
    assert job["stages"] == [
        {"number": 1, "name": "First", "status": "pending", "rejections": 0},
        {"number": 2, "name": "Second", "status": "pending", "rejections": 0},
    ]


def test_job_start_writes_no_batch_keys(tmp_path):
    start_staged_job(tmp_path)

    job = get_job(tmp_path)
    assert "current_batch" not in job
    assert all("batch" not in stage for stage in job["stages"])


def test_job_start_on_existing_job_updates_path_plan_and_stages_keeping_created_at(tmp_path):
    start_job(tmp_path, path="directo")
    created_at = get_job(tmp_path)["created_at"]
    run(tmp_path, "job-start", "--id", "other", "--title", "Other", "--path", "directo", "--branch", BRANCH)

    start_staged_job(tmp_path)

    data = load(tmp_path)
    job = get_job(tmp_path)
    assert len(data["jobs"]) == 2
    assert job["path"] == "completo"
    assert job["plan"] == ".harness/planes/demo-20261129.md"
    assert len(job["stages"]) == 2
    assert job["created_at"] == created_at


def test_job_start_with_invalid_path_fails_and_keeps_board_unchanged(tmp_path, capsys):
    start_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = start_job(tmp_path, path="rapido")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert capsys.readouterr().err.strip() != ""
    assert board_path(tmp_path).read_bytes() == before


def test_job_start_with_invalid_path_does_not_create_board(tmp_path):
    exit_code = start_job(tmp_path, path="rapido")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert not board_path(tmp_path).exists()


def test_job_start_with_malformed_stage_fails_and_keeps_board_unchanged(tmp_path, capsys):
    start_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = start_job(tmp_path, "--stage", "1|Name|1")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert '"número|nombre"' in capsys.readouterr().err
    assert board_path(tmp_path).read_bytes() == before


def test_job_start_with_a_stage_without_a_name_separator_fails(tmp_path, capsys):
    start_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = start_job(tmp_path, "--stage", "1")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert '"número|nombre"' in capsys.readouterr().err
    assert board_path(tmp_path).read_bytes() == before


def test_job_start_with_non_numeric_stage_number_fails(tmp_path, capsys):
    exit_code = start_job(tmp_path, "--stage", "x|Name")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert '"número|nombre"' in capsys.readouterr().err
    assert not board_path(tmp_path).exists()


def test_stage_set_reviewing_sets_phase_reviewing(tmp_path):
    start_staged_job(tmp_path)

    exit_code = set_stage(tmp_path, 1, "reviewing")

    job = get_job(tmp_path)
    assert exit_code == SUCCESS_EXIT_CODE
    assert job["stages"][0]["status"] == "reviewing"
    assert job["phase"] == "reviewing"


def test_stage_set_implementing_sets_phase_implementing(tmp_path):
    start_staged_job(tmp_path)

    set_stage(tmp_path, 1, "implementing")

    assert get_job(tmp_path)["phase"] == "implementing"


def test_phase_stays_reviewing_when_all_stages_approved_until_close(tmp_path):
    start_staged_job(tmp_path)
    set_stage(tmp_path, 1, "reviewing")

    set_stage(tmp_path, 1, "approved")
    set_stage(tmp_path, 2, "approved")

    assert get_job(tmp_path)["phase"] == "reviewing"


def test_stage_set_from_reviewing_to_returned_increments_rejections(tmp_path):
    start_staged_job(tmp_path)
    set_stage(tmp_path, 1, "reviewing")

    set_stage(tmp_path, 1, "returned")

    stages = get_job(tmp_path)["stages"]
    assert stages[0]["rejections"] == 1
    assert stages[1]["rejections"] == 0


def test_stage_set_from_implementing_to_returned_keeps_rejections(tmp_path):
    start_staged_job(tmp_path)
    set_stage(tmp_path, 1, "implementing")

    set_stage(tmp_path, 1, "returned")

    assert get_job(tmp_path)["stages"][0]["rejections"] == 0


def test_stage_set_with_unknown_job_fails_and_keeps_board_unchanged(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(tmp_path, "stage-set", "--id", "missing", "--stage", "1", "--status", "reviewing")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert capsys.readouterr().err.strip() != ""
    assert board_path(tmp_path).read_bytes() == before


def test_stage_set_with_unknown_stage_fails_and_keeps_board_unchanged(tmp_path):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = set_stage(tmp_path, 9, "reviewing")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert board_path(tmp_path).read_bytes() == before


def test_stage_set_with_invalid_status_fails_and_keeps_board_unchanged(tmp_path):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = set_stage(tmp_path, 1, "done")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert board_path(tmp_path).read_bytes() == before


def test_close_approved_sets_phase_done(tmp_path):
    start_staged_job(tmp_path)

    exit_code = run(tmp_path, "close", "--id", JOB_ID, "--result", "approved")

    job = get_job(tmp_path)
    assert exit_code == SUCCESS_EXIT_CODE
    assert job["phase"] == "done"
    assert job["result"] == "approved"


def test_close_stopped_and_escalated_set_phase_stopped(tmp_path):
    start_staged_job(tmp_path)

    run(tmp_path, "close", "--id", JOB_ID, "--result", "stopped")
    stopped_phase = get_job(tmp_path)["phase"]
    run(tmp_path, "close", "--id", JOB_ID, "--result", "escalated")
    escalated_phase = get_job(tmp_path)["phase"]

    assert stopped_phase == "stopped"
    assert escalated_phase == "stopped"


def test_close_with_unknown_job_fails_and_keeps_board_unchanged(tmp_path):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(tmp_path, "close", "--id", "missing", "--result", "approved")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert board_path(tmp_path).read_bytes() == before


def test_close_with_invalid_result_fails(tmp_path):
    start_staged_job(tmp_path)

    exit_code = run(tmp_path, "close", "--id", JOB_ID, "--result", "maybe")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert get_job(tmp_path)["result"] is None


def test_first_write_adds_harness_folder_to_git_exclude_once(tmp_path):
    (tmp_path / ".git" / "info").mkdir(parents=True)

    start_job(tmp_path)
    start_job(tmp_path)

    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert exclude.splitlines().count(".harness/") == 1


def test_git_exclude_keeps_existing_lines_and_adds_missing_newline(tmp_path):
    info = tmp_path / ".git" / "info"
    info.mkdir(parents=True)
    (info / "exclude").write_text("*.log", encoding="utf-8")

    start_job(tmp_path)

    assert (info / "exclude").read_text(encoding="utf-8").splitlines() == ["*.log", ".harness/"]


def git(cwd, *args):
    """Run git in ``cwd`` with a fixed identity and return its stdout."""
    completed = subprocess.run(
        [
            "git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
            "-c", "commit.gpgsign=false", *args,
        ],
        cwd=str(cwd), capture_output=True, text=True, check=True,
    )
    return completed.stdout


@pytest.mark.skipif(not GIT_AVAILABLE, reason="git is not installed")
def test_job_start_in_git_worktree_excludes_harness_folder_once(tmp_path):
    main_repo = tmp_path / "main"
    worktree = tmp_path / "wt"
    main_repo.mkdir()
    git(main_repo, "init", "-q")
    git(main_repo, "commit", "-q", "--allow-empty", "-m", "init")
    git(main_repo, "worktree", "add", "-q", str(worktree), "-b", "work")
    assert worktree.joinpath(".git").is_file()

    start_job(worktree)
    start_job(worktree)

    status = git(worktree, "status", "--porcelain")
    exclude = (main_repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert ".harness" not in status
    assert exclude.splitlines().count(".harness/") == 1


def test_git_exclude_falls_back_to_git_folder_when_git_is_unavailable(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()

    def missing_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(board.subprocess, "run", missing_git)

    exit_code = start_job(tmp_path)

    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert exit_code == SUCCESS_EXIT_CODE
    assert exclude.splitlines() == [".harness/"]


def test_git_exclude_failure_leaves_board_json_unchanged(tmp_path):
    start_job(tmp_path)
    before = board_path(tmp_path).read_text(encoding="utf-8")
    (tmp_path / ".git" / "info" / "exclude").mkdir(parents=True)

    exit_code = run(
        tmp_path, "job-start", "--id", "other", "--title", "Other", "--path", "directo",
        "--branch", BRANCH,
    )

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert board_path(tmp_path).read_text(encoding="utf-8") == before


def test_job_start_with_repeated_stage_numbers_fails_and_changes_nothing(tmp_path, capsys):
    exit_code = start_job(tmp_path, "--stage", "1|First", "--stage", "1|Again")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "repetidos" in capsys.readouterr().err
    assert not board_path(tmp_path).exists()


def test_job_start_without_git_folder_succeeds_and_does_not_touch_gitignore(tmp_path):
    exit_code = start_job(tmp_path)

    assert exit_code == SUCCESS_EXIT_CODE
    assert not (tmp_path / ".git").exists()
    assert not (tmp_path / ".gitignore").exists()


def test_invalid_board_json_fails_and_is_not_overwritten(tmp_path, capsys):
    (tmp_path / ".harness").mkdir()
    board_path(tmp_path).write_text("{not json", encoding="utf-8")

    exit_code = start_job(tmp_path)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert capsys.readouterr().err.strip() != ""
    assert board_path(tmp_path).read_text(encoding="utf-8") == "{not json"


def test_board_json_with_unexpected_structure_fails_and_is_not_overwritten(tmp_path):
    (tmp_path / ".harness").mkdir()
    board_path(tmp_path).write_text("[1, 2]", encoding="utf-8")

    exit_code = start_job(tmp_path)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert board_path(tmp_path).read_text(encoding="utf-8") == "[1, 2]"


def test_save_leaves_no_temporary_files(tmp_path):
    start_staged_job(tmp_path)
    set_stage(tmp_path, 1, "reviewing")

    assert os.listdir(tmp_path / ".harness") == ["board.json"]


def test_default_root_is_current_directory_without_git(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    exit_code = board.main(["job-start", "--id", JOB_ID, "--title", "Demo", "--path", "directo", "--branch", BRANCH])

    assert exit_code == SUCCESS_EXIT_CODE
    assert board_path(tmp_path).exists()


def test_default_root_is_git_toplevel_from_subfolder(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subfolder = tmp_path / "sub"
    subfolder.mkdir()
    monkeypatch.chdir(subfolder)

    board.main(["job-start", "--id", JOB_ID, "--title", "Demo", "--path", "directo", "--branch", BRANCH])

    assert board_path(tmp_path.resolve()).exists()
    assert not (subfolder / ".harness").exists()


def corrupt_job(root, mutate):
    """Apply ``mutate`` to the stored job and return the resulting file bytes."""
    data = load(root)
    mutate(data["jobs"][0])
    board_path(root).write_text(json.dumps(data), encoding="utf-8")
    return board_path(root).read_bytes()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda job: job.pop("stages"),
        lambda job: job.pop("result"),
        lambda job: job["stages"][0].pop("status"),
        lambda job: job.update(stages="not a list"),
    ],
    ids=["no-stages", "no-result", "stage-without-status", "stages-not-a-list"],
)
def test_job_with_incomplete_structure_fails_and_keeps_board_unchanged(tmp_path, capsys, mutate):
    start_staged_job(tmp_path)
    before = corrupt_job(tmp_path, mutate)

    exit_code = set_stage(tmp_path, 1, "reviewing")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "Traceback" not in capsys.readouterr().err
    assert board_path(tmp_path).read_bytes() == before


def test_job_without_the_removed_pause_and_notes_keys_is_valid(tmp_path):
    start_staged_job(tmp_path)
    corrupt_job(tmp_path, lambda job: [job.pop("pause", None), job.pop("notes", None)])

    exit_code = set_stage(tmp_path, 1, "reviewing")

    assert exit_code == SUCCESS_EXIT_CODE
    assert get_job(tmp_path)["stages"][0]["status"] == "reviewing"


def test_job_that_is_not_an_object_fails_and_keeps_board_unchanged(tmp_path):
    start_staged_job(tmp_path)
    data = load(tmp_path)
    data["jobs"].append("oops")
    board_path(tmp_path).write_text(json.dumps(data), encoding="utf-8")
    before = board_path(tmp_path).read_bytes()

    exit_code = set_stage(tmp_path, 1, "reviewing")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert board_path(tmp_path).read_bytes() == before


def test_usage_error_prints_spanish_message_and_changes_nothing(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()

    exit_code = run(tmp_path, "stage-set")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "Uso incorrecto:" in capsys.readouterr().err
    assert board_path(tmp_path).read_bytes() == before


@pytest.mark.parametrize("job_id", ["..", ".", "../x", "a/b", "a\\b", "/abs", "x/..", "", " ", "dos palabras", "nulo\x00", "salto\nde línea"])
def test_job_start_rejects_an_id_that_could_leave_the_jobs_folder(tmp_path, capsys, job_id):
    exit_code = run(tmp_path, "job-start", "--id", job_id, "--title", "Demo", "--path", "directo", "--branch", BRANCH)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "--id" in capsys.readouterr().err
    assert not board_path(tmp_path).exists()
    assert not (tmp_path / ".harness" / "trabajos").exists()


@pytest.mark.parametrize("job_id", ["LLT-101", "orquestador-conciso", "v1.2", "a..b", "ñandú_1", "x-", ".hidden"])
def test_job_start_accepts_ticket_and_kebab_case_ids(tmp_path, job_id):
    exit_code = run(tmp_path, "job-start", "--id", job_id, "--title", "Demo", "--path", "directo", "--branch", BRANCH)

    assert exit_code == SUCCESS_EXIT_CODE
    assert load(tmp_path)["jobs"][0]["id"] == job_id


INVALID_ID_COMMANDS = [
    ("stage-set", "--stage", "1", "--status", "approved"),
    ("close", "--result", "stopped"),
    ("review-start", "--iteration", "1", "--base-sha", "abc1234", "--reviewer", "reviewer"),
    ("verdict-path", "--iteration", "1", "--reviewer", "reviewer"),
    (
        "verdict", "--reviewer", "reviewer", "--result", "APROBADA", "--confidence", "0.9",
        "--file", "x.md", "--reviewed-sha", "abc1234",
    ),
]


@pytest.mark.parametrize("command", INVALID_ID_COMMANDS, ids=[command[0] for command in INVALID_ID_COMMANDS])
@pytest.mark.parametrize("job_id", ["../x", "a/b", "..", "dos palabras"])
def test_every_command_with_an_id_rejects_one_that_could_leave_the_jobs_folder(tmp_path, capsys, command, job_id):
    run(tmp_path, "job-start", "--id", "demo", "--title", "Demo", "--path", "directo", "--branch", BRANCH)
    before = board_path(tmp_path).read_bytes()
    capsys.readouterr()

    exit_code = run(tmp_path, command[0], "--id", job_id, *command[1:])

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "El valor de --id no es válido" in capsys.readouterr().err
    assert board_path(tmp_path).read_bytes() == before
    assert not (tmp_path / ".harness" / "trabajos").exists()


REMOVED_COMMANDS = [
    ("pause", "--id", JOB_ID, "--reason", "manual_review", "--detail", "d"),
    ("resume", "--id", JOB_ID, "--decision", "approve"),
    ("note-path", "--id", JOB_ID),
]


@pytest.mark.parametrize("command", REMOVED_COMMANDS, ids=[command[0] for command in REMOVED_COMMANDS])
def test_removed_pause_commands_fail_as_incorrect_usage_and_keep_board(tmp_path, capsys, command):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()
    capsys.readouterr()

    exit_code = run(tmp_path, *command)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "invalid choice" in capsys.readouterr().err
    assert board_path(tmp_path).read_bytes() == before


def test_stage_set_rejects_the_removed_waiting_human_status(tmp_path, capsys):
    start_staged_job(tmp_path)
    before = board_path(tmp_path).read_bytes()
    capsys.readouterr()

    exit_code = set_stage(tmp_path, 1, "waiting_human")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "no es válido" in capsys.readouterr().err
    assert board_path(tmp_path).read_bytes() == before


def test_stage_statuses_have_no_waiting_human():
    assert board.STAGE_STATUSES == ("pending", "implementing", "reviewing", "returned", "approved")


IMPLEMENTING_STAGE = {"number": 1, "status": "implementing", "rejections": 0}


@pytest.mark.parametrize(
    "stages, expected_phase", [([], "planning"), ([IMPLEMENTING_STAGE], "implementing")], ids=["direct", "staged"]
)
def test_derive_phase_ignores_a_leftover_pause(stages, expected_phase):
    job = {"result": None, "stages": stages, "review": None, "pause": {"reason": "decision", "stages": []}}

    assert board.derive_phase(job) == expected_phase


def test_board_script_runs_in_isolated_mode_and_imports_its_sibling_modules(tmp_path):
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "board", "board.py")

    result = subprocess.run(
        [sys.executable, "-I", script, "--root", str(tmp_path), "next-k", "--id", "x"],
        capture_output=True, text=True, timeout=60,
    )

    assert "ModuleNotFoundError" not in result.stderr
    assert result.returncode == INVALID_USAGE_EXIT_CODE
