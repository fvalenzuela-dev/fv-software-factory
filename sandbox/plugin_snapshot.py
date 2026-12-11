"""Snapshot of the plugin folder that the sandbox mounts, when that folder is not a git repo (S-01).

``experiments.prepare_container`` normally takes the snapshot with ``git archive HEAD``. A plugin
installed from a marketplace lives in a cache folder that is not a git repo (or, worse, is inside
another one), so there is no ``HEAD`` to archive. Then the folder itself is copied into the same tar
file that ``git archive`` would leave, and the ``tar -x`` step that follows does not change.

What goes into the sandbox is decided here, so the filter is strict: symbolic links are never
followed, only regular files are copied, the folders ``.git``, ``.harness``, ``__pycache__`` and
``.venv`` are skipped at any depth, anything that ``protect_secrets.is_secret_path`` flags (S-01) is
left out, and the sum of the sizes has a cap so a wrong folder (for example a ``CLAUDE_PLUGIN_ROOT`` that
was not replaced) cannot put half a disk in the container. Nothing here talks to Docker.
"""

import os
import stat
import sys
import tarfile
from pathlib import Path
from typing import Callable, List, Optional, Tuple

SANDBOX_DIR = Path(__file__).resolve().parent
ROOT_DIR = SANDBOX_DIR.parent
for _folder in (SANDBOX_DIR, ROOT_DIR / "board", ROOT_DIR / "hooks" / "scripts"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import board  # noqa: E402
import protect_secrets  # noqa: E402
import rescue  # noqa: E402
import schema_check  # noqa: E402

GitRunner = Callable[[str, List[str]], str]

SOURCE_GIT = "git"
SOURCE_COPY = "copy"
MAX_SNAPSHOT_BYTES = 50 * 1024 * 1024
EXCLUDED_FOLDER_NAMES = frozenset({".git", ".harness", "__pycache__", ".venv"})
TOPLEVEL_ARGS = ["rev-parse", "--show-toplevel"]
TAR_WRITE_MODE = "w"
MANIFEST_RELATIVE_PATH = ".claude-plugin/plugin.json"
VERSION_KEY = "version"

SIZE_MESSAGE = (
    "the plugin snapshot is larger than {limit} bytes ({size} bytes); check that the plugin folder is the right one"
)


class SnapshotError(Exception):
    """The plugin folder cannot become a snapshot (for example, it is too big)."""


def snapshot_source(root: Path, git: GitRunner) -> str:
    """Tell how the snapshot of ``root`` is taken: with git or by copying the folder.

    A folder inside another repo is not taken for the factory: only the root of a repo is ``git``.

    Args:
        root: Folder of the plugin.
        git: Runs ``git -C <root> <args>`` and returns its output.

    Returns:
        ``SOURCE_GIT`` if ``root`` is the top level of a git repo, else ``SOURCE_COPY``.
    """
    try:
        top = git(str(root), TOPLEVEL_ARGS).strip()
    except board.BoardError:
        return SOURCE_COPY
    return SOURCE_GIT if Path(top).resolve() == root.resolve() else SOURCE_COPY


def collect_files(root: Path) -> List[Tuple[str, str, int]]:
    """List the files that enter the snapshot, never following a symbolic link.

    Args:
        root: Folder of the plugin.

    Returns:
        ``(absolute path, name relative to root, size)`` of each regular file that passes the filter.
    """
    found: List[Tuple[str, str, int]] = []
    for folder, directories, names in os.walk(str(root), followlinks=False):
        directories[:] = sorted(
            name
            for name in directories
            if name not in EXCLUDED_FOLDER_NAMES and not os.path.islink(os.path.join(folder, name))
        )
        for name in sorted(names):
            path = os.path.join(folder, name)
            info = os.lstat(path)
            relative = os.path.relpath(path, str(root)).replace(os.sep, board.PATH_SEPARATOR)
            if stat.S_ISREG(info.st_mode) and not protect_secrets.is_secret_path(relative):
                found.append((path, relative, info.st_size))
    return found


def write_tarball(root: Path, tarball: Path, max_bytes: Optional[int] = None) -> None:
    """Write the files of ``root`` that pass the filter into a tar file, or fail before leaving a partial one.

    Args:
        root: Folder of the plugin.
        tarball: Tar file to write; an old one is replaced.
        max_bytes: Cap of the sum of the sizes; ``MAX_SNAPSHOT_BYTES`` if ``None``.

    Raises:
        SnapshotError: If the files add up to more than the cap (nothing is written).
    """
    limit = MAX_SNAPSHOT_BYTES if max_bytes is None else max_bytes
    files = collect_files(root)
    size = sum(entry[2] for entry in files)
    if size > limit:
        raise SnapshotError(SIZE_MESSAGE.format(limit=limit, size=size))
    partial = tarball.with_name(tarball.name + rescue.PARTIAL_SUFFIX)
    try:
        with tarfile.open(str(partial), TAR_WRITE_MODE) as archive:
            for path, relative, _ in files:
                archive.add(path, arcname=relative, recursive=False)
        os.replace(str(partial), str(tarball))
    finally:
        if partial.exists():
            partial.unlink()


def read_plugin_version(root: Path) -> Optional[str]:
    """Read the ``version`` of ``<root>/.claude-plugin/plugin.json``.

    Args:
        root: Folder of the plugin.

    Returns:
        The version text, or ``None`` if the file is missing, is not JSON or has no text version.
    """
    try:
        manifest = schema_check.read_json(str(root / MANIFEST_RELATIVE_PATH))
    except ValueError:
        return None
    version = manifest.get(VERSION_KEY) if isinstance(manifest, dict) else None
    return version if isinstance(version, str) else None
