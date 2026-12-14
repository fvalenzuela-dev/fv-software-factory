"""Integration tests for ``close_run``: real git in ``tmp_path``, a local bare remote and a fake ``gh``.

The only push goes to a bare repository in a temporary folder (``file://``); ``gh`` is never run: a double
answers it and records what it was given. These tests are out of the mutation runner (they launch git).
"""

import json
import subprocess
from pathlib import Path

import pytest

import board
import closing
import git_client
import pricing
import process_runner
import request
import review_support
import spending
import summary

ROOT = Path(__file__).resolve().parent.parent
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
PRICES = ROOT / "tests" / "fixtures" / "prices_valid.json"
MAIN = "main"
BRANCH = "feature/campo-telefono"
TRACKED = "docs/tareas/campo-telefono.md"
PR_URL = "https://github.com/owner/repo/pull/12"
PLUGIN = ".claude-plugin/plugin.json"
CHANGELOG = "CHANGELOG.md"
PLUGIN_TEXT = '{\n  "name": "fabrica",\n  "version": "0.16.0"\n}\n'
CHANGELOG_TEXT = "# Changelog\n\n## [Sin publicar]\n\n### Agregado\n- Algo.\n\n## [0.16.0] - 2026-12-11\n"
SCOPE = "campo-telefono-E1"


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
    ).stdout.strip()


def write_and_commit(root, subject, files):
    for name, content in files.items():
        target = Path(root) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", subject)
    return git(root, "rev-parse", "HEAD")


class FakeGh:
    """Runner that sends ``gh`` to a double and every other command to the real process runner."""

    def __init__(self):
        self.gh_calls = []

    def __call__(self, args, **kwargs):
        if args[0] == "gh":
            self.gh_calls.append({"args": list(args), **kwargs})
            return process_runner.ProcessOutcome(returncode=0, stdout=PR_URL + "\n", stderr="", pid=1, timed_out=False)
        return process_runner.run_process(args, **kwargs)


class World:
    """A working repository on ``feature/campo-telefono`` with a bare ``origin``, ready to be closed."""

    def __init__(self, tmp_path):
        self.root = tmp_path / "repo"
        self.bare = tmp_path / "origin.git"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", "--bare", "-b", MAIN, str(self.bare)], check=True)
        git(self.root, "init", "-q", "-b", MAIN)
        git(self.root, "config", "user.name", "tester")
        git(self.root, "config", "user.email", "tester@example.com")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "remote", "add", "origin", self.bare.as_uri())
        self.base_sha = write_and_commit(
            self.root, "chore: base",
            {"base.txt": "base\n", PLUGIN: PLUGIN_TEXT, CHANGELOG: CHANGELOG_TEXT},
        )
        git(self.root, "push", "-q", "origin", MAIN)
        git(self.root, "switch", "-q", "-c", BRANCH)
        self.head = write_and_commit(self.root, "feat: work", {"src/a.py": "a = 1\n"})
        self.digest = git_client.snapshot(str(self.root)).config_digest
        self.request = request.parse_request(json.loads(REQUEST_FIXTURE.read_text(encoding="utf-8")))
        self.board = review_support.FakeBoard(str(self.root))
        self.trace = review_support.FakeTrace()
        self.gh = FakeGh()
        self.meter = spending.RunMeter(self.request.limits, pricing.load_price_table(str(PRICES)))

    def close(self, ending):
        setup = closing.CloseSetup(
            request=self.request, base_sha=self.base_sha, base_branch=MAIN, start_config_digest=self.digest,
            verification=("pytest",),
        )
        tools = closing.CloseTools(
            board=self.board, trace=self.trace, meter=self.meter, root=str(self.root), runner=self.gh,
            today=lambda: "2026-12-12",
        )
        return closing.close_run(setup, ending, tools)

    def ending(self, result=board.RESULT_APPROVED, reason=None):
        return summary.RunEnding(result, reason, (), 1, 0, self.head, ())

    def remote_refs(self):
        output = git(self.bare, "for-each-ref", "--format=%(refname) %(objectname)")
        return dict(line.split() for line in output.splitlines())

    def has_branch(self):
        return "refs/heads/" + BRANCH in self.remote_refs()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_an_accepted_run_publishes_only_its_branch_with_the_summary_and_opens_the_pull_request(world):
    main_before = git(world.bare, "rev-parse", MAIN)

    result = world.close(world.ending())

    local_head = git(world.root, "rev-parse", "HEAD")
    refs = world.remote_refs()
    assert refs == {"refs/heads/" + MAIN: main_before, "refs/heads/" + BRANCH: local_head}
    assert git(world.bare, "show", "--name-only", "--format=", BRANCH) == TRACKED
    assert git(world.bare, "log", "--format=%s", f"{world.head}..{BRANCH}").splitlines() == [
        f"docs({SCOPE}): resumen de la tarea", f"chore({SCOPE}): versión 0.17.0",
    ]
    assert git(world.bare, "tag") == ""
    assert result.pushed is True
    assert result.pr_url == PR_URL
    assert result.summary_commit == local_head
    assert result.problems == ()
    assert result.board_closed is True
    assert world.board.named("close") == [{"job_id": "campo-telefono", "result": board.RESULT_APPROVED}]
    assert len(world.gh.gh_calls) == 1
    text = (world.root / TRACKED).read_text(encoding="utf-8")
    assert world.gh.gh_calls[0]["stdin"].startswith(text)


def test_a_not_accepted_run_publishes_the_branch_and_opens_no_pull_request(world):
    result = world.close(world.ending(summary.RESULT_NOT_ACCEPTED, board.REASON_THREE_REJECTIONS))

    assert world.has_branch()
    assert world.gh.gh_calls == []
    assert result.pushed is True
    assert result.pr_url is None
    assert world.board.named("close") == [{"job_id": "campo-telefono", "result": board.RESULT_ESCALATED}]


def test_a_stopped_run_commits_the_summary_locally_and_publishes_nothing(world):
    result = world.close(world.ending(board.RESULT_STOPPED, "cortada desde fuera"))

    assert git(world.root, "show", "--name-only", "--format=", "HEAD") == TRACKED
    assert git(world.root, "log", "-1", "--format=%s") == "docs(campo-telefono-E1): resumen de la tarea"
    assert not world.has_branch()
    assert world.gh.gh_calls == []
    assert result.pushed is False
    assert world.board.named("close") == [{"job_id": "campo-telefono", "result": board.RESULT_STOPPED}]


def test_a_remote_changed_after_the_photo_is_not_pushed_to(world):
    git(world.root, "remote", "set-url", "origin", (world.bare.parent / "elsewhere.git").as_uri())

    result = world.close(world.ending())

    assert not world.has_branch()
    assert world.gh.gh_calls == []
    assert result.pushed is False
    assert result.pr_url is None
    assert closing.CONFIG_CHANGED_MESSAGE in result.problems[0]
    assert result.ending.result == board.RESULT_APPROVED
    assert world.board.named("close") == [{"job_id": "campo-telefono", "result": board.RESULT_APPROVED}]


def test_an_accepted_feature_leaves_the_version_commit_before_the_summary_and_publishes_it(world):
    result = world.close(world.ending())

    version_commit = git(world.root, "rev-parse", "HEAD~1")
    assert result.version_commit == version_commit
    assert git(world.root, "log", "-1", "--format=%s", version_commit) == f"chore({SCOPE}): versión 0.17.0"
    assert sorted(git(world.root, "show", "--name-only", "--format=", version_commit).splitlines()) == [
        PLUGIN, CHANGELOG,
    ]
    assert '"version": "0.17.0"' in git(world.root, "show", f"{BRANCH}:{PLUGIN}")
    assert "## [0.17.0] - 2026-12-12" in git(world.bare, "show", f"{BRANCH}:{CHANGELOG}")
    assert git(world.root, "status", "--porcelain", "--untracked-files=no") == ""
    assert result.pushed is True
    assert result.problems == ()


def test_an_accepted_node_run_commits_package_json_its_lock_and_the_changelog_together(tmp_path):
    world = World(tmp_path)
    package = '{\n  "name": "demo",\n  "version": "2.0.0"\n}\n'
    lock = '{\n  "name": "demo",\n  "version": "2.0.0",\n  "packages": {\n    "": {\n      "version": "2.0.0"\n    }\n  }\n}\n'
    git(world.root, "rm", "-q", PLUGIN)
    world.head = write_and_commit(
        world.root, "chore: node project", {"package.json": package, "package-lock.json": lock},
    )
    world.digest = git_client.snapshot(str(world.root)).config_digest

    result = world.close(world.ending())

    assert sorted(git(world.root, "show", "--name-only", "--format=", result.version_commit).splitlines()) == [
        CHANGELOG, "package-lock.json", "package.json",
    ]
    assert git(world.root, "show", f"{BRANCH}:package-lock.json") == lock.replace("2.0.0", "2.1.0").rstrip("\n")
