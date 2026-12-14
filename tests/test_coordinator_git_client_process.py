"""Tests for ``coordinator/git_client.py`` against real git repositories in ``tmp_path`` (no network)."""

import os
import shutil
import stat
import subprocess

import pytest

import board
import git_client

BRANCH = "feature/demo"
DEFAULT_BRANCH = "trunk"


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def commit(root, subject, files=None):
    for name, content in (files or {"f.txt": subject}).items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", subject)
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", DEFAULT_BRANCH)
    commit(tmp_path, "chore: base", {"base.txt": "base", "src/a.py": "a = 1\n"})
    return tmp_path


def make_executable(path, body):
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


# ---------------------------------------------------------------- start_branch


def test_start_branch_creates_the_branch_and_returns_previous_head(repo):
    head = git(repo, "rev-parse", "HEAD")

    started = git_client.start_branch(str(repo), BRANCH)

    assert started == git_client.BranchStart(branch=BRANCH, base_sha=head)
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == BRANCH
    assert git(repo, "rev-parse", "HEAD") == head


def test_start_branch_refuses_tracked_changes(repo):
    (repo / "src" / "a.py").write_text("a = 2\n", encoding="utf-8")

    with pytest.raises(git_client.GitError):
        git_client.start_branch(str(repo), BRANCH)

    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == DEFAULT_BRANCH


def test_start_branch_ignores_untracked_files_and_harness(repo):
    (repo / "scratch.txt").write_text("x", encoding="utf-8")
    (repo / ".harness").mkdir()
    (repo / ".harness" / "board.json").write_text("{}", encoding="utf-8")

    started = git_client.start_branch(str(repo), BRANCH)

    assert started.branch == BRANCH


def test_start_branch_refuses_an_existing_branch(repo):
    git(repo, "branch", BRANCH)
    head = git(repo, "rev-parse", "HEAD")

    with pytest.raises(git_client.GitError):
        git_client.start_branch(str(repo), BRANCH)

    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == DEFAULT_BRANCH
    assert git(repo, "rev-parse", "HEAD") == head


def test_start_branch_refuses_a_repo_without_commits(tmp_path):
    git(tmp_path, "init", "-q", "-b", DEFAULT_BRANCH)

    with pytest.raises(git_client.GitError):
        git_client.start_branch(str(tmp_path), BRANCH)


def test_start_branch_refuses_a_protected_branch_before_calling_git(tmp_path):
    missing = tmp_path / "does-not-exist"

    with pytest.raises(git_client.GitError) as error:
        git_client.start_branch(str(missing), "main")

    assert "main" in str(error.value)


def test_start_branch_allows_a_branch_that_only_prefixes_an_existing_one(repo):
    git(repo, "branch", "feature/demo-2")

    started = git_client.start_branch(str(repo), BRANCH)

    assert started.branch == BRANCH


def test_start_branch_never_runs_repo_hooks(repo):
    marker = repo / "hook-ran"
    make_executable(repo / ".git" / "hooks" / "post-checkout", f"#!/bin/sh\ntouch '{marker}'\n")

    git_client.start_branch(str(repo), BRANCH)

    assert not marker.exists()


# ---------------------------------------------------------------- snapshot


def test_snapshot_reflects_branch_head_refs_and_digest(repo):
    git_client.start_branch(str(repo), BRANCH)

    snap = git_client.snapshot(str(repo))

    assert snap.branch == BRANCH
    assert snap.head == git(repo, "rev-parse", "HEAD")
    assert snap.refs["refs/heads/" + DEFAULT_BRANCH] == snap.head
    assert snap.refs["refs/heads/" + BRANCH] == snap.head
    assert snap.config_digest


def test_snapshot_changes_after_a_commit_and_a_tag(repo):
    git_client.start_branch(str(repo), BRANCH)
    before = git_client.snapshot(str(repo))

    new_head = commit(repo, "feat: algo")
    git(repo, "tag", "v1")
    after = git_client.snapshot(str(repo))

    assert after.head == new_head != before.head
    assert after.refs["refs/heads/" + BRANCH] == new_head
    assert after.refs["refs/tags/v1"] == new_head
    assert "refs/tags/v1" not in before.refs


def test_snapshot_branch_is_none_on_detached_head(repo):
    git(repo, "checkout", "-q", "--detach")

    assert git_client.snapshot(str(repo)).branch is None


def test_config_digest_is_stable_and_changes_with_config_and_hooks(repo):
    first = git_client.snapshot(str(repo)).config_digest
    assert git_client.snapshot(str(repo)).config_digest == first

    git(repo, "config", "core.fsmonitor", "true")
    second = git_client.snapshot(str(repo)).config_digest
    assert second != first

    make_executable(repo / ".git" / "hooks" / "pre-commit", "#!/bin/sh\nexit 0\n")
    third = git_client.snapshot(str(repo)).config_digest
    assert third not in (first, second)


def test_config_digest_changes_when_a_hook_content_changes(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    make_executable(hook, "#!/bin/sh\nexit 0\n")
    first = git_client.snapshot(str(repo)).config_digest

    make_executable(hook, "#!/bin/sh\nexit 1\n")

    assert git_client.snapshot(str(repo)).config_digest != first


# ---------------------------------------------------------------- commits and ancestry


def test_commits_lists_subject_and_files_oldest_first(repo):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "test(demo-E1): 🔴 uno", {"tests/test_a.py": "x"})
    commit(repo, "feat(demo-E1): 🟢 dos", {"src/a.py": "a = 3\n", "src/b.py": "b"})

    result = git_client.commits(str(repo), base)

    assert [item.subject for item in result] == ["test(demo-E1): 🔴 uno", "feat(demo-E1): 🟢 dos"]
    assert result[0].files == ("tests/test_a.py",)
    assert sorted(result[1].files) == ["src/a.py", "src/b.py"]
    assert result[1].sha == git(repo, "rev-parse", "HEAD")


def test_commits_of_an_empty_range_is_empty(repo):
    assert git_client.commits(str(repo), git(repo, "rev-parse", "HEAD")) == []


def test_commits_rejects_an_invalid_base(repo):
    with pytest.raises(git_client.GitError):
        git_client.commits(str(repo), "--all")


def test_rewritten_is_empty_for_a_normal_commit_and_not_after_amend(repo):
    before = git(repo, "rev-parse", "HEAD")
    commit(repo, "feat: uno")
    child = git(repo, "rev-parse", "HEAD")
    assert git_client.rewritten(str(repo), before, child) == []

    git(repo, "commit", "-q", "--amend", "-m", "feat: reescrito")
    amended = git(repo, "rev-parse", "HEAD")

    assert git_client.rewritten(str(repo), child, amended) == [child]


def test_merges_detects_a_merge_commit(repo):
    before = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "side")
    commit(repo, "feat: lado", {"side.txt": "s"})
    git(repo, "checkout", "-q", DEFAULT_BRANCH)
    commit(repo, "feat: principal", {"main.txt": "m"})
    git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    merge = git(repo, "rev-parse", "HEAD")

    assert git_client.merges(str(repo), before, merge) == [merge]


def test_ancestry_combines_rewritten_and_merges(repo):
    before = git(repo, "rev-parse", "HEAD")
    commit(repo, "feat: uno")

    result = git_client.ancestry(str(repo), before, git(repo, "rev-parse", "HEAD"))

    assert result == git_client.Ancestry(rewritten=(), merges=())


# ---------------------------------------------------------------- paths


def test_changed_paths_marks_deletes_and_symlinks(repo):
    base = git(repo, "rev-parse", "HEAD")
    (repo / "base.txt").unlink()
    os.symlink("src/a.py", repo / "link")
    (repo / "src" / "ñandú ü.py").write_text("x", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "feat: cambios")

    changes = {item.path: item for item in git_client.changed_paths(str(repo), base)}

    assert changes["base.txt"].deleted is True
    assert changes["link"].mode == "120000"
    assert changes["link"].deleted is False
    assert changes["src/ñandú ü.py"].mode == "100644"


def test_changed_paths_rejects_an_invalid_base(repo):
    with pytest.raises(git_client.GitError):
        git_client.changed_paths(str(repo), "zzzz")


def test_dirty_paths_sees_tracked_changes_only(repo):
    (repo / "src" / "a.py").write_text("a = 2\n", encoding="utf-8")
    (repo / "untracked.txt").write_text("x", encoding="utf-8")
    (repo / ".harness").mkdir()
    (repo / ".harness" / "board.json").write_text("{}", encoding="utf-8")

    assert git_client.dirty_paths(str(repo)) == ["src/a.py"]


def test_dirty_paths_never_runs_the_configured_fsmonitor(repo):
    marker = repo / "fsmonitor-ran"
    script = repo / "fsmonitor.sh"
    make_executable(script, f"#!/bin/sh\ntouch '{marker}'\nprintf '\\0'\n")
    git(repo, "config", "core.fsmonitor", str(script))
    (repo / "src" / "a.py").write_text("a = 2\n", encoding="utf-8")

    assert git_client.dirty_paths(str(repo)) == ["src/a.py"]
    assert not marker.exists()


# ---------------------------------------------------------------- errors


def test_git_failures_are_git_errors_in_spanish(tmp_path):
    missing = str(tmp_path / "missing")

    with pytest.raises(git_client.GitError) as error:
        git_client.snapshot(missing)

    assert not isinstance(error.value, board.BoardError)
    assert "git" in str(error.value)


def test_snapshot_outside_a_repository_is_a_git_error(tmp_path):
    with pytest.raises(git_client.GitError):
        git_client.snapshot(str(tmp_path))


# ---------------------------------------------------------------- temporary_worktree


def worktree_lines(root):
    return git(root, "worktree", "list", "--porcelain").count("worktree ")


def test_temporary_worktree_checks_out_the_requested_sha_outside_the_repo(repo):
    first = git(repo, "rev-parse", "HEAD")
    commit(repo, "chore: second", {"second.txt": "2"})

    with git_client.temporary_worktree(str(repo), first) as path:
        assert os.path.isfile(os.path.join(path, "base.txt"))
        assert not os.path.exists(os.path.join(path, "second.txt"))
        assert os.path.commonpath([os.path.realpath(path), os.path.realpath(str(repo))]) != os.path.realpath(str(repo))
        assert worktree_lines(repo) == 2


def test_temporary_worktree_leaves_nothing_behind_after_the_block(repo):
    head = git(repo, "rev-parse", "HEAD")

    with git_client.temporary_worktree(str(repo), head) as path:
        temp_dir = os.path.dirname(path)

    assert not os.path.exists(temp_dir)
    assert worktree_lines(repo) == 1


def test_temporary_worktree_cleans_up_when_the_block_raises(repo):
    head = git(repo, "rev-parse", "HEAD")
    seen = {}

    with pytest.raises(RuntimeError):
        with git_client.temporary_worktree(str(repo), head) as path:
            seen["temp_dir"] = os.path.dirname(path)
            raise RuntimeError("boom")

    assert not os.path.exists(seen["temp_dir"])
    assert worktree_lines(repo) == 1


def test_temporary_worktree_cleans_up_when_the_block_removed_the_worktree_itself(repo):
    head = git(repo, "rev-parse", "HEAD")

    with git_client.temporary_worktree(str(repo), head) as path:
        temp_dir = os.path.dirname(path)
        git(repo, "worktree", "remove", "--force", path)

    assert not os.path.exists(temp_dir)


def test_temporary_worktree_does_not_change_refs_or_the_config_digest(repo):
    head = git(repo, "rev-parse", "HEAD")
    before = git_client.snapshot(str(repo))

    with git_client.temporary_worktree(str(repo), head):
        pass

    after = git_client.snapshot(str(repo))
    assert (after.refs, after.config_digest, after.head) == (before.refs, before.config_digest, before.head)
    assert git(repo, "status", "--porcelain") == ""


def test_temporary_worktree_with_an_invalid_sha_is_a_git_error_and_creates_nothing(repo, monkeypatch, tmp_path):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(git_client.tempfile, "tempdir", None)

    with pytest.raises(git_client.GitError):
        with git_client.temporary_worktree(str(repo), "zzzz"):
            pytest.fail("the block must not run")

    assert list(tmp_path.glob(f"{git_client.WORKTREE_TEMP_PREFIX}*")) == []
    assert worktree_lines(repo) == 1


def test_temporary_worktree_with_an_unknown_sha_is_a_git_error(repo):
    with pytest.raises(git_client.GitError):
        with git_client.temporary_worktree(str(repo), "f" * 40):
            pytest.fail("the block must not run")

    assert worktree_lines(repo) == 1


def test_temporary_worktree_prunes_a_worktree_left_by_a_dead_coordinator(repo, tmp_path):
    head = git(repo, "rev-parse", "HEAD")
    orphan = tmp_path / "orphan"
    git(repo, "worktree", "add", "--detach", str(orphan), head)
    shutil.rmtree(orphan)
    assert worktree_lines(repo) == 2

    with git_client.temporary_worktree(str(repo), head):
        assert worktree_lines(repo) == 2

    assert worktree_lines(repo) == 1


def test_temporary_worktree_never_runs_a_repository_hook(repo):
    marker = repo / "hook-ran"
    make_executable(repo / ".git" / "hooks" / "post-checkout", f"#!/bin/sh\ntouch '{marker}'\n")
    head = git(repo, "rev-parse", "HEAD")

    with git_client.temporary_worktree(str(repo), head):
        pass

    assert not marker.exists()


# ---------------------------------------------------------------- commit_file


def configure_identity(repo):
    git(repo, "config", "user.name", "factory")
    git(repo, "config", "user.email", "factory@example.com")


def test_commit_file_commits_only_that_file_and_leaves_other_changes_uncommitted(repo):
    configure_identity(repo)
    git_client.start_branch(str(repo), BRANCH)
    (repo / "docs" / "tareas").mkdir(parents=True)
    (repo / "docs" / "tareas" / "demo.md").write_text("# demo\n", encoding="utf-8")
    (repo / "src" / "a.py").write_text("a = 2\n", encoding="utf-8")

    sha = git_client.commit_file(str(repo), "docs/tareas/demo.md", "docs(demo): resumen de la tarea")

    assert sha == git(repo, "rev-parse", "HEAD")
    assert git(repo, "log", "-1", "--format=%s") == "docs(demo): resumen de la tarea"
    assert git(repo, "show", "--name-only", "--format=", "HEAD") == "docs/tareas/demo.md"
    assert git(repo, "status", "--porcelain", "--untracked-files=no") == "M src/a.py"


def test_commit_file_fails_without_a_configured_identity(repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(name, raising=False)
    git(repo, "config", "user.useConfigOnly", "true")
    (repo / "nuevo.md").write_text("x\n", encoding="utf-8")
    head = git(repo, "rev-parse", "HEAD")

    with pytest.raises(git_client.GitError):
        git_client.commit_file(str(repo), "nuevo.md", "docs(demo): x")

    assert git(repo, "rev-parse", "HEAD") == head


def test_commit_file_fails_when_the_file_has_nothing_to_commit(repo):
    configure_identity(repo)

    with pytest.raises(git_client.GitError):
        git_client.commit_file(str(repo), "base.txt", "docs(demo): nada")


def test_commit_file_treats_a_path_with_pattern_characters_as_literal(repo):
    configure_identity(repo)
    (repo / "ab.md").write_text("v1\n", encoding="utf-8")
    git(repo, "add", "ab.md")
    git(repo, "commit", "-q", "-m", "docs: ab")
    (repo / "ab.md").write_text("v2\n", encoding="utf-8")
    (repo / "a[b].md").write_text("new\n", encoding="utf-8")

    git_client.commit_file(str(repo), "a[b].md", "docs(demo): literal")

    assert git(repo, "show", "--name-only", "--format=", "HEAD") == "a[b].md"
    assert git(repo, "status", "--porcelain", "--untracked-files=no") == "M ab.md"


def test_commit_files_commits_both_files_in_one_commit_and_leaves_other_changes_out(repo):
    configure_identity(repo)
    (repo / "docs").mkdir()
    (repo / "docs" / "a.md").write_text("a\n", encoding="utf-8")
    (repo / "CHANGELOG.md").write_text("c\n", encoding="utf-8")
    (repo / "src" / "a.py").write_text("a = 3\n", encoding="utf-8")
    head = git(repo, "rev-parse", "HEAD")

    sha = git_client.commit_files(str(repo), ["docs/a.md", "CHANGELOG.md"], "chore(demo): versión 1.0.1")

    assert sha == git(repo, "rev-parse", "HEAD")
    assert git(repo, "rev-list", "--count", f"{head}..HEAD") == "1"
    assert git(repo, "show", "--name-only", "--format=", "HEAD").splitlines() == ["CHANGELOG.md", "docs/a.md"]
    assert git(repo, "status", "--porcelain", "--untracked-files=no") == "M src/a.py"


# ---------------------------------------------------------------- push_branch (a local bare remote only)

PUSH_BRANCH = "feature/x"


@pytest.fixture
def pushable(repo, tmp_path_factory):
    bare = tmp_path_factory.mktemp("remote") / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", DEFAULT_BRANCH, str(bare)], check=True)
    git(repo, "remote", "add", "origin", bare.as_uri())
    git(repo, "push", "-q", "origin", DEFAULT_BRANCH)
    git(repo, "switch", "-q", "-c", PUSH_BRANCH)
    commit(repo, "feat: work", {"work.txt": "w"})
    return repo, bare


def remote_refs(bare):
    return subprocess.run(
        ["git", "-C", str(bare), "for-each-ref", "--format=%(refname) %(objectname)"],
        check=True, capture_output=True, text=True,
    ).stdout.splitlines()


def test_push_branch_publishes_only_the_working_branch(pushable):
    repo, bare = pushable
    main_before = git(bare, "rev-parse", DEFAULT_BRANCH)
    git(repo, "tag", "v1")
    git(repo, "branch", "-f", DEFAULT_BRANCH, "HEAD")

    result = git_client.push_branch(str(repo), PUSH_BRANCH, 60)

    assert result == git_client.PushResult(pushed=True, reason=None)
    head = git(repo, "rev-parse", "HEAD")
    assert sorted(remote_refs(bare)) == sorted([
        f"refs/heads/{DEFAULT_BRANCH} {main_before}", f"refs/heads/{PUSH_BRANCH} {head}",
    ])


def test_push_branch_reports_a_remote_that_does_not_exist(pushable):
    repo, bare = pushable
    git(repo, "remote", "set-url", "origin", (bare.parent / "missing.git").as_uri())

    result = git_client.push_branch(str(repo), PUSH_BRANCH, 60)

    assert result.pushed is False
    assert result.reason.startswith("git push falló (código ")


def test_push_branch_never_runs_the_command_of_an_ext_url(pushable, tmp_path):
    repo, _ = pushable
    marker = tmp_path / "marker"
    git(repo, "remote", "set-url", "origin", f"ext::sh -c 'touch {marker}'")

    result = git_client.push_branch(str(repo), PUSH_BRANCH, 60)

    assert result.pushed is False
    assert not marker.exists()


# ---------------------------------------------------------------- fetch_bundle (D170)


def test_fetch_bundle_brings_the_branch_without_a_checkout(repo, tmp_path_factory):
    source = tmp_path_factory.mktemp("source")
    git(source, "clone", "-q", str(repo), ".")
    git(source, "switch", "-q", "-c", BRANCH)
    tip = commit(source, "feat: work", {"work.txt": "w"})
    bundle = tmp_path_factory.mktemp("bundles") / "rama.bundle"
    git(source, "bundle", "create", str(bundle), f"refs/heads/{BRANCH}")
    head_before = git(repo, "rev-parse", "HEAD")

    git_client.fetch_bundle(str(repo), bundle, BRANCH)

    assert git(repo, "rev-parse", f"refs/heads/{BRANCH}") == tip
    assert git(repo, "branch", "--show-current") == DEFAULT_BRANCH
    assert git(repo, "rev-parse", "HEAD") == head_before
    assert not (repo / "work.txt").exists()


def test_fetch_bundle_fails_on_a_truncated_bundle_and_creates_no_branch(repo, tmp_path_factory):
    source = tmp_path_factory.mktemp("source")
    git(source, "clone", "-q", str(repo), ".")
    git(source, "switch", "-q", "-c", BRANCH)
    commit(source, "feat: work", {"work.txt": "w"})
    bundle = tmp_path_factory.mktemp("bundles") / "rama.bundle"
    git(source, "bundle", "create", str(bundle), f"refs/heads/{BRANCH}")
    data = bundle.read_bytes()
    bundle.write_bytes(data[: len(data) // 2])

    with pytest.raises(git_client.GitError) as error:
        git_client.fetch_bundle(str(repo), bundle, BRANCH)

    assert error.value.rejected is False
    assert git(repo, "branch", "--list", BRANCH) == ""


# ---------------------------------------------------------------- modified_existing_tests


def test_modified_existing_tests_lists_modified_and_deleted_tests_only(repo):
    commit(repo, "chore: tests", {"tests/test_a.py": "a\n", "tests/test_b.py": "b\n", "app.py": "x\n"})
    base = git(repo, "rev-parse", "HEAD")
    (repo / "tests" / "test_a.py").write_text("changed\n", encoding="utf-8")
    (repo / "tests" / "test_b.py").unlink()
    (repo / "tests" / "test_c.py").write_text("new\n", encoding="utf-8")
    (repo / "app.py").write_text("changed\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "feat: cambios")

    result = git_client.modified_existing_tests(str(repo), base)

    assert sorted(result) == ["tests/test_a.py", "tests/test_b.py"]


def test_a_renamed_test_shows_the_old_path_and_not_the_new_one(repo):
    commit(repo, "chore: tests", {"tests/test_a.py": "line one\nline two\nline three\n"})
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "mv", "tests/test_a.py", "tests/test_z.py")
    git(repo, "commit", "-q", "-m", "refactor: renombre")

    result = git_client.modified_existing_tests(str(repo), base)

    assert result == ["tests/test_a.py"]


def test_modified_existing_tests_is_empty_without_test_changes(repo):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "feat: algo", {"src/a.py": "a = 2\n", "tests/test_new.py": "n\n"})

    assert git_client.modified_existing_tests(str(repo), base) == []


def test_modified_existing_tests_keeps_paths_with_spaces_and_non_ascii(repo):
    commit(repo, "chore: tests", {"tests/test ñ.py": "a\n"})
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "fix: cambio", {"tests/test ñ.py": "b\n"})

    assert git_client.modified_existing_tests(str(repo), base) == ["tests/test ñ.py"]


def test_modified_existing_tests_rejects_an_invalid_base(repo):
    with pytest.raises(git_client.GitError):
        git_client.modified_existing_tests(str(repo), "zzzz")


# ---------------------------------------------------------------- continue_branch


def test_continue_branch_switches_to_a_local_branch_and_returns_its_tip(repo):
    git(repo, "switch", "-q", "-c", BRANCH)
    tip = commit(repo, "feat: work")
    git(repo, "switch", "-q", DEFAULT_BRANCH)
    refs_before = git(repo, "for-each-ref", "--format=%(refname)")

    started = git_client.continue_branch(str(repo), BRANCH)

    assert started == git_client.BranchStart(branch=BRANCH, base_sha=tip)
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == BRANCH
    assert git(repo, "for-each-ref", "--format=%(refname)") == refs_before


def test_continue_branch_keeps_the_branch_when_already_on_it(repo):
    git(repo, "switch", "-q", "-c", BRANCH)
    tip = commit(repo, "feat: work")

    started = git_client.continue_branch(str(repo), BRANCH)

    assert started.base_sha == tip
    assert git(repo, "rev-parse", "HEAD") == tip


def test_continue_branch_creates_a_local_copy_of_a_remote_only_branch(repo, tmp_path_factory):
    remote = tmp_path_factory.mktemp("remote")
    git(remote, "init", "-q", "--bare", "-b", DEFAULT_BRANCH)
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "switch", "-q", "-c", BRANCH)
    tip = commit(repo, "feat: work")
    git(repo, "push", "-q", "origin", BRANCH)
    git(repo, "switch", "-q", DEFAULT_BRANCH)
    git(repo, "branch", "-q", "-D", BRANCH)
    git(repo, "fetch", "-q", "origin")

    started = git_client.continue_branch(str(repo), BRANCH)

    assert started == git_client.BranchStart(branch=BRANCH, base_sha=tip)
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == BRANCH
    assert git(repo, "rev-parse", "refs/heads/" + BRANCH) == tip
    assert subprocess.run(
        ["git", "-C", str(repo), "config", "--get", f"branch.{BRANCH}.remote"], capture_output=True,
    ).returncode != 0


def test_continue_branch_fails_when_the_branch_exists_nowhere(repo):
    with pytest.raises(git_client.GitError):
        git_client.continue_branch(str(repo), BRANCH)

    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == DEFAULT_BRANCH


def test_continue_branch_refuses_tracked_changes(repo):
    git(repo, "branch", BRANCH)
    (repo / "src" / "a.py").write_text("a = 2\n", encoding="utf-8")

    with pytest.raises(git_client.GitError) as caught:
        git_client.continue_branch(str(repo), BRANCH)

    assert "src/a.py" in str(caught.value)
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == DEFAULT_BRANCH


@pytest.mark.parametrize("branch", ["main", "master", "develop", "qa"])
def test_continue_branch_refuses_a_protected_branch(repo, branch):
    with pytest.raises(git_client.GitError):
        git_client.continue_branch(str(repo), branch)


def test_continue_branch_refuses_a_branch_without_the_work_prefix(repo):
    git(repo, "branch", "otra/x")

    with pytest.raises(git_client.GitError):
        git_client.continue_branch(str(repo), "otra/x")


# ---------------------------------------------------------------- is_ancestor


def test_is_ancestor_is_true_for_an_older_commit_and_false_otherwise(repo):
    old = git(repo, "rev-parse", "HEAD")
    new = commit(repo, "feat: next")
    git(repo, "switch", "-q", "-c", "feature/side", old)
    side = commit(repo, "feat: side")

    assert git_client.is_ancestor(str(repo), old, new) is True
    assert git_client.is_ancestor(str(repo), new, old) is False
    assert git_client.is_ancestor(str(repo), side, new) is False
