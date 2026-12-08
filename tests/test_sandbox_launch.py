"""Tests of the launcher (``sandbox/launch.py``): Docker, Claude and the host bundle steps are simulated.

The host repository is a real temporary git repo (the pre-checks use real git); only the bundle
verification and the ``fetch`` go through a fake git, so no test needs a real bundle here.
"""

import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import pytest

import board
import experiments
import factory_experiments
import launch
import sandbox_config
from sandbox_support import (
    CLAUDE_TOKEN,
    CLAUDE_VALUE,
    ENVIRON,
    FIXED_NOW,
    GITHUB_TOKEN,
    GITHUB_VALUE,
    Call,
    FakeRunner,
    is_archive,
    is_backup,
    is_clone,
    is_exec,
    is_firewall,
    is_mkdir,
    is_run,
    is_tar,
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
OTHER_REQUEST_SLUG = "otro-pedido"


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
    return args[:2] == ["git", "-C"] and args[2] == str(experiments.FACTORY_ROOT) and "rev-parse" in args


def is_cleanup(args: List[str]) -> bool:
    return is_exec(args) and "rm" in args and "-f" in args


def is_stop(args: List[str]) -> bool:
    return args[:2] == ["docker", "stop"]


def is_remove(args: List[str]) -> bool:
    return args[:2] == ["docker", "rm"]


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

    def copy_traces(self, destination: Path) -> None:
        """Bring a bundle for ``rama.bundle`` and the seeded traces for anything else."""
        if destination.name.endswith("rama.bundle"):
            destination.write_bytes(BUNDLE_BYTES)
        else:
            super().copy_traces(destination)

    def answer_other(self, arguments: List[str]) -> experiments.CommandOutput:
        """Answer the coordinator run and the branch check; leave the rest to the base class."""
        if is_run(arguments) and self.on_container_run is not None:
            self.on_container_run()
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
    """Records the bundle verification and the fetch in the runner log; real git for the rest."""

    def __init__(self, runner: FakeRunner, fail_on: Optional[str] = None, plugin_fails: bool = False) -> None:
        self.runner = runner
        self.fail_on = fail_on
        self.plugin_fails = plugin_fails

    def __call__(self, root: str, args: List[str]) -> str:
        if root == str(experiments.FACTORY_ROOT):
            self.runner.calls.append(Call(["git", "-C", root, *args], None, None, {}))
            if self.plugin_fails:
                raise board.BoardError("simulated git failure")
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


def launch_main(
    tmp_path: Path,
    project: Path,
    runner: FakeRunner,
    data: Optional[Dict[str, Any]] = None,
    environ: Optional[Dict[str, str]] = None,
    git: Optional[Callable[[str, List[str]], str]] = None,
    now: datetime = FIXED_NOW,
    extra: Sequence[str] = (),
) -> int:
    request_path = write_request(tmp_path, data)
    return launch.main(
        ["--repo", str(project), "--request", str(request_path), *extra],
        runner=runner,
        environ=ENVIRON if environ is None else environ,
        now=lambda: now,
        clock=lambda: 0.0,
        git=FakeGit(runner) if git is None else git,
    )


def run_folder(project: Path) -> Path:
    return project / ".harness" / "corridas" / RUN_ID


def result_json(project: Path) -> Dict[str, Any]:
    return json.loads((run_folder(project) / "resultado.json").read_text(encoding="utf-8"))


def assert_in_order(runner: FakeRunner, predicates: Sequence[Callable[[List[str]], bool]]) -> None:
    position = 0
    for predicate in predicates:
        position = runner.find(predicate, position) + 1


def test_without_the_claude_token_it_exits_2_and_runs_nothing(tmp_path, project, capsys):
    runner = LaunchRunner()
    environ = {key: value for key, value in ENVIRON.items() if key != CLAUDE_TOKEN}

    code = launch_main(tmp_path, project, runner, environ=environ)

    assert code == launch.EXIT_USAGE
    assert CLAUDE_TOKEN in capsys.readouterr().err
    assert runner.calls == []


def test_an_invalid_request_exits_2_with_every_reason_and_touches_nothing(tmp_path, project, capsys):
    runner = LaunchRunner()
    data = {key: value for key, value in factory_experiments.DIRECT_REQUEST.items() if key != "acceptance"}

    code = launch_main(tmp_path, project, runner, data=data)

    assert code == launch.EXIT_USAGE
    assert "acceptance" in capsys.readouterr().err
    assert runner.calls == []
    assert not (project / ".harness").exists()


def test_a_folder_that_is_not_a_git_repo_exits_2_without_docker(tmp_path, capsys):
    runner = LaunchRunner()
    plain = tmp_path / "plain"
    plain.mkdir()

    code = launch_main(tmp_path, plain, runner)

    assert code == launch.EXIT_USAGE
    assert runner.calls == []
    assert capsys.readouterr().err


def test_a_repo_without_commits_exits_2_without_docker(tmp_path, capsys):
    runner = LaunchRunner()
    empty = tmp_path / "empty"
    empty.mkdir()
    git_in(empty, "init", "-q", "-b", "main")

    code = launch_main(tmp_path, empty, runner)

    assert code == launch.EXIT_USAGE
    assert runner.calls == []
    assert capsys.readouterr().err


def test_a_branch_that_already_exists_in_the_host_exits_2_naming_it(tmp_path, project, capsys):
    runner = LaunchRunner()
    git_in(project, "branch", BRANCH)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_USAGE
    assert BRANCH in capsys.readouterr().err
    assert runner.calls == []


def test_the_happy_path_runs_every_step_in_order(tmp_path, project):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner)

    assert code == 0
    assert any(f"--name {CONTAINER}" in " ".join(call.args) for call in runner.matching(is_run))
    assert_in_order(
        runner,
        [
            is_archive,
            is_tar,
            is_run,
            is_firewall,
            is_clone,
            is_mkdir,
            is_identity,
            is_tee,
            is_run_script,
            is_branch_check,
            is_bundle_create,
            is_bundle_cp,
            is_bundle_verify,
            is_host_fetch,
            is_cleanup,
            is_backup,
            is_traces_cp,
            is_stop,
            is_remove,
        ],
    )
    assert "--no-publish" in runner.matching(is_run_script)[0].args


def test_the_host_fetch_creates_the_branch_without_checkout_and_with_fsck(tmp_path, project):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner)

    fetch = runner.matching(is_host_fetch)[0].args
    assert "transfer.fsckObjects=true" in fetch
    assert f"refs/heads/{BRANCH}:refs/heads/{BRANCH}" in fetch
    assert str(run_folder(project) / "rama.bundle") in fetch


def test_the_happy_path_writes_the_result_and_prints_the_notice(tmp_path, project, capsys):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner)

    result = result_json(project)
    assert result["run_id"] == RUN_ID
    assert result["job_id"] == JOB_ID
    assert result["branch"] == BRANCH
    assert result["run_exit_code"] == 0
    assert result["exit_code"] == 0
    assert result["branch_fetched"] is True
    assert result["rescue"]["status"] == "ok"
    assert result["container_kept"] is False
    assert result["plugin_sha"] == PLUGIN_SHA
    traces = run_folder(project) / "traces.db"
    assert result["traces"] == str(traces) and traces.is_file()
    assert result["bundle"] == str(run_folder(project) / "rama.bundle")
    out = capsys.readouterr().out
    assert BRANCH in out and str(traces) in out and "resultado.json" in out
    assert not (run_folder(project) / "plugin-snapshot").exists()
    assert not (run_folder(project) / "plugin-snapshot.tar").exists()


def test_only_the_coordinator_run_carries_the_claude_token_and_no_output_leaks_it(tmp_path, project, capsys):
    runner = LaunchRunner(run_stdout=f"report with {CLAUDE_VALUE} inside")

    launch_main(tmp_path, project, runner)

    run = runner.matching(is_run_script)[0]
    assert run.forwarded == [CLAUDE_TOKEN]
    assert run.env[CLAUDE_TOKEN] == CLAUDE_VALUE
    for call in runner.calls:
        assert CLAUDE_VALUE not in " ".join(call.args) and GITHUB_VALUE not in " ".join(call.args)
        assert GITHUB_TOKEN not in call.env and GITHUB_TOKEN not in call.forwarded
        if call is not run:
            assert CLAUDE_TOKEN not in call.env and CLAUDE_TOKEN not in call.forwarded
    stored = (run_folder(project) / "resultado.json").read_text(encoding="utf-8")
    captured = capsys.readouterr()
    for text in (stored, captured.out, captured.err):
        assert CLAUDE_VALUE not in text and GITHUB_VALUE not in text
    assert "[masked]" in stored


def test_a_rejected_run_exits_1_and_still_brings_the_branch(tmp_path, project, capsys):
    runner = LaunchRunner(run_code=1)

    code = launch_main(tmp_path, project, runner)

    assert code == 1
    assert runner.has(is_host_fetch)
    assert "no aceptada" in capsys.readouterr().out


def test_a_usage_error_without_a_branch_in_the_clone_skips_the_bundle_and_closes(tmp_path, project):
    runner = LaunchRunner(run_code=2, branch_exists=False)

    code = launch_main(tmp_path, project, runner)

    assert code == 2
    assert not runner.has(is_bundle_create)
    assert runner.has(is_stop) and runner.has(is_remove)
    assert result_json(project)["branch_fetched"] is False


def test_a_host_timeout_still_brings_the_branch_and_rescues_and_exits_3(tmp_path, project):
    runner = LaunchRunner(raise_when=lambda args, stdin: RUN_SCRIPT in args)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_STOPPED
    assert runner.has(is_host_fetch) and runner.has(is_backup)
    assert result_json(project)["exit_code"] == launch.EXIT_STOPPED
    assert result_json(project)["run_exit_code"] is None


def test_a_keyboard_interrupt_still_brings_the_branch_and_rescues_and_exits_3(tmp_path, project):
    runner = LaunchRunner(interrupt=True)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_STOPPED
    assert runner.has(is_host_fetch) and runner.has(is_backup)


def test_a_failed_firewall_exits_5_without_running_or_rescuing(tmp_path, project, capsys):
    runner = LaunchRunner(fail_when=is_firewall)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_INFRA
    assert not runner.has(is_run_script) and not runner.has(is_backup)
    assert CONTAINER in capsys.readouterr().err


def test_a_failed_bundle_copy_keeps_the_container_and_says_how_to_recover(tmp_path, project, capsys):
    runner = LaunchRunner(fail_when=is_bundle_cp)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_INFRA
    assert runner.has(is_backup)
    assert not runner.has(is_stop) and not runner.has(is_remove)
    out = capsys.readouterr()
    assert CONTAINER in out.out + out.err and "git" in out.out + out.err
    assert result_json(project)["container_kept"] is True
    assert result_json(project)["branch_fetched"] is False


@pytest.mark.parametrize("failing_step", ["verify", "fetch"])
def test_a_failed_host_verification_or_fetch_keeps_the_container(tmp_path, project, failing_step):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, git=FakeGit(runner, fail_on=failing_step))

    assert code == launch.EXIT_INFRA
    assert runner.has(is_backup)
    assert not runner.has(is_stop) and not runner.has(is_remove)
    assert result_json(project)["branch_fetched"] is False


def test_a_failed_rescue_exits_5_keeps_the_container_and_the_snapshot(tmp_path, project):
    runner = LaunchRunner(fail_when=is_backup)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_INFRA
    result = result_json(project)
    assert result["rescue"]["status"] == "failed"
    assert result["container_kept"] is True
    assert result["traces"] is None
    assert (run_folder(project) / "plugin-snapshot").is_dir()


def test_the_run_id_has_the_job_id_and_the_start_time():
    assert launch.run_id_for(JOB_ID, FIXED_NOW) == RUN_ID
    assert launch.run_id_for(JOB_ID, LATER_NOW) != RUN_ID


def container_name(runner: FakeRunner) -> str:
    args = runner.matching(is_run)[0].args
    return args[args.index("--name") + 1]


def test_two_runs_of_the_same_request_get_different_folders_and_containers(tmp_path, project):
    first = LaunchRunner()
    second = LaunchRunner()

    launch_main(tmp_path, project, first)
    launch_main(tmp_path, project, second, now=LATER_NOW)

    assert container_name(first) != container_name(second)
    assert len(list((project / ".harness" / "corridas").iterdir())) == 2


def test_a_request_with_a_ticket_gets_a_valid_container_name(tmp_path, project):
    runner = LaunchRunner()
    data = dict(factory_experiments.DIRECT_REQUEST, ticket="LLT-101", slug="campo-nuevo")

    launch_main(tmp_path, project, runner, data=data)

    name = container_name(runner)
    assert name == "fabrica-LLT-101-campo-nuevo-20261205-103015"
    assert sandbox_config.CONTAINER_NAME_PATTERN.fullmatch(name)


def test_the_harness_folder_of_the_project_is_excluded_from_git(tmp_path, project):
    launch_main(tmp_path, project, LaunchRunner())

    exclude = (project / ".git" / "info" / "exclude").read_text(encoding="utf-8")

    assert ".harness/" in exclude.splitlines()


def launch_catching(*args: Any, **kwargs: Any) -> Tuple[Optional[int], Optional[Exception]]:
    """Run ``launch_main`` and return ``(code, error)``; an escaping exception is the error."""
    try:
        return launch_main(*args, **kwargs), None
    except Exception as error:  # noqa: BLE001 - the test asserts that nothing escapes
        return None, error


def tee_request(runner: FakeRunner) -> Dict[str, Any]:
    """Return the request document that ``run.py`` received through ``tee``."""
    return json.loads(runner.matching(is_tee)[0].stdin or "")


def test_the_request_is_read_once_and_a_file_that_disappears_changes_nothing(tmp_path, project):
    path = tmp_path / "pedido.json"
    runner = LaunchRunner(on_container_run=lambda: path.unlink())

    code, error = launch_catching(tmp_path, project, runner)

    assert error is None
    assert code == 0
    assert tee_request(runner) == factory_experiments.DIRECT_REQUEST
    assert runner.has(is_host_fetch) and runner.has(is_backup)


def test_a_request_replaced_by_another_one_after_the_check_is_not_used(tmp_path, project):
    path = tmp_path / "pedido.json"
    other = dict(factory_experiments.DIRECT_REQUEST, slug=OTHER_REQUEST_SLUG)
    runner = LaunchRunner(on_container_run=lambda: path.write_text(json.dumps(other), encoding="utf-8"))

    code, error = launch_catching(tmp_path, project, runner)

    assert error is None
    assert tee_request(runner) == factory_experiments.DIRECT_REQUEST
    assert any(f"refs/heads/{BRANCH}:refs/heads/{BRANCH}" in call.args for call in runner.matching(is_host_fetch))
    assert runner.has(is_stop) and runner.has(is_remove)


def test_the_plugin_sha_is_taken_before_the_container_starts(tmp_path, project):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner)

    assert runner.find(is_plugin_sha) < runner.find(is_run)


def test_the_manual_recovery_command_verifies_the_bundle_and_runs_in_the_project(tmp_path, project, capsys):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner, git=FakeGit(runner, fail_on="fetch"))

    out = capsys.readouterr().out
    assert "git bundle verify" in out
    assert "transfer.fsckObjects=true" in out
    assert "carpeta del proyecto" in out


def test_a_bundle_that_failed_verification_is_not_offered_for_a_manual_fetch(tmp_path, project, capsys):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner, git=FakeGit(runner, fail_on="verify"))

    out = capsys.readouterr().out
    assert "git fetch" not in out
    assert BRANCH in out


def test_a_folder_inside_a_repo_but_not_its_root_exits_2_without_docker(tmp_path, project, capsys):
    runner = LaunchRunner()
    inner = project / "inner"
    inner.mkdir()

    code = launch_main(tmp_path, inner, runner)

    assert code == launch.EXIT_USAGE
    assert runner.calls == []
    assert "raíz" in capsys.readouterr().err


def test_an_unexpected_error_in_the_run_exits_5_and_the_finally_still_runs(tmp_path, project):
    runner = LaunchRunner(raises=RuntimeError("boom"))

    code, error = launch_catching(tmp_path, project, runner)

    assert error is None
    assert code == launch.EXIT_INFRA
    assert runner.has(is_host_fetch) and runner.has(is_backup)
    assert "RuntimeError" in result_json(project)["report"]


@pytest.mark.parametrize("run_code,expected", [(4, 4), (7, launch.EXIT_INFRA)])
def test_the_exit_code_of_the_run_passes_through_or_becomes_5_when_it_is_not_one_of_its_codes(
    tmp_path, project, run_code, expected
):
    runner = LaunchRunner(run_code=run_code)

    code = launch_main(tmp_path, project, runner)

    assert code == expected
    assert runner.has(is_host_fetch) and runner.has(is_backup)


def test_a_failed_bundle_creation_keeps_the_container_and_exits_5(tmp_path, project):
    runner = LaunchRunner(fail_when=is_bundle_create)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_INFRA
    assert not runner.has(is_bundle_cp)
    assert not runner.has(is_stop) and not runner.has(is_remove)


def test_a_branch_check_that_fails_for_another_reason_is_not_taken_as_a_missing_branch(tmp_path, project):
    runner = LaunchRunner(fail_when=is_branch_check)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_INFRA
    assert not runner.has(is_stop) and not runner.has(is_remove)


def test_a_failed_preparation_step_of_the_coordinator_exits_5_and_still_rescues(tmp_path, project):
    runner = LaunchRunner(fail_when=is_identity)

    code = launch_main(tmp_path, project, runner)

    assert code == launch.EXIT_INFRA
    assert not runner.has(is_run_script)
    assert runner.has(is_backup)
    assert "falló" in result_json(project)["report"]


def test_a_failing_plugin_sha_lookup_leaves_it_null(tmp_path, project):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, git=FakeGit(runner, plugin_fails=True))

    assert code == 0
    assert result_json(project)["plugin_sha"] is None


def test_a_repo_that_is_a_file_exits_2_without_docker(tmp_path, capsys):
    runner = LaunchRunner()
    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")

    code = launch_main(tmp_path, file_path, runner)

    assert code == launch.EXIT_USAGE
    assert runner.calls == []


def test_an_invalid_image_name_exits_2_without_docker(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, extra=["--image", "bad image"])

    assert code == launch.EXIT_USAGE
    assert runner.calls == []
    assert "configuración inválida" in capsys.readouterr().err


@pytest.mark.parametrize("content", [None, "{not json"])
def test_a_request_file_that_is_missing_or_not_json_exits_2_without_docker(tmp_path, project, capsys, content):
    runner = LaunchRunner()
    request_path = tmp_path / "pedido.json"
    if content is not None:
        request_path.write_text(content, encoding="utf-8")

    code = launch.main(
        ["--repo", str(project), "--request", str(request_path)],
        runner=runner,
        environ=ENVIRON,
        now=lambda: FIXED_NOW,
        clock=lambda: 0.0,
        git=FakeGit(runner),
    )

    assert code == launch.EXIT_USAGE
    assert runner.calls == []
    assert capsys.readouterr().err


def test_a_custom_output_dir_holds_the_run_folder(tmp_path, project):
    runner = LaunchRunner()
    output = tmp_path / "salida"

    code = launch_main(tmp_path, project, runner, extra=["--output-dir", str(output)])

    assert code == 0
    assert (output / RUN_ID / "resultado.json").is_file()
