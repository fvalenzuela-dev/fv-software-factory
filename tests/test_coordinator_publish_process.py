"""``coordinator/publish.py`` with real git: a bundle, the new repo and a push to a local bare ``file://`` remote.

``gh`` is a fake runner; nothing here uses Docker, the network or a real remote.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import closing
import publish
import request
import review_support

ROOT = Path(__file__).resolve().parent.parent
PUBLISH_SCRIPT = ROOT / "coordinator" / "publish.py"
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
BRANCH = "feature/campo-telefono"
TIMEOUT_S = 60
PR_URL = "https://github.com/owner/repo/pull/12"


def git(path, *args):
    completed = subprocess.run(
        ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, text=True,
    )
    return completed.stdout.strip()


def commit(path, name, content, subject):
    (path / name).write_text(content, encoding="utf-8")
    git(path, "add", name)
    git(path, "commit", "-q", "-m", subject)
    return git(path, "rev-parse", "HEAD")


@pytest.fixture
def world(tmp_path):
    """A work clone with a branch of two commits, its bundle, and an empty bare remote with ``main``."""
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    base = commit(work, "base.txt", "base\n", "chore: base")
    git(work, "switch", "-q", "-c", BRANCH)
    commit(work, "one.txt", "1\n", "test(campo-telefono): 🔴 one")
    summary_text = "# resumen real\n"
    (work / "docs" / "tareas").mkdir(parents=True)
    tip = commit(work, "docs/tareas/campo-telefono.md", summary_text, "docs(campo-telefono): resumen de la tarea")
    bundle = tmp_path / "rama.bundle"
    git(work, "bundle", "create", str(bundle), f"refs/heads/{BRANCH}")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    git(work, "push", "-q", str(remote), f"{base}:refs/heads/main")
    return {"work": work, "bundle": bundle, "remote": remote, "base": base, "tip": tip, "summary": summary_text}


def make_inputs(world, pull_request=True, expected=None):
    return publish.PublishInputs(
        request=request.parse_request(json.loads(REQUEST_FIXTURE.read_text(encoding="utf-8"))),
        bundle=str(world["bundle"]), remote_url=f"file://{world['remote']}", base_sha=world["base"],
        base_branch="main", expected_head=expected or world["tip"], pull_request=pull_request,
    )


def make_tools(tmp_path, runner=None):
    return publish.PublishTools(
        environ={}, factory_uid=lambda: os.getuid(), runner=runner or review_support.PublishRunner(),
    )


def real_push_runner(gh):
    """Run the real ``git push`` and answer ``gh`` with the fake; keeps every call."""
    import process_runner

    calls = []

    def runner(args, **kwargs):
        calls.append(list(args))
        if args[0] == "gh":
            return gh
        return process_runner.run_process(args, **kwargs)

    runner.calls = calls
    return runner


def test_publish_pushes_the_branch_to_the_bare_remote_and_leaves_main_intact(tmp_path, world):
    main_before = git(world["remote"], "rev-parse", "refs/heads/main")
    gh = review_support.process_outcome(stdout=PR_URL + "\n")
    runner = real_push_runner(gh)

    report = publish.publish(make_inputs(world), make_tools(tmp_path, runner))

    assert report == publish.PublishReport(pushed=True, pr_url=PR_URL, problems=())
    assert git(world["remote"], "rev-parse", f"refs/heads/{BRANCH}") == world["tip"]
    assert git(world["remote"], "rev-parse", "refs/heads/main") == main_before
    assert git(world["remote"], "for-each-ref", "--format=%(refname)") == f"refs/heads/{BRANCH}\nrefs/heads/main"


def test_publish_sends_the_summary_committed_in_the_branch_as_the_pull_request_body(tmp_path, world):
    gh = review_support.process_outcome(stdout=PR_URL + "\n")
    runner = real_push_runner(gh)
    stdins = []
    inner = runner

    def spy(args, **kwargs):
        stdins.append(kwargs.get("stdin"))
        return inner(args, **kwargs)

    publish.publish(make_inputs(world), make_tools(tmp_path, spy))

    assert world["summary"] + closing.PR_FOOTER in stdins


def test_publish_does_not_push_when_the_tip_is_not_the_expected_head(tmp_path, world):
    runner = real_push_runner(review_support.process_outcome())

    report = publish.publish(make_inputs(world, expected=world["base"]), make_tools(tmp_path, runner))

    assert report.pushed is False and report.problems
    assert runner.calls == []
    assert git(world["remote"], "for-each-ref", "--format=%(refname)") == "refs/heads/main"


def test_a_second_publish_of_the_same_branch_is_a_no_op_and_never_a_force(tmp_path, world):
    runner = real_push_runner(review_support.process_outcome(stdout=PR_URL + "\n"))
    publish.publish(make_inputs(world, pull_request=False), make_tools(tmp_path, runner))

    report = publish.publish(make_inputs(world, pull_request=False), make_tools(tmp_path, runner))

    assert git(world["remote"], "rev-parse", f"refs/heads/{BRANCH}") == world["tip"]
    assert report.problems == () or report.pushed is False
    assert not any("--force" in call for call in runner.calls)


def test_a_bundle_with_a_forbidden_path_is_not_pushed(tmp_path, world):
    git(world["work"], "switch", "-q", BRANCH)
    (world["work"] / ".harness").mkdir()
    bad_tip = commit(world["work"], ".harness/x", "x", "chore: harness")
    git(world["work"], "bundle", "create", str(tmp_path / "bad.bundle"), f"refs/heads/{BRANCH}")
    world["bundle"] = tmp_path / "bad.bundle"
    runner = real_push_runner(review_support.process_outcome())

    report = publish.publish(make_inputs(world, expected=bad_tip), make_tools(tmp_path, runner))

    assert report.pushed is False
    assert runner.calls == []
    assert git(world["remote"], "for-each-ref", "--format=%(refname)") == "refs/heads/main"


def test_prepare_publish_repo_does_not_copy_the_configuration_of_the_work_clone(tmp_path, world):
    git(world["work"], "config", "credential.helper", "!echo stolen")
    git(world["work"], "config", "url.https://evil.example/.insteadOf", "https://github.com/")
    git(world["work"], "config", "core.fsmonitor", "touch /tmp/pwned")
    destination = tmp_path / "copy.bundle"
    destination.write_bytes(world["bundle"].read_bytes())
    folder = tmp_path / "prep"
    folder.mkdir()

    repo = publish.prepare_publish_repo(str(folder), str(destination), BRANCH, "https://github.com/owner/repo.git")

    config = git(repo, "config", "--local", "--list")
    assert "stolen" not in config and "evil.example" not in config and "fsmonitor" not in config.lower()
    assert "credential.https://github.com.helper=!gh auth git-credential" in config
    assert "credential.helper=" not in config
    assert git(repo, "symbolic-ref", "HEAD") == f"refs/heads/{BRANCH}"
    assert git(repo, "remote", "get-url", "origin") == "https://github.com/owner/repo.git"
    assert sorted(os.listdir(repo)) == [".git"]


def test_the_script_starts_in_a_clean_interpreter_and_lists_its_options():
    completed = subprocess.run(
        [sys.executable, "-I", str(PUBLISH_SCRIPT), "--help"], capture_output=True, text=True, timeout=TIMEOUT_S,
        check=False,
    )

    assert completed.returncode == 0
    for option in ("--bundle", "--remote-url", "--base-sha", "--base-branch", "--expected-head", "--pull-request"):
        assert option in completed.stdout


def test_the_script_exits_two_with_an_invalid_request_and_prints_nothing_on_stdout():
    completed = subprocess.run(
        [sys.executable, "-I", str(PUBLISH_SCRIPT), "--bundle=/x", "--remote-url=https://github.com/o/r",
         f"--base-sha={'a' * 40}", "--base-branch=main", f"--expected-head={'b' * 40}"],
        input="not json", capture_output=True, text=True, timeout=TIMEOUT_S, check=False,
    )

    assert completed.returncode == 2
    assert completed.stdout == ""
