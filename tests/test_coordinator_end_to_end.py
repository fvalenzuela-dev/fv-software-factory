"""End-to-end runs of ``coordinator/run.py`` as a real process, with a scripted ``claude`` found through ``PATH``.

Nothing real is reached: no network, no Docker, no tokens and no publication (``--no-publish``, no remote).
Git is real and local, in a temporary repository with its own author. These tests launch processes, so they
are out of the mutation runner.
"""

import json
import subprocess

import board
import e2e_support as support
import summary

SLUG = "saludo-simple"
BRANCH = "feature/" + SLUG
SUCCESS_CODE = 0
NOT_ACCEPTED_CODE = 1
MAX_RUN_SECONDS = 30
RED_SUBJECT = "test({scope}): 🔴 "
GREEN_SUBJECT = "feat({scope}): 🟢 "
REVISION_SUBJECT = "revisión {k}:"
SUMMARY_PATH = "docs/tareas/" + SLUG + ".md"
UNKNOWN_AGENT = "fabrica:desconocido"
DIRECT_AGENTS = ["implementer", "reviewer"]
COMPLETE_AGENTS = ["explorer", "planner", "implementer", "reviewer", "test-reviewer"]
REJECTING = {"reviewer": "RECHAZADA", "test-reviewer": "RECHAZADA"}
EXPECTED_RETURNS = 3


def run_job(tmp_path, path, verdicts=None):
    """Run a whole job in a fresh repository and return the repository, the process and the calls."""
    repo = tmp_path / "repo"
    support.make_repo(repo)
    bin_dir = tmp_path / "bin"
    log = support.write_fake_claude(bin_dir, verdicts)
    request = support.write_request(tmp_path / "pedido.json", SLUG, path)
    result = support.run_coordinator(repo, request, bin_dir)
    return repo, result, support.read_calls(log), bin_dir


def subjects(repo):
    """Return the subjects of the commits of the working branch that are not in the first commit."""
    base = support.git(repo, "rev-list", "--max-parents=0", "HEAD").split()[-1]
    return support.git(repo, "log", "--format=%s", base + "..HEAD").splitlines()


def assert_clean_local_run(repo, bin_dir):
    """Assert that nothing left the machine: no remote, no ``gh`` call, the author of the test."""
    assert support.git(repo, "remote").strip() == ""
    assert not (bin_dir / support.GH_CALLS_NAME).exists()
    assert support.git(repo, "log", "-1", "--format=%an").strip() == support.GIT_NAME


def test_direct_path_is_accepted_with_red_and_green_commits(tmp_path):
    repo, result, calls, bin_dir = run_job(tmp_path, "directo")

    assert result.returncode == SUCCESS_CODE, result.stderr + result.stdout
    assert support.git(repo, "branch", "--list", BRANCH).strip().endswith(BRANCH)
    log = subjects(repo)
    assert any(item.startswith(RED_SUBJECT.format(scope=SLUG)) for item in log)
    assert any(item.startswith(GREEN_SUBJECT.format(scope=SLUG)) for item in log)
    assert support.git(repo, "show", BRANCH + ":" + SUMMARY_PATH)
    assert [call["agent"] for call in calls] == DIRECT_AGENTS
    assert_clean_local_run(repo, bin_dir)


def test_complete_path_is_accepted_with_every_agent_and_a_valid_plan(tmp_path):
    repo, result, calls, bin_dir = run_job(tmp_path, "completo")

    assert result.returncode == SUCCESS_CODE, result.stderr + result.stdout
    scope = SLUG + "-E1"
    log = subjects(repo)
    assert any(item.startswith(RED_SUBJECT.format(scope=scope)) for item in log)
    assert any(item.startswith(GREEN_SUBJECT.format(scope=scope)) for item in log)
    plans = list((repo / ".harness" / "planes").glob(SLUG + "-*.json"))
    assert len(plans) == 1
    assert json.loads(plans[0].read_text(encoding="utf-8"))["id"] == SLUG
    assert support.git(repo, "show", BRANCH + ":" + SUMMARY_PATH)
    assert [call["agent"] for call in calls] == COMPLETE_AGENTS
    assert_clean_local_run(repo, bin_dir)


def test_a_reviewer_that_always_rejects_ends_with_three_rejections(tmp_path):
    repo, result, calls, bin_dir = run_job(tmp_path, "directo", REJECTING)

    assert result.returncode == NOT_ACCEPTED_CODE, result.stderr + result.stdout
    log = subjects(repo)
    for k in (1, 2):
        assert any(REVISION_SUBJECT.format(k=k) in item for item in log)
    implementers = [call for call in calls if call["agent"] == "implementer"]
    assert len(implementers) == EXPECTED_RETURNS
    assert [call["resume"] for call in implementers] == [False, True, True]
    report = (repo / SUMMARY_PATH).read_text(encoding="utf-8")
    assert summary.REASON_TEXTS[board.REASON_THREE_REJECTIONS] in report
    assert_clean_local_run(repo, bin_dir)


def test_an_unknown_agent_answers_a_visible_error(tmp_path):
    bin_dir = tmp_path / "bin"
    support.write_fake_claude(bin_dir)

    result = subprocess.run(
        [str(bin_dir / "claude"), "-p", "--agent", UNKNOWN_AGENT],
        input="", capture_output=True, text=True, timeout=MAX_RUN_SECONDS,
    )

    answer = json.loads(result.stdout)
    assert answer["is_error"] is True
    assert UNKNOWN_AGENT in answer["result"]
    assert answer["session_id"]

