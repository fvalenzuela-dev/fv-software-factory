"""Rescue of ``traces.db`` from the sandbox container.

Two parts share this module:

* Inside the container, ``rescue.py backup --src ... --dest ...`` makes an online
  copy with the SQLite backup API (the one behind ``sqlite3 .backup``), which also
  captures what is still in the write-ahead log.
* On the host, ``rescue_container`` runs that backup with ``docker exec``, brings the
  copy back with ``docker cp`` (the container never gets a writable mount), verifies it
  and only then stops and removes the container.
"""

import argparse
import re
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

BOARD_DIR = Path(__file__).resolve().parent.parent / "board"
if str(BOARD_DIR) not in sys.path:
    sys.path.insert(0, str(BOARD_DIR))

import board  # noqa: E402
import docker_command  # noqa: E402
import traces_store  # noqa: E402
from firewall import RuleRunner, system_runner  # noqa: E402
from sandbox_config import SandboxConfig  # noqa: E402

CONTAINER_PYTHON = "python3"
CONTAINER_SCRIPT = f"{docker_command.PLUGIN_MOUNT_POINT}/sandbox/rescue.py"
CONTAINER_SOURCE = f"{docker_command.HARNESS_DIR}/{traces_store.DB_FILE_NAME}"
CONTAINER_RESCUE_PATH = f"/tmp/rescue/{traces_store.DB_FILE_NAME}"
PARTIAL_SUFFIX = ".partial"
BACKUP_COMMAND = "backup"
LEAVE_WAL_SQL = "PRAGMA journal_mode = DELETE"
SIDE_FILE_SUFFIXES = ("-wal", "-shm")
CLEANUP_COMMAND = ("rm", "-f", "--")
INTEGRITY_OK = "ok"
FAILURE_CODE = 1
RUN_ID_PATTERN = board.RUN_ID_PATTERN
PARENT_MARKER = board.PARENT_MARKER
TABLE_PATTERN = re.compile(r"CREATE TABLE IF NOT EXISTS (\w+)")
EXPECTED_TABLES = tuple(TABLE_PATTERN.findall(traces_store.SCHEMA_SQL))

INVALID_RUN_ID_MESSAGE = "run_id must be a plain name without '/', spaces or '..'"
SOURCE_MISSING_MESSAGE = "source database does not exist: {path}"
DEST_EXISTS_MESSAGE = "destination already exists and will not be overwritten: {path}"
COPY_MISSING_MESSAGE = "copy does not exist: {path}"
COPY_NOT_REGULAR_MESSAGE = "copy is not a regular file: {path}"
SQLITE_ERROR_MESSAGE = "SQLite error on {path}: {detail}"
INTEGRITY_FAILED_MESSAGE = "integrity_check failed on {path}: {detail}"
MISSING_TABLES_MESSAGE = "copy is missing trace tables: {tables}"
CLEANUP_FAILED_MESSAGE = "removing the previous copy inside the container failed with exit code {code}; the container was kept"
BACKUP_FAILED_MESSAGE = "backup inside the container failed with exit code {code}; the container was kept"
COPY_FAILED_MESSAGE = "docker cp failed with exit code {code}; the container was kept"
VERIFY_FAILED_MESSAGE = "the copy failed verification ({detail}); the container was kept"
STOP_FAILED_MESSAGE = "rescue saved at {path} but docker stop failed with exit code {code}; the container was kept"
REMOVE_FAILED_MESSAGE = "rescue saved at {path} but docker rm failed with exit code {code}"
RESCUED_MESSAGE = "rescue saved at {path}; the container was stopped and removed"
RESCUED_KEPT_MESSAGE = "rescue saved at {path}; the container was kept"
ERROR_MESSAGE = "error: {detail}"


class RescueError(Exception):
    """A rescue step failed; the message says why."""


@dataclass
class RescueResult:
    """Outcome of ``rescue_container``.

    Attributes:
        returncode: ``0`` when the copy was verified and the container removed.
        message: Human-readable summary or the reason for the failure.
        path: Where the verified copy was saved, or ``None`` if there is none.
    """

    returncode: int
    message: str
    path: Optional[Path] = None


def backup_database(src: Path, dest: Path) -> None:
    """Copy a live SQLite database with the online backup API.

    The source is opened read-only. The copy is switched out of WAL mode (the backup
    API keeps that mode) and its ``-wal``/``-shm`` side files are removed, so it opens
    read-only on its own. A partial destination is removed on failure.

    Args:
        src: Database to copy (may be in WAL mode with an open writer).
        dest: New file for the copy; its folder is created if needed.

    Raises:
        RescueError: If the source is missing, the destination exists or SQLite fails.
    """
    if not src.is_file():
        raise RescueError(SOURCE_MISSING_MESSAGE.format(path=src))
    if dest.exists():
        raise RescueError(DEST_EXISTS_MESSAGE.format(path=dest))
    dest.parent.mkdir(parents=True, exist_ok=True)
    source_conn = None
    dest_conn = None
    try:
        source_conn = sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True)
        dest_conn = sqlite3.connect(str(dest))
        source_conn.backup(dest_conn)
        dest_conn.execute(LEAVE_WAL_SQL)
    except sqlite3.Error as error:
        dest.unlink(missing_ok=True)
        raise RescueError(SQLITE_ERROR_MESSAGE.format(path=src, detail=error)) from error
    finally:
        for conn in (source_conn, dest_conn):
            if conn is not None:
                conn.close()
        for suffix in SIDE_FILE_SUFFIXES:
            dest.with_name(dest.name + suffix).unlink(missing_ok=True)


def discard_copy(path: Path) -> None:
    """Remove a rejected copy without following links.

    Args:
        path: Regular file, symbolic link (only the link is removed, never its
            target), folder or nothing at all.
    """
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def verify_copy(path: Path) -> None:
    """Check that a copy is a healthy ``traces.db``.

    Args:
        path: Copy to verify.

    Raises:
        RescueError: If the file is missing, is a symbolic link or not a regular
            file, ``PRAGMA integrity_check`` is not ``ok`` or any table of the
            trace schema is absent.
    """
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise RescueError(COPY_NOT_REGULAR_MESSAGE.format(path=path))
    if not path.is_file():
        raise RescueError(COPY_MISSING_MESSAGE.format(path=path))
    conn = None
    try:
        conn = sqlite3.connect(str(path))
        integrity = [row[0] for row in conn.execute("PRAGMA integrity_check")]
        if integrity != [INTEGRITY_OK]:
            raise RescueError(INTEGRITY_FAILED_MESSAGE.format(path=path, detail="; ".join(integrity)))
        present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    except sqlite3.Error as error:
        raise RescueError(SQLITE_ERROR_MESSAGE.format(path=path, detail=error)) from error
    finally:
        if conn is not None:
            conn.close()
    missing = [table for table in EXPECTED_TABLES if table not in present]
    if missing:
        raise RescueError(MISSING_TABLES_MESSAGE.format(tables=", ".join(missing)))


def check_run_id(run_id: str) -> None:
    """Require a run id that is safe to use as a folder name.

    Args:
        run_id: Identifier of the run.

    Raises:
        ValueError: If it is empty, has a path separator, a space, ``..`` or
            starts with ``-``.
    """
    if not RUN_ID_PATTERN.fullmatch(run_id) or PARENT_MARKER in run_id:
        raise ValueError(INVALID_RUN_ID_MESSAGE)


def rescue_container(
    config: SandboxConfig, run_id: str, runner: Optional[RuleRunner] = None, close: bool = True
) -> RescueResult:
    """Rescue ``traces.db`` from the container, then stop and remove it (unless ``close`` is false).

    A copy left in the container by an earlier attempt is removed first, so a retry
    works. The container is only stopped and removed after the copy was brought to
    ``<rescue_dir>/<run_id>/traces.db`` and passed ``verify_copy`` (which also rejects
    a link or a folder). Any earlier failure leaves the container running. An existing rescue is never overwritten.

    Args:
        config: Validated sandbox settings.
        run_id: Name of the run; becomes a folder under ``config.rescue_dir``.
        runner: Executes one command and returns its exit code; defaults to
            ``firewall.system_runner``.
        close: When false the copy is brought and verified the same way, but the
            container is neither stopped nor removed.

    Returns:
        The outcome, with a non-zero code and a message on any failure.

    Raises:
        ValueError: If ``run_id`` is not a safe folder name.
    """
    check_run_id(run_id)
    runner = runner or system_runner
    dest = config.rescue_dir / run_id / traces_store.DB_FILE_NAME
    if dest.exists():
        return RescueResult(FAILURE_CODE, DEST_EXISTS_MESSAGE.format(path=dest))
    partial = dest.with_name(dest.name + PARTIAL_SUFFIX)

    cleanup_command = [*CLEANUP_COMMAND, CONTAINER_RESCUE_PATH]
    code = runner(docker_command.exec_args(config, cleanup_command, user=docker_command.FACTORY_USER))
    if code:
        return RescueResult(FAILURE_CODE, CLEANUP_FAILED_MESSAGE.format(code=code))

    backup_command = [
        CONTAINER_PYTHON,
        CONTAINER_SCRIPT,
        BACKUP_COMMAND,
        "--src",
        CONTAINER_SOURCE,
        "--dest",
        CONTAINER_RESCUE_PATH,
    ]
    code = runner(docker_command.exec_args(config, backup_command, user=docker_command.FACTORY_USER))
    if code:
        return RescueResult(FAILURE_CODE, BACKUP_FAILED_MESSAGE.format(code=code))

    dest.parent.mkdir(parents=True, exist_ok=True)
    code = runner(["docker", "cp", f"{config.container_name}:{CONTAINER_RESCUE_PATH}", str(partial)])
    if code:
        discard_copy(partial)
        return RescueResult(FAILURE_CODE, COPY_FAILED_MESSAGE.format(code=code))
    try:
        verify_copy(partial)
    except RescueError as error:
        discard_copy(partial)
        return RescueResult(FAILURE_CODE, VERIFY_FAILED_MESSAGE.format(detail=error))
    partial.replace(dest)
    if not close:
        return RescueResult(0, RESCUED_KEPT_MESSAGE.format(path=dest), dest)
    return close_container(config, runner, dest)


def close_container(config: SandboxConfig, runner: RuleRunner, dest: Path) -> RescueResult:
    """Stop and remove the container of a copy that is already saved and verified.

    Args:
        config: Validated sandbox settings.
        runner: Executes one command and returns its exit code.
        dest: Where the verified copy lives (reported in the result).

    Returns:
        A zero code when both commands worked; otherwise the failure, keeping the container
        that could not be stopped or removed.
    """
    code = runner(docker_command.stop_args(config))
    if code:
        return RescueResult(FAILURE_CODE, STOP_FAILED_MESSAGE.format(path=dest, code=code), dest)
    code = runner(docker_command.remove_args(config))
    if code:
        return RescueResult(FAILURE_CODE, REMOVE_FAILED_MESSAGE.format(path=dest, code=code), dest)
    return RescueResult(0, RESCUED_MESSAGE.format(path=dest), dest)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the in-container ``backup`` command.

    Args:
        argv: Command-line arguments, or ``None`` for ``sys.argv``.

    Returns:
        ``0`` on success, ``1`` if the backup fails.
    """
    parser = argparse.ArgumentParser(description="Copy traces.db with the SQLite backup API.")
    commands = parser.add_subparsers(dest="command", required=True)
    backup = commands.add_parser(BACKUP_COMMAND, help="copy a live database")
    backup.add_argument("--src", type=Path, required=True, help="database to copy")
    backup.add_argument("--dest", type=Path, required=True, help="new file for the copy")
    options = parser.parse_args(argv)
    try:
        backup_database(options.src, options.dest)
    except RescueError as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return FAILURE_CODE
    return 0


if __name__ == "__main__":
    sys.exit(main())
