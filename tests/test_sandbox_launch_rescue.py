"""Tests of the second request of the launcher: ordered stop, ``rescatar``, preconditions and the live viewer.

Docker, Claude and the host bundle steps are simulated (``launch_support``); the host repo and the
remote of the stale-base case are real temporary git repos.
"""

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

import launch
import sandbox_config
from launch_support import (
    BRANCH,
    CONTAINER,
    JOB_ID,
    PLUGIN_SHA,
    RUN_ID,
    RUN_SCRIPT,
    STOP_NOT_RUNNING_CODE,
    FakeGit,
    FakeTime,
    LaunchRunner,
    assert_in_order,
    git_in,
    is_bundle_create,
    is_bundle_cp,
    is_bundle_verify,
    is_container_inspect,
    is_container_start,
    is_host_fetch,
    is_image_inspect,
    is_pids_probe,
    is_remove,
    is_run_script,
    is_stop,
    is_stop_script,
    is_traces_cp,
    launch_main,
    project,  # noqa: F401 - fixture used by name
    rescue_main,
    result_json,
    run_folder,
)
from sandbox_support import (
    CLAUDE_TOKEN,
    CLAUDE_VALUE,
    ENVIRON,
    FIXED_NOW,
    GITHUB_TOKEN,
    VIEWER_PORT,
    FakeHttp,
    is_backup,
    is_exec,
    is_firewall,
    is_run,
    is_viewer_start,
)

BRANCH_EXISTS_ELSEWHERE = "feature/otro"
STOP_WAIT_CAP_S = 120.0
STOP_POLL_S = 2.0
VIEWER_URL = f"http://127.0.0.1:{VIEWER_PORT}/"
CUSTOM_PORT = 9000
PRIVILEGED_PORT = 80
TRACE_LIMIT = 300
TRIM_MARKER_ROOM = 40
TIMEOUT_ON_RUN = lambda args, stdin: RUN_SCRIPT in args  # noqa: E731 - a tiny predicate used as a value

STOP_THEN_RESCUE = [
    is_run_script,
    is_stop_script,
    is_pids_probe,
    is_bundle_create,
    is_bundle_cp,
    is_bundle_verify,
    is_host_fetch,
    is_backup,
    is_traces_cp,
    is_stop,
    is_remove,
]


def make_upstream(tmp_path: Path, repo: Path) -> Path:
    """Give ``repo`` an ``origin`` (a local bare repo) with its ``main`` already pushed."""
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
    git_in(repo, "remote", "add", "origin", str(bare))
    git_in(repo, "push", "-q", "-u", "origin", "main")
    return bare


def push_another_commit(tmp_path: Path, bare: Path) -> None:
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True, capture_output=True)
    (other / "second.txt").write_text("second\n", encoding="utf-8")
    git_in(other, "add", "second.txt")
    git_in(other, "commit", "-q", "-m", "second")
    git_in(other, "push", "-q", "origin", "main")


def test_a_base_that_is_behind_its_upstream_exits_2_asking_for_git_pull_without_docker(tmp_path, project, capsys):
    bare = make_upstream(tmp_path, project)
    push_another_commit(tmp_path, bare)
    git_in(project, "fetch", "-q", "origin")
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_USAGE
    assert "git pull" in capsys.readouterr().err
    assert runner.calls == []
    assert not (project / ".harness").exists()


def test_a_base_that_is_ahead_of_its_upstream_still_launches(tmp_path, project):
    make_upstream(tmp_path, project)
    (project / "local.txt").write_text("local\n", encoding="utf-8")
    git_in(project, "add", "local.txt")
    git_in(project, "commit", "-q", "-m", "local")
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner)

    assert code == 0
    assert runner.has(is_run)


def test_a_missing_image_exits_2_with_the_build_command_before_any_container_or_folder(
    tmp_path, project, capsys
):
    runner = LaunchRunner(image_code=1)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_USAGE
    assert "docker build -t fabrica-sandbox sandbox/" in capsys.readouterr().err
    assert runner.has(is_image_inspect) and not runner.has(is_run)
    assert not (project / ".harness").exists()
    for call in runner.calls:
        assert CLAUDE_TOKEN not in call.env and GITHUB_TOKEN not in call.env


def test_docker_that_is_not_installed_exits_2_saying_so(tmp_path, project, capsys):
    runner = LaunchRunner(image_code=127)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_USAGE
    assert "Docker" in capsys.readouterr().err
    assert not runner.has(is_run)


def test_the_result_exists_from_the_start_with_status_running(tmp_path, project):
    runner = LaunchRunner(fail_when=is_firewall)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_INFRA
    result = result_json(project)
    assert result["status"] == "running"
    assert result["exit_code"] is None
    assert result["run_id"] == RUN_ID and result["job_id"] == "humo-directo"
    assert result["branch"] == BRANCH and result["container"] == CONTAINER
    assert result["image"] == sandbox_config.DEFAULT_IMAGE
    assert result["plugin_sha"] == PLUGIN_SHA
    assert result["viewer_url"] == VIEWER_URL
    text = (run_folder(project) / "resultado.json").read_text(encoding="utf-8")
    assert CLAUDE_VALUE not in text


def test_the_final_result_replaces_the_first_one_with_status_finished(tmp_path, project):
    launch_main(tmp_path, project, LaunchRunner())

    result = result_json(project)

    assert result["status"] == "finished"
    assert result["exit_code"] == 0
    assert result["viewer_url"] == VIEWER_URL
    assert result["stop"] == {"requested": False, "stop_code": None, "closed": None}


@pytest.mark.parametrize("cut", ["timeout", "interrupt"])
def test_a_host_cut_runs_stop_py_inside_without_token_and_waits_for_pids_to_go_before_the_branch(
    tmp_path, project, cut
):
    runner = LaunchRunner(
        raise_when=TIMEOUT_ON_RUN if cut == "timeout" else None, interrupt=cut == "interrupt", pids_polls=2
    )
    ticker = FakeTime()

    code = launch_main(tmp_path, project, runner, time_source=ticker)

    assert code == launch.EXIT_STOPPED
    stop = runner.matching(is_stop_script)[0]
    assert stop.args[stop.args.index("-u") + 1] == "factory"
    assert "-e" not in stop.args
    assert stop.args[stop.args.index("--repo") + 1] == "/workspace/repo"
    assert stop.args[stop.args.index("--id") + 1] == JOB_ID
    assert CLAUDE_TOKEN not in stop.env
    assert_in_order(runner, STOP_THEN_RESCUE)
    assert runner.find(is_pids_probe) < runner.find(lambda args: "rev-parse" in args and is_exec(args))
    assert len(runner.matching(is_pids_probe)) == 3
    assert ticker.sleeps == [STOP_POLL_S, STOP_POLL_S]
    assert result_json(project)["stop"] == {"requested": True, "stop_code": 0, "closed": True}


def test_when_stop_py_says_nothing_runs_it_does_not_poll_and_goes_on_with_the_branch(tmp_path, project):
    runner = LaunchRunner(interrupt=True, stop_code=STOP_NOT_RUNNING_CODE)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_STOPPED
    assert not runner.has(is_pids_probe)
    assert runner.has(is_host_fetch) and runner.has(is_backup)
    assert result_json(project)["stop"] == {"requested": True, "stop_code": 3, "closed": True}


def test_when_stop_py_fails_it_does_not_poll_notes_it_and_still_rescues(tmp_path, project):
    runner = LaunchRunner(interrupt=True, stop_code=2)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_STOPPED
    assert not runner.has(is_pids_probe)
    assert runner.has(is_host_fetch) and runner.has(is_backup)
    assert result_json(project)["stop"] == {"requested": True, "stop_code": 2, "closed": False}


def test_a_pids_file_that_never_goes_is_polled_up_to_the_cap_then_the_run_is_rescued_anyway(
    tmp_path, project, capsys
):
    runner = LaunchRunner(interrupt=True, pids_polls=None)
    ticker = FakeTime()

    code = launch_main(tmp_path, project, runner, time_source=ticker)

    assert code == launch.EXIT_STOPPED
    assert STOP_WAIT_CAP_S <= sum(ticker.sleeps) <= STOP_WAIT_CAP_S + STOP_POLL_S
    assert len(runner.matching(is_pids_probe)) == int(STOP_WAIT_CAP_S / STOP_POLL_S)
    assert runner.has(is_host_fetch) and runner.has(is_backup)
    assert result_json(project)["stop"]["closed"] is False
    assert "120" in capsys.readouterr().out


def test_a_second_ctrl_c_while_waiting_skips_the_wait_and_still_brings_the_branch_and_rescues(tmp_path, project):
    runner = LaunchRunner(interrupt=True, pids_polls=None)

    code = launch_main(tmp_path, project, runner, time_source=FakeTime(interrupt_on_sleep=True))

    assert code == launch.EXIT_STOPPED
    assert runner.has(is_host_fetch) and runner.has(is_backup)
    assert result_json(project)["stop"]["closed"] is False


def test_a_third_ctrl_c_during_the_rescue_leaves_the_container_alive_and_names_rescatar(
    tmp_path, project, capsys
):
    runner = LaunchRunner(interrupt=True, interrupt_when=is_backup)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_STOPPED
    assert not runner.has(is_stop) and not runner.has(is_remove)
    assert f"rescatar {RUN_ID}" in capsys.readouterr().out
    assert result_json(project)["status"] == "running"


def test_a_normal_end_of_the_run_does_not_call_stop_py(tmp_path, project):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner)

    assert not runner.has(is_stop_script) and not runner.has(is_pids_probe)


def test_an_unexpected_error_in_bring_branch_home_still_rescues_without_closing_and_exits_5(
    tmp_path, project, capsys
):
    runner = LaunchRunner(crash_when=lambda args: is_exec(args) and "rev-parse" in args)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_INFRA
    assert runner.has(is_backup)
    assert not runner.has(is_stop) and not runner.has(is_remove)
    problem = result_json(project)["branch_problem"]
    assert problem.startswith("RuntimeError: boom") and "[masked]" in problem
    captured = capsys.readouterr()
    assert CLAUDE_VALUE not in captured.out + captured.err


def test_an_unexpected_error_of_the_run_keeps_its_type_and_masked_message_up_to_300_characters(tmp_path, project):
    runner = LaunchRunner(raises=RuntimeError(f"bad {CLAUDE_VALUE} " + "y" * 600))

    launch_main(tmp_path, project, runner)

    report = result_json(project)["report"]
    assert report.startswith("RuntimeError: bad [masked]")
    assert len(report) <= TRACE_LIMIT + TRIM_MARKER_ROOM and "recortado" in report
    assert CLAUDE_VALUE not in report


def launch_with_text(tmp_path: Path, repo: Path, runner: LaunchRunner, text: str) -> int:
    request_path = tmp_path / "pedido.json"
    request_path.write_text(text, encoding="utf-8")
    return launch.main(
        ["--repo", str(repo), "--request", str(request_path)],
        runner=runner,
        environ=ENVIRON,
        now=lambda: FIXED_NOW,
        clock=lambda: 0.0,
        git=FakeGit(runner),
    )


def test_a_request_with_nan_exits_2_with_the_json_reader_message_and_without_docker(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = launch_with_text(tmp_path, project, runner, '{"slug": NaN}')

    assert code == launch.EXIT_USAGE
    assert "no es JSON válido" in capsys.readouterr().err
    assert runner.calls == []


def test_a_request_nested_too_deep_exits_2_without_a_traceback(tmp_path, project, capsys):
    runner = LaunchRunner()
    deep = "[" * 100000 + "]" * 100000

    try:
        code = launch_with_text(tmp_path, project, runner, deep)
    except RecursionError:
        pytest.fail("a deeply nested request must not escape as an exception")

    assert code == launch.EXIT_USAGE
    assert "Traceback" not in capsys.readouterr().err
    assert runner.calls == []


def write_result_file(
    repo: Path, run_id: str = RUN_ID, text: Optional[str] = None, **overrides: Any
) -> Path:
    folder = repo / ".harness" / "corridas" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    data: Dict[str, Any] = {
        "run_id": run_id,
        "job_id": JOB_ID,
        "branch": BRANCH,
        "container": CONTAINER,
        "image": sandbox_config.DEFAULT_IMAGE,
        "plugin_sha": PLUGIN_SHA,
        "viewer_url": VIEWER_URL,
        "status": "running",
        "exit_code": None,
        "run_exit_code": None,
        "stopped_by": None,
        "report": "",
    }
    data.update(overrides)
    path = folder / "resultado.json"
    path.write_text(json.dumps(data) if text is None else text, encoding="utf-8")
    return folder


def test_rescatar_without_a_result_file_exits_2_without_docker(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = rescue_main(project, runner)

    assert code == launch.EXIT_USAGE
    assert runner.calls == []
    assert "resultado.json" in capsys.readouterr().err


@pytest.mark.parametrize("run_id", ["../x", "a/b", "has space", "x..y"])
def test_rescatar_with_an_unsafe_run_id_exits_2_without_docker(project, run_id):
    runner = LaunchRunner()

    code = rescue_main(project, runner, run_id=run_id)

    assert code == launch.EXIT_USAGE
    assert runner.calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"branch": "main"},
        {"branch": BRANCH_EXISTS_ELSEWHERE},
        {"job_id": "otro-pedido"},
        {"job_id": None},
    ],
)
def test_rescatar_with_a_result_whose_branch_does_not_match_its_job_exits_2_without_docker(
    project, overrides
):
    write_result_file(project, **overrides)
    runner = LaunchRunner()

    code = rescue_main(project, runner)

    assert code == launch.EXIT_USAGE
    assert runner.calls == []


def test_rescatar_with_a_result_that_is_not_an_object_exits_2_without_docker(project):
    write_result_file(project, text="[]")
    runner = LaunchRunner()

    code = rescue_main(project, runner)

    assert code == launch.EXIT_USAGE
    assert runner.calls == []


def test_rescatar_derives_the_container_from_the_run_id_and_exits_2_when_it_does_not_exist(project, capsys):
    write_result_file(project, container="fabrica-another-container")
    runner = LaunchRunner(container_status=None)

    code = rescue_main(project, runner)

    assert code == launch.EXIT_USAGE
    inspect = runner.matching(is_container_inspect)[0].args
    assert inspect[-1] == CONTAINER and "{{.State.Status}}" in inspect
    assert CONTAINER in capsys.readouterr().err
    assert not runner.has(is_stop_script)


def test_rescatar_of_a_running_container_stops_waits_brings_the_branch_rescues_closes_and_exits_0(project):
    write_result_file(project)
    runner = LaunchRunner(pids_polls=1)

    code = rescue_main(project, runner)

    assert code == 0
    assert_in_order(runner, [is_container_inspect, *STOP_THEN_RESCUE[1:]])
    assert not runner.has(is_container_start)
    result = result_json(project)
    assert result["status"] == "finished" and result["rescued_by"] == "rescatar"
    assert result["exit_code"] == 0 and result["branch_fetched"] is True
    assert result["container_kept"] is False
    assert result["traces"] == str(run_folder(project) / "traces.db")
    assert (run_folder(project) / "traces.db").is_file()
    for call in runner.calls:
        assert CLAUDE_TOKEN not in call.env and CLAUDE_TOKEN not in call.forwarded
        assert GITHUB_TOKEN not in call.env and GITHUB_TOKEN not in call.forwarded


def test_rescatar_of_a_stopped_container_starts_it_first_and_never_applies_the_firewall(project):
    write_result_file(project)
    runner = LaunchRunner(container_status="exited")

    code = rescue_main(project, runner)

    assert code == 0
    assert runner.find(is_container_inspect) < runner.find(is_container_start) < runner.find(is_stop_script)
    assert not runner.has(is_firewall) and not runner.has(is_run)


def test_rescatar_that_cannot_start_the_container_exits_5(project):
    write_result_file(project)
    runner = LaunchRunner(container_status="exited", fail_when=is_container_start)

    code = rescue_main(project, runner)

    assert code == launch.EXIT_INFRA
    assert not runner.has(is_stop_script)


def test_rescatar_with_the_traces_already_rescued_does_not_copy_them_again_and_only_closes(project):
    folder = write_result_file(project)
    (folder / "traces.db").write_bytes(b"already rescued")
    runner = LaunchRunner()

    code = rescue_main(project, runner)

    assert code == 0
    assert not runner.has(is_backup) and not runner.has(is_traces_cp)
    assert runner.has(is_stop) and runner.has(is_remove)
    assert (folder / "traces.db").read_bytes() == b"already rescued"


def test_rescatar_with_the_branch_already_in_the_host_does_not_bring_it_again_but_still_rescues(project):
    write_result_file(project)
    git_in(project, "branch", BRANCH)
    runner = LaunchRunner()

    code = rescue_main(project, runner)

    assert code == 0
    assert not runner.has(is_bundle_create) and not runner.has(is_host_fetch)
    assert runner.has(is_backup) and runner.has(is_remove)


def test_rescatar_whose_rescue_fails_exits_5_and_keeps_the_container(project):
    write_result_file(project)
    runner = LaunchRunner(fail_when=is_backup)

    code = rescue_main(project, runner)

    assert code == launch.EXIT_INFRA
    assert not runner.has(is_stop) and not runner.has(is_remove)
    assert result_json(project)["container_kept"] is True


def test_rescatar_keeps_a_matching_result_of_the_launcher_run_and_never_trusts_unknown_keys(project):
    write_result_file(project, run_exit_code=1, stopped_by="interrupt", surprise="should not be copied")
    runner = LaunchRunner()

    rescue_main(project, runner)

    result = result_json(project)
    assert result["run_exit_code"] == 1 and result["stopped_by"] == "interrupt"
    assert "surprise" not in result


def test_the_default_viewer_is_published_on_loopback_and_started_inside_as_factory_without_token(tmp_path, project):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner)

    run_args = runner.matching(is_run)[0].args
    assert run_args[run_args.index("-p") + 1] == f"127.0.0.1:{VIEWER_PORT}:{VIEWER_PORT}"
    start = runner.matching(is_viewer_start)[0]
    assert start.args[start.args.index("-u") + 1] == "factory"
    assert "-d" in start.args and "-e" not in start.args
    for option, value in (("--bind", "all"), ("--port", str(VIEWER_PORT)), ("--root", "/workspace/repo")):
        assert start.args[start.args.index(option) + 1] == value
    assert runner.find(is_run) < runner.find(is_viewer_start) < runner.find(is_run_script)


def test_the_viewer_url_goes_at_the_start_and_in_the_notice_when_the_container_stays_alive(
    tmp_path, project, capsys
):
    runner = LaunchRunner(fail_when=is_backup)

    launch_main(tmp_path, project, runner)

    out = capsys.readouterr().out
    assert VIEWER_URL in out.split("Resultado:")[0]
    assert VIEWER_URL in out.split("Resultado:")[1]


def test_with_the_container_closed_the_notice_says_the_viewer_is_off_and_names_the_board_command(
    tmp_path, project, capsys
):
    launch_main(tmp_path, project, LaunchRunner())

    assert f"/fabrica:tablero {RUN_ID}" in capsys.readouterr().out


def test_a_custom_viewer_port_is_the_one_published_and_started(tmp_path, project):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner, extra=["--viewer-port", str(CUSTOM_PORT)], http=FakeHttp(CUSTOM_PORT))

    run_args = runner.matching(is_run)[0].args
    assert run_args[run_args.index("-p") + 1] == f"127.0.0.1:{CUSTOM_PORT}:{CUSTOM_PORT}"
    assert str(CUSTOM_PORT) in runner.matching(is_viewer_start)[0].args
    assert result_json(project)["viewer_url"] == f"http://127.0.0.1:{CUSTOM_PORT}/"


def test_a_privileged_viewer_port_exits_2_without_docker(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, extra=["--viewer-port", str(PRIVILEGED_PORT)])

    assert code == launch.EXIT_USAGE
    assert runner.calls == []
    assert "configuración inválida" in capsys.readouterr().err


def test_no_viewer_publishes_no_port_and_starts_no_viewer(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, extra=["--no-viewer"])

    assert code == 0
    assert "-p" not in runner.matching(is_run)[0].args
    assert not runner.has(is_viewer_start)
    assert result_json(project)["viewer_url"] is None
    assert "visor" not in capsys.readouterr().out.lower()


@pytest.mark.parametrize("failure", ["never answers", "cannot start"])
def test_a_viewer_that_does_not_come_up_does_not_stop_the_run_and_the_notice_says_so(
    tmp_path, project, capsys, failure
):
    runner = LaunchRunner(fail_when=is_viewer_start if failure == "cannot start" else None)
    http = FakeHttp(unready=1000)

    code = launch_main(tmp_path, project, runner, http=http)

    assert code == 0
    assert runner.has(is_run_script)
    assert "no arrancó" in capsys.readouterr().out


def test_a_free_port_is_a_number_inside_the_allowed_range():
    port = launch.pick_free_port()

    assert sandbox_config.MIN_PORT <= port <= sandbox_config.MAX_PORT


def test_rescatar_with_the_traces_saved_but_the_branch_failing_keeps_the_container(project):
    folder = write_result_file(project)
    (folder / "traces.db").write_bytes(b"already rescued")
    runner = LaunchRunner(fail_when=is_bundle_create)

    code = rescue_main(project, runner)

    assert code == launch.EXIT_INFRA
    assert not runner.has(is_stop) and not runner.has(is_remove) and not runner.has(is_backup)


def test_a_pids_probe_that_fails_ends_the_wait_without_closing_and_the_rescue_goes_on(tmp_path, project):
    runner = LaunchRunner(interrupt=True, fail_when=is_pids_probe)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_STOPPED
    assert len(runner.matching(is_pids_probe)) == 1
    assert result_json(project)["stop"]["closed"] is False
    assert runner.has(is_host_fetch) and runner.has(is_backup)


def test_a_result_file_that_cannot_be_written_is_a_warning_and_the_run_goes_on(tmp_path, project, capsys):
    (run_folder(project) / "resultado.json").mkdir(parents=True)

    code = launch_main(tmp_path, project, LaunchRunner())

    assert code == 0
    assert "no se pudo escribir" in capsys.readouterr().err


def test_a_third_ctrl_c_during_rescatar_leaves_the_container_alive_and_names_the_command(project, capsys):
    write_result_file(project)
    runner = LaunchRunner(interrupt_when=is_backup)

    code = rescue_main(project, runner)

    assert code == launch.EXIT_STOPPED
    assert not runner.has(is_remove)
    assert f"rescatar {RUN_ID}" in capsys.readouterr().out


def test_rescatar_with_a_missing_repo_and_a_result_elsewhere_exits_2_with_the_config_message(tmp_path, capsys):
    outputs = tmp_path / "salida"
    write_result_file(tmp_path / "unused")
    folder = outputs / RUN_ID
    folder.mkdir(parents=True)
    (folder / "resultado.json").write_text(
        (tmp_path / "unused" / ".harness" / "corridas" / RUN_ID / "resultado.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    runner = LaunchRunner()

    code = rescue_main(tmp_path / "missing-repo", runner, extra=["--output-dir", str(outputs)])

    assert code == launch.EXIT_USAGE
    assert "configuración inválida" in capsys.readouterr().err
    assert runner.calls == []


def test_rescatar_without_docker_says_so_instead_of_saying_the_container_does_not_exist(project, capsys):
    write_result_file(project)
    runner = LaunchRunner(inspect_code=127)

    code = rescue_main(project, runner)

    assert code == launch.EXIT_USAGE
    error = capsys.readouterr().err
    assert "Docker" in error and "no existe" not in error


def test_a_system_exit_of_the_run_is_not_swallowed_by_an_interrupted_closing(tmp_path, project):
    runner = LaunchRunner(raises=SystemExit(1), interrupt_when=is_backup)

    with pytest.raises(SystemExit):
        launch_main(tmp_path, project, runner)


def test_the_result_keys_copied_by_rescatar_are_kept_only_with_their_expected_type(project):
    write_result_file(
        project, viewer_url={"x": 1}, image=7, plugin_sha=["a"], stopped_by=3, run_exit_code="one"
    )

    rescue_main(project, LaunchRunner())

    result = result_json(project)
    for key in ("viewer_url", "image", "plugin_sha", "stopped_by", "run_exit_code"):
        assert result[key] is None



def test_the_result_keys_copied_by_rescatar_keep_valid_values(project):
    write_result_file(project, stopped_by="interrupt", run_exit_code=3, viewer_url=VIEWER_URL)

    rescue_main(project, LaunchRunner())

    result = result_json(project)
    assert (result["stopped_by"], result["run_exit_code"], result["viewer_url"]) == ("interrupt", 3, VIEWER_URL)


@pytest.mark.parametrize("run_id", ["../x", "a/b"])
def test_rescatar_refuses_an_unsafe_run_id_even_if_a_valid_result_sits_at_that_path(project, capsys, run_id):
    write_result_file(project, run_id=run_id, job_id="a", branch="feature/a")
    runner = LaunchRunner()

    code = rescue_main(project, runner, run_id=run_id)

    assert code == launch.EXIT_USAGE
    assert "run_id inválido" in capsys.readouterr().err
    assert runner.calls == []


def test_rescatar_refuses_a_job_that_is_not_the_one_of_the_branch_even_if_the_run_id_starts_with_it(
    project, capsys
):
    write_result_file(project, job_id="humo")
    runner = LaunchRunner()

    code = rescue_main(project, runner)

    assert code == launch.EXIT_USAGE
    assert "no corresponde" in capsys.readouterr().err
    assert runner.calls == []


# ---------------------------------------------------------------- viewer grace and the end notice

BOARD_SCRIPT = "/factory/board/board.py"
RUN_END_PROBLEM_FRAGMENT = "aviso de fin"
TRACES_JS_PATH = Path(__file__).resolve().parent.parent / "board" / "traces.js"
VIEWER_POLL_INTERVALS_IN_GRACE = 2
GRACE_RUN_END_PR_URL = "https://github.com/owner/repo/pull/12"
CALL_ENVIRONMENT = "env"


def is_run_end(args):
    return is_exec(args) and "run-end" in args


class SleepLog(FakeTime):
    """A fake clock that notes how many docker calls had happened at each sleep."""

    def __init__(self, runner, **kwargs):
        super().__init__(**kwargs)
        self.runner = runner
        self.calls_at_sleep = []

    def sleep(self, seconds):
        super().sleep(seconds)
        self.calls_at_sleep.append(len(self.runner.calls))


def test_the_grace_covers_at_least_two_polls_of_the_page():
    text = TRACES_JS_PATH.read_text(encoding="utf-8")
    poll_ms = int(re.search(r"POLL_INTERVAL_MS\s*=\s*(\d+)", text).group(1))

    assert launch.VIEWER_GRACE_S * 1000 >= VIEWER_POLL_INTERVALS_IN_GRACE * poll_ms


def test_run_end_command_runs_board_py_with_the_run_id_and_only_a_known_pr_url():
    with_pr = launch.run_end_command(JOB_ID, RUN_ID, GRACE_RUN_END_PR_URL)
    without_pr = launch.run_end_command(JOB_ID, RUN_ID, None)

    assert BOARD_SCRIPT in with_pr and "run-end" in with_pr
    assert f"--id={JOB_ID}" in with_pr and f"--run-id={RUN_ID}" in with_pr
    assert f"--pr-url={GRACE_RUN_END_PR_URL}" in with_pr
    assert "--root=/workspace/repo" in with_pr
    assert not any(part.startswith("--pr-url") for part in without_pr)


def test_a_run_that_finished_by_itself_with_the_viewer_up_leaves_the_end_waits_the_grace_and_then_closes(
    tmp_path, project
):
    runner = LaunchRunner()
    ticker = SleepLog(runner)

    code = launch_main(tmp_path, project, runner, time_source=ticker)

    assert code == 0
    end = runner.matching(is_run_end)[0]
    assert end.args[end.args.index("-u") + 1] == "factory"
    assert CLAUDE_TOKEN not in getattr(end, CALL_ENVIRONMENT)
    assert_in_order(runner, [is_run_script, is_host_fetch, is_run_end, is_backup, is_traces_cp, is_stop, is_remove])
    assert sum(ticker.sleeps) >= launch.VIEWER_GRACE_S
    assert runner.find(is_traces_cp) < min(ticker.calls_at_sleep)
    assert max(ticker.calls_at_sleep) <= runner.find(is_stop)


@pytest.mark.parametrize("variant", ["no viewer", "viewer failed"])
def test_without_a_live_viewer_there_is_no_grace_and_no_run_end(tmp_path, project, variant):
    runner = LaunchRunner(fail_when=is_viewer_start if variant == "viewer failed" else None)
    ticker = FakeTime()
    extra = ["--no-viewer"] if variant == "no viewer" else []

    code = launch_main(tmp_path, project, runner, extra=extra, time_source=ticker)

    assert code == 0
    assert ticker.sleeps == []
    assert not runner.has(is_run_end)
    assert runner.has(is_stop) and runner.has(is_remove)


def test_a_cut_run_does_not_wait_the_grace_nor_write_the_end(tmp_path, project):
    runner = LaunchRunner(interrupt=True, pids_polls=2)
    ticker = FakeTime()

    code = launch_main(tmp_path, project, runner, time_source=ticker)

    assert code == launch.EXIT_STOPPED
    assert not runner.has(is_run_end)
    assert ticker.sleeps == [STOP_POLL_S, STOP_POLL_S]


def test_a_ctrl_c_during_the_grace_skips_the_rest_and_the_container_is_closed_anyway(tmp_path, project):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, time_source=FakeTime(interrupt_on_sleep=True))

    assert code == 0
    assert runner.has(is_run_end)
    assert runner.find(is_traces_cp) < runner.find(is_stop) < runner.find(is_remove)
    assert result_json(project)["container_kept"] is False


def test_a_failed_run_end_is_a_masked_problem_and_changes_neither_the_grace_nor_the_exit_code(
    tmp_path, project, capsys
):
    runner = LaunchRunner(fail_when=is_run_end)
    ticker = FakeTime()

    code = launch_main(tmp_path, project, runner, time_source=ticker)

    assert code == 0
    assert sum(ticker.sleeps) >= launch.VIEWER_GRACE_S
    assert runner.find(is_traces_cp) < runner.find(is_stop) < runner.find(is_remove)
    assert RUN_END_PROBLEM_FRAGMENT in capsys.readouterr().out


def test_rescatar_neither_waits_a_grace_nor_writes_the_end(project):
    write_result_file(project)
    runner = LaunchRunner(pids_polls=1)
    ticker = FakeTime()

    code = rescue_main(project, runner, time_source=ticker)

    assert code == 0
    assert not runner.has(is_run_end)
    assert launch.VIEWER_GRACE_S not in ticker.sleeps
    assert runner.has(is_stop) and runner.has(is_remove)


def test_an_unexpected_error_while_leaving_the_end_is_a_masked_problem_and_the_container_is_still_closed(
    tmp_path, project, capsys
):
    runner = LaunchRunner(crash_when=is_run_end)

    code = launch_main(tmp_path, project, runner)

    out = capsys.readouterr().out
    assert code == 0
    assert "RuntimeError: boom [masked]" in out
    assert CLAUDE_VALUE not in out
    assert runner.find(is_traces_cp) < runner.find(is_stop) < runner.find(is_remove)
