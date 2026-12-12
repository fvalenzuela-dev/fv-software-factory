"""Tests of ``--check``, ``--detach``, ``--run-id`` and ``estado`` of the launcher (``sandbox/launch.py``).

Docker, Claude and the start of the detached process are simulated at the borders; the host repo is a
real temporary git repo. No test runs Docker, ``claude``, ``gh`` or the network.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

import board
import experiments
import factory_experiments
import launch
from launch_support import (  # noqa: F401 - ``project`` is a fixture used by name
    ALIAS_VALUE,
    BRANCH,
    GITHUB_ALIAS_VALUE,
    CONTAINER,
    JOB_ID,
    LAUNCHER_START,
    PLUGIN_SHA,
    RUN_ID,
    FakeGit,
    FakeSpawn,
    LaunchRunner,
    alias_environ,
    git_in,
    github_alias_environ,
    is_image_inspect,
    launch_main,
    project,
    rescue_main,
    result_json,
    run_folder,
    status_main,
)
from sandbox_support import CLAUDE_TOKEN, CLAUDE_VALUE, ENVIRON, GITHUB_TOKEN, GITHUB_VALUE, is_run

LAUNCH_SCRIPT = Path(launch.__file__).resolve()
TICKET_REQUEST: Dict[str, Any] = {**factory_experiments.DIRECT_REQUEST, "ticket": "LLT-101", "slug": "algo"}
TICKET_JOB_ID = "LLT-101-algo"
TICKET_BRANCH = "feature/LLT-101-algo"
OTHER_RUN_ID = "otro-20261211-101500"
OWN_RUN_ID = "humo-directo-20261211-101500"
ORIGIN = "git@github.com:owner/repo.git"
LOG_FILE = "lanzador.log"
RUN_ID_PARAMETERS = ["../x", "a/b", "-x", ""]
PLUGIN_VERSION = "0.14.0"
ENVIRON_WITHOUT_CLAUDE = {key: value for key, value in ENVIRON.items() if key != CLAUDE_TOKEN}
ENVIRON_WITHOUT_GITHUB = {key: value for key, value in ENVIRON.items() if key != GITHUB_TOKEN}


def option_pair(command: List[str], option: str) -> str:
    """Return the value that follows ``option`` in a command."""
    return command[command.index(option) + 1]


def write_requests_file(project_path: Path, name: str, data: Dict[str, Any]) -> Path:
    """Write a request inside ``<repo>/.harness/pedidos/`` and return its path."""
    folder = project_path / board.HARNESS_DIR_NAME / board.REQUESTS_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def check_main(tmp_path: Path, project_path: Path, runner: LaunchRunner, **kwargs: Any) -> int:
    """Run ``launch.py --check``; extra options go in ``extra``."""
    extra = ["--check", *kwargs.pop("extra", [])]
    return launch_main(tmp_path, project_path, runner, extra=extra, **kwargs)


def detach_main(tmp_path: Path, project_path: Path, runner: LaunchRunner, spawn: FakeSpawn, **kwargs: Any) -> int:
    """Run ``launch.py --detach`` with a fake start of the process."""
    extra = ["--detach", *kwargs.pop("extra", [])]
    return launch_main(tmp_path, project_path, runner, extra=extra, spawn=spawn, **kwargs)


def make_upstream_behind(tmp_path: Path, repo: Path) -> None:
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
    git_in(repo, "remote", "add", "origin", str(bare))
    git_in(repo, "push", "-q", "-u", "origin", "main")
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True, capture_output=True)
    (other / "second.txt").write_text("second\n", encoding="utf-8")
    git_in(other, "add", "second.txt")
    git_in(other, "commit", "-q", "-m", "second")
    git_in(other, "push", "-q", "origin", "main")
    git_in(repo, "fetch", "-q", "origin")


def test_the_requests_folder_name_is_defined_once_in_board():
    assert board.REQUESTS_DIR_NAME == "pedidos"


# ---------------------------------------------------------------- --check


def test_check_of_a_valid_request_exits_0_prints_the_summary_and_never_calls_docker(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = check_main(tmp_path, project, runner)

    assert code == 0
    assert "Pedido válido: humo-directo (rama feature/humo-directo, camino directo)" in capsys.readouterr().out
    assert runner.calls == []


def test_check_prints_the_complete_path_of_a_complete_request(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = check_main(tmp_path, project, runner, data=factory_experiments.COMPLETE_REQUEST)

    assert code == 0
    assert "(rama feature/humo-completo, camino completo)" in capsys.readouterr().out


def test_check_without_the_claude_token_exits_2_naming_only_the_variable(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = check_main(tmp_path, project, runner, environ=ENVIRON_WITHOUT_CLAUDE)

    err = capsys.readouterr().err
    assert code == launch.EXIT_USAGE
    assert CLAUDE_TOKEN in err
    assert CLAUDE_VALUE not in err


def test_check_of_an_invalid_request_exits_2_with_one_reason_per_line(tmp_path, project, capsys):
    runner = LaunchRunner()
    data = {
        key: value for key, value in factory_experiments.DIRECT_REQUEST.items() if key not in ("acceptance", "title")
    }

    code = check_main(tmp_path, project, runner, data=data)

    lines = [line for line in capsys.readouterr().err.splitlines() if line]
    assert code == launch.EXIT_USAGE
    assert len(lines) >= 2
    assert all(line.startswith("error: ") for line in lines)
    assert any("acceptance" in line for line in lines) and any("title" in line for line in lines)


def test_check_of_a_broken_json_exits_2(tmp_path, project, capsys):
    runner = LaunchRunner()
    broken = tmp_path / "roto.json"
    broken.write_text("{not json", encoding="utf-8")

    code = check_main(tmp_path, project, runner, request_path=broken)

    assert code == launch.EXIT_USAGE
    assert capsys.readouterr().err.startswith("error: ")


def test_check_with_a_branch_that_already_exists_exits_2(tmp_path, project, capsys):
    runner = LaunchRunner()
    git_in(project, "branch", BRANCH)

    code = check_main(tmp_path, project, runner)

    assert code == launch.EXIT_USAGE
    assert BRANCH in capsys.readouterr().err


def test_check_with_a_base_behind_its_upstream_exits_2(tmp_path, project, capsys):
    make_upstream_behind(tmp_path, project)
    runner = LaunchRunner()

    code = check_main(tmp_path, project, runner)

    assert code == launch.EXIT_USAGE
    assert "git pull" in capsys.readouterr().err


def test_check_with_publish_needs_the_github_token(tmp_path, project, capsys):
    git_in(project, "remote", "add", "origin", ORIGIN)
    runner = LaunchRunner()

    code = check_main(tmp_path, project, runner, environ=ENVIRON_WITHOUT_GITHUB, extra=["--publish"])

    assert code == launch.EXIT_USAGE
    assert GITHUB_TOKEN in capsys.readouterr().err


def test_check_with_publish_and_a_github_origin_exits_0(tmp_path, project):
    git_in(project, "remote", "add", "origin", ORIGIN)
    runner = LaunchRunner()

    code = check_main(tmp_path, project, runner, extra=["--publish"])

    assert code == 0
    assert runner.calls == []


def test_check_of_a_file_in_the_requests_folder_with_another_name_exits_2_naming_the_expected_one(
    tmp_path, project, capsys
):
    runner = LaunchRunner()
    path = write_requests_file(project, "otro.json", TICKET_REQUEST)

    code = check_main(tmp_path, project, runner, request_path=path)

    assert code == launch.EXIT_USAGE
    assert f"{TICKET_JOB_ID}.json" in capsys.readouterr().err


def test_check_of_a_file_in_the_requests_folder_with_the_right_name_exits_0(tmp_path, project):
    runner = LaunchRunner()
    path = write_requests_file(project, f"{TICKET_JOB_ID}.json", TICKET_REQUEST)

    assert check_main(tmp_path, project, runner, request_path=path) == 0


def test_check_does_not_demand_the_name_outside_the_requests_folder(tmp_path, project):
    runner = LaunchRunner()
    other_folder = project / "elsewhere"
    other_folder.mkdir()
    path = other_folder / "cualquiera.json"
    path.write_text(json.dumps(TICKET_REQUEST), encoding="utf-8")

    assert check_main(tmp_path, project, runner, request_path=path) == 0


def test_check_leaves_the_harness_folder_out_of_git_and_writes_nothing_else(tmp_path, project):
    runner = LaunchRunner()

    check_main(tmp_path, project, runner)

    exclude = (project / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert board.EXCLUDE_ENTRY in exclude.splitlines()
    assert not (project / board.HARNESS_DIR_NAME).exists()
    assert subprocess.run(
        ["git", "-C", str(project), "status", "--porcelain"], capture_output=True, text=True, check=True
    ).stdout == ""


def test_check_and_detach_cannot_be_given_together(tmp_path, project, capsys):
    runner = LaunchRunner()

    with pytest.raises(SystemExit) as error:
        launch_main(tmp_path, project, runner, extra=["--check", "--detach"])

    assert error.value.code == launch.EXIT_USAGE
    assert "not allowed with" in capsys.readouterr().err


# ---------------------------------------------------------------- run_id_matches and --run-id


@pytest.mark.parametrize(
    "run_id, job_id, expected",
    [
        ("a-b-20261211-101500", "a-b", True),
        ("a-bc-20261211-101500", "a-b", False),
        ("a-b", "a-b", False),
        ("a-b-", "a-b", True),
        ("x-a-b-20261211-101500", "a-b", False),
    ],
)
def test_run_id_matches_only_ids_built_for_that_job(run_id, job_id, expected):
    assert launch.run_id_matches(run_id, job_id) is expected


def test_run_id_of_the_request_names_the_run_folder_and_the_container(tmp_path, project):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, extra=["--run-id", OWN_RUN_ID])

    folder = project / ".harness" / "corridas" / OWN_RUN_ID
    assert code == 0
    assert json.loads((folder / "resultado.json").read_text(encoding="utf-8"))["run_id"] == OWN_RUN_ID
    assert not run_folder(project).exists()
    assert any(f"--name fabrica-{OWN_RUN_ID}" in " ".join(call.args) for call in runner.matching(is_run))


def test_a_run_id_of_another_job_exits_2_and_launches_nothing(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, extra=["--run-id", OTHER_RUN_ID])

    assert code == launch.EXIT_USAGE
    assert OTHER_RUN_ID in capsys.readouterr().err
    assert not runner.has(is_run)


@pytest.mark.parametrize("run_id", RUN_ID_PARAMETERS)
def test_an_unsafe_run_id_exits_2_and_launches_nothing(tmp_path, project, run_id):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, extra=[f"--run-id={run_id}"])

    assert code == launch.EXIT_USAGE
    assert not runner.has(is_run)


def test_a_run_id_whose_folder_already_has_a_result_exits_2_and_keeps_the_file(tmp_path, project, capsys):
    folder = project / ".harness" / "corridas" / OWN_RUN_ID
    folder.mkdir(parents=True)
    existing = folder / "resultado.json"
    existing.write_text('{"keep": true}', encoding="utf-8")
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, extra=["--run-id", OWN_RUN_ID])

    assert code == launch.EXIT_USAGE
    assert "resultado.json" in capsys.readouterr().err
    assert existing.read_text(encoding="utf-8") == '{"keep": true}'
    assert not runner.has(is_run)


def test_the_run_id_option_exists_but_is_hidden_from_the_help(capsys):
    assert launch.parse_arguments(["--request", "x.json", "--run-id", OWN_RUN_ID]).run_id == OWN_RUN_ID

    with pytest.raises(SystemExit):
        launch.main(["--help"])

    assert "--run-id" not in capsys.readouterr().out


# ---------------------------------------------------------------- --detach


def test_detach_starts_one_process_with_the_same_options_minus_detach_plus_the_run_id_and_port(tmp_path, project):
    runner = LaunchRunner()
    spawn = FakeSpawn()

    code = detach_main(tmp_path, project, runner, spawn)

    assert code == 0
    assert len(spawn.commands) == 1
    command = spawn.commands[0]
    assert command[:3] == [sys.executable, "-I", str(LAUNCH_SCRIPT)]
    assert option_pair(command, "--run-id") == RUN_ID
    assert option_pair(command, "--viewer-port") == "8765"
    assert os.path.isabs(option_pair(command, "--request"))
    assert option_pair(command, "--request") == str(tmp_path / "pedido.json")
    assert option_pair(command, "--repo") == str(project.resolve())
    assert "--detach" not in command
    assert "--publish" not in command


def test_detach_with_publish_passes_publish_on(tmp_path, project):
    git_in(project, "remote", "add", "origin", ORIGIN)
    spawn = FakeSpawn()

    code = detach_main(tmp_path, project, LaunchRunner(), spawn, extra=["--publish"])

    assert code == 0
    assert "--publish" in spawn.commands[0]


def test_detach_without_viewer_passes_no_viewer_and_no_port(tmp_path, project):
    spawn = FakeSpawn()

    detach_main(tmp_path, project, LaunchRunner(), spawn, extra=["--no-viewer"])

    command = spawn.commands[0]
    assert "--no-viewer" in command
    assert "--viewer-port" not in command


def test_detach_keeps_the_viewer_port_the_person_chose_and_the_image_and_the_output_folder(tmp_path, project):
    spawn = FakeSpawn()
    output = tmp_path / "runs"

    detach_main(
        tmp_path,
        project,
        LaunchRunner(),
        spawn,
        extra=["--viewer-port", "9100", "--image", "mi-imagen", "--output-dir", str(output)],
    )

    command = spawn.commands[0]
    assert option_pair(command, "--viewer-port") == "9100"
    assert option_pair(command, "--image") == "mi-imagen"
    assert option_pair(command, "--output-dir") == str(output)
    assert (output / RUN_ID).is_dir()


def test_detach_without_an_output_folder_does_not_pass_one(tmp_path, project):
    spawn = FakeSpawn()

    detach_main(tmp_path, project, LaunchRunner(), spawn)

    assert "--output-dir" not in spawn.commands[0]


def test_detach_tells_the_run_id_the_viewer_the_log_and_the_status_command(tmp_path, project, capsys):
    spawn = FakeSpawn()

    code = detach_main(tmp_path, project, LaunchRunner(), spawn)

    out = capsys.readouterr().out
    assert code == 0
    assert RUN_ID in out
    assert "Visor en vivo: http://127.0.0.1:8765/" in out
    assert str(run_folder(project) / LOG_FILE) in out
    assert f"launch.py estado {RUN_ID}" in out


def test_detach_without_viewer_does_not_print_a_viewer_line(tmp_path, project, capsys):
    detach_main(tmp_path, project, LaunchRunner(), FakeSpawn(), extra=["--no-viewer"])

    assert "Visor" not in capsys.readouterr().out


def test_detach_hands_the_new_log_to_the_process_and_writes_no_result_itself(tmp_path, project):
    spawn = FakeSpawn()

    detach_main(tmp_path, project, LaunchRunner(), spawn)

    assert spawn.log_names == [str(run_folder(project) / LOG_FILE)]
    assert spawn.log_existed == [True]
    assert not (run_folder(project) / "resultado.json").exists()


def test_detach_only_asks_docker_whether_the_image_exists(tmp_path, project):
    runner = LaunchRunner()

    detach_main(tmp_path, project, runner, FakeSpawn())

    assert runner.calls
    assert all(is_image_inspect(call.args) for call in runner.calls)


def test_a_failed_validation_exits_2_and_starts_nothing(tmp_path, project):
    spawn = FakeSpawn()

    code = detach_main(tmp_path, project, LaunchRunner(), spawn, environ=ENVIRON_WITHOUT_CLAUDE)

    assert code == launch.EXIT_USAGE
    assert spawn.commands == []
    assert not (project / ".harness").exists()


def test_a_missing_image_exits_2_and_starts_nothing(tmp_path, project, capsys):
    spawn = FakeSpawn()

    code = detach_main(tmp_path, project, LaunchRunner(image_code=1), spawn)

    assert code == launch.EXIT_USAGE
    assert spawn.commands == []
    assert capsys.readouterr().err


def test_a_process_that_cannot_start_exits_5_with_the_masked_reason(tmp_path, project, capsys):
    spawn = FakeSpawn(raises=OSError(f"cannot start {CLAUDE_VALUE}"))

    code = detach_main(tmp_path, project, LaunchRunner(), spawn)

    err = capsys.readouterr().err
    assert code == launch.EXIT_INFRA
    assert "OSError" in err
    assert CLAUDE_VALUE not in err


def test_an_existing_log_exits_2_without_starting_and_keeps_the_old_one(tmp_path, project, capsys):
    folder = run_folder(project)
    folder.mkdir(parents=True)
    (folder / LOG_FILE).write_text("old log", encoding="utf-8")
    spawn = FakeSpawn()

    code = detach_main(tmp_path, project, LaunchRunner(), spawn)

    assert code == launch.EXIT_USAGE
    assert spawn.commands == []
    assert (folder / LOG_FILE).read_text(encoding="utf-8") == "old log"
    assert LOG_FILE in capsys.readouterr().err


def test_a_log_that_is_a_symlink_is_never_followed(tmp_path, project):
    folder = run_folder(project)
    folder.mkdir(parents=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    (folder / LOG_FILE).symlink_to(victim)
    spawn = FakeSpawn()

    code = detach_main(tmp_path, project, LaunchRunner(), spawn)

    assert code == launch.EXIT_USAGE
    assert spawn.commands == []
    assert victim.read_text(encoding="utf-8") == "keep"


# ---------------------------------------------------------------- the process of a detached run keeps its identity


def test_the_first_running_result_names_the_launcher_process_and_the_finished_one_keeps_it(tmp_path, project):
    seen: List[Dict[str, Any]] = []
    runner = LaunchRunner(on_container_run=lambda: seen.append(json.loads(
        (run_folder(project) / "resultado.json").read_text(encoding="utf-8")
    )))

    launch_main(tmp_path, project, runner, start_token=lambda pid: f"{LAUNCHER_START}-{pid}")

    expected = {"pid": os.getpid(), "start": f"{LAUNCHER_START}-{os.getpid()}"}
    assert seen[0]["status"] == "running"
    assert seen[0]["launcher"] == expected
    assert result_json(project)["launcher"] == expected


# ---------------------------------------------------------------- the snapshot of the plugin


def make_plugin_folder(tmp_path: Path, size: int = 1) -> Path:
    folder = tmp_path / "installed-plugin"
    (folder / ".claude-plugin").mkdir(parents=True)
    (folder / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": PLUGIN_VERSION}), encoding="utf-8")
    (folder / "agents").mkdir()
    (folder / "agents" / "x.md").write_bytes(b"x" * size)
    return folder


def test_a_factory_that_is_a_git_repo_is_archived_with_git_and_records_its_sha_and_version(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(experiments, "FACTORY_ROOT", make_plugin_folder(tmp_path))
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner)

    result = result_json(project)
    assert code == 0
    assert result["plugin_source"] == "git"
    assert result["plugin_sha"] == PLUGIN_SHA
    assert result["plugin_version"] == PLUGIN_VERSION
    assert any("archive" in call.args for call in runner.calls)


def test_a_factory_that_is_not_a_git_repo_is_copied_and_has_no_sha(tmp_path, project, monkeypatch):
    monkeypatch.setattr(experiments, "FACTORY_ROOT", make_plugin_folder(tmp_path))
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, git=FakeGit(runner, not_a_repo=True))

    result = result_json(project)
    assert code == 0
    assert result["plugin_source"] == "copy"
    assert result["plugin_sha"] is None
    assert result["plugin_version"] == PLUGIN_VERSION
    assert not any("archive" in call.args for call in runner.calls)
    assert any(call.args[:1] == ["tar"] for call in runner.calls)


def test_the_running_result_already_has_the_source_and_the_version(tmp_path, project, monkeypatch):
    monkeypatch.setattr(experiments, "FACTORY_ROOT", make_plugin_folder(tmp_path))
    seen: List[Dict[str, Any]] = []
    runner = LaunchRunner(on_container_run=lambda: seen.append(json.loads(
        (run_folder(project) / "resultado.json").read_text(encoding="utf-8")
    )))

    launch_main(tmp_path, project, runner, git=FakeGit(runner, not_a_repo=True))

    assert (seen[0]["plugin_source"], seen[0]["plugin_version"]) == ("copy", PLUGIN_VERSION)


def test_a_copy_over_the_limit_exits_5_before_docker_run(tmp_path, project, monkeypatch, capsys):
    import plugin_snapshot

    monkeypatch.setattr(experiments, "FACTORY_ROOT", make_plugin_folder(tmp_path, size=5))
    monkeypatch.setattr(plugin_snapshot, "MAX_SNAPSHOT_BYTES", 1)
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, git=FakeGit(runner, not_a_repo=True))

    assert code == launch.EXIT_INFRA
    assert not runner.has(is_run)
    assert "snapshot" in capsys.readouterr().err


# ---------------------------------------------------------------- estado


STORED_RESULT: Dict[str, Any] = {
    "run_id": RUN_ID,
    "job_id": JOB_ID,
    "branch": BRANCH,
    "container": CONTAINER,
    "status": "finished",
    "exit_code": 0,
    "viewer_url": "http://127.0.0.1:8765/",
    "traces": "/tmp/runs/traces.db",
    "publish": {"requested": True, "mode": "pull_request", "pushed": True, "pr_url": "https://github.com/o/r/pull/3"},
}


def write_status(project_path: Path, **overrides: Any) -> Path:
    """Write the ``resultado.json`` of the run, with ``overrides`` (a ``None`` value removes the key)."""
    folder = run_folder(project_path)
    folder.mkdir(parents=True, exist_ok=True)
    data = {**STORED_RESULT, **overrides}
    path = folder / "resultado.json"
    path.write_text(json.dumps({key: value for key, value in data.items() if value is not None}), encoding="utf-8")
    return path


def write_log(project_path: Path, text: str) -> Path:
    folder = run_folder(project_path)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / LOG_FILE
    path.write_text(text, encoding="utf-8")
    return path


def status_out(project_path: Path, capsys: Any, **kwargs: Any) -> "tuple[int, str, str]":
    runner = LaunchRunner()
    code = status_main(project_path, runner, **kwargs)
    captured = capsys.readouterr()
    assert runner.calls == []
    return code, captured.out, captured.err


def test_a_finished_run_shows_its_result_branch_pull_request_and_traces_but_not_the_viewer(
    project, capsys
):
    write_status(project)

    code, out, _ = status_out(project, capsys)

    assert code == 0
    assert "terminada" in out
    assert launch.RESULT_TEXTS[0] in out
    assert BRANCH in out
    assert "https://github.com/o/r/pull/3" in out
    assert "/tmp/runs/traces.db" in out
    assert "http://127.0.0.1:8765/" not in out


def test_a_running_run_with_its_launcher_alive_is_in_progress_and_shows_the_viewer(project, capsys):
    write_status(project, status="running", exit_code=None, launcher={"pid": 77, "start": LAUNCHER_START})

    code, out, _ = status_out(project, capsys, start_token=lambda pid: LAUNCHER_START if pid == 77 else None)

    assert code == 0
    assert "en curso" in out
    assert "http://127.0.0.1:8765/" in out
    assert "ya no corre" not in out


@pytest.mark.parametrize("current", ["another-token", None])
def test_a_running_run_whose_launcher_is_gone_says_so_and_proposes_the_rescue(project, capsys, current):
    write_status(project, status="running", exit_code=None, launcher={"pid": 77, "start": LAUNCHER_START})

    code, out, _ = status_out(project, capsys, start_token=lambda pid: current)

    assert code == 0
    assert "el lanzador ya no corre" in out
    assert f"python3 {LAUNCH_SCRIPT} rescatar {RUN_ID}" in out


def test_a_launcher_that_stored_no_start_token_cannot_be_checked_and_counts_as_alive(project, capsys):
    write_status(project, status="running", exit_code=None, launcher={"pid": 77, "start": None})

    _, out, _ = status_out(project, capsys, start_token=lambda pid: None)

    assert "en curso" in out
    assert "ya no corre" not in out


def test_a_launcher_with_a_start_token_that_is_not_text_counts_as_gone(project, capsys):
    write_status(project, status="running", exit_code=None, launcher={"pid": 77, "start": 5})

    _, out, _ = status_out(project, capsys, start_token=lambda pid: None)

    assert "el lanzador ya no corre" in out


def test_a_running_run_from_before_the_launcher_field_is_shown_in_progress(project, capsys):
    write_status(project, status="running", exit_code=None)

    code, out, _ = status_out(project, capsys, start_token=lambda pid: None)

    assert code == 0
    assert "en curso" in out
    assert "ya no corre" not in out


def test_a_launcher_with_a_pid_that_is_not_a_number_counts_as_gone(project, capsys):
    write_status(project, status="running", exit_code=None, launcher={"pid": "77", "start": LAUNCHER_START})

    _, out, _ = status_out(project, capsys, start_token=lambda pid: LAUNCHER_START)

    assert "el lanzador ya no corre" in out


def test_without_a_result_but_with_a_log_it_says_the_run_did_not_start_or_is_validating(project, capsys):
    write_log(project, "validating\nstill validating\n")

    code, out, _ = status_out(project, capsys)

    assert code == 0
    assert "no arrancó o sigue validando" in out
    assert "still validating" in out


def test_without_a_result_and_without_a_log_it_exits_2(project, capsys):
    code, _, err = status_out(project, capsys)

    assert code == launch.EXIT_USAGE
    assert RUN_ID in err


@pytest.mark.parametrize("run_id", ["../x", "a/b"])
def test_an_unsafe_run_id_exits_2(project, capsys, run_id):
    code, _, err = status_out(project, capsys, run_id=run_id)

    assert code == launch.EXIT_USAGE
    assert err.startswith("error: ")


def test_a_result_of_another_job_exits_2(project, capsys):
    write_status(project, job_id="otro", branch="feature/otro")

    code, _, err = status_out(project, capsys)

    assert code == launch.EXIT_USAGE
    assert "otro" in err


@pytest.mark.parametrize("exit_code", [9, "0", 2.5, True])
def test_an_exit_code_that_is_not_known_does_not_crash_and_is_called_unknown(project, capsys, exit_code):
    write_status(project, exit_code=exit_code)

    code, out, _ = status_out(project, capsys)

    assert code == 0
    assert "resultado desconocido" in out


@pytest.mark.parametrize("exit_code", sorted(launch.RESULT_TEXTS))
def test_every_known_exit_code_shows_its_text(project, capsys, exit_code):
    write_status(project, exit_code=exit_code)

    _, out, _ = status_out(project, capsys)

    assert launch.RESULT_TEXTS[exit_code] in out


def test_only_the_last_twenty_log_lines_are_shown(project, capsys):
    write_status(project)
    write_log(project, "\n".join(f"line-{number}" for number in range(100)) + "\n")

    _, out, _ = status_out(project, capsys)

    assert "line-99" in out and "line-80" in out
    assert "line-79" not in out


def test_a_secret_in_the_log_is_masked(project, capsys):
    write_status(project)
    secret = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"
    write_log(project, f"token {secret} leaked\n")

    _, out, _ = status_out(project, capsys)

    assert secret not in out
    assert "leaked" in out


def test_a_very_long_log_line_is_trimmed(project, capsys):
    write_status(project)
    write_log(project, "y" * 1000 + "\n")

    _, out, _ = status_out(project, capsys)

    assert "y" * 1000 not in out
    assert "y" * launch.REPORT_LIMIT in out


def test_only_the_end_of_a_huge_log_is_read(project, capsys):
    write_status(project)
    write_log(project, "first-line\n" + "filler\n" * (launch.LOG_TAIL_BYTES // 3) + "last-line\n")

    _, out, _ = status_out(project, capsys)

    assert "last-line" in out
    assert "first-line" not in out


def test_a_log_that_is_a_symlink_is_not_read_and_the_person_is_told(project, capsys, tmp_path):
    write_status(project)
    victim = tmp_path / "victim.txt"
    victim.write_text("content-of-another-file\n", encoding="utf-8")
    (run_folder(project) / LOG_FILE).symlink_to(victim)

    code, out, _ = status_out(project, capsys)

    assert code == 0
    assert "content-of-another-file" not in out
    assert "enlace" in out


def test_a_text_in_the_result_is_masked_and_a_value_of_the_wrong_type_is_ignored(project, capsys):
    secret = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"
    write_status(project, traces=f"/tmp/{secret}/traces.db", publish="no-es-un-objeto")

    code, out, _ = status_out(project, capsys)

    assert code == 0
    assert secret not in out


def test_an_unpublished_run_does_not_print_publication_lines(project, capsys):
    write_status(project, publish={"requested": False})

    _, out, _ = status_out(project, capsys)

    assert "Publicada" not in out


def test_a_published_branch_without_pull_request_shows_the_push_only(project, capsys):
    write_status(project, publish={"requested": True, "mode": "push", "pushed": True, "pr_url": None})

    _, out, _ = status_out(project, capsys)

    assert "Publicada: sí" in out
    assert "PR:" not in out


def test_status_needs_no_token(project, capsys):
    write_status(project)
    runner = LaunchRunner()

    code = launch.main(["estado", RUN_ID, "--repo", str(project)], runner=runner, environ={})

    assert code == 0
    assert runner.calls == []


def test_status_accepts_an_output_folder(project, capsys, tmp_path):
    folder = tmp_path / "elsewhere" / RUN_ID
    folder.mkdir(parents=True)
    (folder / "resultado.json").write_text(json.dumps(STORED_RESULT), encoding="utf-8")
    runner = LaunchRunner()

    code = status_main(project, runner, extra=["--output-dir", str(tmp_path / "elsewhere")])

    assert code == 0
    assert BRANCH in capsys.readouterr().out
    assert runner.calls == []


def test_status_help_lists_the_run_id_and_exits_0(capsys):
    with pytest.raises(SystemExit) as error:
        launch.main(["estado", "--help"])

    assert error.value.code == 0
    assert "run_id" in capsys.readouterr().out


def test_the_spawn_default_is_the_real_one(monkeypatch):
    seen: Dict[str, Any] = {}
    monkeypatch.setattr(launch, "launch_run", lambda options, services: seen.update(services=services) or 0)

    launch.main(["--request", "x.json"])

    assert seen["services"].spawn is launch.spawn_detached
    assert seen["services"].read_start_token.__name__ == "read_start_token"


def test_a_run_folder_that_cannot_be_created_exits_5_without_starting(tmp_path, project, capsys):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("file", encoding="utf-8")
    spawn = FakeSpawn()

    code = detach_main(tmp_path, project, LaunchRunner(), spawn, extra=["--output-dir", str(blocker)])

    assert code == launch.EXIT_INFRA
    assert spawn.commands == []
    assert "NotADirectoryError" in capsys.readouterr().err


def test_a_log_that_is_not_a_regular_file_is_ignored(project, capsys):
    write_status(project)
    (run_folder(project) / LOG_FILE).mkdir()

    code, out, _ = status_out(project, capsys)

    assert code == 0
    assert launch.LOG_HEADER_LINE not in out
    assert BRANCH in out


# ---------------------------------------------------------------- revisión 1


def test_a_snapshot_that_fails_before_docker_run_says_no_container_was_created_and_finishes_the_result(
    tmp_path, project, monkeypatch, capsys
):
    import plugin_snapshot

    monkeypatch.setattr(experiments, "FACTORY_ROOT", make_plugin_folder(tmp_path, size=5))
    monkeypatch.setattr(plugin_snapshot, "MAX_SNAPSHOT_BYTES", 1)
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, git=FakeGit(runner, not_a_repo=True))

    err = capsys.readouterr().err
    result = result_json(project)
    assert code == launch.EXIT_INFRA
    assert "quedó vivo" not in err
    assert launch.NO_CONTAINER_LINE in err
    assert (result["status"], result["exit_code"]) == ("finished", launch.EXIT_INFRA)


def test_status_of_a_run_whose_snapshot_failed_does_not_propose_the_rescue(tmp_path, project, monkeypatch, capsys):
    import plugin_snapshot

    monkeypatch.setattr(experiments, "FACTORY_ROOT", make_plugin_folder(tmp_path, size=5))
    monkeypatch.setattr(plugin_snapshot, "MAX_SNAPSHOT_BYTES", 1)
    runner = LaunchRunner()
    launch_main(tmp_path, project, runner, git=FakeGit(runner, not_a_repo=True))
    capsys.readouterr()

    code, out, _ = status_out(project, capsys)

    assert code == 0
    assert "terminada" in out
    assert "rescatar" not in out


def test_a_status_with_an_invalid_repo_exits_2_instead_of_a_traceback(tmp_path, project, capsys):
    folder = tmp_path / "elsewhere" / RUN_ID
    folder.mkdir(parents=True)
    (folder / "resultado.json").write_text(json.dumps(STORED_RESULT), encoding="utf-8")
    missing = tmp_path / "no-repo"

    code = launch.main(
        ["estado", RUN_ID, "--repo", str(missing), "--output-dir", str(tmp_path / "elsewhere")],
        runner=LaunchRunner(),
    )

    assert code == launch.EXIT_USAGE
    assert capsys.readouterr().err.startswith("error: ")


def test_a_stored_pull_request_url_that_is_not_a_pull_request_is_dropped(project, capsys):
    write_status(project, publish={"requested": True, "mode": "pull_request", "pushed": True, "pr_url": "javascript:alert(1)"})

    _, out, _ = status_out(project, capsys)

    assert "javascript:" not in out


def test_the_stored_publication_problems_are_one_line_trimmed_and_limited(project, capsys):
    problems = ["first\nline " + "z" * 1000] + [f"problem-{number}" for number in range(40)]
    write_status(project, publish={"requested": True, "mode": "push", "pushed": False, "pr_url": None, "problems": problems})

    _, out, _ = status_out(project, capsys)

    assert "z" * 1000 not in out
    assert "first line" in out
    assert f"problem-{launch.MAX_PUBLISH_PROBLEMS - 2}" in out
    assert f"problem-{launch.MAX_PUBLISH_PROBLEMS - 1}" not in out


def test_a_stored_mode_that_is_not_a_known_one_counts_as_none(project, capsys):
    write_status(project, publish={"requested": True, "mode": "x\ny", "pushed": False, "pr_url": None, "problems": []})

    _, out, _ = status_out(project, capsys)

    assert launch.NOT_PUBLISHED_LINE in out
    assert "x\ny" not in out


def test_detach_leaves_the_harness_folder_out_of_git_before_creating_the_run_folder(tmp_path, project):
    spawn = FakeSpawn()

    detach_main(tmp_path, project, LaunchRunner(), spawn)

    exclude = (project / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert board.EXCLUDE_ENTRY in exclude.splitlines()


def test_the_rescue_hints_use_the_absolute_path_of_the_launcher():
    assert str(LAUNCH_SCRIPT) in launch.RESCUE_COMMAND_LINE
    assert str(LAUNCH_SCRIPT) in launch.LAUNCHER_GONE_LINE.format(run_id=RUN_ID)


def test_detach_never_carries_the_token_values_in_the_command_or_the_output(tmp_path, project, capsys):
    spawn = FakeSpawn()

    detach_main(tmp_path, project, LaunchRunner(), spawn)

    everything = " ".join(" ".join(command) for command in spawn.commands) + capsys.readouterr().out
    assert CLAUDE_VALUE not in everything
    assert GITHUB_VALUE not in everything


# ---------------------------------------------------------------- the alias of the Claude token


def test_check_with_only_the_alias_exits_0_and_never_prints_its_value(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = check_main(tmp_path, project, runner, environ=alias_environ())

    captured = capsys.readouterr()
    assert code == 0
    assert ALIAS_VALUE not in captured.out + captured.err
    assert runner.calls == []


def test_detach_with_only_the_alias_starts_a_command_without_the_value_or_the_alias_name(tmp_path, project, capsys):
    spawn = FakeSpawn()

    code = detach_main(tmp_path, project, LaunchRunner(), spawn, environ=alias_environ())

    everything = " ".join(" ".join(command) for command in spawn.commands) + capsys.readouterr().out
    assert code == 0
    assert len(spawn.commands) == 1
    assert ALIAS_VALUE not in everything
    assert experiments.CLAUDE_TOKEN_ALIAS_NAME not in everything


def test_detach_publish_with_only_the_github_alias_starts_a_command_without_the_value_or_the_alias_name(
    tmp_path, project, capsys
):
    git_in(project, "remote", "add", "origin", ORIGIN)
    spawn = FakeSpawn()

    code = detach_main(
        tmp_path, project, LaunchRunner(), spawn, environ=github_alias_environ(), extra=["--publish"]
    )

    everything = " ".join(" ".join(command) for command in spawn.commands) + capsys.readouterr().out
    assert code == 0
    assert len(spawn.commands) == 1
    assert GITHUB_ALIAS_VALUE not in everything
    assert experiments.GITHUB_TOKEN_ALIAS_NAME not in everything


def test_estado_and_rescatar_do_not_ask_for_any_claude_token(tmp_path, project, capsys, monkeypatch):
    monkeypatch.delenv(CLAUDE_TOKEN, raising=False)

    rescue_code = rescue_main(project, LaunchRunner(), environ={})
    status_code = status_main(project, LaunchRunner())

    err = capsys.readouterr().err
    assert rescue_code == launch.EXIT_USAGE and status_code == launch.EXIT_USAGE
    assert CLAUDE_TOKEN not in err
