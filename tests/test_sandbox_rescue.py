"""Tests of the traces.db rescue: real SQLite in WAL mode, Docker simulated at the border."""

import sqlite3
from pathlib import Path
from typing import List, Optional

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

    def __init__(self, copy_source: Optional[Path] = None, fail_on: Optional[str] = None):
        self.calls: List[List[str]] = []
        self.copy_source = copy_source
        self.fail_on = fail_on
        self.destination_present_at_stop: Optional[bool] = None
        self.destination: Optional[Path] = None

    def __call__(self, args: List[str]) -> int:
        """Record ``args``, fake ``docker cp`` and fail on the configured verb."""
        self.calls.append(args)
        verb = args[1]
        if verb == self.fail_on:
            return FAILED_CODE
        if verb == "cp" and self.copy_source is not None:
            Path(args[3]).write_bytes(self.copy_source.read_bytes())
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
    assert docker.verbs() == ["exec", "cp", "stop", "rm"]
    assert docker.destination_present_at_stop is True
    assert count_events(rescued_path(config)) == ROW_COUNT


def test_rescue_backup_command_runs_as_factory_with_the_container_paths(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy)

    rescue.rescue_container(config, RUN_ID, runner=docker)

    backup = docker.calls[0]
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

    source = docker.calls[1][2]
    assert source == f"{config.container_name}:{rescue.CONTAINER_RESCUE_PATH}"


def test_rescue_stops_and_removes_the_configured_container(config, valid_copy):
    docker = FakeDocker(copy_source=valid_copy)

    rescue.rescue_container(config, RUN_ID, runner=docker)

    assert docker.calls[2] == docker_command.stop_args(config)
    assert docker.calls[3] == docker_command.remove_args(config)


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
    assert docker.verbs() == ["exec", "cp"]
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
