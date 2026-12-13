"""Tests of the launcher (``sandbox/launch.py``): Docker, Claude and the host bundle steps are simulated.

The shared fakes live in ``launch_support``; the host repository is a real temporary git repo.
"""

import json
from typing import Any, Dict, Optional, Tuple

import pytest

import experiments
import factory_experiments
import launch
import launch_steps
import probar
import sandbox_config
from launch_support import (  # noqa: F401 - ``project`` is a fixture used by name
    ALIAS_VALUE,
    BRANCH,
    CONTAINER,
    JOB_ID,
    LATER_NOW,
    OTHER_REQUEST_SLUG,
    PLUGIN_SHA,
    RUN_ID,
    RUN_SCRIPT,
    FakeGit,
    LaunchRunner,
    alias_environ,
    assert_in_order,
    git_in,
    is_branch_check,
    is_bundle_create,
    is_bundle_cp,
    is_bundle_verify,
    is_cleanup,
    is_host_fetch,
    is_identity,
    is_plugin_sha,
    is_remove,
    is_run_script,
    is_stop,
    is_tee,
    is_traces_cp,
    launch_main,
    project,
    result_json,
    run_folder,
)
from sandbox_support import (
    CLAUDE_TOKEN,
    CLAUDE_VALUE,
    ENVIRON,
    FIXED_NOW,
    GITHUB_TOKEN,
    GITHUB_VALUE,
    FakeRunner,
    is_archive,
    is_backup,
    is_clone,
    is_firewall,
    is_mkdir,
    is_run,
    is_tar,
)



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
    assert CONTAINER in out.out + out.err and f"rescatar {RUN_ID}" in out.out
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


def test_a_branch_that_could_not_come_back_points_to_the_rescue_command_not_to_a_manual_one(
    tmp_path, project, capsys
):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner, git=FakeGit(runner, fail_on="fetch"))

    out = capsys.readouterr().out
    assert f"python3 {launch.LAUNCH_SCRIPT} rescatar {RUN_ID}" in out
    assert "docker cp" not in out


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


# ---------------------------------------------------------------- the alias of the Claude token


def test_a_run_with_only_the_alias_forwards_the_standard_token_by_name_and_never_the_alias(tmp_path, project, capsys):
    runner = LaunchRunner()

    code = launch_main(tmp_path, project, runner, environ=alias_environ())

    run = runner.matching(is_run_script)[0]
    assert code == 0
    assert run.forwarded == [CLAUDE_TOKEN]
    assert run.env[CLAUDE_TOKEN] == ALIAS_VALUE
    for call in runner.calls:
        joined = " ".join(call.args)
        assert ALIAS_VALUE not in joined and experiments.CLAUDE_TOKEN_ALIAS_NAME not in joined
        assert experiments.CLAUDE_TOKEN_ALIAS_NAME not in call.env
        if call is not run:
            assert CLAUDE_TOKEN not in call.env and CLAUDE_TOKEN not in call.forwarded
    captured = capsys.readouterr()
    stored = (run_folder(project) / "resultado.json").read_text(encoding="utf-8")
    for text in (stored, captured.out, captured.err):
        assert ALIAS_VALUE not in text


def test_with_both_variables_the_run_uses_the_standard_token(tmp_path, project):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner, environ=alias_environ(standard=CLAUDE_VALUE))

    run = runner.matching(is_run_script)[0]
    assert run.env[CLAUDE_TOKEN] == CLAUDE_VALUE
    assert all(experiments.CLAUDE_TOKEN_ALIAS_NAME not in call.env for call in runner.calls)


def test_without_any_claude_token_the_message_names_both_variables_and_docker_is_not_touched(
    tmp_path, project, capsys
):
    runner = LaunchRunner()
    environ = {key: value for key, value in ENVIRON.items() if key != CLAUDE_TOKEN}

    code = launch_main(tmp_path, project, runner, environ=environ)

    err = capsys.readouterr().err
    assert code == launch.EXIT_USAGE
    assert launch.missing_token_message(CLAUDE_TOKEN) in err
    assert runner.calls == []


def test_publish_without_the_github_token_still_names_only_that_token_with_the_alias(tmp_path, project, capsys):
    runner = LaunchRunner()
    environ = {key: value for key, value in alias_environ().items() if key != GITHUB_TOKEN}

    code = launch_main(tmp_path, project, runner, environ=environ, extra=["--publish"])

    assert code == launch.EXIT_USAGE
    assert launch.missing_token_message(GITHUB_TOKEN) in capsys.readouterr().err


@pytest.mark.parametrize("name", [CLAUDE_TOKEN, GITHUB_TOKEN])
def test_the_missing_token_message_names_the_token_and_its_own_alias_with_nothing_unreplaced(name):
    alias = experiments.TOKEN_ALIASES[name]

    message = launch.missing_token_message(name)

    assert name in message and alias in message
    assert "{" not in message and "}" not in message


def test_the_missing_token_message_does_not_name_the_alias_of_the_other_token():
    message = launch.missing_token_message(GITHUB_TOKEN)

    assert experiments.CLAUDE_TOKEN_ALIAS_NAME not in message


def test_the_old_claude_only_message_no_longer_exists():
    assert not hasattr(launch, "MISSING_CLAUDE_TOKEN_MESSAGE")


# ---------------------------------------------------------------- measured preparation steps


def steps_tees(runner):
    return [call for call in runner.matching(is_tee) if launch_steps.FILE_SUFFIX in " ".join(call.args)]


def delivered_steps(runner):
    """Return the steps the launcher wrote for ``run.py`` and check the option names their file."""
    tees = steps_tees(runner)
    assert len(tees) == 1
    run_call = runner.matching(is_run_script)[0]
    path = run_call.args[run_call.args.index("--launcher-steps") + 1]
    assert path.endswith(launch_steps.FILE_SUFFIX) and path in tees[0].args
    assert runner.calls.index(tees[0]) < runner.calls.index(run_call)
    return launch_steps.parse_steps(tees[0].stdin)


def test_the_launcher_delivers_one_step_per_preparation_step_with_the_viewer(tmp_path, project):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner)

    steps = delivered_steps(runner)
    assert [step.step for step in steps] == ["snapshot", "docker_run", "firewall", "clone", "mkdir", "viewer"]
    assert {step.result for step in steps} == {"ok"}


def test_the_launcher_delivers_no_viewer_step_without_the_viewer(tmp_path, project):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner, extra=["--no-viewer"])

    assert [step.step for step in delivered_steps(runner)] == ["snapshot", "docker_run", "firewall", "clone", "mkdir"]


def test_the_steps_carry_no_host_path_command_or_token(tmp_path, project):
    runner = LaunchRunner()

    launch_main(tmp_path, project, runner)

    written = steps_tees(runner)[0].stdin
    for forbidden in (str(tmp_path), str(project), CLAUDE_VALUE, GITHUB_VALUE, "docker exec", "git archive"):
        assert forbidden not in written


def test_probar_without_a_target_is_a_usage_error_of_its_own_parser(capsys):
    with pytest.raises(SystemExit) as stop:
        launch.main(["probar"], runner=FakeRunner())

    assert stop.value.code == 2
    assert "launch.py probar" in capsys.readouterr().err


def test_detener_without_an_id_is_a_usage_error_of_its_own_parser(capsys):
    with pytest.raises(SystemExit) as stop:
        launch.main(["detener"], runner=FakeRunner())

    assert stop.value.code == 2
    assert "launch.py detener" in capsys.readouterr().err


def local_mode():
    """Return the local mode module, imported by the test that needs it."""
    import probar_local as module

    return module


def run_probar_main(project, *arguments: str) -> int:
    return launch.main(["probar", *arguments, "--repo", str(project)], runner=FakeRunner())


def test_probar_by_default_runs_the_local_mode(project, monkeypatch):
    probar_local = local_mode()
    seen: Dict[str, Any] = {}

    def fake_run_local(target, repo, contract_path, borders, run_branch_of):
        seen.update(target=target, repo=repo, contract=contract_path)
        return 0

    monkeypatch.setattr(probar_local, "run_local", fake_run_local)

    code = run_probar_main(project, "feature/x")

    assert code == 0
    assert seen == {"target": "feature/x", "repo": project.resolve(), "contract": None}


def test_probar_local_passes_the_contract_option_and_returns_the_exit_code(project, monkeypatch):
    probar_local = local_mode()
    seen: Dict[str, Any] = {}

    def fake_run_local(target, repo, contract_path, borders, run_branch_of):
        seen["contract"] = contract_path
        return 5

    monkeypatch.setattr(probar_local, "run_local", fake_run_local)
    contract = project / ".harness" / "probar" / "c.json"

    code = run_probar_main(project, "feature/x", "--contract", str(contract))

    assert code == 5
    assert seen["contract"] == contract


def test_probar_local_resolves_a_run_id_with_its_result(project, tmp_path, monkeypatch):
    probar_local = local_mode()
    seen: Dict[str, Any] = {}

    def fake_run_local(target, repo, contract_path, borders, run_branch_of):
        seen["branch"] = run_branch_of(target)
        return 0

    monkeypatch.setattr(probar_local, "run_local", fake_run_local)
    probe_run_id = "mi-app-20261205-103015"
    run_folder = project / ".harness" / "corridas" / probe_run_id
    run_folder.mkdir(parents=True)
    (run_folder / "resultado.json").write_text(json.dumps({"job_id": "mi-app", "branch": "feature/mi-app"}), encoding="utf-8")

    run_probar_main(project, probe_run_id)

    assert seen["branch"] == "feature/mi-app"


def test_probar_local_without_a_result_gives_no_run_branch(project, monkeypatch):
    probar_local = local_mode()
    seen: Dict[str, Any] = {}

    def fake_run_local(target, repo, contract_path, borders, run_branch_of):
        seen["branch"] = run_branch_of(target)
        return 0

    monkeypatch.setattr(probar_local, "run_local", fake_run_local)

    run_probar_main(project, "feature/x")

    assert seen["branch"] is None


def test_probar_aislado_runs_the_docker_flow_as_before(project, monkeypatch):
    probar_local = local_mode()
    git_in(project, "branch", "feature/x")
    seen: Dict[str, Any] = {}

    def fake_run_probe(branch, repo, output_dir, context_for, git, now, pick_port, contract_path=None):
        seen.update(branch=branch, contract=contract_path)
        return 0

    monkeypatch.setattr(probar, "run_probe", fake_run_probe)
    monkeypatch.setattr(probar_local, "run_local", lambda *args: pytest.fail("local mode must not run"))

    code = run_probar_main(project, "feature/x", "--aislado")

    assert code == 0
    assert seen == {"branch": "feature/x", "contract": None}


def test_probar_terminar_runs_the_local_termination_without_a_target(project, monkeypatch):
    probar_local = local_mode()
    seen: Dict[str, Any] = {}

    def fake_terminate(repo, borders):
        seen["repo"] = repo
        return 0

    monkeypatch.setattr(probar_local, "run_terminate", fake_terminate)

    code = run_probar_main(project, "--terminar")

    assert code == 0
    assert seen["repo"] == project.resolve()


@pytest.mark.parametrize(
    "arguments",
    [["feature/x", "--terminar"], ["--terminar", "--aislado"], ["--aislado"]],
    ids=["terminar-with-target", "terminar-with-aislado", "aislado-without-target"],
)
def test_probar_invalid_combinations_are_usage_errors(project, arguments, capsys):
    with pytest.raises(SystemExit) as stop:
        run_probar_main(project, *arguments)

    assert stop.value.code == 2
    assert "launch.py probar" in capsys.readouterr().err
