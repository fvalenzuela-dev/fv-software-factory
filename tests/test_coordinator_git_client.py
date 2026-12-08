"""Unit tests for the pure parsers of ``coordinator/git_client.py`` (no git involved)."""

import pytest

import board
import git_client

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
        (COMMIT_ROOT, ["add", "--", COMMIT_PATH]),
        (COMMIT_ROOT, ["-c", "commit.gpgsign=false", "commit", "--only", f"--message={COMMIT_MESSAGE}", "--", COMMIT_PATH]),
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
