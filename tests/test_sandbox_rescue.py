"""Tests of the traces.db rescue: real SQLite in WAL mode, Docker simulated at the border."""

import importlib
import os
import sqlite3
import sys
from pathlib import Path
from typing import Callable, List, Optional

import pytest

import docker_command
import rescue
import sandbox_config
import traces_store

ROW_COUNT = 3
EVENT_KIND = "prompt"
EVENT_TIME = "2026-12-05T00:00:00.000Z"
RUN_ID = "run-1"
FAILED_CODE = 3
NOT_A_DATABASE = b"this is not a sqlite database" * 100
PAGE_SIZE = 4096
INDEX_NAME = "large_value"
INDEXED_VALUE = b"value-00005"
DAMAGED_PREFIX = b"VALUE"
LARGE_TABLE_ROWS = 20
LARGE_TABLE_SQL = "CREATE TABLE large (id INTEGER PRIMARY KEY, value TEXT)"
LARGE_INDEX_SQL = "CREATE INDEX " + INDEX_NAME + " ON large (value)"
INDEX_ROOT_SQL = "SELECT rootpage FROM sqlite_master WHERE name = ?"
UNRELATED_TABLE_SQL = "CREATE TABLE unrelated (id INTEGER)"


def make_live_database(root: Path, rows: int = ROW_COUNT) -> sqlite3.Connection:
    """Create ``<root>/.harness/traces.db`` in WAL mode with rows left in the WAL.

    Returns:
        The still-open writer connection (closing it would checkpoint the WAL).
    """
    (root / ".harness").mkdir(parents=True)
    conn = traces_store.open_store(str(root))
    assert conn is not None
    conn.execute("PRAGMA wal_autocheckpoint = 0")
    for _ in range(rows):
        traces_store.append_event(conn, EVENT_KIND, at=EVENT_TIME)
    return conn


def count_events(path: Path) -> int:
    """Return the number of rows in the ``events`` table of ``path``."""
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def live_db(tmp_path: Path):
    """Yield the path of a WAL database with unflushed rows, then close it."""
    conn = make_live_database(tmp_path / "live")
    yield tmp_path / "live" / ".harness" / "traces.db"
    conn.close()


@pytest.fixture
def valid_copy(tmp_path: Path, live_db: Path) -> Path:
    """Return a verified-good copy of the live database."""
    dest = tmp_path / "good" / "traces.db"
    rescue.backup_database(live_db, dest)
    return dest


def test_backup_includes_rows_still_in_the_wal(tmp_path, live_db):
    dest = tmp_path / "out" / "traces.db"
    wal = live_db.with_name("traces.db-wal")
    assert wal.stat().st_size > 0

    rescue.backup_database(live_db, dest)

    assert count_events(dest) == ROW_COUNT


WAL_FORMAT_VERSION = 2
FORMAT_VERSION_OFFSETS = (18, 19)
SQLITE_SIDE_FILE_SUFFIXES = ("-wal", "-shm")


def test_backup_leaves_a_copy_that_is_not_in_wal_mode(tmp_path, live_db):
    dest = tmp_path / "out" / "traces.db"

    rescue.backup_database(live_db, dest)

    header = dest.read_bytes()[: max(FORMAT_VERSION_OFFSETS) + 1]
    assert [header[offset] for offset in FORMAT_VERSION_OFFSETS] != [WAL_FORMAT_VERSION] * 2
    assert sorted(path.name for path in dest.parent.iterdir()) == ["traces.db"]


def test_backup_copy_opens_read_only_without_its_side_files(tmp_path, live_db):
    dest = tmp_path / "out" / "traces.db"
    rescue.backup_database(live_db, dest)

    conn = sqlite3.connect(f"{dest.resolve().as_uri()}?mode=ro", uri=True)
    try:
        try:
            count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        except sqlite3.OperationalError as error:
            count, journal_mode = str(error), None
    finally:
        conn.close()

    assert count == ROW_COUNT
    assert journal_mode != "wal"


def test_verifying_the_copy_leaves_no_side_files_next_to_it(valid_copy):
    rescue.verify_copy(valid_copy)

    leftovers = [
        path.name
        for path in valid_copy.parent.iterdir()
        if path.name.endswith(SQLITE_SIDE_FILE_SUFFIXES)
    ]
    assert leftovers == []


def test_backup_of_a_missing_source_fails_without_creating_the_destination(tmp_path):
    dest = tmp_path / "out" / "traces.db"

    with pytest.raises(rescue.RescueError, match="does not exist"):
        rescue.backup_database(tmp_path / "missing.db", dest)

    assert not dest.exists()


def test_backup_never_overwrites_an_existing_destination(tmp_path, live_db):
    dest = tmp_path / "traces.db"
    dest.write_bytes(b"keep me")

    with pytest.raises(rescue.RescueError, match="already exists"):
        rescue.backup_database(live_db, dest)

    assert dest.read_bytes() == b"keep me"


def test_backup_of_a_corrupt_source_removes_the_partial_destination(tmp_path):
    source = tmp_path / "bad.db"
    source.write_bytes(NOT_A_DATABASE)
    dest = tmp_path / "out" / "traces.db"

    with pytest.raises(rescue.RescueError):
        rescue.backup_database(source, dest)

    assert not dest.exists()


def test_valid_copy_passes_the_verification(valid_copy):
    rescue.verify_copy(valid_copy)


def test_verification_rejects_a_corrupt_copy(tmp_path):
    copy = tmp_path / "traces.db"
    copy.write_bytes(NOT_A_DATABASE)

    with pytest.raises(rescue.RescueError):
        rescue.verify_copy(copy)


def make_damaged_database(path: Path) -> None:
    """Write a valid SQLite file whose index page was altered on disk.

    The index leaf page is overwritten so one indexed value no longer matches its
    table row. The file still opens and queries fine, and ``PRAGMA integrity_check``
    reports an error row instead of raising, which is the case ``verify_copy`` must reject.
    """
    conn = sqlite3.connect(str(path))
    conn.execute(LARGE_TABLE_SQL)
    conn.execute(LARGE_INDEX_SQL)
    rows = [("value-%05d" % number,) for number in range(LARGE_TABLE_ROWS)]
    conn.executemany("INSERT INTO large (value) VALUES (?)", rows)
    conn.commit()
    root_page = conn.execute(INDEX_ROOT_SQL, (INDEX_NAME,)).fetchone()[0]
    conn.close()
    data = bytearray(path.read_bytes())
    page_start = (root_page - 1) * PAGE_SIZE
    value_start = page_start + data[page_start : page_start + PAGE_SIZE].index(INDEXED_VALUE)
    data[value_start : value_start + len(DAMAGED_PREFIX)] = DAMAGED_PREFIX
    path.write_bytes(bytes(data))


def test_verification_rejects_a_valid_sqlite_copy_with_a_damaged_inner_page(tmp_path):
    copy = tmp_path / "traces.db"
    make_damaged_database(copy)
    conn = sqlite3.connect(str(copy))
    assert [row[0] for row in conn.execute("PRAGMA integrity_check")] != ["ok"]
    conn.close()

    with pytest.raises(rescue.RescueError, match="integrity_check failed"):
        rescue.verify_copy(copy)


def test_verification_rejects_a_copy_without_the_trace_tables(tmp_path):
    copy = tmp_path / "traces.db"
    conn = sqlite3.connect(str(copy))
    conn.execute(UNRELATED_TABLE_SQL)
    conn.commit()
    conn.close()

    with pytest.raises(rescue.RescueError, match="sessions"):
        rescue.verify_copy(copy)


def test_verification_rejects_a_missing_file(tmp_path):
    with pytest.raises(rescue.RescueError, match="does not exist"):
        rescue.verify_copy(tmp_path / "missing.db")


def test_expected_tables_come_from_the_trace_schema():
    assert set(rescue.EXPECTED_TABLES) == {"sessions", "agents", "tool_calls", "events"}


def test_main_backup_returns_zero_and_copies_the_rows(tmp_path, live_db):
    dest = tmp_path / "out" / "traces.db"

    code = rescue.main(["backup", "--src", str(live_db), "--dest", str(dest)])

    assert code == 0
    assert count_events(dest) == ROW_COUNT


def test_main_backup_reports_the_error_and_returns_one(tmp_path, capsys):
    code = rescue.main(
        ["backup", "--src", str(tmp_path / "missing.db"), "--dest", str(tmp_path / "o.db")]
    )

    assert code == 1
    assert "does not exist" in capsys.readouterr().err


class FakeDocker:
    """Runner that records every command and fakes the ones that touch Docker."""

    def __init__(
        self,
        copy_source: Optional[Path] = None,
        fail_on: Optional[str] = None,
        fail_at: Optional[int] = None,
        on_copy: Optional[Callable[[Path], None]] = None,
    ):
        self.calls: List[List[str]] = []
        self.copy_source = copy_source
        self.fail_on = fail_on
        self.fail_at = fail_at
        self.on_copy = on_copy
        self.destination_present_at_stop: Optional[bool] = None
        self.destination: Optional[Path] = None

    def __call__(self, args: List[str]) -> int:
        """Record ``args``, fake ``docker cp`` and fail on the configured verb."""
        self.calls.append(args)
        verb = args[1]
        if verb == "cp" and self.on_copy is not None:
            self.on_copy(Path(args[3]))
        elif verb == "cp" and self.copy_source is not None:
            Path(args[3]).write_bytes(self.copy_source.read_bytes())
        if verb == self.fail_on or len(self.calls) - 1 == self.fail_at:
            return FAILED_CODE
        if verb == "stop" and self.destination is not None:
            self.destination_present_at_stop = self.destination.is_file()
        return 0

    def verbs(self) -> List[str]:
        """Return the docker verb of each recorded call."""
        return [call[1] for call in self.calls]


@pytest.fixture
def config(tmp_path: Path) -> sandbox_config.SandboxConfig:
    """Build a config whose rescue folder lives under ``tmp_path``."""
    repo = tmp_path / "repo"
    snapshot = tmp_path / "plugin"
    repo.mkdir()
    snapshot.mkdir()
    return sandbox_config.SandboxConfig(
        repo_path=repo, plugin_snapshot=snapshot, rescue_dir=tmp_path / "rescue"
    )


def rescued_path(config: sandbox_config.SandboxConfig, run_id: str = RUN_ID) -> Path:
    """Return where ``rescue_container`` must leave the copy."""
    return config.rescue_dir / run_id / "traces.db"


def test_rescue_runs_backup_as_factory_then_copies_verifies_stops_and_removes(
    config, valid_copy
):
    docker = FakeDocker(copy_source=valid_copy)
    docker.destination = rescued_path(config)

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    assert result.returncode == 0
    assert result.path == rescued_path(config)
    assert docker.verbs() == ["exec", "exec", "cp", "stop", "rm"]
    assert docker.destination_present_at_stop is True
    assert count_events(rescued_path(config)) == ROW_COUNT


def test_rescue_backup_command_runs_as_factory_with_the_container_paths(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy)

    rescue.rescue_container(config, RUN_ID, runner=docker)

    backup = docker.calls[1]
    expected = docker_command.exec_args(
        config,
        [
            rescue.CONTAINER_PYTHON,
            f"{docker_command.PLUGIN_MOUNT_POINT}/sandbox/rescue.py",
            "backup",
            "--src",
            f"{docker_command.HARNESS_DIR}/traces.db",
            "--dest",
            rescue.CONTAINER_RESCUE_PATH,
        ],
        user=docker_command.FACTORY_USER,
    )
    assert backup == expected
    assert backup[:4] == ["docker", "exec", "-u", docker_command.FACTORY_USER]
    assert "-e" not in backup
    assert backup[-6:] == [
        f"{docker_command.PLUGIN_MOUNT_POINT}/sandbox/rescue.py",
        "backup",
        "--src",
        f"{docker_command.HARNESS_DIR}/traces.db",
        "--dest",
        rescue.CONTAINER_RESCUE_PATH,
    ]
    assert backup[-7] == rescue.CONTAINER_PYTHON


def test_rescue_copies_from_the_container_path(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy)

    rescue.rescue_container(config, RUN_ID, runner=docker)

    source = docker.calls[2][2]
    assert source == f"{config.container_name}:{rescue.CONTAINER_RESCUE_PATH}"


def test_rescue_stops_and_removes_the_configured_container(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy)

    rescue.rescue_container(config, RUN_ID, runner=docker)

    assert docker.calls[3] == docker_command.stop_args(config)
    assert docker.calls[4] == docker_command.remove_args(config)


@pytest.mark.parametrize("failing_verb", ["exec", "cp"])
def test_rescue_keeps_the_container_when_backup_or_copy_fails(config, valid_copy, failing_verb):
    docker = FakeDocker(copy_source=valid_copy, fail_on=failing_verb)

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    assert result.returncode != 0
    assert result.message
    assert "stop" not in docker.verbs()
    assert "rm" not in docker.verbs()
    assert not rescued_path(config).exists()


def test_rescue_keeps_the_container_when_the_copy_fails_verification(config, tmp_path):
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(NOT_A_DATABASE)
    docker = FakeDocker(copy_source=corrupt)

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    assert result.returncode != 0
    assert result.message
    assert docker.verbs() == ["exec", "exec", "cp"]
    assert not rescued_path(config).exists()


def test_rescue_refuses_to_overwrite_a_previous_rescue(config, valid_copy):
    existing = rescued_path(config)
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"previous rescue")
    docker = FakeDocker(copy_source=valid_copy)

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    assert result.returncode != 0
    assert docker.calls == []
    assert existing.read_bytes() == b"previous rescue"


def test_rescue_does_not_remove_the_container_when_stop_fails(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy, fail_on="stop")

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    assert result.returncode != 0
    assert "rm" not in docker.verbs()
    assert rescued_path(config).is_file()


def test_rescue_reports_failure_when_remove_fails(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy, fail_on="rm")

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    assert result.returncode != 0
    assert result.path == rescued_path(config)


@pytest.mark.parametrize("run_id", ["", "a/b", "..", "../x", "a/..", "x..y", "-rf", "a b"])
def test_rescue_rejects_unsafe_run_ids(config, run_id):
    docker = FakeDocker()

    with pytest.raises(ValueError):
        rescue.rescue_container(config, run_id, runner=docker)

    assert docker.calls == []


def test_rescue_defaults_to_the_folder_under_the_repo(tmp_path, valid_copy):
    repo = tmp_path / "repo"
    snapshot = tmp_path / "plugin"
    repo.mkdir()
    snapshot.mkdir()
    default_config = sandbox_config.SandboxConfig(repo_path=repo, plugin_snapshot=snapshot)

    result = rescue.rescue_container(default_config, RUN_ID, runner=FakeDocker(copy_source=valid_copy))

    expected = repo.resolve() / ".harness" / "corridas" / RUN_ID / "traces.db"
    assert result.path == expected
    assert expected.is_file()


def test_rescue_removes_a_previous_copy_in_the_container_before_the_backup(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy)

    rescue.rescue_container(config, RUN_ID, runner=docker)

    expected = docker_command.exec_args(
        config, ["rm", "-f", "--", rescue.CONTAINER_RESCUE_PATH], user=docker_command.FACTORY_USER
    )
    assert docker.calls[0] == expected
    assert "-e" not in docker.calls[0]
    assert docker.calls[1][-1] == rescue.CONTAINER_RESCUE_PATH


def test_rescue_keeps_the_container_and_skips_the_backup_when_the_cleanup_fails(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy, fail_at=0)

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    assert result.returncode != 0
    assert result.message
    assert docker.verbs() == ["exec"]
    assert not rescued_path(config).exists()


def test_rescue_keeps_the_container_when_the_backup_after_the_cleanup_fails(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy, fail_at=1)

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    assert result.returncode != 0
    assert docker.verbs() == ["exec", "exec"]


def test_rescue_succeeds_when_retried_after_a_failed_verification(config, valid_copy, tmp_path):
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(NOT_A_DATABASE)
    first = FakeDocker(copy_source=corrupt)
    rescue.rescue_container(config, RUN_ID, runner=first)

    second = FakeDocker(copy_source=valid_copy)
    result = rescue.rescue_container(config, RUN_ID, runner=second)

    assert result.returncode == 0
    assert second.calls[0][-5:] == [config.container_name, "rm", "-f", "--", rescue.CONTAINER_RESCUE_PATH]
    assert count_events(rescued_path(config)) == ROW_COUNT


def link_to(target: Path) -> Callable[[Path], None]:
    """Return a ``docker cp`` effect that leaves a symbolic link to ``target``."""

    def effect(partial: Path) -> None:
        os.symlink(str(target), str(partial))

    return effect


def make_directory_with_a_file(partial: Path) -> None:
    """``docker cp`` effect that leaves a folder, as ``docker cp`` does onto an existing folder."""
    partial.mkdir()
    (partial / "traces.db").write_bytes(b"inside")


def attempt_rescue(config, runner) -> object:
    """Run ``rescue_container`` and return its result, or the ``OSError`` it let escape."""
    try:
        return rescue.rescue_container(config, RUN_ID, runner=runner)
    except OSError as error:
        return error


def test_verification_rejects_a_symbolic_link_to_a_healthy_database(tmp_path, valid_copy):
    link = tmp_path / "traces.db.partial"
    os.symlink(str(valid_copy), str(link))

    with pytest.raises(rescue.RescueError, match="not a regular file"):
        rescue.verify_copy(link)


def test_verification_rejects_a_folder(tmp_path):
    folder = tmp_path / "traces.db.partial"
    folder.mkdir()

    with pytest.raises(rescue.RescueError, match="not a regular file"):
        rescue.verify_copy(folder)


def test_rescue_refuses_a_partial_that_is_a_link_and_leaves_its_target_alone(config, valid_copy):
    docker = FakeDocker(on_copy=link_to(valid_copy))

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    partial = rescued_path(config).with_name("traces.db.partial")
    assert result.returncode != 0
    assert "not a regular file" in result.message
    assert docker.verbs() == ["exec", "exec", "cp"]
    assert not os.path.lexists(partial)
    assert not rescued_path(config).exists()
    assert valid_copy.is_file()


def test_rescue_removes_a_partial_link_to_a_folder_without_touching_the_folder(config, tmp_path):
    target = tmp_path / "target-folder"
    target.mkdir()
    (target / "keep.txt").write_bytes(b"keep me")
    docker = FakeDocker(on_copy=link_to(target))

    result = attempt_rescue(config, docker)

    partial = rescued_path(config).with_name("traces.db.partial")
    assert isinstance(result, rescue.RescueResult), f"rescue crashed: {result!r}"
    assert result.returncode != 0
    assert not os.path.lexists(partial)
    assert (target / "keep.txt").read_bytes() == b"keep me"


def test_rescue_refuses_a_partial_that_is_a_folder_and_removes_it(config):
    docker = FakeDocker(on_copy=make_directory_with_a_file)

    result = attempt_rescue(config, docker)

    partial = rescued_path(config).with_name("traces.db.partial")
    assert isinstance(result, rescue.RescueResult), f"rescue crashed: {result!r}"
    assert result.returncode != 0
    assert "not a regular file" in result.message
    assert docker.verbs() == ["exec", "exec", "cp"]
    assert not os.path.lexists(partial)


def test_rescue_removes_a_folder_left_by_a_failed_docker_cp(config):
    docker = FakeDocker(on_copy=make_directory_with_a_file, fail_on="cp")

    result = attempt_rescue(config, docker)

    assert isinstance(result, rescue.RescueResult), f"rescue crashed: {result!r}"
    assert result.returncode != 0
    assert not os.path.lexists(rescued_path(config).with_name("traces.db.partial"))


def test_importing_rescue_again_does_not_duplicate_the_board_path(monkeypatch):
    board_dir = str(rescue.BOARD_DIR)
    monkeypatch.setattr(sys, "path", [board_dir] + [entry for entry in sys.path if entry != board_dir])
    before = list(sys.path)

    importlib.reload(rescue)

    assert sys.path == before
    assert sys.path.count(board_dir) == 1


def test_importing_rescue_adds_the_board_path_when_it_is_missing(monkeypatch):
    board_dir = str(rescue.BOARD_DIR)
    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if entry != board_dir])

    importlib.reload(rescue)

    assert sys.path[0] == board_dir


def test_rescue_with_close_false_verifies_the_copy_but_keeps_the_container(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy)

    result = rescue.rescue_container(config, RUN_ID, runner=docker, close=False)

    assert result.returncode == 0
    assert result.path == rescued_path(config)
    assert docker.verbs() == ["exec", "exec", "cp"]
    assert count_events(rescued_path(config)) == ROW_COUNT
    assert "kept" in result.message
    assert "removed" not in result.message


def test_rescue_with_close_false_still_fails_when_the_copy_is_rejected(config):
    docker = FakeDocker(fail_on="cp")

    result = rescue.rescue_container(config, RUN_ID, runner=docker, close=False)

    assert result.returncode == rescue.FAILURE_CODE
    assert "stop" not in docker.verbs()


def test_rescue_closes_the_container_by_default(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy)

    result = rescue.rescue_container(config, RUN_ID, runner=docker)

    assert docker.verbs()[-2:] == ["stop", "rm"]
    assert "removed" in result.message
