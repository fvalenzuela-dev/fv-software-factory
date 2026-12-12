"""Unit tests for the pure parsers of ``coordinator/git_client.py`` (no git involved)."""

import pytest

import board
import git_client
import process_runner
import review_support

NUL = "\x00"
SHA_1 = "1" * 40
SHA_2 = "2" * 40
ZERO = "0" * 40


def raw(mode_old, mode_new, status, path):
    return f":{mode_old} {mode_new} {ZERO} {SHA_1} {status}{NUL}{path}{NUL}"


def test_parse_raw_diff_reads_add_modify_and_delete():
    output = raw("000000", "100644", "A", "src/new.py") + raw("100644", "100755", "M", "src/m.py")
    output += raw("100644", "000000", "D", "src/old.py")

    changes = git_client.parse_raw_diff(output)

    assert changes == [
        git_client.ChangedPath(path="src/new.py", mode="100644", deleted=False),
        git_client.ChangedPath(path="src/m.py", mode="100755", deleted=False),
        git_client.ChangedPath(path="src/old.py", mode="000000", deleted=True),
    ]


def test_parse_raw_diff_keeps_symlink_mode():
    changes = git_client.parse_raw_diff(raw("000000", "120000", "A", "link"))

    assert changes[0].mode == "120000"
    assert changes[0].deleted is False


def test_parse_raw_diff_keeps_spaces_and_non_ascii_in_paths():
    output = raw("000000", "100644", "A", "a b/ñandú.py")

    assert git_client.parse_raw_diff(output)[0].path == "a b/ñandú.py"


def test_parse_raw_diff_of_empty_output_is_empty():
    assert git_client.parse_raw_diff("") == []


@pytest.mark.parametrize(
    "output",
    [
        f":100644 100644 {ZERO} {SHA_1} M{NUL}",
        "src/a.py" + NUL,
        f":100644 100644 {ZERO} M{NUL}src/a.py{NUL}",
    ],
)
def test_parse_raw_diff_rejects_malformed_entries(output):
    with pytest.raises(git_client.GitError):
        git_client.parse_raw_diff(output)


def test_parse_refs_builds_a_dictionary():
    output = f"refs/heads/main{NUL}{SHA_1}\nrefs/tags/v1{NUL}{SHA_2}\n"

    assert git_client.parse_refs(output) == {"refs/heads/main": SHA_1, "refs/tags/v1": SHA_2}


def test_parse_refs_of_empty_output_is_empty():
    assert git_client.parse_refs("") == {}


def test_parse_refs_rejects_a_line_without_object():
    with pytest.raises(git_client.GitError):
        git_client.parse_refs("refs/heads/main\n")


def status_entry(code, path):
    return f"{code} {path}{NUL}"


def test_parse_status_keeps_tracked_changes_and_skips_harness():
    output = status_entry(" M", "src/a.py") + status_entry(" M", ".harness/board.json")

    assert git_client.parse_status(output) == ["src/a.py"]


def test_parse_status_keeps_both_paths_of_a_rename():
    output = f"R  new.py{NUL}old.py{NUL}" + status_entry("A ", "b.py")

    assert git_client.parse_status(output) == ["new.py", "old.py", "b.py"]


def test_parse_status_of_empty_output_is_empty():
    assert git_client.parse_status("") == []


def test_parse_status_does_not_skip_names_that_only_start_like_harness():
    assert git_client.parse_status(status_entry(" M", ".harness2/x")) == [".harness2/x"]
    assert git_client.parse_status(status_entry(" M", ".harness")) == []


def test_parse_refs_and_raw_diff_messages_name_the_bad_entry():
    with pytest.raises(git_client.GitError) as refs_error:
        git_client.parse_refs("refs/heads/main\n")
    with pytest.raises(git_client.GitError) as diff_error:
        git_client.parse_raw_diff("src/a.py" + NUL)

    assert str(refs_error.value) == (
        "La salida de git for-each-ref no tiene el formato esperado: refs/heads/main."
    )
    assert str(diff_error.value) == "La salida de git diff no tiene el formato esperado: src/a.py."


@pytest.mark.parametrize("line", [f"{NUL}{SHA_1}", f"refs/heads/main{NUL}", f"{NUL}"])
def test_parse_refs_rejects_empty_name_or_object(line):
    with pytest.raises(git_client.GitError):
        git_client.parse_refs(line + "\n")


def test_parse_status_handles_a_copy_and_a_worktree_rename():
    output = f" C copy.py{NUL}orig.py{NUL}" + f" R moved.py{NUL}before.py{NUL}" + status_entry("??", "x.py")

    assert git_client.parse_status(output) == ["copy.py", "orig.py", "moved.py", "before.py", "x.py"]


def test_parse_status_does_not_swallow_the_next_entry_after_a_plain_change():
    output = status_entry("M ", "a.py") + status_entry(" D", "b.py")

    assert git_client.parse_status(output) == ["a.py", "b.py"]


def test_parse_status_rename_without_origin_keeps_only_the_new_path():
    assert git_client.parse_status(f"R  new.py{NUL}") == ["new.py"]


@pytest.mark.parametrize("path", [".harness", ".harness/x", ".Harness/x", ".HARNESS/a/b"])
def test_is_harness_path_ignores_case_and_covers_the_whole_folder(path):
    assert git_client.is_harness_path(path) is True


@pytest.mark.parametrize("path", [".harness2/x", "docs/.harness/x", "harness/x", ""])
def test_is_harness_path_only_matches_the_first_component(path):
    assert git_client.is_harness_path(path) is False


def test_parse_status_skips_the_harness_folder_whatever_its_case():
    output = status_entry(" M", ".Harness/board.json") + status_entry(" M", "src/a.py")

    assert git_client.parse_status(output) == ["src/a.py"]


# ---------------------------------------------------------------- commit_file

COMMIT_ROOT = "/repo"
COMMIT_PATH = "docs/tareas/demo.md"
COMMIT_MESSAGE = "docs(demo): resumen de la tarea"
NEW_SHA = "c" * 40


class GitCalls:
    """Records every call to ``board.run_git`` and answers ``rev-parse`` with a sha."""

    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, root, args):
        self.calls.append((root, list(args)))
        if self.fail_on is not None and self.fail_on in args:
            raise board.BoardError("git falló")
        return NEW_SHA + "\n" if "rev-parse" in args else ""


def test_commit_file_adds_and_commits_only_that_path_and_returns_the_new_sha(monkeypatch):
    calls = GitCalls()
    monkeypatch.setattr(board, "run_git", calls)

    sha = git_client.commit_file(COMMIT_ROOT, COMMIT_PATH, COMMIT_MESSAGE)

    assert sha == NEW_SHA
    assert calls.calls == [
        (COMMIT_ROOT, ["--literal-pathspecs", "add", "--", COMMIT_PATH]),
        (
            COMMIT_ROOT,
            ["--literal-pathspecs", "-c", "commit.gpgsign=false", "commit", "--only", f"--message={COMMIT_MESSAGE}", "--", COMMIT_PATH],
        ),
        (COMMIT_ROOT, ["rev-parse", "HEAD"]),
    ]


@pytest.mark.parametrize("failing", ["add", "commit", "rev-parse"])
def test_commit_file_turns_a_git_failure_into_a_git_error(monkeypatch, failing):
    monkeypatch.setattr(board, "run_git", GitCalls(fail_on=failing))

    with pytest.raises(git_client.GitError, match="git falló"):
        git_client.commit_file(COMMIT_ROOT, COMMIT_PATH, COMMIT_MESSAGE)


def test_commit_file_stops_at_the_first_failure(monkeypatch):
    calls = GitCalls(fail_on="add")
    monkeypatch.setattr(board, "run_git", calls)

    with pytest.raises(git_client.GitError):
        git_client.commit_file(COMMIT_ROOT, COMMIT_PATH, COMMIT_MESSAGE)

    assert len(calls.calls) == 1


def test_commit_file_keeps_a_message_that_looks_like_an_option_as_one_argument(monkeypatch):
    calls = GitCalls()
    monkeypatch.setattr(board, "run_git", calls)

    git_client.commit_file(COMMIT_ROOT, COMMIT_PATH, "--amend\nx")

    assert "--message=--amend\nx" in calls.calls[1][1]


def test_commit_file_marks_the_path_as_literal_before_each_subcommand(monkeypatch):
    calls = GitCalls()
    monkeypatch.setattr(board, "run_git", calls)

    git_client.commit_file(COMMIT_ROOT, "docs/a[b].md", COMMIT_MESSAGE)

    add_call, commit_call = calls.calls[0][1], calls.calls[1][1]
    assert add_call[0] == git_client.LITERAL_PATHSPECS
    assert commit_call[0] == git_client.LITERAL_PATHSPECS
    assert git_client.LITERAL_PATHSPECS == "--literal-pathspecs"


# ---------------------------------------------------------------- commit_files

SECOND_PATH = ".claude-plugin/plugin.json"


def test_commit_files_adds_and_commits_all_the_paths_in_one_commit(monkeypatch):
    calls = GitCalls()
    monkeypatch.setattr(board, "run_git", calls)

    sha = git_client.commit_files(COMMIT_ROOT, [COMMIT_PATH, SECOND_PATH], COMMIT_MESSAGE)

    assert sha == NEW_SHA
    assert calls.calls == [
        (COMMIT_ROOT, ["--literal-pathspecs", "add", "--", COMMIT_PATH, SECOND_PATH]),
        (
            COMMIT_ROOT,
            [
                "--literal-pathspecs", "-c", "commit.gpgsign=false", "commit", "--only", f"--message={COMMIT_MESSAGE}",
                "--", COMMIT_PATH, SECOND_PATH,
            ],
        ),
        (COMMIT_ROOT, ["rev-parse", "HEAD"]),
    ]


def test_commit_files_with_no_paths_raises_without_calling_git(monkeypatch):
    calls = GitCalls()
    monkeypatch.setattr(board, "run_git", calls)

    with pytest.raises(git_client.GitError, match=git_client.NO_PATHS_MESSAGE):
        git_client.commit_files(COMMIT_ROOT, [], COMMIT_MESSAGE)

    assert calls.calls == []


def test_commit_files_turns_a_git_failure_into_a_git_error(monkeypatch):
    monkeypatch.setattr(board, "run_git", GitCalls(fail_on="commit"))

    with pytest.raises(git_client.GitError, match="git falló"):
        git_client.commit_files(COMMIT_ROOT, [COMMIT_PATH], COMMIT_MESSAGE)


# ---------------------------------------------------------------- push_args and push_branch

PUSH_ROOT = "/repo"
PUSH_BRANCH = "feature/x"
FORBIDDEN_PUSH_TOKENS = ("HEAD", "--force", "-f", "--mirror", "--all", "--tags", "--delete")
SECRET_TOKEN = "ghp_" + "a" * 36


def push_outcome(returncode=0, stderr="", timed_out=False, stdout=""):
    return process_runner.ProcessOutcome(returncode=returncode, stdout=stdout, stderr=stderr, pid=1, timed_out=timed_out)


def test_push_args_builds_the_exact_command_with_an_explicit_refspec():
    args = git_client.push_args(PUSH_ROOT, PUSH_BRANCH)

    assert args == [
        "git", "-C", PUSH_ROOT, *board.GIT_HARDENING_ARGS,
        "-c", "push.followTags=false", "-c", "protocol.ext.allow=never",
        "push", "--porcelain", "--no-verify", "origin", "refs/heads/feature/x:refs/heads/feature/x",
    ]


def test_push_args_never_carries_a_forbidden_token():
    args = git_client.push_args(PUSH_ROOT, "feature/merge-lists")

    assert not set(args) & set(FORBIDDEN_PUSH_TOKENS)
    assert "refs/heads/feature/merge-lists:refs/heads/feature/merge-lists" in args


@pytest.mark.parametrize(
    "branch",
    [
        "main", "master", "develop", "qa", "feature/../main", "feature/main", "fix/qa", "main/x", "-x", "--force",
        "feature/a:b", "feature/a b", "feature/a*", "feature/a^", "feature/a~1", "feature/a?", "feature/a[0]",
        "feature/a\\b", "feature/a\nb", "feature/a@{1}", "feature/a..b", "",
    ],
)
def test_push_args_rejects_protected_or_malformed_branches(branch):
    with pytest.raises(git_client.GitError):
        git_client.push_args(PUSH_ROOT, branch)


@pytest.mark.parametrize("branch", ["feature/x", "fix/x", "feature/campo-telefono", "fix/LLT-101-arreglo"])
def test_push_args_accepts_a_working_branch_prefix(branch):
    args = git_client.push_args(PUSH_ROOT, branch)

    assert args[-1] == f"refs/heads/{branch}:refs/heads/{branch}"


@pytest.mark.parametrize("branch", ["campo-telefono", "hotfix/x", "release/x", "features/x", "feature", "fix", "Feature/x"])
def test_push_args_rejects_a_branch_without_a_working_prefix(branch):
    with pytest.raises(git_client.GitError) as error:
        git_client.push_args(PUSH_ROOT, branch)

    assert str(error.value) == git_client.PROTECTED_BRANCH_MESSAGE.format(branch=branch)


@pytest.mark.parametrize("branch", ["campo-telefono", "hotfix/x", "release/x"])
def test_push_branch_does_not_launch_anything_for_a_branch_without_a_working_prefix(branch):
    runner = review_support.FakeRunner(push_outcome())

    with pytest.raises(git_client.GitError):
        git_client.push_branch(PUSH_ROOT, branch, 120, runner=runner)

    assert runner.calls == []


def test_check_branch_name_accepts_a_protected_name_because_only_its_shape_is_checked():
    git_client.check_branch_name("main")
    git_client.check_branch_name("feature/merge-x")
    with pytest.raises(git_client.GitError):
        git_client.check_branch_name("-x")
    with pytest.raises(git_client.GitError):
        git_client.check_branch_name("")
    with pytest.raises(git_client.GitError):
        git_client.check_branch_name("a..b")


def test_push_branch_does_not_launch_anything_for_a_protected_branch():
    runner = review_support.FakeRunner(push_outcome())

    with pytest.raises(git_client.GitError):
        git_client.push_branch(PUSH_ROOT, "main", 120, runner=runner)

    assert runner.calls == []


@pytest.mark.parametrize("token", ["--force", "merge"])
def test_push_branch_refuses_a_forbidden_token_before_launching_anything(monkeypatch, token):
    runner = review_support.FakeRunner(push_outcome())
    monkeypatch.setattr(git_client, "push_args", lambda root, branch: ["git", "push", token, "origin"])

    with pytest.raises(git_client.GitError) as error:
        git_client.push_branch(PUSH_ROOT, PUSH_BRANCH, 120, runner=runner)

    assert token in str(error.value)
    assert runner.calls == []


def test_push_branch_runs_the_command_in_the_repo_with_the_inherited_environment():
    runner = review_support.FakeRunner(push_outcome())

    result = git_client.push_branch(PUSH_ROOT, PUSH_BRANCH, 77, runner=runner)

    assert result == git_client.PushResult(pushed=True, reason=None)
    assert len(runner.calls) == 1
    call = runner.calls[0]
    assert call["args"] == git_client.push_args(PUSH_ROOT, PUSH_BRANCH)
    assert call["cwd"] == PUSH_ROOT
    assert call["timeout_s"] == 77
    assert call["env"] is None
    assert call.get("stdin") is None


def test_push_branch_turns_a_failure_into_one_masked_line_with_a_limit():
    stderr = f"remote: denied\n{SECRET_TOKEN}\n" + "x" * 1000
    runner = review_support.FakeRunner(push_outcome(returncode=1, stderr=stderr))

    result = git_client.push_branch(PUSH_ROOT, PUSH_BRANCH, 120, runner=runner)

    assert result.pushed is False
    assert "\n" not in result.reason
    assert SECRET_TOKEN not in result.reason
    assert result.reason.startswith("git push falló (código 1): remote: denied")
    detail = result.reason[len("git push falló (código 1): "):]
    assert detail.startswith("remote: denied")
    assert len(detail) < git_client.PUSH_ERROR_LIMIT + 40
    assert len(detail) > git_client.PUSH_ERROR_LIMIT
    assert git_client.PUSH_ERROR_LIMIT == 300


def test_push_branch_keeps_a_short_error_whole():
    runner = review_support.FakeRunner(push_outcome(returncode=128, stderr="fatal: no remote"))

    result = git_client.push_branch(PUSH_ROOT, PUSH_BRANCH, 120, runner=runner)

    assert result == git_client.PushResult(pushed=False, reason="git push falló (código 128): fatal: no remote")


def test_push_branch_reports_a_missing_git():
    runner = review_support.FakeRunner(push_outcome(returncode=127, stderr="no such file"))

    result = git_client.push_branch(PUSH_ROOT, PUSH_BRANCH, 120, runner=runner)

    assert result == git_client.PushResult(pushed=False, reason="git no está disponible.")


def test_push_branch_reports_a_timeout_even_with_a_zero_code():
    runner = review_support.FakeRunner(push_outcome(returncode=0, timed_out=True))

    result = git_client.push_branch(PUSH_ROOT, PUSH_BRANCH, 120, runner=runner)

    assert result == git_client.PushResult(pushed=False, reason="Se agotó el tiempo del push.")


def test_push_branch_turns_a_value_error_of_the_runner_into_a_failed_push():
    runner = review_support.FakeRunner(push_outcome(), error=ValueError("cwd is not a directory: /repo"))

    result = git_client.push_branch(PUSH_ROOT, PUSH_BRANCH, 120, runner=runner)

    assert result.pushed is False
    assert result.reason == "git push no pudo lanzarse: cwd is not a directory: /repo"


def test_push_branch_cuts_the_stderr_at_exactly_three_hundred_characters():
    runner = review_support.FakeRunner(push_outcome(returncode=1, stderr="x" * 1000))

    result = git_client.push_branch(PUSH_ROOT, PUSH_BRANCH, 120, runner=runner)

    assert result.reason == "git push falló (código 1): " + "x" * 300 + "…[recortado 700]"


def test_push_branch_cuts_a_runner_error_at_exactly_three_hundred_characters():
    runner = review_support.FakeRunner(push_outcome(), error=ValueError("z" * 1000))

    result = git_client.push_branch(PUSH_ROOT, PUSH_BRANCH, 120, runner=runner)

    assert result.reason == "git push no pudo lanzarse: " + "z" * 300 + "…[recortado 700]"


def test_push_args_error_messages_are_the_expected_texts():
    with pytest.raises(git_client.GitError) as malformed:
        git_client.push_args(PUSH_ROOT, "-x")
    with pytest.raises(git_client.GitError) as protected:
        git_client.push_args(PUSH_ROOT, "main")

    assert str(malformed.value) == "La rama '-x' no es un nombre válido para publicar."
    assert str(protected.value) == "La rama 'main' es protegida o no es una rama de trabajo; no se publica."


# ---------------------------------------------------------------- fetch_bundle (D170)

BUNDLE_BRANCH = "feature/x"
BUNDLE_REF = "refs/heads/feature/x"
BUNDLE_ROOT = "/repo"


class RecordingGit:
    """``git(root, args)`` double: records each call and fails when the arguments contain ``fail_on``."""

    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, root, args):
        self.calls.append((root, list(args)))
        if self.fail_on is not None and self.fail_on in args:
            raise board.BoardError("simulated git failure")
        return ""


@pytest.fixture
def bundle_file(tmp_path):
    path = tmp_path / "rama.bundle"
    path.write_bytes(b"bundle")
    return path


def test_git_error_is_not_a_rejection_unless_it_says_so():
    assert git_client.GitError("x").rejected is False
    assert git_client.GitError("x", rejected=True).rejected is True


def test_fetch_bundle_verifies_and_fetches_with_fsck_and_an_explicit_refspec(bundle_file):
    git = RecordingGit()

    git_client.fetch_bundle(BUNDLE_ROOT, bundle_file, BUNDLE_BRANCH, git)

    assert git.calls == [
        (BUNDLE_ROOT, ["bundle", "verify", str(bundle_file)]),
        (BUNDLE_ROOT, [
            "-c", "transfer.fsckObjects=true", "fetch", "--no-tags", str(bundle_file), f"{BUNDLE_REF}:{BUNDLE_REF}",
        ]),
    ]


def test_fetch_bundle_rejects_a_symbolic_link_without_calling_git(tmp_path, bundle_file):
    link = tmp_path / "link.bundle"
    link.symlink_to(bundle_file)
    git = RecordingGit()

    with pytest.raises(git_client.GitError) as error:
        git_client.fetch_bundle(BUNDLE_ROOT, link, BUNDLE_BRANCH, git)

    assert error.value.rejected is True
    assert str(error.value) == git_client.BUNDLE_NOT_REGULAR_MESSAGE.format(path=link)
    assert git.calls == []


@pytest.mark.parametrize("kind", ["folder", "missing"])
def test_fetch_bundle_rejects_a_folder_or_a_missing_file_without_calling_git(tmp_path, kind):
    target = tmp_path / "thing"
    if kind == "folder":
        target.mkdir()
    git = RecordingGit()

    with pytest.raises(git_client.GitError) as error:
        git_client.fetch_bundle(BUNDLE_ROOT, target, BUNDLE_BRANCH, git)

    assert error.value.rejected is True
    assert git.calls == []


def test_fetch_bundle_marks_a_failed_verification_as_a_rejection_and_does_not_fetch(bundle_file):
    git = RecordingGit(fail_on="verify")

    with pytest.raises(git_client.GitError) as error:
        git_client.fetch_bundle(BUNDLE_ROOT, bundle_file, BUNDLE_BRANCH, git)

    assert error.value.rejected is True
    assert "simulated git failure" in str(error.value)
    assert str(error.value) == git_client.BUNDLE_REJECTED_MESSAGE.format(detail="simulated git failure")
    assert len(git.calls) == 1


def test_fetch_bundle_does_not_mark_a_failed_fetch_as_a_rejection(bundle_file):
    git = RecordingGit(fail_on="fetch")

    with pytest.raises(git_client.GitError) as error:
        git_client.fetch_bundle(BUNDLE_ROOT, bundle_file, BUNDLE_BRANCH, git)

    assert error.value.rejected is False
    assert str(error.value) == git_client.BUNDLE_REJECTED_MESSAGE.format(detail="simulated git failure")
    assert len(git.calls) == 2


@pytest.mark.parametrize("branch", ["feature/a:b", "-x", "", "feature/a..b"])
def test_fetch_bundle_rejects_a_malformed_branch_without_calling_git(bundle_file, branch):
    git = RecordingGit()

    with pytest.raises(git_client.GitError) as error:
        git_client.fetch_bundle(BUNDLE_ROOT, bundle_file, branch, git)

    assert error.value.rejected is False
    assert git.calls == []


def test_fetch_bundle_accepts_a_text_path(bundle_file):
    git = RecordingGit()

    git_client.fetch_bundle(BUNDLE_ROOT, str(bundle_file), BUNDLE_BRANCH, git)

    assert git.calls[0] == (BUNDLE_ROOT, ["bundle", "verify", str(bundle_file)])

