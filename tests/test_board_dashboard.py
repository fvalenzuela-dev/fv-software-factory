"""Unit tests for the ``dashboard`` command of ``board.py``.

Every test runs ``board.main`` against a temporary project folder. The command
must prepare the ``.harness`` folder, print the command that starts the plugin trace
server (loopback only, serving a whitelist) and never touch ``board.json``.
"""

import shlex
from pathlib import Path

import pytest

import board
from board_support import board_path, run

INVALID_USAGE_EXIT_CODE = 2
SUCCESS_EXIT_CODE = 0
SERVER_SCRIPT = Path(__file__).resolve().parent.parent / "board" / "trace_server.py"
DEFAULT_PORT = 8765
CUSTOM_PORT = 9000
LOW_PORT = 80
HIGH_PORT = 65536
MIN_VALID_PORT = 1024
MAX_VALID_PORT = 65535
SERVER_PREFIX = ["python3", "-I", "-u"]
EXISTING_BOARD = '{"schema_version": 1, "jobs": []}\n'


def index_path(root):
    return root / ".harness" / "index.html"


def serve_command(output):
    """Return the printed server command, the first line of the output."""
    return output.splitlines()[0]


def test_dashboard_creates_harness_folder_without_copying_any_page(tmp_path):
    exit_code = run(tmp_path, "dashboard")

    assert exit_code == SUCCESS_EXIT_CODE
    assert (tmp_path / ".harness").is_dir()
    assert not index_path(tmp_path).exists()


def test_dashboard_excludes_harness_folder_from_git_once(tmp_path):
    (tmp_path / ".git").mkdir()

    first_exit_code = run(tmp_path, "dashboard")
    second_exit_code = run(tmp_path, "dashboard")

    assert (first_exit_code, second_exit_code) == (SUCCESS_EXIT_CODE, SUCCESS_EXIT_CODE)
    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert exclude.splitlines().count(".harness/") == 1


def test_dashboard_without_git_folder_still_succeeds(tmp_path):
    exit_code = run(tmp_path, "dashboard")

    assert exit_code == SUCCESS_EXIT_CODE
    assert not (tmp_path / ".git").exists()


def test_dashboard_prints_the_trace_server_command_with_root_and_port(tmp_path, capsys):
    exit_code = run(tmp_path, "dashboard")

    assert exit_code == SUCCESS_EXIT_CODE
    command = shlex.split(serve_command(capsys.readouterr().out))
    assert command == SERVER_PREFIX + [
        str(SERVER_SCRIPT), "--root", str(tmp_path), "--port", str(DEFAULT_PORT),
    ]


def test_dashboard_command_does_not_use_the_static_http_server(tmp_path, capsys):
    run(tmp_path, "dashboard")

    command = serve_command(capsys.readouterr().out)
    assert "http.server" not in command
    assert "--directory" not in command


def test_dashboard_quotes_a_root_path_with_spaces(tmp_path, capsys):
    root = tmp_path / "my project"
    root.mkdir()

    exit_code = run(root, "dashboard")

    assert exit_code == SUCCESS_EXIT_CODE
    command = shlex.split(serve_command(capsys.readouterr().out))
    assert command[command.index("--root") + 1] == str(root)


def test_dashboard_prints_the_url_with_the_default_port(tmp_path, capsys):
    exit_code = run(tmp_path, "dashboard")

    assert exit_code == SUCCESS_EXIT_CODE
    assert "http://127.0.0.1:%d/" % DEFAULT_PORT in capsys.readouterr().out.splitlines()


def test_dashboard_with_custom_port_uses_it_in_command_and_url(tmp_path, capsys):
    exit_code = run(tmp_path, "dashboard", "--port", str(CUSTOM_PORT))

    lines = capsys.readouterr().out.splitlines()
    assert exit_code == SUCCESS_EXIT_CODE
    assert shlex.split(lines[0])[-1] == str(CUSTOM_PORT)
    assert "http://127.0.0.1:%d/" % CUSTOM_PORT in lines


def test_dashboard_with_port_below_range_fails_without_creating_anything(tmp_path, capsys):
    exit_code = run(tmp_path, "dashboard", "--port", str(LOW_PORT))

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "1024" in capsys.readouterr().err
    assert not (tmp_path / ".harness").exists()


@pytest.mark.parametrize("port", [MIN_VALID_PORT, MAX_VALID_PORT])
def test_dashboard_accepts_the_exact_port_limits(tmp_path, capsys, port):
    exit_code = run(tmp_path, "dashboard", "--port", str(port))

    assert exit_code == SUCCESS_EXIT_CODE
    assert "http://127.0.0.1:%d/" % port in capsys.readouterr().out.splitlines()


def test_dashboard_with_port_above_range_fails(tmp_path, capsys):
    exit_code = run(tmp_path, "dashboard", "--port", str(HIGH_PORT))

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "65535" in capsys.readouterr().err


def test_dashboard_with_non_numeric_port_fails(tmp_path, capsys):
    exit_code = run(tmp_path, "dashboard", "--port", "abc")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "--port" in capsys.readouterr().err
    assert not (tmp_path / ".harness").exists()


def test_dashboard_does_not_create_board_json(tmp_path):
    exit_code = run(tmp_path, "dashboard")

    assert exit_code == SUCCESS_EXIT_CODE
    assert (tmp_path / ".harness").is_dir()
    assert not board_path(tmp_path).exists()


def test_dashboard_does_not_modify_an_existing_board_json(tmp_path):
    board_path(tmp_path).parent.mkdir()
    board_path(tmp_path).write_text(EXISTING_BOARD, encoding="utf-8")

    exit_code = run(tmp_path, "dashboard")

    assert exit_code == SUCCESS_EXIT_CODE
    assert board_path(tmp_path).read_text(encoding="utf-8") == EXISTING_BOARD


def test_dashboard_reports_a_missing_trace_server_script(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(board, "TRACE_SERVER_PATH", str(tmp_path / "missing.py"))

    exit_code = run(tmp_path, "dashboard")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "trace_server" in capsys.readouterr().err


RUN_ID = "humo-directo-20261205-103015"
INVALID_RUN_IDS = ["../x", "a/b", "has space", "..", "x..y"]


def make_rescued_run(root, run_id=RUN_ID):
    folder = root / ".harness" / "corridas" / run_id
    folder.mkdir(parents=True)
    (folder / "traces.db").write_bytes(b"copy")
    return folder / "traces.db"


def test_dashboard_run_prints_the_command_with_the_rescued_database_and_no_root(tmp_path, capsys):
    database = make_rescued_run(tmp_path)

    exit_code = run(tmp_path, "dashboard", "--run", RUN_ID)

    assert exit_code == SUCCESS_EXIT_CODE
    lines = capsys.readouterr().out.splitlines()
    assert shlex.split(lines[0]) == SERVER_PREFIX + [
        str(SERVER_SCRIPT), "--traces", str(database), "--port", str(DEFAULT_PORT),
    ]
    assert "--root" not in lines[0]
    assert lines[1] == "http://127.0.0.1:%d/" % DEFAULT_PORT


def test_dashboard_run_keeps_the_custom_port(tmp_path, capsys):
    make_rescued_run(tmp_path)

    exit_code = run(tmp_path, "dashboard", "--run", RUN_ID, "--port", str(CUSTOM_PORT))

    assert exit_code == SUCCESS_EXIT_CODE
    assert shlex.split(serve_command(capsys.readouterr().out))[-1] == str(CUSTOM_PORT)


def test_dashboard_run_of_a_run_without_a_copy_exits_2_naming_it(tmp_path, capsys):
    exit_code = run(tmp_path, "dashboard", "--run", RUN_ID)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    error = capsys.readouterr().err
    assert RUN_ID in error and "corrida" in error


@pytest.mark.parametrize("run_id", INVALID_RUN_IDS)
def test_dashboard_run_with_an_unsafe_name_exits_2_without_looking_outside_the_runs_folder(
    tmp_path, capsys, run_id
):
    outside = tmp_path / "x"
    outside.mkdir()
    (outside / "traces.db").write_bytes(b"outside")

    exit_code = run(tmp_path, "dashboard", "--run", run_id)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    captured = capsys.readouterr()
    assert captured.out == "" and "corrida" in captured.err


def test_the_runs_folder_is_one_constant_shared_with_the_sandbox():
    import sandbox_config

    assert Path(board.RUNS_DIR) == sandbox_config.RESCUE_SUBDIR


def test_dashboard_with_a_file_where_the_harness_folder_should_be_exits_2(tmp_path, capsys):
    (tmp_path / ".harness").write_text("not a folder", encoding="utf-8")

    exit_code = run(tmp_path, "dashboard")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert ".harness" in capsys.readouterr().err


@pytest.mark.parametrize("run_id,expected", [("humo-1.2_x", True), ("a/b", False), ("..", False), ("x..y", False), ("", False), ("-x", False), ("a b", False)])
def test_a_run_id_is_safe_only_as_a_plain_folder_name(run_id, expected):
    assert board.is_safe_run_id(run_id) is expected
