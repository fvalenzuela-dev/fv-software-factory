"""Tests for the ``diff-check`` command of ``board.py``.

Every test builds a real git repository in ``tmp_path`` (git is local and
deterministic, so it is not mocked) and runs ``board.main`` against it.
"""

import json
import subprocess

import pytest

from board_support import run

SUCCESS_EXIT_CODE = 0
INVALID_USAGE_EXIT_CODE = 2
MODE_DIRECT = "direct"
MODE_STAGE = "stage"
MODE_BATCH = "batch"
DIRECT_LIMITS = {"change_files": 3, "change_lines": 100, "total_lines": 250}
STAGE_LIMITS = {"files": 8, "lines": 600}
DIRECT_KEYS = {
    "mode", "change_files", "change_lines", "test_lines", "doc_lines", "total_lines", "limits", "exceeded",
}
STAGE_KEYS = {"mode", "files", "lines", "deleted_files", "test_lines", "limits", "exceeded"}
INVALID_MODE_MARKER = "El modo 'otro'"
INVALID_BATCH_MODE_MARKER = "El modo 'batch'"
INVALID_SHA_MARKER = "SHA"
USAGE_ERROR_MARKER = "Uso incorrecto"


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "base.txt").write_text("base\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "chore: base")
    return tmp_path


def head(root):
    return git(root, "rev-parse", "HEAD")


def write_lines(root, name, count):
    """Write ``count`` lines into ``root/name``, creating folders."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x\n" * count, encoding="utf-8")


def commit_all(root, subject="chore: change"):
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", subject)


def check(repo, capsys, base, mode):
    """Run ``diff-check`` and return ``(exit_code, parsed_stdout, stderr)``."""
    capsys.readouterr()
    code = run(repo, "diff-check", "--base", base, "--mode", mode)
    captured = capsys.readouterr()
    out = json.loads(captured.out) if captured.out.strip() else None
    return code, out, captured.err


def direct(repo, capsys, base):
    code, out, err = check(repo, capsys, base, MODE_DIRECT)
    assert code == SUCCESS_EXIT_CODE, err
    return out


def stage(repo, capsys, base):
    code, out, err = check(repo, capsys, base, MODE_STAGE)
    assert code == SUCCESS_EXIT_CODE, err
    return out


def test_direct_accepts_three_change_files_with_one_hundred_lines(repo, capsys):
    base = head(repo)
    for name, count in (("a.py", 40), ("b.py", 30), ("c.py", 30)):
        write_lines(repo, name, count)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert set(out) == DIRECT_KEYS
    assert out["mode"] == MODE_DIRECT
    assert out["change_files"] == 3
    assert out["change_lines"] == 100
    assert out["total_lines"] == 100
    assert out["limits"] == DIRECT_LIMITS
    assert out["exceeded"] == []


def test_direct_flags_a_fourth_change_file(repo, capsys):
    base = head(repo)
    for name in ("a.py", "b.py", "c.py", "d.py"):
        write_lines(repo, name, 1)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["change_files"] == 4
    assert out["exceeded"] == ["change_files"]


def test_direct_flags_change_lines_over_one_hundred(repo, capsys):
    base = head(repo)
    write_lines(repo, "a.py", 101)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["change_lines"] == 101
    assert out["exceeded"] == ["change_lines"]


def test_direct_flags_total_lines_when_tests_and_docs_push_it_over(repo, capsys):
    base = head(repo)
    write_lines(repo, "a.py", 90)
    write_lines(repo, "tests/test_x.py", 100)
    write_lines(repo, "README.md", 61)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert (out["change_lines"], out["test_lines"], out["doc_lines"]) == (90, 100, 61)
    assert out["total_lines"] == 251
    assert out["exceeded"] == ["total_lines"]


def test_direct_reports_every_exceeded_limit_in_a_fixed_order(repo, capsys):
    base = head(repo)
    for name in ("a.py", "b.py", "c.py", "d.py"):
        write_lines(repo, name, 70)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["exceeded"] == ["change_files", "change_lines", "total_lines"]


def test_direct_counts_agents_and_changelog_in_any_folder_as_documentation(repo, capsys):
    base = head(repo)
    write_lines(repo, "docs/sub/AGENTS.md", 5)
    write_lines(repo, "CHANGELOG.md", 7)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["doc_lines"] == 12
    assert out["change_files"] == 0
    assert out["change_lines"] == 0


def test_direct_counts_other_markdown_as_a_change_file(repo, capsys):
    base = head(repo)
    write_lines(repo, "docs/guia.md", 3)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["change_files"] == 1
    assert out["change_lines"] == 3
    assert out["doc_lines"] == 0


@pytest.mark.parametrize(
    "name",
    [
        "pkg/foo_test.go",
        "web/a.spec.ts",
        "web/a.test.js",
        "conftest.py",
        "sub/conftest.py",
        "pytest.ini",
        ".coveragerc",
        "jest.config.js",
        "test_top.py",
        "tests/helper.py",
        "pkg/test/helper.py",
        "pkg/__tests__/helper.js",
    ],
)
def test_direct_counts_test_files_as_tests(repo, capsys, name):
    base = head(repo)
    write_lines(repo, name, 4)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["test_lines"] == 4
    assert out["change_files"] == 0


@pytest.mark.parametrize("name", ["src/contest.py", "latest.py", "src/testing/util.py", "specs.py"])
def test_direct_does_not_mistake_similar_names_for_tests(repo, capsys, name):
    base = head(repo)
    write_lines(repo, name, 4)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["change_files"] == 1
    assert out["test_lines"] == 0


def test_deleted_lines_count_like_added_lines(repo, capsys):
    write_lines(repo, "old.py", 10)
    commit_all(repo)
    base = head(repo)
    (repo / "old.py").unlink()
    write_lines(repo, "new.py", 5)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["change_files"] == 2
    assert out["change_lines"] == 15


def test_binary_file_counts_as_a_file_with_zero_lines(repo, capsys):
    base = head(repo)
    (repo / "logo.bin").write_bytes(b"\x00\x01\x02\x03" * 8)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["change_files"] == 1
    assert out["change_lines"] == 0
    assert out["exceeded"] == []


def test_path_with_space_and_accent_is_classified_by_its_real_name(repo, capsys):
    base = head(repo)
    write_lines(repo, "docs/guía con espacio/README.md", 6)
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["doc_lines"] == 6
    assert out["change_files"] == 0


def test_renamed_file_counts_as_one_deletion_and_one_addition(repo, capsys):
    write_lines(repo, "tests/helper.py", 9)
    commit_all(repo)
    base = head(repo)
    git(repo, "mv", "tests/helper.py", "src_helper.py")
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert out["test_lines"] == 9
    assert out["change_lines"] == 9
    assert out["change_files"] == 1
    assert out["total_lines"] == 18


def test_direct_with_base_equal_to_head_reports_zeros(repo, capsys):
    out = direct(repo, capsys, head(repo))

    assert (out["change_files"], out["change_lines"], out["test_lines"], out["doc_lines"]) == (0, 0, 0, 0)
    assert out["total_lines"] == 0
    assert out["exceeded"] == []


def test_stage_excludes_tests_from_files_and_lines_and_reports_test_lines(repo, capsys):
    base = head(repo)
    for index in range(3):
        write_lines(repo, "src/f%d.py" % index, 100)
    for index in range(6):
        write_lines(repo, "tests/test_f%d.py" % index, 150)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert set(out) == STAGE_KEYS
    assert out["mode"] == MODE_STAGE
    assert (out["files"], out["lines"], out["test_lines"]) == (3, 300, 900)
    assert out["limits"] == STAGE_LIMITS
    assert out["exceeded"] == []


def test_stage_flags_lines_over_six_hundred(repo, capsys):
    base = head(repo)
    write_lines(repo, "a.py", 601)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert out["lines"] == 601
    assert out["exceeded"] == ["lines"]


def test_stage_accepts_exactly_six_hundred_lines(repo, capsys):
    base = head(repo)
    write_lines(repo, "a.py", 600)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert out["lines"] == 600
    assert out["exceeded"] == []


def test_stage_flags_nine_change_files(repo, capsys):
    base = head(repo)
    for index in range(9):
        write_lines(repo, "f%d.py" % index, 1)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert out["files"] == 9
    assert out["exceeded"] == ["files"]


def test_stage_accepts_exactly_eight_change_files(repo, capsys):
    base = head(repo)
    for index in range(8):
        write_lines(repo, "f%d.py" % index, 75)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert (out["files"], out["lines"]) == (8, 600)
    assert out["exceeded"] == []


def test_stage_counts_documentation_in_files_and_lines(repo, capsys):
    base = head(repo)
    write_lines(repo, "README.md", 7)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert (out["files"], out["lines"], out["test_lines"]) == (1, 7, 0)


def test_stage_counts_a_binary_as_a_file_with_zero_lines(repo, capsys):
    base = head(repo)
    (repo / "logo.bin").write_bytes(b"\x00\x01\x02\x03" * 8)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert (out["files"], out["lines"]) == (1, 0)


def test_stage_flags_both_limits_in_a_fixed_order(repo, capsys):
    base = head(repo)
    for index in range(9):
        write_lines(repo, "f%d.py" % index, 100)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert out["exceeded"] == ["files", "lines"]


def test_stage_with_base_equal_to_head_reports_zeros(repo, capsys):
    out = stage(repo, capsys, head(repo))

    assert (out["files"], out["lines"], out["test_lines"]) == (0, 0, 0)
    assert out["exceeded"] == []


def test_batch_mode_is_no_longer_valid(repo, capsys):
    code, out, err = check(repo, capsys, head(repo), MODE_BATCH)

    assert code == INVALID_USAGE_EXIT_CODE
    assert out is None
    assert INVALID_BATCH_MODE_MARKER in err


def test_unknown_mode_is_a_usage_error_in_spanish(repo, capsys):
    code, out, err = check(repo, capsys, head(repo), "otro")

    assert code == INVALID_USAGE_EXIT_CODE
    assert out is None
    assert INVALID_MODE_MARKER in err


@pytest.mark.parametrize("base", ["zzz", "deadbeefdeadbeef"])
def test_invalid_or_unknown_base_is_a_usage_error(repo, capsys, base):
    code, out, err = check(repo, capsys, base, MODE_STAGE)

    assert code == INVALID_USAGE_EXIT_CODE
    assert out is None
    assert INVALID_SHA_MARKER in err


def test_base_that_looks_like_an_option_is_rejected_without_output(repo, capsys):
    code, out, err = check(repo, capsys, "--output=x", MODE_STAGE)

    assert code == INVALID_USAGE_EXIT_CODE
    assert out is None
    assert err.strip()
    assert not (repo / "x").exists()


def test_root_that_is_not_a_git_repository_is_a_usage_error(tmp_path, capsys):
    code, out, err = check(tmp_path, capsys, "abcd", MODE_STAGE)

    assert code == INVALID_USAGE_EXIT_CODE
    assert out is None
    assert err.strip()
    assert USAGE_ERROR_MARKER not in err


def test_diff_check_creates_no_harness_folder(repo, capsys):
    base = head(repo)
    write_lines(repo, "a.py", 1)
    commit_all(repo)

    direct(repo, capsys, base)

    assert not (repo / ".harness").exists()


def delete_files(root, names):
    """Delete the tracked ``names`` from the working tree of ``root``."""
    for name in names:
        (root / name).unlink()


@pytest.fixture
def repo_with_ten_files(repo):
    """Return ``(repo, base)`` where ``base`` already tracks ``d0..d8.py`` and ``keep.py``."""
    for index in range(9):
        write_lines(repo, "d%d.py" % index, 1)
    write_lines(repo, "keep.py", 1)
    commit_all(repo)
    return repo, head(repo)


def test_stage_does_not_count_deleted_change_files_in_files(repo_with_ten_files, capsys):
    repo, base = repo_with_ten_files
    delete_files(repo, ["d%d.py" % index for index in range(9)])
    write_lines(repo, "keep.py", 2)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert (out["files"], out["deleted_files"]) == (1, 9)
    assert "files" not in out["exceeded"]


def test_stage_counts_the_lines_of_a_deleted_file(repo, capsys):
    write_lines(repo, "big.py", 700)
    commit_all(repo)
    base = head(repo)
    delete_files(repo, ["big.py"])
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert (out["files"], out["lines"], out["deleted_files"]) == (0, 700, 1)
    assert out["exceeded"] == ["lines"]


def test_stage_still_flags_nine_modified_files(repo, capsys):
    for index in range(9):
        write_lines(repo, "m%d.py" % index, 1)
    commit_all(repo)
    base = head(repo)
    for index in range(9):
        write_lines(repo, "m%d.py" % index, 2)
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert (out["files"], out["deleted_files"]) == (9, 0)
    assert out["exceeded"] == ["files"]


def test_stage_ignores_a_deleted_test_file_in_files_and_deleted_files(repo, capsys):
    write_lines(repo, "tests/test_old.py", 5)
    commit_all(repo)
    base = head(repo)
    delete_files(repo, ["tests/test_old.py"])
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert (out["files"], out["deleted_files"], out["lines"], out["test_lines"]) == (0, 0, 0, 5)


def test_stage_counts_a_rename_as_one_file_and_one_deleted_file(repo, capsys):
    write_lines(repo, "old_name.py", 3)
    commit_all(repo)
    base = head(repo)
    git(repo, "mv", "old_name.py", "new_name.py")
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert (out["files"], out["deleted_files"]) == (1, 1)


def test_stage_counts_a_deleted_documentation_file_as_deleted(repo, capsys):
    write_lines(repo, "README.md", 4)
    commit_all(repo)
    base = head(repo)
    delete_files(repo, ["README.md"])
    commit_all(repo)

    out = stage(repo, capsys, base)

    assert (out["files"], out["lines"], out["deleted_files"]) == (0, 4, 1)


def test_stage_reports_no_deleted_files_when_base_is_head(repo, capsys):
    out = stage(repo, capsys, head(repo))

    assert out["deleted_files"] == 0


def test_direct_keeps_its_result_when_a_file_is_deleted(repo_with_ten_files, capsys):
    repo, base = repo_with_ten_files
    delete_files(repo, ["d0.py"])
    commit_all(repo)

    out = direct(repo, capsys, base)

    assert set(out) == DIRECT_KEYS
    assert (out["change_files"], out["change_lines"], out["total_lines"]) == (1, 1, 1)
    assert out["exceeded"] == []
