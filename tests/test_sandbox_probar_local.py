"""Tests of the local mode of ``launch.py probar`` (``sandbox/probar_local.py``).

The host repository is a real temporary git repo; the process borders (gh, install, spawn, HTTP
probe, port check, signals and the clock) are fakes, so no test starts a process or opens a port.
"""

import json
import signal
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

import board
import probar
import probar_local
import protect_secrets
from launch_support import git_in, project  # noqa: F401 - ``project`` is a fixture used by name

BRANCH = "feature/mi-app"
OTHER_BRANCH = "feature/otra"
APP_PORT = 8123
SPAWN_PID = 4242
START_TOKEN = "start-4242"
CONTRACT = {"install": "make deps", "command": "python app.py", "port": APP_PORT, "ready_path": "/salud"}
USAGE = 2
FAILED = 5
FORBIDDEN_VERBS = ("commit", "merge", "push", "stash", "reset", "clean", "restore", "checkout")
PR_NUMBER = "42"
LOG_LINE = "Traceback: boom"


class RecordingGit:
    """Real git that remembers every call."""

    def __init__(self) -> None:
        self.calls: List[List[str]] = []

    def __call__(self, root: str, args: List[str]) -> str:
        self.calls.append(list(args))
        return board.run_git(root, args)

    def verbs(self) -> List[str]:
        return [call[0] for call in self.calls]

    def has(self, verb: str) -> bool:
        return verb in self.verbs()


class World:
    """The fake borders of one test and what they saw."""

    def __init__(
        self,
        gh_output: Any = None,
        install_code: int = 0,
        ready_on: Optional[int] = 1,
        port_free: bool = True,
        token: Optional[str] = START_TOKEN,
    ) -> None:
        self.git = RecordingGit()
        self.gh_output = gh_output
        self.gh_calls: List[List[str]] = []
        self.install_code = install_code
        self.install_calls: List[Any] = []
        self.spawn_calls: List[Any] = []
        self.ready_on = ready_on
        self.probes: List[str] = []
        self.port_free = port_free
        self.port_checks: List[int] = []
        self.kills: List[Any] = []
        self.alive = False
        self.token = token
        self.sleeps: List[float] = []

    def run_gh(self, args: List[str], cwd: str) -> str:
        self.gh_calls.append(list(args))
        if isinstance(self.gh_output, Exception):
            raise self.gh_output
        return self.gh_output

    def run_install(self, script: str, cwd: str, log: Path) -> int:
        self.install_calls.append((script, cwd, log))
        return self.install_code

    def spawn(self, script: str, cwd: str, log: Path) -> int:
        self.spawn_calls.append((script, cwd, log))
        log.write_text(LOG_LINE + "\n", encoding="utf-8")
        self.alive = True
        return SPAWN_PID

    def http_ready(self, url: str) -> bool:
        self.probes.append(url)
        return self.ready_on is not None and len(self.probes) >= self.ready_on

    def port_is_free(self, port: int) -> bool:
        self.port_checks.append(port)
        return self.port_free

    def kill_group(self, pgid: int, sig: int) -> None:
        self.kills.append((pgid, sig))
        self.alive = False

    def group_alive(self, pgid: int) -> bool:
        return self.alive

    def read_start_token(self, pid: int) -> Optional[str]:
        return self.token

    def borders(self) -> probar_local.LocalBorders:
        return probar_local.LocalBorders(
            git=self.git,
            run_gh=self.run_gh,
            run_install=self.run_install,
            spawn=self.spawn,
            http_ready=self.http_ready,
            port_is_free=self.port_is_free,
            kill_group=self.kill_group,
            group_alive=self.group_alive,
            sleep=self.sleeps.append,
            read_start_token=self.read_start_token,
        )


def run_branch_of_none(target: str) -> Optional[str]:
    return None


def make_branch(project: Path, name: str = BRANCH, contract: Optional[Dict[str, Any]] = CONTRACT) -> None:
    git_in(project, "checkout", "-q", "-b", name)
    if contract is not None:
        folder = project / ".fabrica"
        folder.mkdir()
        (folder / "probar.json").write_text(json.dumps(contract), encoding="utf-8")
        git_in(project, "add", ".fabrica/probar.json")
    git_in(project, "commit", "-q", "--allow-empty", "-m", "branch")
    git_in(project, "checkout", "-q", "main")


def head_of(project: Path) -> str:
    return board.run_git(str(project), ["rev-parse", "--abbrev-ref", "HEAD"]).strip()


def state_of(project: Path) -> Dict[str, Any]:
    return json.loads((project / ".harness" / "probar" / "local.json").read_text(encoding="utf-8"))


def state_path(project: Path) -> Path:
    return project / ".harness" / "probar" / "local.json"


def run_local(project: Path, world: World, target: str = BRANCH, contract_path: Optional[Path] = None,
              run_branch_of: Any = run_branch_of_none) -> int:
    return probar_local.run_local(target, project, contract_path, world.borders(), run_branch_of)


def add_origin(project: Path, tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    git_in(tmp_path, "init", "-q", "--bare", str(origin))
    git_in(project, "remote", "add", "origin", str(origin))
    git_in(project, "push", "-q", "origin", "--all")
    return origin


def test_dirty_tracked_file_exits_2_without_touching_the_tree(project):
    make_branch(project)
    (project / "README.md").write_text("changed\n", encoding="utf-8")
    world = World(ready_on=1)

    code = run_local(project, world)

    assert code == USAGE
    for verb in ("fetch", "switch", "stash", "checkout", "restore"):
        assert not world.git.has(verb)
    assert head_of(project) == "main"
    assert (project / "README.md").read_text(encoding="utf-8") == "changed\n"
    assert world.spawn_calls == []


def test_dirty_tree_message_says_why(project, capsys):
    make_branch(project)
    (project / "README.md").write_text("changed\n", encoding="utf-8")

    run_local(project, World())

    assert probar_local.DIRTY_TREE_MESSAGE.split("{")[0] in capsys.readouterr().err


def test_untracked_files_do_not_make_the_tree_dirty(project):
    make_branch(project)
    (project / "notes.txt").write_text("x\n", encoding="utf-8")
    world = World()

    code = run_local(project, world)

    assert code == 0
    assert head_of(project) == BRANCH


def test_pr_number_is_resolved_with_gh(project):
    make_branch(project, "feature/x")
    world = World(gh_output=json.dumps({"headRefName": "feature/x"}))

    code = run_local(project, world, target=PR_NUMBER)

    assert code == 0
    assert world.gh_calls == [["pr", "view", PR_NUMBER, "--json", "headRefName"]]
    assert head_of(project) == "feature/x"


@pytest.mark.parametrize(
    "gh_output",
    [probar.ProbeError("gh failed"), json.dumps({"other": 1}), "not json", json.dumps(["x"])],
    ids=["gh-fails", "no-head-ref", "not-json", "not-object"],
)
def test_pr_that_cannot_be_resolved_exits_2_without_touching_the_tree(project, gh_output):
    make_branch(project)
    world = World(gh_output=gh_output)

    code = run_local(project, world, target=PR_NUMBER)

    assert code == USAGE
    assert not world.git.has("switch")
    assert head_of(project) == "main"


def test_existing_branch_is_fetched_and_switched_and_previous_is_saved(project, tmp_path):
    make_branch(project)
    add_origin(project, tmp_path)
    world = World()

    code = run_local(project, world)

    assert code == 0
    assert ["fetch", "origin", BRANCH] in world.git.calls
    assert ["switch", BRANCH] in world.git.calls
    assert head_of(project) == BRANCH
    assert state_of(project)["previous"] == "main"


def test_failed_fetch_falls_back_to_the_local_branch(project, tmp_path):
    make_branch(project)
    add_origin(project, tmp_path)
    git_in(project, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
    world = World()

    code = run_local(project, world)

    assert code == 0
    assert head_of(project) == BRANCH


def test_branch_only_in_origin_is_created_tracking_it(project, tmp_path):
    make_branch(project)
    add_origin(project, tmp_path)
    git_in(project, "branch", "-q", "-D", BRANCH)
    world = World()

    code = run_local(project, world)

    assert code == 0
    assert ["switch", "-c", BRANCH, "--track", f"origin/{BRANCH}"] in world.git.calls
    assert head_of(project) == BRANCH


def test_run_id_with_a_result_uses_the_branch_of_the_result(project):
    make_branch(project, OTHER_BRANCH)
    world = World()

    code = run_local(project, world, target="mi-app-20261205", run_branch_of=lambda target: OTHER_BRANCH)

    assert code == 0
    assert head_of(project) == OTHER_BRANCH


def test_branch_that_does_not_exist_exits_2_without_switch(project):
    world = World()

    code = run_local(project, world, target="feature/nope")

    assert code == USAGE
    assert not world.git.has("switch")
    assert head_of(project) == "main"


def test_invalid_branch_name_exits_2(project):
    world = World()

    code = run_local(project, world, target="--upload-pack=x")

    assert code == USAGE
    assert world.git.calls == []


def test_branch_without_contract_exits_2_without_switch(project):
    make_branch(project, contract=None)
    world = World()

    code = run_local(project, world)

    assert code == USAGE
    assert not world.git.has("switch")
    assert head_of(project) == "main"


@pytest.mark.parametrize(
    "contract",
    [{**CONTRACT, "port": 80}, {**CONTRACT, "ready_path": "salud"}],
    ids=["port-out-of-range", "ready-path-without-slash"],
)
def test_invalid_contract_exits_2_without_switch(project, contract):
    make_branch(project, contract=contract)
    world = World()

    code = run_local(project, world)

    assert code == USAGE
    assert not world.git.has("switch")


def test_contract_outside_the_probar_folder_exits_2(project, tmp_path):
    make_branch(project, contract=None)
    outside = tmp_path / "contract.json"
    outside.write_text(json.dumps(CONTRACT), encoding="utf-8")
    world = World()

    code = run_local(project, world, contract_path=outside)

    assert code == USAGE
    assert not world.git.has("switch")


def test_contract_inside_the_probar_folder_replaces_the_one_of_the_branch(project):
    make_branch(project, contract=None)
    folder = project / ".harness" / "probar"
    folder.mkdir(parents=True)
    contract = folder / "contrato.json"
    contract.write_text(json.dumps(CONTRACT), encoding="utf-8")
    world = World()

    code = run_local(project, world, contract_path=contract)

    assert code == 0
    assert head_of(project) == BRANCH


def test_happy_path_installs_spawns_records_state_and_prints_the_url(project, capsys):
    make_branch(project)
    world = World(ready_on=3)

    code = run_local(project, world)

    output = capsys.readouterr().out
    assert code == 0
    assert [call[0] for call in world.install_calls] == ["make deps"]
    assert [call[0] for call in world.spawn_calls] == ["python app.py"]
    assert world.spawn_calls[0][1] == str(project)
    assert world.probes == [f"http://127.0.0.1:{APP_PORT}/salud"] * 3
    assert len(world.sleeps) == 2
    state = state_of(project)
    assert state["branch"] == BRANCH
    assert state["previous"] == "main"
    assert state["pid"] == SPAWN_PID
    assert state["pgid"] == SPAWN_PID
    assert state["port"] == APP_PORT
    assert state["start"] == START_TOKEN
    assert Path(state["log"]).parent == project / ".harness" / "probar"
    assert f"http://127.0.0.1:{APP_PORT}/salud" in output
    assert probar_local.WARNING_LINE in output
    assert probar_local.TERMINATE_HINT_LINE in output


def test_contract_without_install_skips_it(project):
    make_branch(project, contract={"command": "python app.py", "port": APP_PORT})
    world = World()

    code = run_local(project, world)

    assert code == 0
    assert world.install_calls == []
    assert world.probes == [f"http://127.0.0.1:{APP_PORT}/"]


def test_failed_install_returns_to_the_previous_branch_and_exits_5(project):
    make_branch(project)
    world = World(install_code=1)

    code = run_local(project, world)

    assert code == FAILED
    assert world.spawn_calls == []
    assert head_of(project) == "main"
    assert not state_path(project).exists()


def test_app_that_never_answers_is_stopped_and_cleaned(project, capsys):
    make_branch(project)
    world = World(ready_on=None)

    code = run_local(project, world)

    captured = capsys.readouterr()
    assert code == FAILED
    assert len(world.probes) == probar_local.READY_ATTEMPTS
    assert world.kills[0] == (SPAWN_PID, signal.SIGTERM)
    assert head_of(project) == "main"
    assert not state_path(project).exists()
    assert LOG_LINE in captured.err


def test_busy_port_exits_2_without_switch_or_spawn(project):
    make_branch(project)
    world = World(port_free=False)

    code = run_local(project, world)

    assert code == USAGE
    assert world.port_checks == [APP_PORT]
    assert not world.git.has("switch")
    assert world.install_calls == [] and world.spawn_calls == []


def test_probe_in_progress_exits_2_without_starting_another(project, capsys):
    make_branch(project)
    state_path(project).parent.mkdir(parents=True)
    state_path(project).write_text("{}", encoding="utf-8")
    world = World()

    code = run_local(project, world)

    assert code == USAGE
    assert world.git.calls == []
    assert "--terminar" in capsys.readouterr().err


def terminate(project: Path, world: World) -> int:
    return probar_local.run_terminate(project, world.borders())


def test_terminate_kills_only_the_saved_group_and_returns_to_the_previous_branch(project):
    make_branch(project)
    world = World()
    run_local(project, world)

    code = terminate(project, world)

    assert code == 0
    assert world.kills == [(SPAWN_PID, signal.SIGTERM)]
    assert head_of(project) == "main"
    assert not state_path(project).exists()


def test_terminate_sends_sigkill_when_the_group_ignores_sigterm(project):
    make_branch(project)
    world = World()
    run_local(project, world)
    world.kill_group = lambda pgid, sig: world.kills.append((pgid, sig))
    stubborn = world.borders()

    code = probar_local.run_terminate(project, stubborn)

    assert code == 0
    assert world.kills[-1] == (SPAWN_PID, signal.SIGKILL)
    assert len(world.sleeps) >= probar_local.TERMINATE_ATTEMPTS


def test_terminate_with_a_different_fingerprint_kills_nothing(project, capsys):
    make_branch(project)
    world = World()
    run_local(project, world)
    world.token = "someone-else"

    code = terminate(project, world)

    assert code == 0
    assert world.kills == []
    assert head_of(project) == "main"
    assert not state_path(project).exists()
    assert "no se apagó" in capsys.readouterr().out


def test_terminate_with_a_dirty_tree_keeps_the_branch_and_exits_2(project, capsys):
    make_branch(project)
    world = World()
    run_local(project, world)
    (project / "README.md").write_text("changed\n", encoding="utf-8")

    code = terminate(project, world)

    assert code == USAGE
    assert world.kills == [(SPAWN_PID, signal.SIGTERM)]
    assert head_of(project) == BRANCH
    assert "main" in capsys.readouterr().err
    assert (project / "README.md").read_text(encoding="utf-8") == "changed\n"


def test_terminate_without_a_probe_says_so_and_exits_0(project, capsys):
    world = World()

    code = terminate(project, world)

    assert code == 0
    assert probar_local.NO_PROBE_LINE in capsys.readouterr().out
    assert world.git.calls == []


def test_terminate_with_unreadable_state_exits_2(project):
    state_path(project).parent.mkdir(parents=True)
    state_path(project).write_text("not json", encoding="utf-8")

    code = terminate(project, World())

    assert code == USAGE


def test_no_command_names_a_protected_file_or_changes_history(project, tmp_path):
    make_branch(project)
    add_origin(project, tmp_path)
    world = World(gh_output=json.dumps({"headRefName": BRANCH}))
    run_local(project, world, target=PR_NUMBER)
    terminate(project, world)

    commands = [["git", *call] for call in world.git.calls] + [["gh", *call] for call in world.gh_calls]

    assert commands
    for command in commands:
        assert protect_secrets.find_secret_in_command(" ".join(command)) is None
        assert command[1] not in FORBIDDEN_VERBS
    assert all(call[0] != "gh" or call[1] == "pr" for call in commands)


# ---------------------------------------------------------------- probe_branch


def write_probe_state(project: Path, branch: str = BRANCH) -> None:
    probar_local.write_state(
        project,
        {
            "branch": branch, "previous": "main", "detached": False, "pid": SPAWN_PID, "pgid": SPAWN_PID,
            "start": START_TOKEN, "port": APP_PORT, "log": "local.log", "url": "http://127.0.0.1:8123",
        },
    )


def test_probe_branch_gives_the_branch_of_the_probe_in_progress(project):
    write_probe_state(project)

    assert probar_local.probe_branch(project) == BRANCH


def test_probe_branch_is_none_without_a_probe_in_progress(project):
    assert probar_local.probe_branch(project) is None


def test_probe_branch_raises_local_error_when_the_state_is_unreadable(project):
    state_path(project).parent.mkdir(parents=True)
    state_path(project).write_text("{no es json", encoding="utf-8")

    with pytest.raises(probar_local.LocalError):
        probar_local.probe_branch(project)
