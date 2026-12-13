"""Integration tests for the trace events that ``board.py`` appends to ``.harness/traces.db``.

Each state-changing subcommand must leave exactly one event with its ``kind`` and
``actor``; a failing subcommand must leave none; and a broken database must never
change the exit code or ``board.json``. The database is a real SQLite file in ``tmp_path``.
"""

import json
import re
import sqlite3

import pytest

import traces_store
from board_support import board_path, run

SUCCESS_EXIT_CODE = 0
INVALID_USAGE_EXIT_CODE = 2
JOB_ID = "demo"
BRANCH_JOB_ID = "abc"
ISO_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
ACTOR_ORCHESTRATOR = "orchestrator"
REVIEWER_NAME = "reviewer"
GITLAB_TOKEN = "glpat-" + "aB3dE5gH7jK9mN1pQ3sT"
CORRUPT_DB_BYTES = b"this is not a sqlite database" * 50


def prepare_harness(root):
    """Create ``.harness/`` with an empty store, as the hooks or a previous run would."""
    (root / ".harness").mkdir(exist_ok=True)
    conn = traces_store.open_store(str(root))
    conn.close()


def read_events(root):
    """Return every event row as a dict, with ``detail`` decoded from JSON."""
    db_path = root / ".harness" / "traces.db"
    if not db_path.exists():
        return []
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT * FROM events ORDER BY id").fetchall()
    finally:
        conn.close()
    events = []
    for row in rows:
        event = dict(row)
        event["detail"] = json.loads(event["detail_json"]) if event["detail_json"] else None
        events.append(event)
    return events


def events_of(root, kind):
    return [event for event in read_events(root) if event["kind"] == kind]


def start_job(root, job_id=JOB_ID):
    exit_code = run(
        root, "job-start", "--id", job_id, "--title", "Demo", "--path", "completo",
        "--branch", "feature/demo", "--stage", "1|One", "--stage", "2|Two",
    )
    assert exit_code == SUCCESS_EXIT_CODE
    return exit_code


def start_review(root, reviewers=(REVIEWER_NAME, "test-reviewer")):
    options = [option for name in reviewers for option in ("--reviewer", name)]
    return run(
        root, "review-start", "--id", JOB_ID, "--iteration", "2", "--base-sha", "abc123",
        "--stage", "1", *options,
    )


def write_verdict_file(root):
    path = root / ".harness" / "trabajos" / JOB_ID / "veredictos" / "e1-i2-reviewer.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("verdict", encoding="utf-8")
    return path


@pytest.fixture
def harness_root(tmp_path):
    prepare_harness(tmp_path)
    return tmp_path


def test_job_start_appends_job_start_event_with_orchestrator_actor(harness_root):
    exit_code = start_job(harness_root)

    events = read_events(harness_root)
    assert exit_code == SUCCESS_EXIT_CODE
    assert len(events) == 1
    assert events[0]["kind"] == "job_start"
    assert events[0]["job_id"] == JOB_ID
    assert events[0]["actor"] == ACTOR_ORCHESTRATOR
    assert ISO_PATTERN.match(events[0]["at"])


def test_stage_set_appends_event_with_stage_and_status(harness_root):
    start_job(harness_root)

    exit_code = run(harness_root, "stage-set", "--id", JOB_ID, "--stage", "2", "--status", "implementing")

    events = events_of(harness_root, "stage_set")
    assert exit_code == SUCCESS_EXIT_CODE
    assert len(events) == 1
    assert events[0]["job_id"] == JOB_ID
    assert events[0]["stage"] == 2
    assert events[0]["batch"] is None
    assert events[0]["actor"] == ACTOR_ORCHESTRATOR
    assert events[0]["detail"]["status"] == "implementing"


def test_review_start_appends_event_with_stage_iteration_reviewers_and_stages(harness_root):
    start_job(harness_root)

    exit_code = start_review(harness_root)

    events = events_of(harness_root, "review_start")
    assert exit_code == SUCCESS_EXIT_CODE
    assert len(events) == 1
    assert events[0]["job_id"] == JOB_ID
    assert events[0]["stage"] == 1
    assert events[0]["batch"] is None
    assert events[0]["iteration"] == 2
    assert events[0]["actor"] == ACTOR_ORCHESTRATOR
    assert events[0]["detail"]["reviewers"] == [REVIEWER_NAME, "test-reviewer"]
    assert events[0]["detail"]["stages"] == [1]


def test_verdict_appends_event_with_reviewer_actor_result_and_confidence(harness_root):
    start_job(harness_root)
    start_review(harness_root)
    verdict_file = write_verdict_file(harness_root)

    exit_code = run(
        harness_root, "verdict", "--id", JOB_ID, "--reviewer", REVIEWER_NAME, "--result", "RECHAZADA",
        "--confidence", "0.7", "--file", str(verdict_file), "--reviewed-sha", "def456", "--stage", "1",
    )

    events = events_of(harness_root, "verdict")
    assert exit_code == SUCCESS_EXIT_CODE
    assert len(events) == 1
    assert events[0]["actor"] == "reviewer:" + REVIEWER_NAME
    assert events[0]["job_id"] == JOB_ID
    assert events[0]["stage"] == 1
    assert events[0]["batch"] is None
    assert events[0]["iteration"] == 2
    assert events[0]["detail"]["result"] == "RECHAZADA"
    assert events[0]["detail"]["confidence"] == 0.7


def test_close_appends_event_with_result(harness_root):
    start_job(harness_root)

    exit_code = run(harness_root, "close", "--id", JOB_ID, "--result", "approved")

    events = events_of(harness_root, "close")
    assert exit_code == SUCCESS_EXIT_CODE
    assert len(events) == 1
    assert events[0]["job_id"] == JOB_ID
    assert events[0]["actor"] == ACTOR_ORCHESTRATOR
    assert events[0]["detail"]["result"] == "approved"


def test_plan_path_appends_event_with_job_id_derived_from_branch(harness_root):
    exit_code = run(harness_root, "plan-path", "--branch", "feature/" + BRANCH_JOB_ID, "--date", "20261203")

    events = events_of(harness_root, "plan_path")
    assert exit_code == SUCCESS_EXIT_CODE
    assert len(events) == 1
    assert events[0]["job_id"] == BRANCH_JOB_ID
    assert events[0]["actor"] == ACTOR_ORCHESTRATOR
    assert events[0]["detail"]["branch"] == "feature/" + BRANCH_JOB_ID


def test_plan_path_without_prior_harness_dir_creates_it_and_records_event(tmp_path):
    exit_code = run(tmp_path, "plan-path", "--branch", "feature/" + BRANCH_JOB_ID, "--date", "20261203")

    events = events_of(tmp_path, "plan_path")
    assert exit_code == SUCCESS_EXIT_CODE
    assert len(events) == 1
    assert events[0]["job_id"] == BRANCH_JOB_ID


def test_failing_subcommand_appends_no_event(harness_root):
    exit_code = run(harness_root, "stage-set", "--id", "missing", "--stage", "1", "--status", "implementing")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert read_events(harness_root) == []


def test_read_only_subcommands_append_no_event(harness_root):
    start_job(harness_root)
    before = len(read_events(harness_root))

    run(harness_root, "verdict-path", "--id", JOB_ID, "--iteration", "1", "--reviewer", REVIEWER_NAME, "--stage", "1")

    assert before == 1
    assert len(read_events(harness_root)) == before


def test_corrupt_database_keeps_exit_code_and_board_json_identical(tmp_path, monkeypatch):
    plain_root = tmp_path / "plain"
    broken_root = tmp_path / "broken"
    plain_root.mkdir()
    broken_root.mkdir()
    (plain_root / ".harness").mkdir()
    (broken_root / ".harness").mkdir()
    (broken_root / ".harness" / "traces.db").write_bytes(CORRUPT_DB_BYTES)
    calls = []
    real_open = traces_store.open_store
    monkeypatch.setattr(traces_store, "open_store", lambda root: calls.append(root) or real_open(root))

    plain_code = start_job(plain_root)
    broken_code = start_job(broken_root)

    plain_json = json.loads(board_path(plain_root).read_text(encoding="utf-8"))
    broken_json = json.loads(board_path(broken_root).read_text(encoding="utf-8"))
    for payload in (plain_json, broken_json):
        payload.pop("updated_at")
        for job in payload["jobs"]:
            job.pop("created_at")
            job.pop("updated_at")
    assert len(calls) == 1
    assert plain_code == SUCCESS_EXIT_CODE
    assert broken_code == SUCCESS_EXIT_CODE
    assert broken_json == plain_json


@pytest.mark.parametrize("error", [sqlite3.OperationalError("database is locked"), OSError("disk error")])
def test_write_failure_keeps_exit_code_and_board_json(harness_root, monkeypatch, error):
    attempts = []

    def failing_append(*args, **kwargs):
        attempts.append(kwargs.get("actor"))
        raise error

    monkeypatch.setattr(traces_store, "append_event", failing_append)

    exit_code = start_job(harness_root)

    stored = json.loads(board_path(harness_root).read_text(encoding="utf-8"))
    assert len(attempts) == 1
    assert exit_code == SUCCESS_EXIT_CODE
    assert [job["id"] for job in stored["jobs"]] == [JOB_ID]



def test_state_command_does_not_create_the_database_when_it_does_not_exist(tmp_path):
    exit_code = start_job(tmp_path)

    assert exit_code == SUCCESS_EXIT_CODE
    assert (tmp_path / ".harness" / "board.json").exists()
    assert not (tmp_path / ".harness" / "traces.db").exists()


RUN_ID = "demo-20261212-101500"
PR_URL = "https://github.com/owner/repo/pull/7"
ACTOR_LAUNCHER = "launcher"
LONG_URL = "https://github.com/" + "a" * 3000
INVALID_RUN_END_OPTIONS = [
    pytest.param(("--run-id", "../evil"), "--run-id", id="run-id-with-parent-marker"),
    pytest.param(("--run-id", RUN_ID, "--pr-url", "http://github.com/o/r/pull/1"), "--pr-url", id="url-not-https"),
    pytest.param(("--run-id", RUN_ID, "--pr-url", PR_URL + "\nInjected"), "--pr-url", id="url-with-line-break"),
    pytest.param(("--run-id", RUN_ID, "--pr-url", "https://github.com/o/r/pull/1 x"), "--pr-url", id="url-with-space"),
    pytest.param(("--run-id", RUN_ID, "--pr-url", LONG_URL), "--pr-url", id="url-too-long"),
]


def test_run_end_appends_event_with_launcher_actor_run_id_and_pr_url(harness_root):
    start_job(harness_root)
    board_before = board_path(harness_root).read_bytes()

    exit_code = run(harness_root, "run-end", "--id", JOB_ID, "--run-id", RUN_ID, "--pr-url", PR_URL)

    events = events_of(harness_root, "run_end")
    assert exit_code == SUCCESS_EXIT_CODE
    assert len(events) == 1
    assert events[0]["job_id"] == JOB_ID
    assert events[0]["actor"] == ACTOR_LAUNCHER
    assert events[0]["detail"] == {"run_id": RUN_ID, "pr_url": PR_URL}
    assert board_path(harness_root).read_bytes() == board_before


def test_run_end_without_pr_url_records_a_null_pr_url(harness_root):
    exit_code = run(harness_root, "run-end", "--id", JOB_ID, "--run-id", RUN_ID)

    events = events_of(harness_root, "run_end")
    assert exit_code == SUCCESS_EXIT_CODE
    assert events[0]["detail"] == {"run_id": RUN_ID, "pr_url": None}


@pytest.mark.parametrize("options, option_name", INVALID_RUN_END_OPTIONS)
def test_run_end_with_invalid_data_exits_2_naming_the_option_and_appends_no_event(
    harness_root, capsys, options, option_name
):
    exit_code = run(harness_root, "run-end", "--id", JOB_ID, *options)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert option_name in capsys.readouterr().err
    assert events_of(harness_root, "run_end") == []


def test_run_end_does_not_create_the_database_when_it_does_not_exist(tmp_path):
    exit_code = run(tmp_path, "run-end", "--id", JOB_ID, "--run-id", RUN_ID)

    assert exit_code == SUCCESS_EXIT_CODE
    assert not (tmp_path / ".harness" / "traces.db").exists()


def test_job_start_masks_a_token_in_the_title(harness_root):
    exit_code = run(
        harness_root, "job-start", "--id", JOB_ID, "--title", "Fix " + GITLAB_TOKEN,
        "--path", "completo", "--branch", "feature/demo", "--stage", "1|One",
    )

    events = events_of(harness_root, "job_start")
    assert exit_code == SUCCESS_EXIT_CODE
    assert GITLAB_TOKEN not in json.dumps(events)
    assert "[REDACTADO]" in events[0]["detail"]["title"]
