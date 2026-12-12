"""Helpers shared by the launcher tests: a fake process border that also plays ``run.py``, ``stop.py`` and git.

Docker, Claude and the host bundle steps are simulated. The host repository is a real temporary
git repo (the pre-checks use real git); only the bundle verification and the ``fetch`` go through
a fake git, so no test needs a real bundle here.
"""

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import pytest

import board
import experiments
import factory_experiments
import launch
from sandbox_support import (
    CLAUDE_VALUE,
    ENVIRON,
    FIXED_NOW,
    VIEWER_PORT,
    Call,
    FakeHttp,
    FakeRunner,
    is_exec,
    is_run,
    seed_factory_events,
)

JOB_ID = "humo-directo"
BRANCH = "feature/humo-directo"
RUN_ID = "humo-directo-20261205-103015"
CONTAINER = f"fabrica-{RUN_ID}"
RUN_SCRIPT = "/factory/coordinator/run.py"
REPORT = "Resultado: aceptada\nRama: feature/humo-directo"
BUNDLE_BYTES = b"bundle-bytes"
LATER_NOW = datetime(2026, 12, 5, 10, 30, 16)
PLUGIN_SHA = "a" * 40
STOP_SCRIPT = "/factory/coordinator/stop.py"
PIDS_FILE = f"/workspace/repo/.harness/trabajos/{JOB_ID}/pids.json"
STOP_NOT_RUNNING_CODE = 3
PIDS_PRESENT_CODE = 0
PIDS_GONE_CODE = 1
MAX_CLOCK_CALLS = 1000
OTHER_REQUEST_SLUG = "otro-pedido"
SPAWN_PID = 4242
LAUNCHER_START = "start-token-1"
ALIAS_VALUE = "centinela-alias-123"
GITHUB_ALIAS_VALUE = "centinela-gh-456"


def is_run_script(args: List[str]) -> bool:
    return is_exec(args) and RUN_SCRIPT in args


def is_identity(args: List[str]) -> bool:
    return is_exec(args) and "user.name" in args


def is_tee(args: List[str]) -> bool:
    return is_exec(args) and "tee" in args


def is_branch_check(args: List[str]) -> bool:
    return is_exec(args) and "rev-parse" in args


def is_bundle_create(args: List[str]) -> bool:
    return is_exec(args) and "bundle" in args and "create" in args


def is_cp(args: List[str]) -> bool:
    return args[:2] == ["docker", "cp"]


def is_bundle_cp(args: List[str]) -> bool:
    return is_cp(args) and args[2].endswith("rama.bundle")


def is_traces_cp(args: List[str]) -> bool:
    return is_cp(args) and args[2].endswith("traces.db")


def is_bundle_verify(args: List[str]) -> bool:
    return args[:3] == ["git", "bundle", "verify"]


def is_host_fetch(args: List[str]) -> bool:
    return args[:1] == ["git"] and "fetch" in args


def is_plugin_sha(args: List[str]) -> bool:
    return args[:2] == ["git", "-C"] and args[2] == str(experiments.FACTORY_ROOT) and args[-2:] == ["rev-parse", "HEAD"]


def is_cleanup(args: List[str]) -> bool:
    return is_exec(args) and "rm" in args and "-f" in args


def is_stop(args: List[str]) -> bool:
    return args[:2] == ["docker", "stop"]


def is_remove(args: List[str]) -> bool:
    return args[:2] == ["docker", "rm"]


def is_stop_script(args: List[str]) -> bool:
    return is_exec(args) and STOP_SCRIPT in args


def is_pids_probe(args: List[str]) -> bool:
    return is_exec(args) and args[-3:] == ["test", "-e", PIDS_FILE]


def is_image_inspect(args: List[str]) -> bool:
    return args[:3] == ["docker", "image", "inspect"]


def is_container_inspect(args: List[str]) -> bool:
    return args[:3] == ["docker", "container", "inspect"]


def is_container_start(args: List[str]) -> bool:
    return args[:2] == ["docker", "start"]


class FakeTime:
    """A clock that only moves when the code sleeps, so no test waits for real."""

    def __init__(self, interrupt_on_sleep: bool = False) -> None:
        self.seconds = 0.0
        self.clock_calls = 0
        self.sleeps: List[float] = []
        self.interrupt_on_sleep = interrupt_on_sleep

    def clock(self) -> float:
        self.clock_calls += 1
        assert self.clock_calls <= MAX_CLOCK_CALLS, "a wait loop does not advance the fake clock"
        return self.seconds

    def sleep(self, seconds: float) -> None:
        if self.interrupt_on_sleep:
            raise KeyboardInterrupt
        self.sleeps.append(seconds)
        self.seconds += seconds


class LaunchRunner(FakeRunner):
    """A fake process border that also answers the run of ``run.py`` and the branch of the clone."""

    def __init__(
        self,
        run_code: int = 0,
        run_stdout: str = REPORT,
        branch_exists: bool = True,
        interrupt: bool = False,
        on_container_run: Optional[Callable[[], None]] = None,
        raises: Optional[BaseException] = None,
        stop_code: int = 0,
        pids_polls: Optional[int] = 0,
        image_code: int = 0,
        container_status: Optional[str] = "running",
        inspect_code: int = 0,
        interrupt_when: Optional[Callable[[List[str]], bool]] = None,
        crash_when: Optional[Callable[[List[str]], bool]] = None,
        **overrides: Any,
    ) -> None:
        def seed(conn: Any) -> None:
            seed_factory_events(conn, JOB_ID)

        overrides.setdefault("traces_seed", seed)
        super().__init__(**overrides)
        self.run_code = run_code
        self.run_stdout = run_stdout
        self.branch_exists = branch_exists
        self.interrupt = interrupt
        self.on_container_run = on_container_run
        self.raises = raises
        self.stop_code = stop_code
        self.pids_polls = pids_polls
        self.image_code = image_code
        self.container_status = container_status
        self.inspect_code = inspect_code
        self.interrupt_when = interrupt_when
        self.crash_when = crash_when

    def copy_traces(self, destination: Path) -> None:
        """Bring a bundle for ``rama.bundle`` and the seeded traces for anything else."""
        if destination.name.endswith("rama.bundle"):
            destination.write_bytes(BUNDLE_BYTES)
        else:
            super().copy_traces(destination)

    def answer_other(self, arguments: List[str]) -> experiments.CommandOutput:
        """Answer the coordinator run and the branch check; leave the rest to the base class."""
        if self.interrupt_when is not None and self.interrupt_when(arguments):
            raise KeyboardInterrupt
        if self.crash_when is not None and self.crash_when(arguments):
            raise RuntimeError(f"boom {CLAUDE_VALUE}")
        if is_run(arguments) and self.on_container_run is not None:
            self.on_container_run()
        if is_image_inspect(arguments):
            return experiments.CommandOutput(self.image_code, "sha256:abc\n" if not self.image_code else "", "")
        if is_container_inspect(arguments):
            if self.inspect_code:
                return experiments.CommandOutput(self.inspect_code, "", "docker: command not found")
            if self.container_status is None:
                return experiments.CommandOutput(1, "", "No such container")
            return experiments.CommandOutput(0, f"{self.container_status}\n", "")
        if is_stop_script(arguments):
            return experiments.CommandOutput(self.stop_code, "", "")
        if is_pids_probe(arguments):
            if self.pids_polls is None or self.pids_polls > 0:
                self.pids_polls = None if self.pids_polls is None else self.pids_polls - 1
                return experiments.CommandOutput(PIDS_PRESENT_CODE, "", "")
            return experiments.CommandOutput(PIDS_GONE_CODE, "", "")
        if is_run_script(arguments):
            if self.interrupt:
                raise KeyboardInterrupt
            if self.raises is not None:
                raise self.raises
            return experiments.CommandOutput(self.run_code, self.run_stdout, "")
        if is_branch_check(arguments):
            return experiments.CommandOutput(0 if self.branch_exists else 1, "", "")
        return super().answer_other(arguments)


class FakeGit:
    """Records the bundle verification and the fetch in the runner log; real git for the rest.

    The folder of the factory answers like a repo root (``--show-toplevel``) unless ``not_a_repo``
    is set (the plugin installed from a marketplace); its ``HEAD`` is the fixed ``PLUGIN_SHA``.
    """

    def __init__(
        self,
        runner: FakeRunner,
        fail_on: Optional[str] = None,
        plugin_fails: bool = False,
        not_a_repo: bool = False,
    ) -> None:
        self.runner = runner
        self.fail_on = fail_on
        self.plugin_fails = plugin_fails
        self.not_a_repo = not_a_repo

    def __call__(self, root: str, args: List[str]) -> str:
        if root == str(experiments.FACTORY_ROOT):
            self.runner.calls.append(Call(["git", "-C", root, *args], None, None, {}))
            if self.not_a_repo or (self.plugin_fails and "HEAD" in args):
                raise board.BoardError("simulated git failure")
            if "--show-toplevel" in args:
                return root + "\n"
            return PLUGIN_SHA + "\n"
        if "bundle" not in args and "fetch" not in args:
            return board.run_git(root, args)
        self.runner.calls.append(Call(["git", *args], None, None, {}))
        if self.fail_on in args:
            raise board.BoardError("simulated git failure")
        return ""


def git_in(path: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A real host repo with one commit."""
    root = tmp_path / "project"
    root.mkdir()
    git_in(root, "init", "-q", "-b", "main")
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    git_in(root, "add", "README.md")
    git_in(root, "commit", "-q", "-m", "first")
    return root


def write_request(tmp_path: Path, data: Optional[Dict[str, Any]] = None) -> Path:
    path = tmp_path / "pedido.json"
    path.write_text(json.dumps(factory_experiments.DIRECT_REQUEST if data is None else data), encoding="utf-8")
    return path


class FakeSpawn:
    """Stands for the start of the detached process: records the command and what it got as log."""

    def __init__(self, pid: int = SPAWN_PID, raises: Optional[BaseException] = None) -> None:
        self.pid = pid
        self.raises = raises
        self.commands: List[List[str]] = []
        self.log_names: List[str] = []
        self.log_existed: List[bool] = []

    def __call__(self, command: List[str], log: Any) -> int:
        self.commands.append(list(command))
        self.log_names.append(log.name)
        self.log_existed.append(os.path.lexists(log.name))
        if self.raises is not None:
            raise self.raises
        return self.pid


def launch_main(
    tmp_path: Path,
    project: Path,
    runner: FakeRunner,
    data: Optional[Dict[str, Any]] = None,
    environ: Optional[Dict[str, str]] = None,
    git: Optional[Callable[[str, List[str]], str]] = None,
    now: datetime = FIXED_NOW,
    extra: Sequence[str] = (),
    http: Optional[FakeHttp] = None,
    time_source: Optional[FakeTime] = None,
    port: int = VIEWER_PORT,
    spawn: Optional[Callable[[List[str], Any], int]] = None,
    start_token: Optional[Callable[[int], Optional[str]]] = None,
    request_path: Optional[Path] = None,
) -> int:
    if request_path is None:
        request_path = write_request(tmp_path, data)
    ticker = FakeTime() if time_source is None else time_source
    optional: Dict[str, Any] = {}
    if spawn is not None:
        optional["spawn"] = spawn
    if start_token is not None:
        optional["read_start_token"] = start_token
    return launch.main(
        ["--repo", str(project), "--request", str(request_path), *extra],
        runner=runner,
        environ=ENVIRON if environ is None else environ,
        now=lambda: now,
        clock=ticker.clock,
        git=FakeGit(runner) if git is None else git,
        fetch=FakeHttp(port) if http is None else http,
        sleep=ticker.sleep,
        pick_port=lambda: port,
        **optional,
    )


def status_main(
    project: Path,
    runner: FakeRunner,
    run_id: str = RUN_ID,
    start_token: Optional[Callable[[int], Optional[str]]] = None,
    extra: Sequence[str] = (),
) -> int:
    """Run ``launch.py estado <run_id>``; the process border is only there to prove it is never used."""
    optional: Dict[str, Any] = {}
    if start_token is not None:
        optional["read_start_token"] = start_token
    return launch.main(["estado", run_id, "--repo", str(project), *extra], runner=runner, **optional)


def rescue_main(
    project: Path,
    runner: FakeRunner,
    run_id: str = RUN_ID,
    environ: Optional[Dict[str, str]] = None,
    git: Optional[Callable[[str, List[str]], str]] = None,
    time_source: Optional[FakeTime] = None,
    extra: Sequence[str] = (),
) -> int:
    ticker = FakeTime() if time_source is None else time_source
    return launch.main(
        ["rescatar", run_id, "--repo", str(project), *extra],
        runner=runner,
        environ={key: value for key, value in ENVIRON.items() if key != "CLAUDE_CODE_OAUTH_TOKEN"}
        if environ is None
        else environ,
        clock=ticker.clock,
        git=FakeGit(runner) if git is None else git,
        sleep=ticker.sleep,
    )


def alias_environ(standard: Optional[str] = None) -> Dict[str, str]:
    """Return the test environment with only the Claude token alias (and the standard token if given)."""
    environ = {key: value for key, value in ENVIRON.items() if key != experiments.CLAUDE_TOKEN_NAME}
    environ[experiments.CLAUDE_TOKEN_ALIAS_NAME] = ALIAS_VALUE
    if standard is not None:
        environ[experiments.CLAUDE_TOKEN_NAME] = standard
    return environ


def github_alias_environ(standard: Optional[str] = None) -> Dict[str, str]:
    """Return the test environment with only the GitHub token alias (and the standard token if given)."""
    environ = {key: value for key, value in ENVIRON.items() if key != experiments.GITHUB_TOKEN_NAME}
    environ[experiments.GITHUB_TOKEN_ALIAS_NAME] = GITHUB_ALIAS_VALUE
    if standard is not None:
        environ[experiments.GITHUB_TOKEN_NAME] = standard
    return environ


def run_folder(project: Path) -> Path:
    return project / ".harness" / "corridas" / RUN_ID


def result_json(project: Path) -> Dict[str, Any]:
    return json.loads((run_folder(project) / "resultado.json").read_text(encoding="utf-8"))


def assert_in_order(runner: FakeRunner, predicates: Sequence[Callable[[List[str]], bool]]) -> None:
    position = 0
    for predicate in predicates:
        position = runner.find(predicate, position) + 1
