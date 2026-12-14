"""Unit tests for ``coordinator/publish.py``: the publication step that runs with ``GH_TOKEN`` (no git push, ``gh`` or network)."""

import contextlib
import dataclasses
import io
import json
import os
import re
import runpy
import shutil
import sys
import tempfile
import types
from pathlib import Path

import pytest

import board
import closing
import git_client
import process_runner
import protect_secrets
import publish
import request
import review_support
import summary

ROOT = Path(__file__).resolve().parent.parent
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
BRANCH = "feature/campo-telefono"
BASE_SHA = "a" * 40
HEAD_SHA = "b" * 40
OTHER_SHA = "c" * 40
BASE_BRANCH = "main"
REMOTE_URL = "https://github.com/owner/repo.git"
FAKE_TOKEN = "ghp_" + "a" * 36
PR_URL = "https://github.com/owner/repo/pull/12"
SUMMARY_TEXT = "# resumen\n\n- Resultado: aceptada\n"
FORBIDDEN_TOKENS = ("merge", "--force", "HEAD:main")


def make_request(**overrides):
    data = json.loads(REQUEST_FIXTURE.read_text(encoding="utf-8"))
    data.update(overrides)
    return request.parse_request(data)


def process_outcome(stdout="", returncode=0, stderr="", timed_out=False):
    return process_runner.ProcessOutcome(returncode=returncode, stdout=stdout, stderr=stderr, pid=1, timed_out=timed_out)


class FakeRunGit:
    """``run_git(root, args)`` double: records each call and answers the tip and the summary."""

    def __init__(self, environ=None, tip=HEAD_SHA, summary_text=SUMMARY_TEXT, fail_on=None, raises=None):
        self.calls = []
        self.environ = environ
        self.environment_at_first_call = None
        self.tip = tip
        self.summary_text = summary_text
        self.fail_on = fail_on
        self.raises = raises

    def __call__(self, root, args):
        if not self.calls and self.environ is not None:
            self.environment_at_first_call = dict(self.environ)
        self.calls.append((root, list(args)))
        if self.raises is not None:
            raise self.raises
        if self.fail_on is not None and self.fail_on in args:
            raise board.BoardError(f"simulated failure {FAKE_TOKEN}")
        if args[:2] == ["rev-parse", "--verify"]:
            return self.tip + "\n"
        if args[:1] == ["show"]:
            if self.summary_text is None:
                raise board.BoardError("missing path")
            return self.summary_text
        return ""

    def arguments(self):
        return [args for _, args in self.calls]


class Scene:
    """Everything ``publish.publish`` needs, with doubles for git, the runner and the filesystem."""

    def __init__(self, tmp_path, pull_request=True, base_branch=BASE_BRANCH, uid_offset=0, **git_overrides):
        self.tmp_path = tmp_path
        self.bundle = tmp_path / "rama.bundle"
        self.bundle.write_bytes(b"bundle-bytes")
        self.environ = {"PATH": "/usr/bin"}
        self.run_git = FakeRunGit(environ=self.environ, **git_overrides)
        self.git = review_support.FakeGit(
            git_client.RepoSnapshot(head=HEAD_SHA, branch=BRANCH, refs={}, config_digest="digest")
        )
        self.runner = review_support.PublishRunner()
        self.folders = []
        self.inputs = publish.PublishInputs(
            request=make_request(), bundle=str(self.bundle), remote_url=REMOTE_URL, base_sha=BASE_SHA,
            base_branch=base_branch, expected_head=HEAD_SHA, pull_request=pull_request,
        )
        self.uid_offset = uid_offset

    @contextlib.contextmanager
    def temp_folder(self):
        folder = tempfile.mkdtemp(dir=self.tmp_path, prefix="pub-")
        self.folders.append(folder)
        try:
            yield folder
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def tools(self):
        return publish.PublishTools(
            git=self.git, run_git=self.run_git, runner=self.runner, environ=self.environ,
            factory_uid=lambda: os.getuid() + self.uid_offset, temp_folder=self.temp_folder,
        )

    def run(self):
        return publish.publish(self.inputs, self.tools())


@pytest.fixture
def scene(tmp_path):
    return Scene(tmp_path)


# ---------------------------------------------------------------- github_remote_url


@pytest.mark.parametrize(
    "text",
    [
        "https://github.com/o/r.git", "https://github.com/o/r", "git@github.com:o/r.git", "git@github.com:o/r",
        "ssh://git@github.com/o/r", "ssh://git@github.com/o/r.git",
    ],
)
def test_github_remote_url_normalizes_every_accepted_form(text):
    assert publish.github_remote_url(text) == "https://github.com/o/r.git"


def test_github_remote_url_keeps_dots_dashes_and_underscores_in_names():
    assert publish.github_remote_url("https://github.com/my-org_1/my.repo-x") == "https://github.com/my-org_1/my.repo-x.git"


@pytest.mark.parametrize(
    "text",
    [
        "https://gitlab.com/o/r.git", "https://user:pw@github.com/o/r.git", "http://github.com/o/r.git",
        "ext::sh -c x", "file:///tmp/r", "https://github.com/o/../r", "https://github.com/o/r/extra",
        "https://github.com/o/r r", "https://github.com/o/r\n", "https://github.com/o/r\nhttps://github.com/x/y",
        "", "https://github.com/o/..", "https://github.com/./r", "https://github.com/../r", "https://github.com/o/.git",
        "https://github.com/o/", "https://github.com//r", "git@github.com:o/r/x", "ssh://git@github.com/o",
        "git@gitlab.com:o/r.git", "https://github.com:443/o/r", "https://github.com/o/r?x=1", "https://github.com/o/r#x",
        "-oProxyCommand=x", "https://evilgithub.com/o/r", "https://github.com.evil.com/o/r",
    ],
)
def test_github_remote_url_rejects_everything_else(text):
    with pytest.raises(ValueError):
        publish.github_remote_url(text)


# ---------------------------------------------------------------- isolated_environment


def test_isolated_environment_is_exactly_the_documented_variables(tmp_path):
    env = publish.isolated_environment(str(tmp_path))

    assert env == {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "HOME": str(tmp_path / "home"),
        "GH_CONFIG_DIR": str(tmp_path / "gh"),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
    }


def test_isolated_environment_has_no_secret_name(tmp_path):
    env = publish.isolated_environment(str(tmp_path))

    assert not set(env) & set(protect_secrets.SENSITIVE_VARIABLE_NAMES)
    assert "GH_TOKEN" not in env


# ---------------------------------------------------------------- copy_bundle


def test_copy_bundle_copies_a_regular_file_of_the_expected_owner_byte_for_byte(tmp_path):
    source = tmp_path / "source.bundle"
    source.write_bytes(bytes(range(256)) * 10)
    destination = tmp_path / "copy.bundle"

    publish.copy_bundle(str(source), str(destination), os.getuid())

    assert destination.read_bytes() == source.read_bytes()


def test_copy_bundle_refuses_a_symbolic_link_without_following_it(tmp_path):
    real = tmp_path / "real.bundle"
    real.write_bytes(b"x")
    link = tmp_path / "link.bundle"
    link.symlink_to(real)
    destination = tmp_path / "copy.bundle"

    with pytest.raises(publish.PublishError):
        publish.copy_bundle(str(link), str(destination), os.getuid())

    assert not destination.exists()


def test_copy_bundle_refuses_a_file_of_another_owner(tmp_path):
    source = tmp_path / "source.bundle"
    source.write_bytes(b"x")
    destination = tmp_path / "copy.bundle"

    with pytest.raises(publish.PublishError) as error:
        publish.copy_bundle(str(source), str(destination), os.getuid() + 1)

    assert str(error.value) == publish.BUNDLE_OWNER_MESSAGE.format(path=source)
    assert not destination.exists()


def test_copy_bundle_checks_the_owner_with_the_injected_fstat(tmp_path):
    source = tmp_path / "source.bundle"
    source.write_bytes(b"x")
    real = os.fstat

    class Foreign:
        def __init__(self, info):
            self.st_mode = info.st_mode
            self.st_uid = 4242

    with pytest.raises(publish.PublishError):
        publish.copy_bundle(str(source), str(tmp_path / "copy"), os.getuid(), fstat=lambda fd: Foreign(real(fd)))


@pytest.mark.parametrize("kind", ["folder", "missing"])
def test_copy_bundle_refuses_a_folder_or_a_missing_file(tmp_path, kind):
    source = tmp_path / "thing"
    if kind == "folder":
        source.mkdir()

    with pytest.raises(publish.PublishError):
        publish.copy_bundle(str(source), str(tmp_path / "copy"), os.getuid())


def test_copy_bundle_refuses_a_named_pipe(tmp_path):
    source = tmp_path / "pipe"
    os.mkfifo(source)

    with pytest.raises(publish.PublishError) as error:
        publish.copy_bundle(str(source), str(tmp_path / "copy"), os.getuid())

    assert str(error.value) == publish.BUNDLE_NOT_REGULAR_MESSAGE.format(path=source)


# ---------------------------------------------------------------- prepare_publish_repo


def test_prepare_publish_repo_runs_the_exact_git_commands(tmp_path):
    git = FakeRunGit()
    bundle = tmp_path / "rama.bundle"
    bundle.write_bytes(b"x")

    repo = publish.prepare_publish_repo(str(tmp_path), str(bundle), BRANCH, REMOTE_URL, git)

    assert repo == str(tmp_path / "repo")
    assert os.path.isdir(repo)
    ref = f"refs/heads/{BRANCH}"
    assert git.arguments() == [
        ["init", "--quiet", "--template="],
        ["bundle", "verify", str(bundle)],
        ["-c", "transfer.fsckObjects=true", "fetch", "--no-tags", str(bundle), f"{ref}:{ref}"],
        ["symbolic-ref", "HEAD", ref],
        ["remote", "add", "origin", REMOTE_URL],
        ["config", "--local", "credential.https://github.com.helper", "!gh auth git-credential"],
    ]
    assert {root for root, _ in git.calls} == {repo}


def test_prepare_publish_repo_lets_a_rejected_bundle_raise_git_error(tmp_path):
    bundle = tmp_path / "rama.bundle"
    bundle.write_bytes(b"x")

    with pytest.raises(git_client.GitError):
        publish.prepare_publish_repo(str(tmp_path), str(bundle), BRANCH, REMOTE_URL, FakeRunGit(fail_on="verify"))


# ---------------------------------------------------------------- publish


def test_publish_pushes_and_opens_the_pull_request(scene):
    report = scene.run()

    repo = os.path.join(scene.folders[0], "repo")
    push = scene.runner.named("push")[0]
    gh = scene.runner.named("gh")[0]
    assert report == publish.PublishReport(pushed=True, pr_url=PR_URL, problems=())
    assert report.ok is True
    assert push["args"] == git_client.push_args(repo, BRANCH)
    assert push["cwd"] == repo
    assert push["timeout_s"] == closing.PUBLISH_TIMEOUT_S
    assert gh["args"] == closing.pull_request_args(scene.inputs.request, BASE_BRANCH)
    assert "--base=main" in gh["args"] and f"--head={BRANCH}" in gh["args"]
    assert gh["stdin"] == SUMMARY_TEXT + closing.PR_FOOTER
    assert gh["cwd"] == repo
    assert gh["timeout_s"] == closing.PUBLISH_TIMEOUT_S


def test_publish_reads_the_summary_of_the_expected_head_from_the_new_repo(scene):
    scene.run()

    path = summary.summary_path(scene.inputs.request)
    assert ["show", f"{HEAD_SHA}:{path}"] in scene.run_git.arguments()


def test_publish_without_a_pull_request_never_launches_gh(tmp_path):
    scene = Scene(tmp_path, pull_request=False)

    report = scene.run()

    assert report == publish.PublishReport(pushed=True, pr_url=None, problems=())
    assert report.ok is True
    assert scene.runner.named("gh") == []
    assert len(scene.runner.named("push")) == 1
    assert not any(args[:1] == ["show"] for args in scene.run_git.arguments())


def test_publish_does_not_push_when_the_tip_is_not_the_expected_head(tmp_path):
    scene = Scene(tmp_path, tip=OTHER_SHA)

    report = scene.run()

    assert report.pushed is False and report.pr_url is None and report.ok is False
    assert report.problems == (publish.TIP_MISMATCH_MESSAGE.format(actual=OTHER_SHA[:7], expected=HEAD_SHA[:7]),)
    assert scene.runner.calls == []


@pytest.mark.parametrize("reason", ["secret", "merge", "harness"])
def test_publish_does_not_push_when_publish_checks_fail(tmp_path, reason):
    scene = Scene(tmp_path)
    if reason == "secret":
        scene.git.changes = [git_client.ChangedPath(path="." + "env", mode="100644", deleted=False)]
    elif reason == "harness":
        scene.git.changes = [git_client.ChangedPath(path=".harness/x", mode="100644", deleted=False)]
    else:
        scene.git.ancestry_result = git_client.Ancestry(rewritten=(), merges=(OTHER_SHA,))

    report = scene.run()

    assert report.pushed is False and report.ok is False
    assert len(report.problems) == 1
    assert report.problems[0].startswith("No se publicó la rama: ")
    assert scene.runner.calls == []


def test_publish_checks_use_the_digest_of_the_new_repo_and_detect_a_change_before_the_push(tmp_path):
    scene = Scene(tmp_path)
    original = scene.git.snapshot
    calls = []

    def changing(root):
        photo = original(root)
        calls.append(root)
        if len(calls) > 1:
            return git_client.RepoSnapshot(head=photo.head, branch=photo.branch, refs={}, config_digest="changed")
        return photo

    scene.git.snapshot = changing

    report = scene.run()

    assert report.pushed is False
    assert closing.CONFIG_CHANGED_MESSAGE in report.problems[0]
    assert scene.runner.calls == []


def test_publish_checks_receive_the_request_base_new_repo_and_expected_head(scene):
    scene.run()

    repo = os.path.join(scene.folders[0], "repo")
    assert ("changed_paths", (repo, BASE_SHA)) in scene.git.calls
    assert ("merges", (repo, BASE_SHA, HEAD_SHA)) in scene.git.calls


@pytest.mark.parametrize("failure", ["code", "timeout", "missing"])
def test_publish_reports_a_failed_push_and_opens_no_pull_request(scene, failure):
    if failure == "code":
        scene.runner.push = process_outcome(returncode=1, stderr=f"fatal: rejected {FAKE_TOKEN}")
    elif failure == "timeout":
        scene.runner.push = process_outcome(returncode=-9, timed_out=True)
    else:
        scene.runner.push = process_outcome(returncode=process_runner.COMMAND_NOT_FOUND_CODE)

    report = scene.run()

    assert report.pushed is False and report.pr_url is None and report.ok is False
    assert len(report.problems) == 1
    assert FAKE_TOKEN not in report.problems[0]
    assert scene.runner.named("gh") == []


def test_publish_keeps_pushed_true_when_gh_fails(scene):
    scene.runner.gh = process_outcome(returncode=1, stderr="gh: boom")

    report = scene.run()

    assert report.pushed is True and report.pr_url is None and report.ok is False
    assert len(report.problems) == 1 and "gh: boom" in report.problems[0]


def test_publish_reports_a_gh_output_without_a_url(scene):
    scene.runner.gh = process_outcome(stdout="created\n")

    report = scene.run()

    assert report.pushed is True and report.pr_url is None
    assert report.problems == (closing.NO_URL_MESSAGE,)


@pytest.mark.parametrize("base", [None, ""])
def test_publish_without_a_base_branch_pushes_but_opens_no_pull_request(tmp_path, base):
    scene = Scene(tmp_path, base_branch=base)

    report = scene.run()

    assert report == publish.PublishReport(pushed=True, pr_url=None, problems=(closing.NO_BASE_BRANCH_MESSAGE,))
    assert scene.runner.named("gh") == []


def test_publish_opens_the_pull_request_with_a_fixed_text_when_the_branch_has_no_summary(tmp_path):
    scene = Scene(tmp_path, summary_text=None)

    report = scene.run()

    assert report.pr_url == PR_URL
    assert scene.runner.named("gh")[0]["stdin"] == publish.NO_SUMMARY_BODY + closing.PR_FOOTER


def test_publish_trims_a_summary_over_the_limit(tmp_path):
    scene = Scene(tmp_path, summary_text="x" * (summary.SUMMARY_LIMIT + 500))

    scene.run()

    body = scene.runner.named("gh")[0]["stdin"]
    assert body.startswith("x" * summary.SUMMARY_LIMIT)
    assert "x" * (summary.SUMMARY_LIMIT + 1) not in body
    assert "recortado" in body


def test_publish_masks_a_token_in_the_summary_it_sends(tmp_path):
    scene = Scene(tmp_path, summary_text=f"token {FAKE_TOKEN}\n")

    scene.run()

    assert FAKE_TOKEN not in scene.runner.named("gh")[0]["stdin"]


def test_publish_turns_a_git_error_with_a_token_into_a_masked_one_line_problem(tmp_path):
    scene = Scene(tmp_path, fail_on="symbolic-ref")

    report = scene.run()

    assert report.pushed is False
    assert len(report.problems) == 1
    assert FAKE_TOKEN not in report.problems[0] and "\n" not in report.problems[0]
    assert report.problems[0].startswith(closing.STEP_FAILED_MESSAGE.format(step=publish.STEP_PREPARE, error=""))
    assert scene.runner.calls == []


def test_publish_refuses_a_bundle_of_another_owner_before_any_git_call(tmp_path):
    scene = Scene(tmp_path, uid_offset=1)

    report = scene.run()

    assert report.pushed is False and len(report.problems) == 1
    assert scene.run_git.calls == []
    assert scene.runner.calls == []


def test_publish_applies_the_isolated_environment_before_the_first_git_call(scene):
    scene.run()

    folder = scene.folders[0]
    assert scene.run_git.environment_at_first_call == {"PATH": "/usr/bin", **publish.isolated_environment(folder)}


def test_publish_removes_its_temporary_folder_on_success_on_a_problem_and_on_interruption(tmp_path):
    ok = Scene(tmp_path)
    ok.run()
    failed = Scene(tmp_path, fail_on="init")
    failed.run()
    interrupted = Scene(tmp_path, raises=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        interrupted.run()

    folders = ok.folders + failed.folders + interrupted.folders
    assert len(folders) == 3
    assert not any(os.path.exists(folder) for folder in folders)


def test_publish_turns_an_unexpected_exception_into_a_problem_and_still_removes_the_folder(tmp_path):
    scene = Scene(tmp_path, raises=RuntimeError("boom"))

    report = scene.run()

    assert report.pushed is False and len(report.problems) == 1 and "boom" in report.problems[0]
    assert not os.path.exists(scene.folders[0])


def test_publish_never_launches_a_merge_a_force_or_a_push_to_main(scene):
    scene.run()

    commands = scene.run_git.arguments() + [call["args"] for call in scene.runner.calls]
    for command in commands:
        for token in FORBIDDEN_TOKENS:
            assert token not in command
        assert not any(token.endswith(":refs/heads/main") for token in command)


def test_publish_report_is_ok_only_when_pushed_without_problems():
    assert publish.PublishReport(True, None, ()).ok is True
    assert publish.PublishReport(False, None, ()).ok is False
    assert publish.PublishReport(True, None, ("x",)).ok is False


# ---------------------------------------------------------------- main


def request_text():
    return REQUEST_FIXTURE.read_text(encoding="utf-8")


def arguments(**overrides):
    values = {
        "bundle": "/tmp/rescue/rama.bundle", "remote-url": "git@github.com:owner/repo.git", "base-sha": BASE_SHA,
        "base-branch": BASE_BRANCH, "expected-head": HEAD_SHA,
    }
    values.update(overrides)
    return [f"--{name}={value}" for name, value in values.items() if value is not None]


class FakePublish:
    """Replaces ``publish.publish`` so ``main`` can be tested without any process."""

    def __init__(self, report):
        self.report = report
        self.inputs = None

    def __call__(self, inputs, tools):
        self.inputs = inputs
        return self.report


def run_main(monkeypatch, capsys, argv, text, report=None):
    fake = FakePublish(report or publish.PublishReport(True, PR_URL, ()))
    monkeypatch.setattr(publish, "publish", fake)
    code = publish.main(argv, stdin=io.StringIO(text), environ={})
    captured = capsys.readouterr()
    return code, captured, fake


def test_main_prints_one_json_line_and_exits_zero_when_everything_was_published(monkeypatch, capsys):
    code, captured, fake = run_main(monkeypatch, capsys, arguments() + ["--pull-request"], request_text())

    assert code == 0
    assert json.loads(captured.out) == {"pushed": True, "pr_url": PR_URL, "problems": []}
    assert captured.out.count("\n") == 1
    assert fake.inputs.remote_url == "https://github.com/owner/repo.git"
    assert fake.inputs.pull_request is True
    assert fake.inputs.base_sha == BASE_SHA and fake.inputs.expected_head == HEAD_SHA
    assert fake.inputs.request.branch == BRANCH
    assert fake.inputs.bundle == "/tmp/rescue/rama.bundle"


def test_main_without_the_flag_does_not_ask_for_a_pull_request(monkeypatch, capsys):
    _, _, fake = run_main(monkeypatch, capsys, arguments(), request_text())

    assert fake.inputs.pull_request is False


def test_main_exits_one_and_prints_masked_one_line_problems_when_something_was_not_published(monkeypatch, capsys):
    report = publish.PublishReport(True, None, (f"first\nline {FAKE_TOKEN}", "second"))

    code, captured, _ = run_main(monkeypatch, capsys, arguments(), request_text(), report)

    assert code == 1
    data = json.loads(captured.out)
    assert data["pushed"] is True and data["pr_url"] is None
    assert len(data["problems"]) == 2
    assert FAKE_TOKEN not in captured.out and "\n" not in data["problems"][0]


def test_main_trims_each_problem(monkeypatch, capsys):
    report = publish.PublishReport(False, None, ("y" * 5000,))

    _, captured, _ = run_main(monkeypatch, capsys, arguments(), request_text(), report)

    assert len(json.loads(captured.out)["problems"][0]) <= publish.PROBLEM_LIMIT + 40


def test_main_turns_an_empty_base_branch_into_none(monkeypatch, capsys):
    _, _, fake = run_main(monkeypatch, capsys, arguments(**{"base-branch": ""}), request_text())

    assert fake.inputs.base_branch is None


@pytest.mark.parametrize(
    "text",
    ["", "not json", "[]", '{"slug": "x"}', '{"schema_version": NaN}'],
)
def test_main_rejects_an_invalid_request_with_two_and_launches_nothing(monkeypatch, capsys, text):
    code, captured, fake = run_main(monkeypatch, capsys, arguments(), text)

    assert code == 2
    assert captured.out == "" and captured.err != ""
    assert fake.inputs is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"base-sha": "xyz"}, {"base-sha": "a" * 39}, {"base-sha": "A" * 40}, {"expected-head": "a" * 41},
        {"expected-head": "abc"}, {"remote-url": "https://gitlab.com/o/r.git"}, {"base-branch": "main..x"},
        {"base-branch": "-x"},
    ],
)
def test_main_rejects_invalid_arguments_with_two_and_launches_nothing(monkeypatch, capsys, overrides):
    code, captured, fake = run_main(monkeypatch, capsys, arguments(**overrides), request_text())

    assert code == 2
    assert captured.out == ""
    assert fake.inputs is None


def test_main_rejects_a_request_with_a_protected_branch(monkeypatch, capsys):
    data = json.loads(request_text())
    data["slug"] = "main"

    code, _, fake = run_main(monkeypatch, capsys, arguments(), json.dumps(data))

    assert code == 2 and fake.inputs is None


def test_main_rejects_a_request_over_the_size_limit(monkeypatch, capsys):
    code, _, fake = run_main(monkeypatch, capsys, arguments(), " " * (publish.MAX_REQUEST_CHARS + 1))

    assert code == 2 and fake.inputs is None


def test_main_requires_every_option(monkeypatch):
    monkeypatch.setattr(publish, "publish", FakePublish(None))

    with pytest.raises(SystemExit) as error:
        publish.main(arguments(**{"expected-head": None}), stdin=io.StringIO(""), environ={})

    assert error.value.code == 2


# ---------------------------------------------------------------- failures of each step (characterization)


@pytest.mark.parametrize("method", ["snapshot"])
def test_publish_stops_with_a_problem_when_the_photo_of_the_new_repo_cannot_be_read(tmp_path, method):
    scene = Scene(tmp_path)
    scene.git.fail_snapshot_at = 0

    report = scene.run()

    assert report.pushed is False and len(report.problems) == 1
    assert scene.runner.calls == []


def test_publish_stops_with_a_problem_when_the_tip_cannot_be_read(tmp_path):
    scene = Scene(tmp_path, fail_on="--verify")

    report = scene.run()

    assert report.pushed is False and len(report.problems) == 1
    assert scene.runner.calls == []


def test_publish_stops_with_a_problem_when_the_publish_checks_raise(monkeypatch, scene):
    def boom(*args):
        raise RuntimeError("checks broke")

    monkeypatch.setattr(closing, "publish_checks", boom)

    report = scene.run()

    assert report.pushed is False and "checks broke" in report.problems[0]
    assert scene.runner.calls == []


def test_publish_stops_with_a_problem_when_the_push_raises(monkeypatch, scene):
    def refuse(*args):
        raise git_client.GitError("protected")

    monkeypatch.setattr(git_client, "push_branch", refuse)

    report = scene.run()

    assert report.pushed is False and "protected" in report.problems[0]
    assert scene.runner.named("gh") == []


def test_main_rejects_an_empty_bundle_path(monkeypatch, capsys):
    code, _, fake = run_main(monkeypatch, capsys, arguments(bundle=""), request_text())

    assert code == 2 and fake.inputs is None


def test_factory_uid_is_the_uid_of_the_factory_user(monkeypatch):
    asked = []

    def lookup(name):
        asked.append(name)
        return types.SimpleNamespace(pw_uid=4321)

    monkeypatch.setattr(publish.pwd, "getpwnam", lookup)

    assert publish.factory_uid() == 4321
    assert asked == ["factory"]


# ---------------------------------------------------------------- texts, defaults and boundaries (characterization)


def test_temporary_folder_yields_an_existing_prefixed_folder_and_removes_it_even_if_already_gone():
    with publish.temporary_folder() as folder:
        assert os.path.isdir(folder)
        assert os.path.basename(folder).startswith("factory-publish-")
        shutil.rmtree(folder)

    assert not os.path.exists(folder)


def test_temporary_folder_removes_the_folder_when_the_block_raises():
    with pytest.raises(RuntimeError):
        with publish.temporary_folder() as folder:
            (Path(folder) / "file").write_text("x", encoding="utf-8")
            raise RuntimeError("boom")

    assert not os.path.exists(folder)


def test_the_default_tools_are_the_real_ones():
    tools = publish.PublishTools()

    assert tools.git is git_client
    assert tools.run_git is board.run_git
    assert tools.runner is process_runner.run_process
    assert tools.environ is os.environ
    assert tools.factory_uid is publish.factory_uid
    assert tools.temp_folder is publish.temporary_folder


@pytest.mark.parametrize("name", ["PublishInputs", "PublishTools", "PublishReport"])
def test_the_value_objects_are_frozen(name, scene):
    objects = {"PublishInputs": scene.inputs, "PublishTools": scene.tools(), "PublishReport": publish.PublishReport(True, None, ())}

    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(objects[name], "bundle" if name == "PublishInputs" else "pushed" if name == "PublishReport" else "git", None)


def test_the_bundle_is_opened_without_following_links_and_without_blocking():
    assert publish.BUNDLE_OPEN_FLAGS == os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def test_copy_bundle_never_overwrites_an_existing_destination(tmp_path):
    source = tmp_path / "source.bundle"
    source.write_bytes(b"new")
    destination = tmp_path / "copy.bundle"
    destination.write_bytes(b"old")

    with pytest.raises(FileExistsError):
        publish.copy_bundle(str(source), str(destination), os.getuid())

    assert destination.read_bytes() == b"old"


def test_the_bundle_copy_and_the_repo_live_in_the_temporary_folder(scene):
    scene.run()

    folder = scene.folders[0]
    fetch = next(args for args in scene.run_git.arguments() if "fetch" in args)
    assert os.path.join(folder, "rama.bundle") in fetch
    assert {root for root, _ in scene.run_git.calls} == {os.path.join(folder, "repo")}


def test_the_help_describes_the_command_and_every_option():
    text = publish.build_parser().format_help()

    for expected in (
        "Publica la rama de trabajo desde un repositorio nuevo armado con el bundle (paso aparte, con GH_TOKEN).",
        "Bundle de la rama dentro del contenedor.",
        "URL del origin (solo GitHub): se normaliza a https://github.com/<dueño>/<repo>.git.",
        "Commit del que partió la corrida (40 caracteres hexadecimales).",
        "Rama contra la que se abre el PR (vacía: se publica sin PR).",
        "Punta que debe tener la rama del bundle (40 caracteres hexadecimales).",
        "Abre el PR después del push.",
    ):
        assert re.search(r"(^|\s)" + re.escape(" ".join(expected.split())) + r"(\s|$)", " ".join(text.split()))


@pytest.mark.parametrize("missing", ["bundle", "remote-url", "base-sha", "expected-head"])
def test_every_required_option_is_required(monkeypatch, missing):
    monkeypatch.setattr(publish, "publish", FakePublish(None))

    with pytest.raises(SystemExit) as error:
        publish.main(arguments(**{missing: None}), stdin=io.StringIO(request_text()), environ={})

    assert error.value.code == 2


def test_the_base_branch_is_optional_and_empty_by_default(monkeypatch, capsys):
    _, _, fake = run_main(monkeypatch, capsys, arguments(**{"base-branch": None}), request_text())

    assert fake.inputs.base_branch is None


def run_main_for_error(monkeypatch, capsys, argv, text):
    _, captured, _ = run_main(monkeypatch, capsys, argv, text)
    return captured.err.strip()


def test_main_says_which_option_has_a_bad_sha(monkeypatch, capsys):
    base = run_main_for_error(monkeypatch, capsys, arguments(**{"base-sha": "xyz"}), request_text())
    head = run_main_for_error(monkeypatch, capsys, arguments(**{"expected-head": "xyz"}), request_text())

    assert base == "--base-sha debe tener 40 caracteres hexadecimales en minúscula"
    assert head == "--expected-head debe tener 40 caracteres hexadecimales en minúscula"


def test_main_error_texts_are_the_expected_ones(monkeypatch, capsys):
    remote = run_main_for_error(monkeypatch, capsys, arguments(**{"remote-url": "https://gitlab.com/o/r"}), request_text())
    bundle = run_main_for_error(monkeypatch, capsys, arguments(bundle=""), request_text())
    large = run_main_for_error(monkeypatch, capsys, arguments(), " " * (publish.MAX_REQUEST_CHARS + 1))
    base = run_main_for_error(monkeypatch, capsys, arguments(**{"base-branch": "a..b"}), request_text())
    broken = run_main_for_error(monkeypatch, capsys, arguments(), "{")
    invalid = run_main_for_error(monkeypatch, capsys, arguments(), "[]")

    assert remote == (
        "la URL del remoto no es de GitHub: use https://github.com/<dueño>/<repo>, git@github.com:<dueño>/<repo> "
        "o ssh://git@github.com/<dueño>/<repo>, sin credenciales"
    )
    assert bundle == "--bundle no puede estar vacío"
    assert large == "el pedido por stdin supera 100000 caracteres"
    assert base.startswith("--base-branch inválida: ")
    assert broken.startswith("el pedido por stdin no es JSON válido: ")
    assert invalid.startswith("pedido inválido: ")


def test_main_accepts_a_request_of_exactly_the_size_limit_and_refuses_one_more_character(monkeypatch, capsys):
    exact = request_text().rstrip("\n")
    padded = exact + " " * (publish.MAX_REQUEST_CHARS - len(exact))
    assert len(padded) == publish.MAX_REQUEST_CHARS

    accepted, _, _ = run_main(monkeypatch, capsys, arguments(), padded)
    refused, _, _ = run_main(monkeypatch, capsys, arguments(), padded + " ")

    assert (accepted, refused) == (0, 2)


def test_main_hands_the_real_environment_to_the_tools_unless_one_is_given(monkeypatch):
    seen = []
    monkeypatch.setattr(publish, "publish", lambda inputs, tools: seen.append(tools) or publish.PublishReport(True, None, ()))
    given = {"A": "1"}

    publish.main(arguments(), stdin=io.StringIO(request_text()), environ=None)
    publish.main(arguments(), stdin=io.StringIO(request_text()), environ=given)

    assert seen[0].environ is os.environ
    assert seen[1].environ is given


def test_main_prints_non_ascii_problems_as_they_are(monkeypatch, capsys):
    report = publish.PublishReport(False, None, ("falló la publicación",))

    _, captured, _ = run_main(monkeypatch, capsys, arguments(), request_text(), report)

    assert "falló la publicación" in captured.out


def test_running_the_file_as_a_script_exits_with_the_code_of_main(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["publish.py", "--bundle=x"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    with pytest.raises(SystemExit) as error:
        runpy.run_path(publish.__file__, run_name="__main__")

    assert error.value.code == 2


def test_the_problem_of_each_failed_step_names_the_step(tmp_path, monkeypatch):
    prepare = Scene(tmp_path, fail_on="symbolic-ref").run().problems[0]
    scene = Scene(tmp_path)
    scene.git.fail_snapshot_at = 0
    snapshot = scene.run().problems[0]
    tip = Scene(tmp_path, fail_on="--verify").run().problems[0]
    monkeypatch.setattr(closing, "publish_checks", lambda *args: 1 / 0)
    checks = Scene(tmp_path).run().problems[0]
    monkeypatch.undo()
    monkeypatch.setattr(git_client, "push_branch", lambda *args: 1 / 0)
    push = Scene(tmp_path).run().problems[0]
    monkeypatch.undo()
    monkeypatch.setattr(closing, "open_pull_request", lambda *args: 1 / 0)
    pull_request = Scene(tmp_path).run().problems[0]

    assert prepare.startswith("Falló la preparación del repositorio de publicación: ")
    assert snapshot.startswith("Falló la foto del repositorio de publicación: ")
    assert tip.startswith("Falló la lectura de la punta de la rama: ")
    assert checks.startswith("Falló la compuerta de publicación: ")
    assert push.startswith("Falló el push de la rama: ")
    assert pull_request.startswith("Falló la apertura del PR: ")


def test_the_texts_of_the_bundle_checks_and_the_tip_are_the_expected_ones(tmp_path):
    source = tmp_path / "source.bundle"
    source.write_bytes(b"x")
    with pytest.raises(publish.PublishError) as owner:
        publish.copy_bundle(str(source), str(tmp_path / "copy"), os.getuid() + 1)
    with pytest.raises(publish.PublishError) as missing:
        publish.copy_bundle(str(tmp_path / "none"), str(tmp_path / "copy"), os.getuid())
    tip = Scene(tmp_path, tip=OTHER_SHA).run().problems[0]
    no_summary_body = Scene(tmp_path, summary_text=None)
    no_summary_body.run()

    assert str(owner.value) == f"el bundle {source} no es del usuario de la fábrica"
    assert str(missing.value) == f"no se pudo abrir el bundle {tmp_path / 'none'}: No such file or directory"
    assert tip == f"La punta de la rama en el bundle es {OTHER_SHA[:7]} y se esperaba {HEAD_SHA[:7]}."
    assert no_summary_body.runner.named("gh")[0]["stdin"].startswith(
        "La rama no trae el resumen de la tarea (docs/tareas); revise sus commits."
    )


def test_publish_sends_closes_to_gh_when_the_request_has_an_issue(scene):
    scene.inputs = dataclasses.replace(scene.inputs, request=make_request(issue=42))

    scene.run()

    stdin = scene.runner.named("gh")[0]["stdin"]
    assert stdin == SUMMARY_TEXT + "\n\nCloses #42" + closing.PR_FOOTER


# ---------------------------------------------------------------- correction run on an existing branch

EXISTING_PR_URL = "https://github.com/owner/repo/pull/7"


def correction_scene(tmp_path, **options):
    run = Scene(tmp_path, **options)
    run.inputs = dataclasses.replace(
        run.inputs, request=make_request(slug="campo-telefono-c1", continue_branch=BRANCH),
    )
    return run


def test_publish_of_a_correction_with_an_open_pull_request_only_pushes(tmp_path):
    run = correction_scene(tmp_path)
    run.runner.listing = process_outcome(stdout=EXISTING_PR_URL + "\n")

    report = run.run()

    assert report.pushed is True
    assert report.pr_url == EXISTING_PR_URL
    assert report.problems == ()
    assert run.runner.named("gh") == []
    assert len(run.runner.named("gh_list")) == 1


def test_publish_of_a_correction_without_a_pull_request_opens_one(tmp_path):
    run = correction_scene(tmp_path)

    report = run.run()

    assert report.pr_url == PR_URL
    assert len(run.runner.named("gh")) == 1


def test_publish_of_a_correction_does_not_open_a_duplicate_when_gh_pr_list_fails(tmp_path):
    run = correction_scene(tmp_path)
    run.runner.listing = process_outcome(returncode=1, stderr="boom")

    report = run.run()

    assert report.pushed is True
    assert report.pr_url is None
    assert run.runner.named("gh") == []
    assert len(report.problems) == 1


def test_publish_of_a_correction_is_blocked_when_the_history_was_rewritten(tmp_path):
    run = correction_scene(tmp_path)
    run.git.ancestry_result = git_client.Ancestry(rewritten=(OTHER_SHA,), merges=())

    report = run.run()

    assert report.pushed is False
    assert run.runner.calls == []


def test_publish_of_a_normal_run_never_calls_gh_pr_list(tmp_path):
    run = Scene(tmp_path)

    run.run()

    assert run.runner.named("gh_list") == []
