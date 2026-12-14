"""Tests of ``launch.py probar`` and ``detener`` (``sandbox/probar.py``): Docker, HTTP and the clock are simulated.

The host repository is a real temporary git repo whose branch carries ``.fabrica/probar.json``.
"""

import json
from datetime import datetime
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import pytest

import board
import experiments
import launch
import probar
from launch_support import (  # noqa: F401 - ``project`` is a fixture used by name
    git_in,
    is_remove,
    is_stop,
    project,
)
from sandbox_support import (
    CLAUDE_TOKEN,
    CLAUDE_VALUE,
    ENVIRON,
    FIXED_NOW,
    GITHUB_TOKEN,
    GITHUB_VALUE,
    is_clone,
    is_exec,
    is_firewall,
    is_run,
)

BRANCH = "feature/mi-app"
HOST_PORT = 40000
APP_PORT = 8000
CONTRACT = {
    "install": "pip install -r requirements.txt",
    "command": "python app.py",
    "port": APP_PORT,
    "ready_path": "/salud",
}
RUN_ID = "mi-app-20261205-103015"
LOG_LINE = "Traceback: boom"
FAILED = 5
USAGE = 2
FACTORY_ALIASES = ("FABRICA_CLAUDE_TOKEN", "FABRICA_GH_TOKEN")
TOKEN_NAMES = (CLAUDE_TOKEN, GITHUB_TOKEN, *FACTORY_ALIASES)
TOKEN_VALUES = (CLAUDE_VALUE, GITHUB_VALUE)


class ProbeRunner:
    """Records every process call; one predicate can make a call fail and ``tail`` answers a log."""

    def __init__(self, fail_when: Any = None, log_text: str = "") -> None:
        self.argument_lists: List[List[str]] = []
        self.environments: List[Dict[str, str]] = []
        self.fail_when = fail_when
        self.log_text = log_text

    def __call__(self, args, stdin, timeout, env):
        arguments = list(args)
        self.argument_lists.append(arguments)
        self.environments.append(dict(env))
        if self.fail_when is not None and self.fail_when(arguments):
            return experiments.CommandOutput(FAILED, "", "simulated failure")
        if "tail" in arguments:
            return experiments.CommandOutput(0, self.log_text, "")
        return experiments.CommandOutput(0, "", "")


class Fetch:
    """Plays the app: answers ``status`` every time and remembers the URLs."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.urls: List[str] = []

    def __call__(self, url, host_header=None):
        self.urls.append(url)
        return experiments.HttpResponse(self.status, "")


def plugin_git(root: str, args: List[str]) -> str:
    """Real git for the project; the plugin folder answers like a repo root."""
    if root == str(experiments.FACTORY_ROOT):
        return root + "\n"
    return board.run_git(root, args)


def make_branch(project, contract: Optional[str], branch: str = BRANCH) -> None:
    """Create ``branch`` with ``contract`` as ``.fabrica/probar.json`` (no file if ``None``)."""
    git_in(project, "checkout", "-q", "-b", branch)
    if contract is not None:
        folder = project / ".fabrica"
        folder.mkdir()
        (folder / "probar.json").write_text(contract, encoding="utf-8")
        git_in(project, "add", ".fabrica/probar.json")
    git_in(project, "commit", "-q", "--allow-empty", "-m", "branch")
    git_in(project, "checkout", "-q", "main")


def make_valid_branch(project, **overrides: Any) -> None:
    contract = {**CONTRACT, **overrides}
    make_branch(project, json.dumps({key: value for key, value in contract.items() if value is not None}))


def run_probar(
    project, runner, target: str = BRANCH, fetch: Optional[Fetch] = None, sleeps=None, extra: Sequence[str] = ()
) -> int:
    return launch.main(
        ["probar", target, "--aislado", "--repo", str(project), *extra],
        runner=runner,
        environ=ENVIRON,
        now=lambda: FIXED_NOW,
        git=plugin_git,
        fetch=Fetch() if fetch is None else fetch,
        sleep=(sleeps if sleeps is not None else []).append,
        pick_port=lambda: HOST_PORT,
    )


def user_of(args: List[str]) -> Optional[str]:
    return args[args.index("-u") + 1] if "-u" in args else None


def shell_steps(runner: ProbeRunner) -> List[List[str]]:
    return [args for args in runner.argument_lists if is_exec(args) and "sh" in args and "-c" in args]


def test_a_valid_contract_starts_the_container_and_prints_its_id_and_url(project, capsys):
    make_valid_branch(project)
    runner, fetch = ProbeRunner(), Fetch()

    code = run_probar(project, runner, fetch=fetch)

    out = capsys.readouterr().out
    assert code == 0
    assert f"http://127.0.0.1:{HOST_PORT}" in out
    assert probar.PROBE_CONTAINER_PREFIX in out
    assert fetch.urls == [f"http://127.0.0.1:{HOST_PORT}/salud"]


def test_a_valid_contract_runs_docker_run_firewall_clone_install_and_command_in_order(project):
    make_valid_branch(project)
    runner = ProbeRunner()

    run_probar(project, runner)

    calls = runner.argument_lists
    run_call = next(args for args in calls if is_run(args))
    firewall = next(args for args in calls if is_firewall(args))
    clone = next(args for args in calls if is_clone(args))
    install, command = shell_steps(runner)
    assert run_call[-1] == "fabrica-sandbox"
    assert f"127.0.0.1:{HOST_PORT}:{APP_PORT}" in run_call
    assert clone[clone.index("clone") + 1 :][:2] == ["--branch", BRANCH]
    assert user_of(clone) == "factory"
    assert user_of(install) == user_of(command) == "factory"
    assert CONTRACT["install"] in install[-1]
    assert CONTRACT["command"] in command[-1]
    assert "-d" in command
    order = [calls.index(step) for step in (run_call, firewall, clone, install, command)]
    assert order == sorted(order)


def test_a_run_id_is_resolved_to_the_branch_of_its_result(project):
    make_valid_branch(project)
    run_folder = project / ".harness" / "corridas" / RUN_ID
    run_folder.mkdir(parents=True)
    (run_folder / "resultado.json").write_text(json.dumps({"job_id": "mi-app", "branch": BRANCH}), encoding="utf-8")
    runner = ProbeRunner()

    code = run_probar(project, runner, target=RUN_ID)

    clone = next(args for args in runner.argument_lists if is_clone(args))
    assert code == 0
    assert BRANCH in clone


def test_a_run_id_without_result_exits_2_without_docker(project, capsys):
    runner = ProbeRunner()

    code = run_probar(project, runner, target=RUN_ID)

    assert code == USAGE
    assert runner.argument_lists == []
    assert RUN_ID in capsys.readouterr().err


def test_a_branch_that_does_not_exist_exits_2_without_docker(project, capsys):
    runner = ProbeRunner()

    code = run_probar(project, runner, target="feature/nada")

    assert code == USAGE
    assert runner.argument_lists == []
    assert "no existe" in capsys.readouterr().err


def test_a_branch_without_the_contract_exits_2_naming_the_file_without_docker(project, capsys):
    make_branch(project, None)
    runner = ProbeRunner()

    code = run_probar(project, runner)

    assert code == USAGE
    assert runner.argument_lists == []
    assert probar.CONTRACT_PATH in capsys.readouterr().err


@pytest.mark.parametrize(
    "contract, field",
    [
        ({"install": "make", "port": APP_PORT}, "command"),
        ({"command": "python app.py"}, "port"),
        ({"command": "python app.py", "port": 80}, "port"),
        ({"command": "python app.py", "port": APP_PORT, "extra": 1}, "extra"),
        ({"command": "python app.py", "port": APP_PORT, "ready_path": "salud"}, "ready_path"),
        ({"command": "", "port": APP_PORT}, "command"),
    ],
)
def test_an_invalid_contract_exits_2_naming_the_failing_field_without_docker(project, capsys, contract, field):
    make_branch(project, json.dumps(contract))
    runner = ProbeRunner()

    code = run_probar(project, runner)

    assert code == USAGE
    assert runner.argument_lists == []
    assert field in capsys.readouterr().err


def test_a_broken_json_contract_exits_2_naming_the_file_without_docker(project, capsys):
    make_branch(project, "{not json")
    runner = ProbeRunner()

    code = run_probar(project, runner)

    assert code == USAGE
    assert runner.argument_lists == []
    assert probar.CONTRACT_PATH in capsys.readouterr().err


def test_a_contract_without_install_and_ready_path_skips_the_install_and_polls_the_root(project):
    make_valid_branch(project, install=None, ready_path=None)
    runner, fetch = ProbeRunner(), Fetch()

    code = run_probar(project, runner, fetch=fetch)

    steps = shell_steps(runner)
    assert code == 0
    assert len(steps) == 1
    assert CONTRACT["command"] in steps[0][-1]
    assert fetch.urls == [f"http://127.0.0.1:{HOST_PORT}/"]


def test_no_docker_call_names_or_carries_a_token(project):
    make_valid_branch(project)
    runner = ProbeRunner()

    run_probar(project, runner)

    assert runner.argument_lists
    for args, environment in zip(runner.argument_lists, runner.environments):
        text = " ".join(args)
        assert not any(name in text for name in TOKEN_NAMES)
        assert not any(value in text for value in TOKEN_VALUES)
        assert not any(name in environment for name in TOKEN_NAMES)


def test_a_probe_that_never_answers_exits_5_shows_the_app_log_and_removes_the_container(project, capsys):
    make_valid_branch(project)
    runner = ProbeRunner(log_text=LOG_LINE)
    fetch, sleeps = Fetch(status=0), []

    code = run_probar(project, runner, fetch=fetch, sleeps=sleeps)

    captured = capsys.readouterr()
    calls = runner.argument_lists
    assert code == FAILED
    assert len(fetch.urls) == probar.READY_ATTEMPTS
    assert len(sleeps) == probar.READY_ATTEMPTS - 1
    assert LOG_LINE in captured.out + captured.err
    assert any(is_stop(args) for args in calls)
    assert any(is_remove(args) for args in calls)


@pytest.mark.parametrize("failing", [is_run, is_firewall, is_clone])
def test_a_failed_preparation_step_exits_5_and_removes_the_container(project, capsys, failing):
    make_valid_branch(project)
    runner = ProbeRunner(fail_when=failing)

    code = run_probar(project, runner)

    calls = runner.argument_lists
    assert code == FAILED
    assert capsys.readouterr().err != ""
    assert any(is_stop(args) for args in calls)
    assert any(is_remove(args) for args in calls)


def test_detener_stops_and_removes_the_probe_container(project):
    name = probar.PROBE_CONTAINER_PREFIX + "mi-app-20261205-103015"
    runner = ProbeRunner()

    code = launch.main(["detener", name, "--repo", str(project)], runner=runner, environ=ENVIRON)

    assert code == 0
    assert runner.argument_lists == [["docker", "stop", name], ["docker", "rm", name]]


@pytest.mark.parametrize(
    "name",
    ["fabrica-mi-app-20261205-103015", "otro-contenedor", "fabrica-probar-a b", "fabrica-probar-../x", "fabrica-probar-"],
)
def test_detener_rejects_any_name_that_is_not_a_probe_container_without_docker(project, capsys, name):
    runner = ProbeRunner()

    code = launch.main(["detener", name, "--repo", str(project)], runner=runner, environ=ENVIRON)

    assert code == USAGE
    assert runner.argument_lists == []
    assert capsys.readouterr().err != ""


LOCAL_CONTRACT = {"install": "make deps", "command": "node server.js", "port": 3000}
LOCAL_DIR_PARTS = (".harness", "probar")


def write_local_contract(project, text: str, name: str = "x.json", parts=LOCAL_DIR_PARTS) -> Path:
    folder = Path(project).joinpath(*parts)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def test_a_local_contract_starts_a_branch_that_has_no_contract(project):
    make_branch(project, None)
    path = write_local_contract(project, json.dumps(LOCAL_CONTRACT))
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", str(path)])

    run_call = next(args for args in runner.argument_lists if is_run(args))
    install, command = shell_steps(runner)
    assert code == 0
    assert f"127.0.0.1:{HOST_PORT}:3000" in run_call
    assert LOCAL_CONTRACT["install"] in install[-1]
    assert LOCAL_CONTRACT["command"] in command[-1]


def test_a_local_contract_wins_over_the_contract_of_the_branch(project):
    make_valid_branch(project)
    path = write_local_contract(project, json.dumps(LOCAL_CONTRACT))
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", str(path)])

    command = shell_steps(runner)[-1]
    assert code == 0
    assert LOCAL_CONTRACT["command"] in command[-1]
    assert CONTRACT["command"] not in command[-1]


def test_a_relative_local_contract_is_resolved_against_the_current_directory(project, monkeypatch):
    make_branch(project, None)
    write_local_contract(project, json.dumps(LOCAL_CONTRACT))
    monkeypatch.chdir(project)
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", ".harness/probar/x.json"])

    assert code == 0
    assert any(is_run(args) for args in runner.argument_lists)


def test_a_local_contract_outside_the_folder_exits_2_naming_the_folder_without_docker(project, capsys):
    make_valid_branch(project)
    path = project / "x.json"
    path.write_text(json.dumps(LOCAL_CONTRACT), encoding="utf-8")
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", str(path)])

    assert code == USAGE
    assert runner.argument_lists == []
    assert ".harness/probar/" in capsys.readouterr().err


def test_a_local_contract_that_leaves_the_folder_with_dots_exits_2_without_docker(project, capsys):
    make_valid_branch(project)
    write_local_contract(project, json.dumps(LOCAL_CONTRACT), name="ok.json", parts=())
    escaping = project / ".harness" / "probar" / ".." / "ok.json"
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", str(escaping)])

    assert code == USAGE
    assert runner.argument_lists == []
    assert ".harness/probar/" in capsys.readouterr().err


def test_a_symbolic_link_inside_the_folder_exits_2_naming_the_link_without_docker(project, capsys):
    make_valid_branch(project)
    target = project / "outside.json"
    target.write_text(json.dumps(LOCAL_CONTRACT), encoding="utf-8")
    folder = project / ".harness" / "probar"
    folder.mkdir(parents=True)
    link = folder / "link.json"
    os.symlink(target, link)
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", str(link)])

    assert code == USAGE
    assert runner.argument_lists == []
    assert str(link) in capsys.readouterr().err


def test_a_directory_as_local_contract_exits_2_without_docker(project, capsys):
    make_valid_branch(project)
    folder = project / ".harness" / "probar" / "sub.json"
    folder.mkdir(parents=True)
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", str(folder)])

    assert code == USAGE
    assert runner.argument_lists == []
    assert str(folder) in capsys.readouterr().err


def test_a_missing_local_contract_exits_2_without_docker(project, capsys):
    make_valid_branch(project)
    missing = project / ".harness" / "probar" / "nada.json"
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", str(missing)])

    assert code == USAGE
    assert runner.argument_lists == []
    assert str(missing) in capsys.readouterr().err


def test_a_broken_local_contract_exits_2_naming_the_path_without_docker(project, capsys):
    make_valid_branch(project)
    path = write_local_contract(project, "{not json")
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", str(path)])

    assert code == USAGE
    assert runner.argument_lists == []
    assert str(path) in capsys.readouterr().err


@pytest.mark.parametrize(
    "contract, field",
    [
        ({"command": "python app.py"}, "port"),
        ({"command": "python app.py", "port": APP_PORT, "extra": 1}, "extra"),
        ({"command": "python app.py", "port": APP_PORT, "ready_path": "salud"}, "ready_path"),
    ],
)
def test_an_invalid_local_contract_exits_2_naming_the_failing_field_without_docker(project, capsys, contract, field):
    make_valid_branch(project)
    path = write_local_contract(project, json.dumps(contract))
    runner = ProbeRunner()

    code = run_probar(project, runner, extra=["--contract", str(path)])

    assert code == USAGE
    assert runner.argument_lists == []
    assert field in capsys.readouterr().err


def test_branch_slug_replaces_invalid_characters_with_one_separator_and_trims_the_ends():
    slug = probar.branch_slug("feature/mi app:x")

    assert slug == "feature-mi-app-x"


def test_branch_slug_is_cut_to_the_maximum_length():
    slug = probar.branch_slug("a" * (probar.ID_SLUG_MAX_LENGTH + 20))

    assert slug == "a" * probar.ID_SLUG_MAX_LENGTH


def test_probe_id_uses_the_branch_slug():
    now = datetime(2026, 12, 14, 10, 30, 0)

    name = probar.probe_id("feature/x", now)

    assert probar.branch_slug("feature/x") in name
