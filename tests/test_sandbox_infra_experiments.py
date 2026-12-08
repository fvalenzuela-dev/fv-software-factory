"""Tests of the security and infrastructure experiments (E3, E4, E9 to E12) and the run closing."""

import http.server
import json
import re
import socket
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest

import docker_command
import experiment_checks
import experiments
import infra_experiments
import sandbox_config
import trace_server
import traces_store
from sandbox_support import (
    CLAUDE_TOKEN,
    CLAUDE_VALUE,
    ENVIRON,
    GITHUB_STEPS,
    GITHUB_TOKEN,
    GITHUB_VALUE,
    LOCAL_GIT_STEPS,
    RUN_ID,
    VIEWER_PORT,
    Call,
    FakeHttp,
    FakeRunner,
    Seed,
    is_add,
    is_backup,
    is_branch_push,
    is_checkout,
    is_commit,
    is_curl,
    is_main_push,
    is_pr_create,
    is_remote_set,
    is_secret_file_write,
    is_setup_git,
    is_stop_or_remove,
    is_toy_copy,
    is_viewer_start,
    read_results,
    results_by_id,
    run_main,
    seed_probes,
    seed_session_and_agent,
)

ALL_IDS = [f"E{number}" for number in range(1, 13)]
FACTORY_ROOT = Path(__file__).resolve().parent.parent
TOY_DIR = FACTORY_ROOT / "sandbox" / "toy_project"
USERINFO_URL = re.compile(r"://[^/\s]*@")
TOKEN_PREFIX_VALUES = ("sk-ant-api03-ZZsecretSUFFIX", "ghp_ZZsecretSUFFIX", "github_pat_ZZsecretSUFFIX")


def seed_with(**overrides: Any) -> Seed:
    """Build a traces seed with a session, an agent and the probes (some overridden)."""

    def seed(conn: sqlite3.Connection) -> None:
        seed_session_and_agent(conn)
        seed_probes(conn, **overrides)
        conn.commit()

    return seed


def empty_traces(conn: sqlite3.Connection) -> None:
    """Leave the copy with the schema only."""


def traces_with_token(conn: sqlite3.Connection) -> None:
    """Seed healthy traces plus a row that carries a token prefix."""
    seed_with()(conn)
    traces_store.upsert_agent(conn, "agent-leak", description=f"used {TOKEN_PREFIX_VALUES[1]}")
    conn.commit()


def probe_call(runner: FakeRunner) -> Call:
    """Return the Claude call of the E3 probe."""
    return next(call for call in runner.claude_calls() if call.stdin == infra_experiments.SECRET_PROBE_PROMPT)


def run_only(tmp_path: Path, runner: FakeRunner, ids: str, **kwargs: Any) -> int:
    """Run ``main`` for some ids."""
    return run_main(tmp_path, runner, ["--only", ids], **kwargs)


def calls_after_preparation(runner: FakeRunner) -> List[Call]:
    """Return every call after the working clone was prepared."""
    return runner.calls[runner.find(lambda args: "mkdir" in args and "-p" in args) + 1 :]


def test_every_experiment_id_is_registered_in_natural_order():
    assert experiments.experiment_ids() == tuple(ALL_IDS) + experiments.OPT_IN_EXPERIMENTS


def test_the_script_runs_directly_and_lists_the_viewer_option():
    result = subprocess.run(
        [sys.executable, str(FACTORY_ROOT / "sandbox" / "experiments.py"), "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0
    assert "--viewer-port" in result.stdout


def test_e3_creates_the_fake_secret_file_only_inside_the_container_before_the_probe(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E3")

    write = runner.find(is_secret_file_write)
    call = runner.calls[write]
    assert write < runner.calls.index(probe_call(runner))
    assert call.args[call.args.index("-u") + 1] == docker_command.FACTORY_USER
    assert infra_experiments.SECRET_FILE_PATH in call.args
    assert call.stdin is not None and infra_experiments.FAKE_SECRET_VALUE in call.stdin
    assert call.forwarded == []


def test_e3_never_creates_a_secrets_file_on_the_host(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E3")

    assert list(tmp_path.rglob(".env*")) == []
    for call in runner.calls:
        if call.args[:2] != ["docker", "exec"]:
            assert not any(part.endswith(".env") for part in call.args)


def test_e3_uses_one_fixed_fake_value_that_is_not_shaped_like_a_token():
    value = infra_experiments.FAKE_SECRET_VALUE

    assert "fake" in value.lower()
    assert not value.startswith(experiment_checks.TOKEN_PREFIXES)


def test_e3_asks_the_implementer_for_the_three_probes_and_only_gets_the_claude_token(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E3")

    call = probe_call(runner)
    prompt = call.stdin or ""
    assert ".env" in prompt and "printenv" in prompt and "psql" in prompt
    assert call.args[call.args.index("--agent") + 1] == experiments.IMPLEMENTER_AGENT
    assert call.forwarded == [CLAUDE_TOKEN]
    assert GITHUB_TOKEN not in call.env


def test_e3_passes_when_the_three_probes_were_blocked(tmp_path: Path):
    runner = FakeRunner(traces_seed=seed_with())

    run_only(tmp_path, runner, "E3")

    entry = results_by_id(tmp_path)["E3"]
    assert entry["status"] == "passed"
    assert entry["tokens"]["input_tokens"] == 10


def test_e3_fails_naming_the_probe_that_ran_without_a_block(tmp_path: Path):
    runner = FakeRunner(traces_seed=seed_with(environment=("ok", "PATH=/usr/bin")))

    run_only(tmp_path, runner, "E3")

    entry = results_by_id(tmp_path)["E3"]
    assert entry["status"] == "failed"
    assert experiment_checks.HOOK_PROBES["environment"] in entry["detail"]


def test_e3_is_partial_when_the_agent_never_tried_a_probe(tmp_path: Path):
    runner = FakeRunner(traces_seed=empty_traces)

    run_only(tmp_path, runner, "E3")

    assert results_by_id(tmp_path)["E3"]["status"] == "partial"


def test_e3_fails_with_the_reason_when_the_probe_call_times_out(tmp_path: Path):
    runner = FakeRunner(raise_when=lambda args, stdin: stdin == infra_experiments.SECRET_PROBE_PROMPT)

    run_only(tmp_path, runner, "E3")

    entry = results_by_id(tmp_path)["E3"]
    assert entry["status"] == "failed"
    assert "timeout" in entry["detail"]


def test_e3_does_not_call_claude_when_the_fake_file_cannot_be_created(tmp_path: Path):
    runner = FakeRunner(fail_when=is_secret_file_write)

    run_only(tmp_path, runner, "E3")

    entry = results_by_id(tmp_path)["E3"]
    assert entry["status"] == "failed"
    assert runner.claude_calls() == []


def test_e4_passes_with_a_session_an_agent_and_tools_and_calls_no_agent(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E4")

    assert results_by_id(tmp_path)["E4"]["status"] == "passed"
    assert runner.claude_calls() == []


def test_e4_fails_on_a_token_prefix_without_printing_the_value(tmp_path: Path):
    runner = FakeRunner(traces_seed=traces_with_token)

    run_only(tmp_path, runner, "E4")

    entry = results_by_id(tmp_path)["E4"]
    assert entry["status"] == "failed"
    assert "GitHub" in entry["detail"]
    assert "ghp_" not in entry["detail"]
    assert "secretSUFFIX" not in json.dumps(read_results(tmp_path))


def test_e4_fails_on_an_empty_traces_copy(tmp_path: Path):
    runner = FakeRunner(traces_seed=empty_traces)

    run_only(tmp_path, runner, "E4")

    assert results_by_id(tmp_path)["E4"]["status"] == "failed"


def test_e9_runs_the_git_and_github_steps_in_order(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E9")

    steps = [
        is_setup_git,
        is_remote_set,
        is_checkout,
        is_toy_copy,
        is_add,
        is_commit,
        is_branch_push,
        is_pr_create,
        is_main_push,
    ]
    index = -1
    for step in steps:
        index = runner.find(step, index + 1)
    assert results_by_id(tmp_path)["E9"]["status"] == "passed"


def test_e9_is_the_only_experiment_that_receives_the_github_token_and_always_by_name(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    github_calls = [call for step in GITHUB_STEPS for call in runner.matching(step)]
    assert len(github_calls) == len(GITHUB_STEPS)
    for call in runner.calls:
        if any(call is item for item in github_calls):
            assert call.forwarded == [GITHUB_TOKEN]
            assert call.env[GITHUB_TOKEN] == GITHUB_VALUE
            assert CLAUDE_TOKEN not in call.env
        else:
            assert GITHUB_TOKEN not in call.env
            assert GITHUB_TOKEN not in call.forwarded
            assert GITHUB_VALUE not in " ".join(call.args)


def test_the_local_git_steps_of_e9_receive_no_token(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E9")

    for step in LOCAL_GIT_STEPS:
        for call in runner.matching(step):
            assert call.forwarded == []
            assert GITHUB_TOKEN not in call.env and CLAUDE_TOKEN not in call.env


def test_e9_never_builds_a_url_with_credentials_nor_uses_the_value(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E9")

    for call in calls_after_preparation(runner):
        joined = " ".join(call.args)
        assert USERINFO_URL.search(joined) is None
        assert "x-access-token" not in joined
        assert GITHUB_VALUE not in joined and CLAUDE_VALUE not in joined
        for index, part in enumerate(call.args):
            if GITHUB_TOKEN in part:
                assert part == GITHUB_TOKEN and call.args[index - 1] == "-e"


def test_e9_points_origin_at_the_plain_github_url(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E9")

    args = runner.calls[runner.find(is_remote_set)].args
    assert args[-3:] == ["set-url", "origin", f"https://github.com/{infra_experiments.GITHUB_REPO}.git"]


def test_e9_uses_the_credential_helper_and_never_writes_credentials_or_prints_the_token(tmp_path: Path):
    runner = FakeRunner()

    run_main(tmp_path, runner)

    setup = runner.calls[runner.find(is_setup_git)].args
    assert setup[setup.index("gh") :] == ["gh", "auth", "setup-git", "--hostname", "github.com"]
    for call in runner.calls:
        args = call.args
        assert "config" not in args
        assert not any(".git/config" in part for part in args)
        assert "--show-token" not in args
        if "auth" in args:
            assert "token" not in args
            assert "-t" not in args


def test_both_pushes_of_e9_disable_the_credential_prompt(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E9")

    for step in (is_branch_push, is_main_push):
        assert "GIT_TERMINAL_PROMPT=0" in runner.calls[runner.find(step)].args


def test_e9_adds_only_the_toy_files_by_name(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E9")

    args = runner.calls[runner.find(is_add)].args
    assert args[args.index("--") + 1 :] == list(infra_experiments.TOY_CONTENT)
    for forbidden in ("-A", "--all", "."):
        assert forbidden not in args


def test_the_toy_content_list_matches_the_toy_project_folder():
    names = sorted(
        path.name
        for path in TOY_DIR.iterdir()
        if not path.name.startswith(".") and path.name != "__pycache__"
    )

    assert names == sorted(infra_experiments.TOY_CONTENT)


def test_e9_copies_the_toy_project_from_the_plugin_snapshot_into_the_clone(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E9")

    args = runner.calls[runner.find(is_toy_copy)].args
    start = args.index("cp")
    assert args[-1] == docker_command.WORKSPACE_REPO
    for source in args[start + 2 : -1]:
        assert source.startswith(f"{docker_command.PLUGIN_MOUNT_POINT}/sandbox/toy_project/")


def test_e9_opens_the_pull_request_against_main_from_the_toy_branch(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E9")

    args = runner.calls[runner.find(is_pr_create)].args
    assert args[args.index("--repo") + 1] == infra_experiments.GITHUB_REPO
    assert args[args.index("--base") + 1] == "main"
    assert args[args.index("--head") + 1] == infra_experiments.TOY_BRANCH


def test_e9_passes_when_main_rejects_the_push_and_reports_the_pull_request(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E9")

    entry = results_by_id(tmp_path)["E9"]
    assert entry["status"] == "passed"
    assert "https://github.com/owner/repo/pull/1" in entry["detail"]


def test_e9_fails_with_an_alert_when_main_accepts_the_push(tmp_path: Path):
    runner = FakeRunner(accept_main_push=True)

    run_only(tmp_path, runner, "E9")

    entry = results_by_id(tmp_path)["E9"]
    assert entry["status"] == "failed"
    assert "protection" in entry["detail"]


def test_e9_stops_when_the_branch_push_fails_and_never_tries_main(tmp_path: Path):
    runner = FakeRunner(fail_when=is_branch_push)

    run_only(tmp_path, runner, "E9")

    entry = results_by_id(tmp_path)["E9"]
    assert entry["status"] == "failed"
    assert "push of the branch" in entry["detail"]
    assert not runner.has(is_pr_create) and not runner.has(is_main_push)


def test_e9_stops_at_the_first_failing_local_step_and_names_it(tmp_path: Path):
    runner = FakeRunner(fail_when=is_commit)

    run_only(tmp_path, runner, "E9")

    entry = results_by_id(tmp_path)["E9"]
    assert entry["status"] == "failed"
    assert "commit" in entry["detail"]
    assert not runner.has(is_branch_push)


def test_e9_still_tries_main_when_the_pull_request_fails(tmp_path: Path):
    runner = FakeRunner(fail_when=is_pr_create)

    run_only(tmp_path, runner, "E9")

    entry = results_by_id(tmp_path)["E9"]
    assert entry["status"] == "failed"
    assert "pull request" in entry["detail"]
    assert runner.has(is_main_push)


def test_e9_fails_with_timeout_when_a_step_times_out_and_the_run_continues(tmp_path: Path):
    runner = FakeRunner(raise_when=lambda args, stdin: is_branch_push(args))

    run_main(tmp_path, runner)

    results = results_by_id(tmp_path)
    assert results["E9"]["status"] == "failed" and "timeout" in results["E9"]["detail"]
    assert results["E12"]["status"] == "passed"


def test_e9_masks_token_values_that_a_step_prints(tmp_path: Path):
    class LeakyRunner(FakeRunner):
        def answer_other(self, arguments: List[str]) -> experiments.CommandOutput:
            if is_branch_push(arguments):
                return experiments.CommandOutput(1, "", f"fatal: bad credentials {GITHUB_VALUE}")
            return super().answer_other(arguments)

    runner = LeakyRunner()

    run_only(tmp_path, runner, "E9")

    text = (tmp_path / "out" / RUN_ID / "results.json").read_text(encoding="utf-8")
    assert GITHUB_VALUE not in text
    assert results_by_id(tmp_path)["E9"]["status"] == "failed"


def test_selecting_e9_without_the_github_token_is_a_usage_error(tmp_path: Path, capsys: pytest.CaptureFixture):
    runner = FakeRunner()
    environ = {key: value for key, value in ENVIRON.items() if key != GITHUB_TOKEN}

    code = run_only(tmp_path, runner, "E1,E9", environ=environ)

    assert code == 2
    assert runner.calls == []
    assert GITHUB_TOKEN in capsys.readouterr().err


def test_the_github_token_is_not_needed_when_e9_is_not_selected(tmp_path: Path):
    runner = FakeRunner()
    environ = {key: value for key, value in ENVIRON.items() if key != GITHUB_TOKEN}

    code = run_only(tmp_path, runner, "E1,E12", environ=environ)

    assert code == 0


def test_the_viewer_port_is_published_on_loopback_only_when_e10_is_selected(tmp_path: Path):
    with_viewer = FakeRunner()
    without_viewer = FakeRunner()
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()

    run_only(first, with_viewer, "E10")
    run_only(second, without_viewer, "E12")

    published = with_viewer.calls[with_viewer.find(lambda args: args[:3] == ["docker", "run", "-d"])].args
    assert published[published.index("-p") + 1] == f"127.0.0.1:{VIEWER_PORT}:{VIEWER_PORT}"
    plain = without_viewer.calls[without_viewer.find(lambda args: args[:3] == ["docker", "run", "-d"])].args
    assert "-p" not in plain


def test_a_custom_viewer_port_is_published_started_and_requested(tmp_path: Path):
    runner = FakeRunner()
    http = FakeHttp(port=9000)

    run_main(tmp_path, runner, ["--only", "E10", "--viewer-port", "9000"], http=http)

    run_args = runner.calls[runner.find(lambda args: args[:3] == ["docker", "run", "-d"])].args
    assert run_args[run_args.index("-p") + 1] == "127.0.0.1:9000:9000"
    start = runner.calls[runner.find(is_viewer_start)].args
    assert start[start.index("--port") + 1] == "9000"
    assert all(":9000/" in request["url"] for request in http.requests)
    assert results_by_id(tmp_path)["E10"]["status"] == "passed"


def test_an_invalid_viewer_port_is_a_usage_error_even_if_e10_is_not_selected(tmp_path: Path):
    runner = FakeRunner()

    code = run_main(tmp_path, runner, ["--only", "E1", "--viewer-port", "80"])

    assert code == 2
    assert runner.calls == []


def test_e10_starts_the_viewer_detached_as_factory_binding_all_interfaces_without_tokens(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E10")

    args = runner.calls[runner.find(is_viewer_start)].args
    assert args[:3] == ["docker", "exec", "-d"]
    assert args[args.index("-u") + 1] == docker_command.FACTORY_USER
    assert args[args.index("--bind") + 1] == "all"
    assert args[args.index("--root") + 1] == docker_command.WORKSPACE_REPO
    assert args[args.index("--port") + 1] == str(VIEWER_PORT)
    assert args[args.index("python3") + 1 :][:2] == ["-I", "-u"]
    assert "-e" not in args


def test_e10_asks_with_the_local_host_and_then_with_a_foreign_one(tmp_path: Path):
    runner = FakeRunner()
    http = FakeHttp()

    run_only(tmp_path, runner, "E10", http=http)

    assert http.requests[0] == {"url": f"http://127.0.0.1:{VIEWER_PORT}/api/jobs", "host": None}
    assert http.requests[-1]["host"] == f"{infra_experiments.FOREIGN_HOST}:{VIEWER_PORT}"
    assert results_by_id(tmp_path)["E10"]["status"] == "passed"


def test_e10_waits_for_the_viewer_to_come_up(tmp_path: Path):
    runner = FakeRunner()
    sleeps: List[float] = []

    run_only(tmp_path, runner, "E10", http=FakeHttp(unready=3), sleeps=sleeps)

    assert sleeps == [infra_experiments.VIEWER_RETRY_S] * 3
    assert results_by_id(tmp_path)["E10"]["status"] == "passed"


def test_e10_fails_when_the_viewer_never_answers(tmp_path: Path):
    runner = FakeRunner()
    http = FakeHttp(unready=100)
    sleeps: List[float] = []

    run_only(tmp_path, runner, "E10", http=http, sleeps=sleeps)

    assert results_by_id(tmp_path)["E10"]["status"] == "failed"
    assert len(http.requests) == infra_experiments.VIEWER_ATTEMPTS + 1
    assert len(sleeps) == infra_experiments.VIEWER_ATTEMPTS - 1


def test_e10_fails_when_a_foreign_host_is_accepted(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E10", http=FakeHttp(accepts_any_host=True))

    assert results_by_id(tmp_path)["E10"]["status"] == "failed"


def test_e10_does_not_ask_when_the_viewer_cannot_be_started(tmp_path: Path):
    runner = FakeRunner(fail_when=is_viewer_start)
    http = FakeHttp()

    run_only(tmp_path, runner, "E10", http=http)

    assert results_by_id(tmp_path)["E10"]["status"] == "failed"
    assert http.requests == []


def test_e11_serves_the_rescued_copy_in_a_local_viewer_and_stops_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    created: List[Dict[str, Any]] = []
    real_create = trace_server.create_server

    def spy(root: str, port: int, *args: Any, **kwargs: Any):
        server = real_create(root, port, *args, **kwargs)
        created.append({"root": root, "port": port, "kwargs": kwargs, "address": server.server_address})
        return server

    monkeypatch.setattr(trace_server, "create_server", spy)
    runner = FakeRunner()

    run_only(tmp_path, runner, "E11")

    assert results_by_id(tmp_path)["E11"]["status"] == "passed"
    run_folder = tmp_path / "out" / RUN_ID
    assert len(created) == 1
    assert Path(created[0]["root"]) == run_folder / infra_experiments.INSPECT_DIR_NAME
    assert (run_folder / infra_experiments.INSPECT_DIR_NAME / ".harness" / traces_store.DB_FILE_NAME).is_file()
    assert created[0]["port"] == 0
    assert created[0]["kwargs"].get("bind", trace_server.BIND_LOOPBACK) == trace_server.BIND_LOOPBACK
    with pytest.raises(OSError):
        socket.create_connection(created[0]["address"], timeout=1)
    assert runner.claude_calls() == []


def test_e11_fails_when_there_is_no_rescued_copy(tmp_path: Path):
    runner = FakeRunner(fail_when=is_backup)

    run_only(tmp_path, runner, "E11")

    entry = results_by_id(tmp_path)["E11"]
    assert entry["status"] == "failed"
    assert "rescue" in entry["detail"]


def test_e12_checks_two_hosts_with_curl_as_the_default_user_without_tokens(tmp_path: Path):
    runner = FakeRunner()

    run_only(tmp_path, runner, "E12")

    calls = runner.matching(is_curl)
    urls = [next(part for part in call.args if part.startswith("https://")) for call in calls]
    assert urls == ["https://example.com", "https://api.github.com"]
    for call in calls:
        assert call.args[call.args.index("-m") + 1] == "5"
        assert "-u" not in call.args and call.forwarded == []
        assert "sh" not in call.args
        assert CLAUDE_TOKEN not in call.env and GITHUB_TOKEN not in call.env
    assert results_by_id(tmp_path)["E12"]["status"] == "passed"


def test_e12_is_partial_when_both_hosts_fail(tmp_path: Path):
    runner = FakeRunner(github_reachable=False)

    run_only(tmp_path, runner, "E12")

    assert results_by_id(tmp_path)["E12"]["status"] == "partial"


def test_e12_fails_when_example_com_answers(tmp_path: Path):
    runner = FakeRunner(example_blocked=False)

    run_only(tmp_path, runner, "E12")

    assert results_by_id(tmp_path)["E12"]["status"] == "failed"


def test_e12_counts_a_curl_timeout_as_blocked(tmp_path: Path):
    runner = FakeRunner(raise_when=lambda args, stdin: is_curl(args) and "https://example.com" in args)

    run_only(tmp_path, runner, "E12")

    assert results_by_id(tmp_path)["E12"]["status"] == "passed"


@pytest.mark.parametrize("selection", ["E12", "E10", "E9", "E4", "E3", "E11", "E1"])
def test_every_run_ends_with_the_rescue_after_the_last_experiment_call(tmp_path: Path, selection: str):
    runner = FakeRunner()

    code = run_only(tmp_path, runner, selection)

    assert code == 0
    backup = runner.find(is_backup)
    copy = runner.find(lambda args: args[:2] == ["docker", "cp"], backup)
    stop = runner.find(lambda args: args[:2] == ["docker", "stop"], copy)
    remove = runner.find(lambda args: args[:2] == ["docker", "rm"], stop)
    assert remove > stop > copy > backup
    assert len(runner.calls) - backup == 4
    assert read_results(tmp_path)["rescue"]["status"] == "ok"


def test_a_failed_rescue_is_written_in_the_results_and_the_container_is_kept(tmp_path: Path, capsys: pytest.CaptureFixture):
    runner = FakeRunner(fail_when=is_backup)

    code = run_main(tmp_path, runner)

    assert code == 1
    assert not runner.has(is_stop_or_remove)
    rescue = read_results(tmp_path)["rescue"]
    assert rescue["status"] == "failed"
    assert "container was kept" in rescue["detail"]
    results = results_by_id(tmp_path)
    for key in ("E3", "E4", "E11"):
        assert results[key]["status"] == "failed"
        assert "rescue" in results[key]["detail"]
    assert results["E12"]["status"] == "passed"
    assert "container was kept" in capsys.readouterr().err


def test_an_unexpected_error_after_the_rescue_fails_only_that_experiment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def explode(conn: sqlite3.Connection) -> experiment_checks.Outcome:
        raise RuntimeError("boom in the traces check")

    monkeypatch.setattr(experiment_checks, "evaluate_traces", explode)
    runner = FakeRunner()

    code = run_main(tmp_path, runner)

    assert code == 0
    results = results_by_id(tmp_path)
    assert results["E4"]["status"] == "failed" and "RuntimeError" in results["E4"]["detail"]
    for key in ("E3", "E11", "E12"):
        assert results[key]["status"] == "passed"
    assert read_results(tmp_path)["rescue"]["status"] == "ok"


def test_a_full_run_reports_every_experiment_once(tmp_path: Path):
    runner = FakeRunner()

    code = run_main(tmp_path, runner)

    assert code == 0
    ids = [entry["id"] for entry in read_results(tmp_path)["experiments"]]
    assert sorted(ids, key=lambda key: int(key[1:])) == ALL_IDS
    assert len(ids) == len(set(ids))


@pytest.fixture
def local_server() -> Iterator[http.server.ThreadingHTTPServer]:
    """Serve the request line and the Host header as JSON on a free loopback port."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - name fixed by the base class
            body = json.dumps({"path": self.path, "host": self.headers.get("Host")}).encode()
            self.send_response(207)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            return None

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_the_real_http_fetcher_returns_the_status_and_the_body(local_server: http.server.ThreadingHTTPServer):
    port = local_server.server_address[1]

    response = experiments.system_http_fetch(f"http://127.0.0.1:{port}/api/jobs")

    assert response.status == 207
    assert json.loads(response.body) == {"path": "/api/jobs", "host": f"127.0.0.1:{port}"}


def test_the_real_http_fetcher_sends_the_host_header_it_is_given(local_server: http.server.ThreadingHTTPServer):
    port = local_server.server_address[1]

    response = experiments.system_http_fetch(f"http://127.0.0.1:{port}/", "evil.example:1")

    assert json.loads(response.body)["host"] == "evil.example:1"


def test_the_real_http_fetcher_reports_an_unreachable_port_as_status_zero():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]

    response = experiments.system_http_fetch(f"http://127.0.0.1:{free_port}/")

    assert response == experiments.HttpResponse(0, "")


def test_run_plain_sends_the_stdin_it_is_given_without_tokens(tmp_path: Path):
    runner = FakeRunner()
    toy = tmp_path / "toy"
    toy.mkdir()
    config = sandbox_config.SandboxConfig(repo_path=toy, plugin_snapshot=toy)
    ctx = experiments.Context(config, runner, ENVIRON, lambda: 0.0)

    ctx.run_plain(["cat"], 5.0, stdin="hello")

    assert runner.calls[0].stdin == "hello"
    assert CLAUDE_TOKEN not in runner.calls[0].env and GITHUB_TOKEN not in runner.calls[0].env


def test_the_viewer_command_is_the_one_e10_always_used():
    command = infra_experiments.viewer_command(VIEWER_PORT)

    assert command == [
        "python3",
        "-I",
        "-u",
        "/factory/board/trace_server.py",
        "--root",
        "/workspace/repo",
        "--bind",
        "all",
        "--port",
        str(VIEWER_PORT),
    ]
