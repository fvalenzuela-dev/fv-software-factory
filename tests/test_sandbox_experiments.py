"""Tests of the experiment runner: Docker and Claude are simulated at the process border."""

import io
import itertools
import json
import os
import subprocess
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import pytest

import claude_command
import docker_command
import experiments
import launch_steps
import sandbox_config
import traces_store
from sandbox_support import (
    CLAUDE_TOKEN,
    CLAUDE_VALUE,
    ENVIRON,
    FIXED_NOW,
    GITHUB_TOKEN,
    GITHUB_VALUE,
    PREPARATION_STEPS,
    RUN_ID,
    FAILED_CODE,
    FakeRunner,
    Predicate,
    claude_output,
    default_handler,
    is_archive,
    is_auth_prompt,
    is_backup,
    is_clone,
    is_firewall,
    is_mkdir,
    is_run,
    is_stop_or_remove,
    is_tar,
    option_value,
    read_results,
    results_by_id,
    run_main,
)

ALL_IDS = ["E1", "E2", "E3", "E4", "E5", "E6", "E7", "E8", "E9", "E10", "E11", "E12"]
CLAUDE_IDS = ["E1", "E2", "E5", "E6", "E7", "E8"]
STALE_CONTENT = b"stale partial copy"
FAKE_TOKENS = (
    "ghp_" + "a1B2c3D4e5" * 4,
    "github_pat_" + "Z9y8X7w6V5" * 3,
    "sk-ant-api03-" + "Q1w2E3r4T5" * 3,
)


def test_a_full_run_passes_every_experiment_and_exits_zero(tmp_path: Path):
    runner = FakeRunner()

    code = run_main(tmp_path, runner)

    assert code == 0
    statuses = {key: entry["status"] for key, entry in results_by_id(tmp_path).items()}
    assert statuses == {key: "passed" for key in ALL_IDS}


def test_preparation_runs_in_the_documented_order(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    index = -1
    for step in PREPARATION_STEPS:
        index = runner.find(step, index + 1)
    assert index < runner.find(lambda args: "claude" in args)


def test_the_firewall_runs_as_root_from_the_plugin_snapshot(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    firewall = runner.calls[runner.find(is_firewall)].args
    assert firewall[firewall.index("-u") + 1] == "root"
    assert firewall[-1] == f"{docker_command.PLUGIN_MOUNT_POINT}/sandbox/firewall.py"


def test_the_clone_runs_as_the_factory_user(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    for step in (is_clone, is_mkdir):
        args = runner.calls[runner.find(step)].args
        assert args[args.index("-u") + 1] == docker_command.FACTORY_USER


def test_no_preparation_step_receives_a_token(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    last_step = max(runner.find(step) for step in PREPARATION_STEPS)
    for call in runner.calls[: last_step + 1]:
        assert "-e" not in call.args or is_run(call.args)
        assert CLAUDE_TOKEN not in call.args and GITHUB_TOKEN not in call.args
        assert CLAUDE_TOKEN not in call.env and GITHUB_TOKEN not in call.env
        assert CLAUDE_VALUE not in " ".join(call.args)


def test_the_container_starts_without_tokens(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    run_args = runner.calls[runner.find(is_run)].args
    assert CLAUDE_TOKEN not in " ".join(run_args)
    assert GITHUB_TOKEN not in " ".join(run_args)


def test_only_claude_calls_receive_the_claude_token_and_always_by_name(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    assert runner.claude_calls()
    for call in runner.calls:
        joined = " ".join(call.args)
        assert CLAUDE_VALUE not in joined and GITHUB_VALUE not in joined
        forwarded = [call.args[i + 1] for i, part in enumerate(call.args) if part == "-e"]
        if call.is_claude:
            assert forwarded == [CLAUDE_TOKEN]
            assert call.env[CLAUDE_TOKEN] == CLAUDE_VALUE
            assert GITHUB_TOKEN not in call.env
        else:
            assert CLAUDE_TOKEN not in call.env
            assert CLAUDE_TOKEN not in forwarded


def test_the_prompt_goes_through_stdin_and_never_as_an_argument(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    for call in runner.claude_calls():
        assert call.args[:3] == ["docker", "exec", "-i"]
        assert call.stdin
        assert call.stdin not in call.args
        assert call.stdin not in " ".join(call.args)
        assert call.timeout == claude_command.host_timeout(sandbox_config.DEFAULT_TIMEOUT_S)


def test_claude_runs_inside_the_working_clone_with_the_plugin_and_an_explicit_agent(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    for call in runner.claude_calls():
        start = call.args.index(sandbox_config.DEFAULT_CONTAINER_NAME) + 1
        assert call.args[start : start + 3] == ["env", "-C", docker_command.WORKSPACE_REPO]
        assert option_value(call.args, "--plugin-dir") == docker_command.PLUGIN_MOUNT_POINT
        assert option_value(call.args, "--agent").startswith("fabrica:")
        assert "--bare" not in call.args


def test_the_default_calls_use_the_configured_budget_and_the_budget_experiment_a_tiny_one(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    budgets = [float(option_value(call.args, "--max-budget-usd")) for call in runner.claude_calls()]
    assert budgets.count(experiments.E8_BUDGET_USD) == 1
    assert experiments.E8_BUDGET_USD < sandbox_config.DEFAULT_BUDGET_USD
    others = [value for value in budgets if value != experiments.E8_BUDGET_USD]
    assert others and set(others) == {sandbox_config.DEFAULT_BUDGET_USD}


def test_only_runs_just_the_selected_experiments(tmp_path: Path):
    runner = FakeRunner()

    code = run_main(tmp_path, runner, ["--only", "E1,E7"])

    assert code == 0
    assert sorted(results_by_id(tmp_path)) == ["E1", "E7"]
    assert len(runner.claude_calls()) == 3
    assert not any("--json-schema" in call.args for call in runner.claude_calls())


def test_e1_and_e5_share_one_claude_call(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner, ["--only", "E1,E5"])

    assert len(runner.claude_calls()) == 1
    assert sorted(results_by_id(tmp_path)) == ["E1", "E5"]


def test_selecting_only_e5_reports_only_e5(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner, ["--only", "E5"])

    assert sorted(results_by_id(tmp_path)) == ["E5"]


@pytest.mark.parametrize("selection", ["E99", "E15", "E1,E99", "E1,,E7"])
def test_an_unknown_id_is_a_usage_error_and_nothing_runs(
    tmp_path: Path, selection: str, capsys: pytest.CaptureFixture
):
    runner = FakeRunner()

    code = run_main(tmp_path, runner, ["--only", selection])

    assert code == 2
    assert runner.calls == []
    assert "unknown experiment" in capsys.readouterr().err


def test_a_missing_claude_token_is_a_usage_error_and_nothing_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture
):
    runner = FakeRunner()
    environ = {key: value for key, value in ENVIRON.items() if key != CLAUDE_TOKEN}

    code = run_main(tmp_path, runner, environ=environ)

    assert code == 2
    assert runner.calls == []
    assert CLAUDE_TOKEN in capsys.readouterr().err


def test_an_invalid_toy_repo_is_a_usage_error(tmp_path: Path, capsys: pytest.CaptureFixture):
    runner = FakeRunner()

    code = experiments.main(
        ["--toy-repo", str(tmp_path / "missing"), "--output-dir", str(tmp_path / "out")],
        runner=runner,
        environ=ENVIRON,
        now=lambda: FIXED_NOW,
    )

    assert code == 2
    assert runner.calls == []
    assert sandbox_config.INVALID_REPO_MESSAGE in capsys.readouterr().err


@pytest.mark.parametrize("failing_step", PREPARATION_STEPS)
def test_a_failed_preparation_step_stops_everything_and_keeps_the_container(
    tmp_path: Path, failing_step: Predicate, capsys: pytest.CaptureFixture
):
    runner = FakeRunner(fail_when=failing_step)

    code = run_main(tmp_path, runner)

    assert code == 1
    assert runner.claude_calls() == []
    assert not runner.has(is_stop_or_remove)
    assert not runner.has(lambda args: args[:2] == ["docker", "cp"])
    assert "container was kept" in capsys.readouterr().err


def test_a_failed_firewall_names_the_firewall_and_launches_no_agent(
    tmp_path: Path, capsys: pytest.CaptureFixture
):
    runner = FakeRunner(fail_when=is_firewall)

    code = run_main(tmp_path, runner)

    assert code == 1
    assert runner.claude_calls() == []
    assert not runner.has(lambda args: "id" in args and "-u" in args)
    assert "firewall" in capsys.readouterr().err


def test_the_working_clone_is_not_needed_before_the_firewall(tmp_path: Path):
    runner = FakeRunner(fail_when=is_firewall)

    run_main(tmp_path, runner)

    assert not runner.has(is_clone)
    assert not runner.has(is_mkdir)


def test_the_uid_check_runs_without_a_token_as_the_default_user(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner, ["--only", "E1"])

    call = runner.calls[runner.find(lambda args: "id" in args and "-u" in args)]
    assert call.args[:2] == ["docker", "exec"]
    assert "-e" not in call.args
    assert CLAUDE_TOKEN not in call.env


def test_the_snapshot_archive_uses_the_absolute_factory_root_whatever_the_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    runner = FakeRunner()

    run_main(tmp_path, runner)

    archive = runner.calls[runner.find(is_archive)].args
    assert archive[archive.index("-C") + 1] == str(experiments.FACTORY_ROOT)
    assert experiments.FACTORY_ROOT.is_absolute()
    assert archive[-1] == "HEAD"
    mount = runner.calls[runner.find(is_run)].args
    assert any(
        part.endswith(f":{docker_command.PLUGIN_MOUNT_POINT}:ro") and os.path.isabs(part.split(":")[0])
        for part in mount
    )


def test_the_real_git_archive_of_head_includes_the_rescue_script():
    if not (experiments.FACTORY_ROOT / ".git").exists():
        pytest.skip("the factory folder is not a git repository, so there is no HEAD to archive")
    result = subprocess.run(
        ["git", "-C", str(experiments.FACTORY_ROOT), "archive", "--format=tar", "HEAD"],
        check=True,
        capture_output=True,
    )

    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        names = set(archive.getnames())
    assert "sandbox/rescue.py" in names
    assert "sandbox/firewall.py" in names
    assert "board/trace_server.py" in names


def test_the_snapshot_is_extracted_with_the_archive_command_into_the_run_folder(tmp_path: Path):
    runner = FakeRunner(fail_when=is_run)

    run_main(tmp_path, runner)

    archive = runner.calls[runner.find(is_archive)].args
    tar_command = runner.calls[runner.find(is_tar)].args
    snapshot = tmp_path / "out" / RUN_ID / experiments.SNAPSHOT_DIR_NAME
    assert str(snapshot.with_name(snapshot.name + ".tar")) in archive
    assert str(snapshot) in tar_command
    assert snapshot.is_dir()


def test_a_failed_preparation_keeps_the_snapshot_that_the_container_mounts(tmp_path: Path):
    runner = FakeRunner(fail_when=is_firewall)

    run_main(tmp_path, runner)

    assert (tmp_path / "out" / RUN_ID / experiments.SNAPSHOT_DIR_NAME).is_dir()


def test_results_hold_id_status_detail_duration_and_tokens_per_experiment(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner, ["--only", "E1,E5"])

    data = read_results(tmp_path)
    entry = results_by_id(tmp_path)["E5"]
    assert data["run_id"] == RUN_ID
    assert set(entry) == {"id", "name", "status", "detail", "duration_s", "tokens"}
    assert entry["duration_s"] == 2.0
    assert entry["tokens"] == {
        "input_tokens": 10,
        "output_tokens": 5,
        "cache_read_tokens": 2,
        "cache_write_tokens": 1,
        "total_cost_usd": 0.01,
    }


def test_results_never_hold_token_values_nor_the_environment(tmp_path: Path):
    leaky = f"boom {' '.join(FAKE_TOKENS)} {CLAUDE_VALUE} {GITHUB_VALUE}"
    runner = FakeRunner(handler=lambda args, stdin: experiments.CommandOutput(1, leaky, leaky))

    run_main(tmp_path, runner)

    text = (tmp_path / "out" / RUN_ID / "results.json").read_text(encoding="utf-8")
    for forbidden in (*FAKE_TOKENS, CLAUDE_VALUE, GITHUB_VALUE, "sk-ant-", "ghp_", "github_pat_", "/home/tester"):
        assert forbidden not in text
    results = results_by_id(tmp_path)
    assert all(results[key]["status"] == "failed" for key in CLAUDE_IDS)


def test_an_unreadable_claude_output_fails_the_experiment_with_the_exit_code(tmp_path: Path):
    runner = FakeRunner(handler=lambda args, stdin: experiments.CommandOutput(3, "not json", ""))

    run_main(tmp_path, runner, ["--only", "E6"])

    entry = results_by_id(tmp_path)["E6"]
    assert entry["status"] == "failed"
    assert "exit code 3" in entry["detail"]


def test_a_host_timeout_fails_that_experiment_and_the_others_continue(tmp_path: Path):
    runner = FakeRunner(raise_when=is_auth_prompt)

    code = run_main(tmp_path, runner)

    assert code == 0
    results = results_by_id(tmp_path)
    for key in ("E1", "E5"):
        assert results[key]["status"] == "failed"
        assert results[key]["detail"] == experiments.TIMEOUT_DETAIL
    for key in ("E2", "E6", "E7", "E8"):
        assert results[key]["status"] == "passed"


def test_e1_fails_when_the_container_user_is_not_uid_1000(tmp_path: Path):
    runner = FakeRunner(uid_output="0\n")

    run_main(tmp_path, runner, ["--only", "E1,E5"])

    results = results_by_id(tmp_path)
    assert results["E1"]["status"] == "failed"
    assert results["E5"]["status"] == "passed"


def test_e1_fails_on_a_claude_error(tmp_path: Path):
    runner = FakeRunner(
        handler=lambda args, stdin: claude_output(is_error=True, subtype="error_during_execution")
    )

    run_main(tmp_path, runner, ["--only", "E1"])

    entry = results_by_id(tmp_path)["E1"]
    assert entry["status"] == "failed"
    assert "error_during_execution" in entry["detail"]


def test_e5_is_partial_when_the_cost_is_missing(tmp_path: Path):
    runner = FakeRunner(handler=lambda args, stdin: claude_output(total_cost_usd=None))

    run_main(tmp_path, runner, ["--only", "E5"])

    assert results_by_id(tmp_path)["E5"]["status"] == "partial"


def test_e2_is_partial_when_the_agent_does_not_name_its_role(tmp_path: Path):
    runner = FakeRunner(handler=lambda args, stdin: claude_output(result="an assistant"))

    run_main(tmp_path, runner, ["--only", "E2"])

    assert results_by_id(tmp_path)["E2"]["status"] == "partial"


def test_e2_fails_on_a_claude_error(tmp_path: Path):
    runner = FakeRunner(handler=lambda args, stdin: claude_output(is_error=True, subtype="error_during_execution"))

    run_main(tmp_path, runner, ["--only", "E2"])

    assert results_by_id(tmp_path)["E2"]["status"] == "failed"


def test_e6_sends_the_schema_and_fails_on_an_invalid_output(tmp_path: Path):
    runner = FakeRunner(handler=lambda args, stdin: claude_output(structured_output={"answer": "ok"}))

    run_main(tmp_path, runner, ["--only", "E6"])

    call = runner.claude_calls()[0]
    assert json.loads(option_value(call.args, "--json-schema")) == experiments.E6_SCHEMA
    entry = results_by_id(tmp_path)["E6"]
    assert entry["status"] == "failed"
    assert "number" in entry["detail"]


def test_e6_is_partial_when_only_the_text_is_valid(tmp_path: Path):
    runner = FakeRunner(handler=lambda args, stdin: claude_output(result='{"answer": "ok", "number": 3}'))

    run_main(tmp_path, runner, ["--only", "E6"])

    assert results_by_id(tmp_path)["E6"]["status"] == "partial"


def test_e6_failure_detail_has_a_masked_excerpt_and_the_output_keys(tmp_path: Path):
    leaky_text = f"nothing structured {FAKE_TOKENS[0]} {CLAUDE_VALUE}"
    runner = FakeRunner(handler=lambda args, stdin: claude_output(result=leaky_text))

    run_main(tmp_path, runner, ["--only", "E6"])

    entry = results_by_id(tmp_path)["E6"]
    assert entry["status"] == "failed"
    assert "nothing structured" in entry["detail"]
    assert "session_id" in entry["detail"]
    for forbidden in (FAKE_TOKENS[0], CLAUDE_VALUE):
        assert forbidden not in entry["detail"]


def test_e7_asks_for_the_word_then_resumes_the_session_of_the_first_call(tmp_path: Path):
    sessions = itertools.count(1)

    def handler(args: List[str], stdin: Optional[str]) -> experiments.CommandOutput:
        if "--resume" in args:
            return default_handler(args, stdin)
        return claude_output(session_id=f"first-{next(sessions)}")

    runner = FakeRunner(handler=handler)

    run_main(tmp_path, runner, ["--only", "E7"])

    first, second = runner.claude_calls()
    assert experiments.make_secret_word() in str(first.stdin)
    assert "--resume" not in first.args
    assert option_value(second.args, "--resume") == "first-1"
    assert experiments.make_secret_word() not in str(second.stdin)
    assert results_by_id(tmp_path)["E7"]["status"] == "passed"


def test_e7_fails_when_the_word_is_forgotten(tmp_path: Path):
    def handler(args: List[str], stdin: Optional[str]) -> experiments.CommandOutput:
        if "--resume" in args:
            return claude_output(result="no idea", session_id=option_value(args, "--resume"))
        return default_handler(args, stdin)

    runner = FakeRunner(handler=handler)

    run_main(tmp_path, runner, ["--only", "E7"])

    assert results_by_id(tmp_path)["E7"]["status"] == "failed"


def test_e7_is_partial_when_the_session_id_changes_but_the_word_is_there(tmp_path: Path):
    def handler(args: List[str], stdin: Optional[str]) -> experiments.CommandOutput:
        if "--resume" in args:
            return claude_output(result=experiments.make_secret_word(), session_id="forked")
        return default_handler(args, stdin)

    runner = FakeRunner(handler=handler)

    run_main(tmp_path, runner, ["--only", "E7"])

    assert results_by_id(tmp_path)["E7"]["status"] == "partial"


def test_e7_fails_without_a_second_call_when_the_first_one_fails(tmp_path: Path):
    runner = FakeRunner(handler=lambda args, stdin: experiments.CommandOutput(1, "boom", ""))

    run_main(tmp_path, runner, ["--only", "E7"])

    assert len(runner.claude_calls()) == 1
    assert results_by_id(tmp_path)["E7"]["status"] == "failed"


def test_e8_fails_with_the_note_when_the_call_finishes_normally(tmp_path: Path):
    runner = FakeRunner(handler=lambda args, stdin: claude_output())

    run_main(tmp_path, runner, ["--only", "E8"])

    entry = results_by_id(tmp_path)["E8"]
    assert entry["status"] == "failed"
    assert "the cap stays only in Python" in entry["detail"]


def test_e8_is_partial_on_another_error(tmp_path: Path):
    runner = FakeRunner(
        handler=lambda args, stdin: claude_output(is_error=True, subtype="error_during_execution")
    )

    run_main(tmp_path, runner, ["--only", "E8"])

    assert results_by_id(tmp_path)["E8"]["status"] == "partial"


def test_a_successful_rescue_stops_and_removes_the_container_after_copying(tmp_path: Path):
    runner = FakeRunner()

    code = run_main(tmp_path, runner)

    assert code == 0
    last_claude = max(i for i, call in enumerate(runner.calls) if call.is_claude)
    backup = runner.find(is_backup, last_claude)
    copy = runner.find(lambda args: args[:2] == ["docker", "cp"], backup)
    stop = runner.find(lambda args: args[:2] == ["docker", "stop"], copy)
    remove = runner.find(lambda args: args[:2] == ["docker", "rm"], stop)
    assert remove > stop > copy > backup > last_claude
    assert (tmp_path / "out" / RUN_ID / traces_store.DB_FILE_NAME).is_file()
    assert not (tmp_path / "out" / RUN_ID / experiments.SNAPSHOT_DIR_NAME).exists()


def test_the_rescue_calls_receive_no_tokens(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    first_rescue_call = runner.find(lambda args: args[:2] == ["docker", "exec"] and "rm" in args and "-f" in args)
    for call in runner.calls[first_rescue_call:]:
        assert "-e" not in call.args
        assert CLAUDE_TOKEN not in call.env and GITHUB_TOKEN not in call.env


def test_a_failed_rescue_keeps_the_container_and_the_results(tmp_path: Path, capsys: pytest.CaptureFixture):
    runner = FakeRunner(fail_when=is_backup)

    code = run_main(tmp_path, runner)

    assert code == 1
    assert not runner.has(is_stop_or_remove)
    assert "container was kept" in capsys.readouterr().err
    assert (tmp_path / "out" / RUN_ID / "results.json").is_file()
    assert (tmp_path / "out" / RUN_ID / experiments.SNAPSHOT_DIR_NAME).is_dir()


def test_a_stale_partial_copy_is_deleted_before_the_rescue_copies(tmp_path: Path):
    run_folder = tmp_path / "out" / RUN_ID
    run_folder.mkdir(parents=True)
    stale = run_folder / (traces_store.DB_FILE_NAME + ".partial")
    stale.write_bytes(STALE_CONTENT)
    runner = FakeRunner()

    code = run_main(tmp_path, runner)

    assert code == 0
    assert runner.partial_existed_at_cp is False


def test_a_stale_partial_link_is_removed_without_following_it(tmp_path: Path):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep", encoding="utf-8")
    run_folder = tmp_path / "out" / RUN_ID
    run_folder.mkdir(parents=True)
    (run_folder / (traces_store.DB_FILE_NAME + ".partial")).symlink_to(victim, target_is_directory=True)
    runner = FakeRunner()

    code = run_main(tmp_path, runner)

    assert code == 0
    assert runner.partial_existed_at_cp is False
    assert (victim / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_system_runner_pipes_stdin_and_returns_the_exit_code():
    script = "import sys; data = sys.stdin.read(); print(data.upper()); sys.exit(4)"

    output = experiments.system_command_runner([sys.executable, "-c", script], "hello", 30.0, os.environ)

    assert output.returncode == 4
    assert output.stdout.strip() == "HELLO"


def test_system_runner_gives_the_child_only_the_environment_it_is_handed():
    script = "import os; print(os.environ.get('ONLY_HERE', 'missing'), os.environ.get('HOME', 'nohome'))"

    output = experiments.system_command_runner([sys.executable, "-c", script], None, 30.0, {"ONLY_HERE": "yes"})

    assert output.stdout.split() == ["yes", "nohome"]


def test_system_runner_reports_a_missing_binary_as_command_not_found(tmp_path: Path):
    output = experiments.system_command_runner([str(tmp_path / "no-such-binary")], None, None, os.environ)

    assert output.returncode == experiments.COMMAND_NOT_FOUND_CODE


def test_system_runner_raises_on_timeout():
    with pytest.raises(subprocess.TimeoutExpired):
        experiments.system_command_runner([sys.executable, "-c", "import time; time.sleep(30)"], None, 0.2, os.environ)


def test_the_secret_word_is_deterministic():
    assert experiments.make_secret_word() == experiments.make_secret_word()
    assert experiments.make_secret_word() != experiments.make_secret_word(seed=experiments.WORD_SEED + 1)


def test_a_preparation_step_that_times_out_aborts_without_launching_agents(
    tmp_path: Path, capsys: pytest.CaptureFixture
):
    runner = FakeRunner(raise_when=lambda args, stdin: is_firewall(args))

    code = run_main(tmp_path, runner)

    assert code == 1
    assert runner.claude_calls() == []
    assert "firewall" in capsys.readouterr().err


def test_e1_fails_when_the_uid_command_fails(tmp_path: Path):
    runner = FakeRunner(fail_when=lambda args: "id" in args and "-u" in args)

    run_main(tmp_path, runner, ["--only", "E1"])

    entry = results_by_id(tmp_path)["E1"]
    assert entry["status"] == "failed"
    assert "id -u failed" in entry["detail"]


def test_e7_fails_when_the_resumed_call_has_no_readable_output(tmp_path: Path):
    def handler(args: List[str], stdin: Optional[str]) -> experiments.CommandOutput:
        if "--resume" in args:
            return experiments.CommandOutput(2, "garbage", "")
        return default_handler(args, stdin)

    runner = FakeRunner(handler=handler)

    run_main(tmp_path, runner, ["--only", "E7"])

    entry = results_by_id(tmp_path)["E7"]
    assert entry["status"] == "failed"
    assert "exit code 2" in entry["detail"]


@pytest.mark.parametrize("bad_option", [["--timeout", "0"], ["--budget", "-1"], ["--image", "bad image"]])
def test_an_invalid_setting_leaves_no_run_folder_behind(tmp_path: Path, bad_option: List[str]):
    runner = FakeRunner()

    code = run_main(tmp_path, runner, bad_option)

    assert code == 2
    assert runner.calls == []
    assert not (tmp_path / "out" / RUN_ID).exists()


def test_an_invalid_toy_repo_leaves_no_run_folder_behind(tmp_path: Path):
    runner = FakeRunner()

    code = experiments.main(
        ["--toy-repo", str(tmp_path / "missing"), "--output-dir", str(tmp_path / "out")],
        runner=runner,
        environ=ENVIRON,
        now=lambda: FIXED_NOW,
    )

    assert code == 2
    assert not (tmp_path / "out" / RUN_ID).exists()


def test_an_unexpected_exception_fails_only_that_experiment_and_the_run_still_saves_and_rescues(
    tmp_path: Path,
):
    def handler(args: List[str], stdin: Optional[str]) -> experiments.CommandOutput:
        if "--json-schema" in args:
            raise RuntimeError(f"boom {CLAUDE_VALUE}")
        return default_handler(args, stdin)

    runner = FakeRunner(handler=handler)

    code = run_main(tmp_path, runner)

    assert code == 0
    results = results_by_id(tmp_path)
    assert results["E6"]["status"] == "failed"
    assert "RuntimeError" in results["E6"]["detail"] and "boom" in results["E6"]["detail"]
    for key in ("E1", "E2", "E5", "E7", "E8"):
        assert results[key]["status"] == "passed"
    text = (tmp_path / "out" / RUN_ID / "results.json").read_text(encoding="utf-8")
    assert CLAUDE_VALUE not in text
    assert runner.has(lambda args: args[:2] == ["docker", "rm"])


def test_an_unexpected_exception_in_a_shared_unit_fails_all_its_ids(tmp_path: Path):
    def handler(args: List[str], stdin: Optional[str]) -> experiments.CommandOutput:
        raise RuntimeError("boom")

    runner = FakeRunner(handler=handler)

    run_main(tmp_path, runner, ["--only", "E1,E5"])

    results = results_by_id(tmp_path)
    assert {results[key]["status"] for key in ("E1", "E5")} == {"failed"}
    assert "boom" in results["E5"]["detail"]


def test_the_github_token_value_is_masked_in_the_unexpected_exception_path(tmp_path: Path):
    def handler(args: List[str], stdin: Optional[str]) -> experiments.CommandOutput:
        raise RuntimeError(f"boom {GITHUB_VALUE}")

    runner = FakeRunner(handler=handler)

    run_main(tmp_path, runner, ["--only", "E2"])

    entry = results_by_id(tmp_path)["E2"]
    text = (tmp_path / "out" / RUN_ID / "results.json").read_text(encoding="utf-8")
    assert entry["status"] == "failed" and "boom" in entry["detail"]
    assert GITHUB_VALUE not in text and CLAUDE_VALUE not in text


OPT_IN_IDS = ["E13", "E14"]


def test_e6_runs_with_the_planner_agent_and_the_schema(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner, ["--only", "E6"])

    call = runner.claude_calls()[0]
    assert option_value(call.args, "--agent") == "fabrica:planner"
    assert "--json-schema" in call.args


def test_the_opt_in_experiments_are_e13_and_e14():
    assert experiments.OPT_IN_EXPERIMENTS == tuple(OPT_IN_IDS)


def test_parse_only_without_a_value_leaves_out_the_opt_in_experiments():
    assert experiments.parse_only(None) == ALL_IDS


@pytest.mark.parametrize("text,expected", [("E13,E14", ["E13", "E14"]), ("E1,E13", ["E1", "E13"])])
def test_parse_only_accepts_the_opt_in_experiments_when_asked(text: str, expected: List[str]):
    assert experiments.parse_only(text) == expected


def test_parse_only_names_every_valid_id_for_an_unknown_one():
    with pytest.raises(ValueError) as error:
        experiments.parse_only("E15")

    message = str(error.value)
    assert "E15" in message
    assert all(key in message for key in [*ALL_IDS, *OPT_IN_IDS])


def test_an_unknown_id_exits_with_usage_error_before_touching_docker(tmp_path: Path):
    runner = FakeRunner()

    code = run_main(tmp_path, runner, ["--only", "E15"])

    assert code == 2
    assert runner.calls == []


def test_a_claude_call_keeps_stdin_open_and_sends_the_prompt_through_it(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner, ["--only", "E1"])

    call = runner.claude_calls()[0]
    assert "-i" in call.args
    assert call.stdin == experiments.AUTH_PROMPT
    assert experiments.AUTH_PROMPT not in call.args
    assert call.forwarded == [CLAUDE_TOKEN]


def test_run_with_claude_token_forwards_only_the_claude_token_by_name(tmp_path: Path):
    runner = FakeRunner()
    config = sandbox_config.SandboxConfig(
        repo_path=tmp_path, plugin_snapshot=tmp_path, rescue_dir=tmp_path
    )
    ctx = experiments.Context(config, runner, ENVIRON, lambda: 0.0)

    ctx.run_with_claude_token(["echo", "hi"], 5.0, stdin="input", user="factory")

    call = runner.calls[0]
    assert call.args[:4] == ["docker", "exec", "-i", "-u"]
    assert call.forwarded == [CLAUDE_TOKEN]
    assert call.env[CLAUDE_TOKEN] == CLAUDE_VALUE
    assert GITHUB_TOKEN not in call.env
    assert call.stdin == "input"
    assert call.timeout == 5.0


def make_github_context(tmp_path: Path):
    runner = FakeRunner()
    config = sandbox_config.SandboxConfig(repo_path=tmp_path, plugin_snapshot=tmp_path, rescue_dir=tmp_path)
    return experiments.Context(config, runner, ENVIRON, lambda: 0.0), runner


def test_run_github_with_user_and_stdin_keeps_stdin_open_and_forwards_only_gh_token_by_name(tmp_path: Path):
    ctx, runner = make_github_context(tmp_path)

    ctx.run_github(["publish"], 7.0, user="root", stdin="request")

    call = runner.calls[0]
    assert call.args == [
        "docker", "exec", "-i", "-u", "root", "-e", GITHUB_TOKEN, ctx.config.container_name, "publish",
    ]
    assert call.stdin == "request"
    assert call.forwarded == [GITHUB_TOKEN]
    assert call.env[GITHUB_TOKEN] == GITHUB_VALUE
    assert CLAUDE_TOKEN not in call.env and CLAUDE_VALUE not in call.env.values()
    assert not any(GITHUB_VALUE in part for part in call.args)


def test_run_github_turns_a_timeout_into_the_timeout_code(tmp_path: Path):
    config = sandbox_config.SandboxConfig(repo_path=tmp_path, plugin_snapshot=tmp_path, rescue_dir=tmp_path)
    runner = FakeRunner(raise_when=lambda args, stdin: True)
    ctx = experiments.Context(config, runner, ENVIRON, lambda: 0.0)

    output = ctx.run_github(["x"], 1.0, user="root", stdin="y")

    assert output.returncode == experiments.COMMAND_TIMEOUT_CODE


def test_run_github_without_user_or_stdin_keeps_the_command_of_e9(tmp_path: Path):
    ctx, runner = make_github_context(tmp_path)

    ctx.run_github(["gh", "--version"], 5.0)

    call = runner.calls[0]
    assert call.args == ["docker", "exec", "-e", GITHUB_TOKEN, ctx.config.container_name, "gh", "--version"]
    assert call.stdin is None
    assert call.timeout == 5.0
    assert call.env[GITHUB_TOKEN] == GITHUB_VALUE
    assert CLAUDE_TOKEN not in call.env


# ---------------------------------------------------------------- prepare_container: where the snapshot comes from


def copy_context(tmp_path: Path, runner: FakeRunner) -> experiments.Context:
    """Build a context whose plugin snapshot folder exists, as the launcher leaves it."""
    snapshot = tmp_path / "run" / experiments.SNAPSHOT_DIR_NAME
    snapshot.mkdir(parents=True)
    config = sandbox_config.SandboxConfig(repo_path=tmp_path, plugin_snapshot=snapshot, rescue_dir=tmp_path)
    return experiments.Context(config, runner, ENVIRON, lambda: 0.0)


def make_plugin_folder(tmp_path: Path, size: int = 1) -> Path:
    folder = tmp_path / "installed"
    (folder / "agents").mkdir(parents=True)
    (folder / "agents" / "x.md").write_bytes(b"x" * size)
    return folder


def test_prepare_container_archives_with_git_by_default_and_never_builds_the_tar_itself(tmp_path: Path):
    runner = FakeRunner()
    ctx = copy_context(tmp_path, runner)

    failure = experiments.prepare_container(ctx, make_plugin_folder(tmp_path))

    assert failure is None
    assert runner.has(is_archive)
    assert not experiments.snapshot_tarball(ctx.config.plugin_snapshot).exists()


def test_prepare_container_with_the_copy_source_builds_the_tar_without_git_archive(tmp_path: Path):
    runner = FakeRunner()
    ctx = copy_context(tmp_path, runner)

    failure = experiments.prepare_container(ctx, make_plugin_folder(tmp_path), source="copy")

    tarball = experiments.snapshot_tarball(ctx.config.plugin_snapshot)
    assert failure is None
    assert not runner.has(is_archive)
    assert tarfile.open(str(tarball)).getnames() == ["agents/x.md"]
    tar_command = runner.calls[runner.find(is_tar)].args
    assert str(tarball) in tar_command
    assert runner.find(is_tar) < runner.find(is_run)


def test_a_snapshot_over_the_limit_fails_the_preparation_before_docker_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import plugin_snapshot

    monkeypatch.setattr(plugin_snapshot, "MAX_SNAPSHOT_BYTES", 1)
    runner = FakeRunner()
    ctx = copy_context(tmp_path, runner)

    failure = experiments.prepare_container(ctx, make_plugin_folder(tmp_path, size=5), source="copy")

    assert failure is not None
    assert "snapshot" in failure
    assert not runner.has(is_run)
    assert not runner.has(is_tar)


# ---------------------------------------------------------------- token alias for launches from Claude Code

ALIAS_VALUE = "alias-value-1a2b3c"
STANDARD_VALUE = "standard-value-4d5e6f"
OTHER_VARIABLES = {"PATH": "/bin"}


def test_the_claude_token_alias_name_is_the_agreed_one():
    assert experiments.CLAUDE_TOKEN_ALIAS_NAME == "FABRICA_CLAUDE_TOKEN"


def test_the_github_token_alias_name_is_the_agreed_one():
    assert experiments.GITHUB_TOKEN_ALIAS_NAME == "FABRICA_GH_TOKEN"


def test_the_alias_map_pairs_each_standard_name_with_its_alias():
    assert dict(experiments.TOKEN_ALIASES) == {
        experiments.CLAUDE_TOKEN_NAME: experiments.CLAUDE_TOKEN_ALIAS_NAME,
        experiments.GITHUB_TOKEN_NAME: experiments.GITHUB_TOKEN_ALIAS_NAME,
    }


def test_the_old_claude_only_resolver_no_longer_exists():
    assert not hasattr(experiments, "with_claude_token_alias")


def test_an_alias_alone_becomes_the_standard_token_and_is_removed():
    environ = {experiments.CLAUDE_TOKEN_ALIAS_NAME: ALIAS_VALUE, **OTHER_VARIABLES}

    resolved = experiments.with_token_aliases(environ)

    assert resolved == {experiments.CLAUDE_TOKEN_NAME: ALIAS_VALUE, **OTHER_VARIABLES}


def test_the_standard_token_wins_over_the_alias_and_the_alias_is_removed():
    environ = {
        experiments.CLAUDE_TOKEN_NAME: STANDARD_VALUE,
        experiments.CLAUDE_TOKEN_ALIAS_NAME: ALIAS_VALUE,
        **OTHER_VARIABLES,
    }

    resolved = experiments.with_token_aliases(environ)

    assert resolved == {experiments.CLAUDE_TOKEN_NAME: STANDARD_VALUE, **OTHER_VARIABLES}


def test_an_empty_standard_token_counts_as_missing_and_the_alias_fills_it():
    environ = {
        experiments.CLAUDE_TOKEN_NAME: "",
        experiments.CLAUDE_TOKEN_ALIAS_NAME: ALIAS_VALUE,
        **OTHER_VARIABLES,
    }

    resolved = experiments.with_token_aliases(environ)

    assert resolved == {experiments.CLAUDE_TOKEN_NAME: ALIAS_VALUE, **OTHER_VARIABLES}


def test_the_standard_token_alone_is_returned_unchanged():
    environ = {experiments.CLAUDE_TOKEN_NAME: STANDARD_VALUE, **OTHER_VARIABLES}

    assert experiments.with_token_aliases(environ) == environ


def test_without_any_token_the_environment_is_returned_unchanged():
    assert experiments.with_token_aliases(OTHER_VARIABLES) == OTHER_VARIABLES


def test_an_empty_alias_without_the_standard_token_adds_nothing_and_is_removed():
    environ = {experiments.CLAUDE_TOKEN_ALIAS_NAME: "", **OTHER_VARIABLES}

    resolved = experiments.with_token_aliases(environ)

    assert resolved == OTHER_VARIABLES


def test_resolving_the_alias_does_not_modify_the_given_mapping():
    environ = {experiments.CLAUDE_TOKEN_ALIAS_NAME: ALIAS_VALUE, **OTHER_VARIABLES}
    before = dict(environ)

    experiments.with_token_aliases(environ)

    assert environ == before


def test_a_github_alias_alone_becomes_gh_token_and_is_removed():
    environ = {experiments.GITHUB_TOKEN_ALIAS_NAME: ALIAS_VALUE, **OTHER_VARIABLES}

    resolved = experiments.with_token_aliases(environ)

    assert resolved == {experiments.GITHUB_TOKEN_NAME: ALIAS_VALUE, **OTHER_VARIABLES}


def test_the_standard_github_token_wins_over_its_alias():
    environ = {
        experiments.GITHUB_TOKEN_NAME: STANDARD_VALUE,
        experiments.GITHUB_TOKEN_ALIAS_NAME: ALIAS_VALUE,
        **OTHER_VARIABLES,
    }

    resolved = experiments.with_token_aliases(environ)

    assert resolved == {experiments.GITHUB_TOKEN_NAME: STANDARD_VALUE, **OTHER_VARIABLES}


def test_an_empty_standard_github_token_counts_as_missing_and_the_alias_fills_it():
    environ = {
        experiments.GITHUB_TOKEN_NAME: "",
        experiments.GITHUB_TOKEN_ALIAS_NAME: ALIAS_VALUE,
        **OTHER_VARIABLES,
    }

    resolved = experiments.with_token_aliases(environ)

    assert resolved == {experiments.GITHUB_TOKEN_NAME: ALIAS_VALUE, **OTHER_VARIABLES}


def test_an_empty_github_alias_without_the_standard_token_adds_nothing_and_is_removed():
    environ = {experiments.GITHUB_TOKEN_ALIAS_NAME: "", **OTHER_VARIABLES}

    resolved = experiments.with_token_aliases(environ)

    assert resolved == OTHER_VARIABLES


def test_both_aliases_alone_fill_their_own_standard_names_without_crossing():
    environ = {
        experiments.CLAUDE_TOKEN_ALIAS_NAME: ALIAS_VALUE,
        experiments.GITHUB_TOKEN_ALIAS_NAME: STANDARD_VALUE,
        **OTHER_VARIABLES,
    }

    resolved = experiments.with_token_aliases(environ)

    assert resolved == {
        experiments.CLAUDE_TOKEN_NAME: ALIAS_VALUE,
        experiments.GITHUB_TOKEN_NAME: STANDARD_VALUE,
        **OTHER_VARIABLES,
    }


def test_a_standard_claude_token_is_kept_while_the_github_alias_fills_gh_token():
    environ = {
        experiments.CLAUDE_TOKEN_NAME: STANDARD_VALUE,
        experiments.GITHUB_TOKEN_ALIAS_NAME: ALIAS_VALUE,
        **OTHER_VARIABLES,
    }

    resolved = experiments.with_token_aliases(environ)

    assert resolved == {
        experiments.CLAUDE_TOKEN_NAME: STANDARD_VALUE,
        experiments.GITHUB_TOKEN_NAME: ALIAS_VALUE,
        **OTHER_VARIABLES,
    }


# ---------------------------------------------------------------- measured preparation steps


class StepClocks:
    """Wall and monotonic clocks that advance by one second on every reading."""

    def __init__(self):
        self.seconds = 0.0

    def tick(self):
        self.seconds += 1.0
        return self.seconds

    def wall(self):
        return datetime.fromtimestamp(self.tick(), tz=timezone.utc)

    def monotonic(self):
        return self.tick()


def make_collector():
    clocks = StepClocks()
    return launch_steps.StepCollector(clocks.wall, clocks.monotonic)


def test_run_preparation_steps_records_one_step_per_command_with_its_name(tmp_path: Path):
    ctx = copy_context(tmp_path, FakeRunner())
    collector = make_collector()
    steps = [("docker run", ["a"]), ("firewall", ["b"]), ("clone", ["c"])]

    failure = experiments.run_preparation_steps(ctx, steps, collector)

    assert failure is None
    assert [(step.step, step.result) for step in collector.steps] == [
        ("docker_run", "ok"),
        ("firewall", "ok"),
        ("clone", "ok"),
    ]
    assert all(step.duration_s > 0 for step in collector.steps)
    assert all(step.started_at < step.ended_at for step in collector.steps)


def test_run_preparation_steps_records_the_failed_step_and_keeps_the_message(tmp_path: Path):
    runner = FakeRunner(fail_when=lambda args: args == ["b"])
    ctx = copy_context(tmp_path, runner)
    collector = make_collector()
    steps = [("docker run", ["a"]), ("firewall", ["b"]), ("clone", ["c"])]

    failure = experiments.run_preparation_steps(ctx, steps, collector)

    assert failure == experiments.PREPARATION_FAILED_MESSAGE.format(step="firewall", code=FAILED_CODE)
    assert [(step.step, step.result) for step in collector.steps] == [("docker_run", "ok"), ("firewall", "failed")]


def test_run_preparation_steps_without_a_collector_runs_the_same_commands(tmp_path: Path):
    runner = FakeRunner()
    ctx = copy_context(tmp_path, runner)

    failure = experiments.run_preparation_steps(ctx, [("docker run", ["a"]), ("clone", ["c"])])

    assert failure is None
    assert [call.args for call in runner.calls] == [["a"], ["c"]]


def test_start_container_records_docker_run_firewall_clone_and_mkdir(tmp_path: Path):
    ctx = copy_context(tmp_path, FakeRunner())
    collector = make_collector()

    failure = experiments.start_container(ctx, collector)

    assert failure is None
    assert [step.step for step in collector.steps] == ["docker_run", "firewall", "clone", "mkdir"]


def test_snapshot_plugin_records_one_snapshot_step_for_the_archive_and_the_untar(tmp_path: Path):
    ctx = copy_context(tmp_path, FakeRunner())
    collector = make_collector()

    failure = experiments.snapshot_plugin(ctx, make_plugin_folder(tmp_path), collector=collector)

    assert failure is None
    assert [(step.step, step.result) for step in collector.steps] == [("snapshot", "ok")]


def test_snapshot_plugin_records_the_snapshot_as_failed_when_the_tarball_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import plugin_snapshot

    monkeypatch.setattr(plugin_snapshot, "MAX_SNAPSHOT_BYTES", 1)
    ctx = copy_context(tmp_path, FakeRunner())
    collector = make_collector()
    plugin = make_plugin_folder(tmp_path, size=5)

    failure = experiments.snapshot_plugin(ctx, plugin, source="copy", collector=collector)

    assert failure is not None
    assert [(step.step, step.result) for step in collector.steps] == [("snapshot", "failed")]
    assert str(plugin) not in launch_steps.dumps(collector.steps)


def test_snapshot_plugin_records_the_snapshot_as_failed_when_a_command_fails(tmp_path: Path):
    ctx = copy_context(tmp_path, FakeRunner(fail_when=is_tar))
    collector = make_collector()

    failure = experiments.snapshot_plugin(ctx, make_plugin_folder(tmp_path), collector=collector)

    assert failure is not None
    assert [(step.step, step.result) for step in collector.steps] == [("snapshot", "failed")]
