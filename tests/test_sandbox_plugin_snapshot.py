"""Tests of the plugin snapshot of a folder that is not a git repo (``sandbox/plugin_snapshot.py``).

This is the only module measured by mutation in its work, so these tests are its runner: only
local temporary folders, real ``tarfile`` and real ``git`` in a temporary repo; no Docker or network.
"""

import json
import os
import subprocess
import tarfile
from pathlib import Path
from typing import List

import pytest

import board
import plugin_snapshot

ENV_FILE = "." + "env"
PEM_FILE = "server." + "pem"
TEMPLATE_FILE = ENV_FILE + ".example"
KEY_FILE = "id_" + "rsa"
MANIFEST_RELATIVE = ".claude-plugin/plugin.json"
VERSION = "0.14.0"
SMALL_LIMIT = 10
EXCLUDED_FOLDERS = [".git", ".harness", "__pycache__", ".venv"]


def write(root: Path, relative: str, content: bytes = b"x") -> Path:
    """Create a file (and its folders) under ``root``."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def names_in(tarball: Path) -> List[str]:
    """Return every member name of a tar file."""
    with tarfile.open(str(tarball)) as archive:
        return archive.getnames()


def run_git(path: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
    )


class FailingGit:
    """A git runner that always fails, like a folder that is not a repo."""

    def __call__(self, root: str, args: List[str]) -> str:
        raise board.BoardError("not a git repository")


# ---------------------------------------------------------------- snapshot_source


def test_the_source_is_git_for_the_root_of_a_repo(tmp_path: Path):
    run_git(tmp_path, "init", "-q")

    assert plugin_snapshot.snapshot_source(tmp_path, board.run_git) == plugin_snapshot.SOURCE_GIT


def test_the_source_is_copy_for_a_folder_without_a_repo():
    assert plugin_snapshot.snapshot_source(Path("/anywhere"), FailingGit()) == plugin_snapshot.SOURCE_COPY


def test_the_source_is_copy_for_a_subfolder_of_another_repo(tmp_path: Path):
    run_git(tmp_path, "init", "-q")
    inside = tmp_path / "plugins" / "fabrica"
    inside.mkdir(parents=True)

    assert plugin_snapshot.snapshot_source(inside, board.run_git) == plugin_snapshot.SOURCE_COPY


def test_the_sources_are_the_documented_words():
    assert (plugin_snapshot.SOURCE_GIT, plugin_snapshot.SOURCE_COPY) == ("git", "copy")


def test_the_default_limit_is_fifty_megabytes():
    assert plugin_snapshot.MAX_SNAPSHOT_BYTES == 50 * 1024 * 1024


# ---------------------------------------------------------------- write_tarball: what goes in


def test_the_tar_has_the_plugin_files_with_relative_names(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "agents/x.md")
    write(root, "sandbox/launch.py")
    write(root, MANIFEST_RELATIVE)
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball)

    assert sorted(names_in(tarball)) == sorted(["agents/x.md", MANIFEST_RELATIVE, "sandbox/launch.py"])


def test_the_content_of_a_file_is_kept(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "a.txt", b"hello")
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball)

    with tarfile.open(str(tarball)) as archive:
        member = archive.extractfile("a.txt")
        assert member is not None
        assert member.read() == b"hello"


@pytest.mark.parametrize("folder", EXCLUDED_FOLDERS)
def test_the_excluded_folders_are_left_out_at_the_root_and_deeper(tmp_path: Path, folder: str):
    root = tmp_path / "plugin"
    write(root, "keep.txt")
    write(root, f"{folder}/inside.txt")
    write(root, f"sandbox/{folder}/deep.txt")
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball)

    assert names_in(tarball) == ["keep.txt"]


def test_a_file_that_is_not_in_an_excluded_folder_but_shares_a_prefix_stays(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, ".gitignore")
    write(root, ".harness-notes.md")
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball)

    assert sorted(names_in(tarball)) == [".gitignore", ".harness-notes.md"]


def test_the_files_that_hold_secrets_are_left_out_but_a_template_stays(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, ENV_FILE)
    write(root, f"config/{ENV_FILE}")
    write(root, PEM_FILE)
    write(root, f"keys/{KEY_FILE}")
    write(root, TEMPLATE_FILE)
    write(root, "board/board.py")
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball)

    assert sorted(names_in(tarball)) == sorted([TEMPLATE_FILE, "board/board.py"])


def test_a_symlink_to_a_file_outside_is_left_out_and_its_target_is_not_read(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "keep.txt")
    outside = write(tmp_path, "outside.txt", b"outside-content")
    (root / "link.txt").symlink_to(outside)
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball)

    assert names_in(tarball) == ["keep.txt"]
    assert b"outside-content" not in tarball.read_bytes()


def test_a_symlink_to_a_folder_is_not_followed(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "keep.txt")
    outside = tmp_path / "outside"
    write(outside, "secret-notes.txt", b"outside-content")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball)

    assert names_in(tarball) == ["keep.txt"]


def test_anything_that_is_not_a_regular_file_is_left_out(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "keep.txt")
    os.mkfifo(str(root / "pipe"))
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball)

    assert names_in(tarball) == ["keep.txt"]


def test_an_empty_folder_gives_a_valid_tar_without_members(tmp_path: Path):
    root = tmp_path / "plugin"
    root.mkdir()
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball)

    assert tarball.is_file()
    assert names_in(tarball) == []


# ---------------------------------------------------------------- write_tarball: the limit


def test_a_folder_over_the_limit_fails_and_leaves_no_tar(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "a.bin", b"x" * 6)
    write(root, "b.bin", b"x" * 6)
    tarball = tmp_path / "out.tar"

    with pytest.raises(plugin_snapshot.SnapshotError) as error:
        plugin_snapshot.write_tarball(root, tarball, max_bytes=SMALL_LIMIT)

    assert f"larger than {SMALL_LIMIT} bytes" in str(error.value)
    assert "plugin snapshot" in str(error.value)
    assert not tarball.exists()
    assert list(tmp_path.glob("out*")) == []


def test_a_folder_exactly_at_the_limit_is_accepted(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "a.bin", b"x" * 4)
    write(root, "b.bin", b"x" * 6)
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball, max_bytes=SMALL_LIMIT)

    assert sorted(names_in(tarball)) == ["a.bin", "b.bin"]


def test_the_files_that_are_left_out_do_not_count_for_the_limit(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "a.bin", b"x" * 4)
    write(root, ".venv/lib/big.bin", b"x" * 1000)
    write(root, ENV_FILE, b"x" * 1000)
    tarball = tmp_path / "out.tar"

    plugin_snapshot.write_tarball(root, tarball, max_bytes=SMALL_LIMIT)

    assert names_in(tarball) == ["a.bin"]


def test_an_old_tar_is_replaced_not_appended(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "new.txt")
    tarball = tmp_path / "out.tar"
    tarball.write_bytes(b"stale")

    plugin_snapshot.write_tarball(root, tarball)

    assert names_in(tarball) == ["new.txt"]


def test_a_folder_over_the_limit_leaves_no_file_next_to_the_tar(tmp_path: Path):
    root = tmp_path / "plugin"
    write(root, "a.bin", b"x" * 20)
    tarball = tmp_path / "out.tar"

    with pytest.raises(plugin_snapshot.SnapshotError):
        plugin_snapshot.write_tarball(root, tarball, max_bytes=SMALL_LIMIT)

    assert sorted(path.name for path in tmp_path.iterdir()) == ["plugin"]


# ---------------------------------------------------------------- read_plugin_version


def write_manifest(root: Path, content: object) -> None:
    write(root, MANIFEST_RELATIVE, json.dumps(content).encode("utf-8"))


def test_the_version_is_read_from_the_manifest(tmp_path: Path):
    write_manifest(tmp_path, {"name": "fabrica", "version": VERSION})

    assert plugin_snapshot.read_plugin_version(tmp_path) == VERSION


@pytest.mark.parametrize("content", [{"name": "x"}, {"version": 3}, {"version": True}, ["0.1.0"], "0.1.0", None])
def test_a_manifest_without_a_text_version_gives_none(tmp_path: Path, content: object):
    write_manifest(tmp_path, content)

    assert plugin_snapshot.read_plugin_version(tmp_path) is None


def test_a_missing_manifest_gives_none(tmp_path: Path):
    assert plugin_snapshot.read_plugin_version(tmp_path) is None


def test_a_broken_manifest_gives_none(tmp_path: Path):
    write(tmp_path, MANIFEST_RELATIVE, b"{not json")

    assert plugin_snapshot.read_plugin_version(tmp_path) is None



def test_a_failure_while_adding_a_file_leaves_neither_the_tar_nor_a_partial_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    root = tmp_path / "plugin"
    write(root, "a.txt")
    tarball = tmp_path / "out.tar"

    def failing_add(self: tarfile.TarFile, *args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(tarfile.TarFile, "add", failing_add)

    with pytest.raises(OSError):
        plugin_snapshot.write_tarball(root, tarball)

    assert sorted(path.name for path in tmp_path.iterdir()) == ["plugin"]
