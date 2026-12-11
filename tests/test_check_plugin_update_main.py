"""Unit, end-to-end and configuration tests for the SessionStart hook of check_plugin_update.

Unit tests inject fake collaborators into ``main``. End-to-end tests run the real
script in a subprocess against local repositories served through ``file://``;
no network is used.
"""

import io
import json
import os
import subprocess
import sys
import time
import types

import pytest

from check_plugin_update import (
    BARE_REPOSITORY_NAME,
    CHECK_INTERVAL_SECONDS,
    DEFAULT_MARKETPLACE_RELATIVE_PATH,
    MARKETPLACE_NAME,
    build_output,
    drain_input,
    load_cache,
    main,
    save_cache,
    silence_stream,
    with_deadline,
)

REPOSITORY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(REPOSITORY_ROOT, "hooks", "scripts", "check_plugin_update.py")
HOOKS_JSON_PATH = os.path.join(REPOSITORY_ROOT, "hooks", "hooks.json")
MANIFEST_RELATIVE_PATH = os.path.join(".claude-plugin", "plugin.json")
NOW = 1_800_000_000
EXPECTED_MESSAGE = (
    "Hay una actualización de la fábrica disponible: 0.1.0 → 0.2.0. "
    "Para instalarla: /plugin marketplace update fabrica-marketplace "
    "y luego /plugin update fabrica@fabrica-marketplace. "
    "Luego ejecute /reload-plugins o reinicie Claude Code."
)


@pytest.fixture(autouse=True)
def isolated_git_environment(tmp_path, monkeypatch):
    """Keep git away from the user's global configuration and SSH settings."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)


class SpyRunner:
    """Runner that records every call and delegates to the real subprocess."""

    def __init__(self):
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        return subprocess.run(command, **kwargs)


def failing_runner(error):
    """Return a runner that always raises ``error``."""

    def runner(command, **kwargs):
        raise error

    return runner


def write_plugin_root(path, version="0.1.0"):
    """Create a plugin root whose manifest declares ``version``."""
    manifest_path = path / MANIFEST_RELATIVE_PATH
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps({"name": "harness", "version": version}), encoding="utf-8")
    return str(path)


def run_real_git(*arguments, cwd=None):
    """Run the real git with a local identity and fail loudly on errors."""
    command = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *arguments]
    subprocess.run(command, cwd=cwd, check=True, capture_output=True)


def create_marketplace(tmp_path, remote_version, marketplace_name=MARKETPLACE_NAME):
    """Create a local origin and a clone of it where Claude Code keeps marketplaces.

    Returns the configuration directory that holds the clone.
    """
    origin = tmp_path / "origin"
    manifest_path = origin / MANIFEST_RELATIVE_PATH
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps({"version": remote_version}), encoding="utf-8")
    run_real_git("init", "--quiet", cwd=origin)
    run_real_git("add", ".", cwd=origin)
    run_real_git("commit", "--quiet", "-m", "initial", cwd=origin)
    config_dir = tmp_path / "config"
    clone_dir = config_dir / "plugins" / "marketplaces" / marketplace_name
    clone_dir.parent.mkdir(parents=True)
    run_real_git("clone", "--quiet", origin.as_uri(), str(clone_dir))
    return str(config_dir)


@pytest.fixture
def session(tmp_path):
    """Return the variables, data directory and clock of a fresh session on 0.1.0."""
    plugin_root = write_plugin_root(tmp_path / "plugin")
    data_dir = str(tmp_path / "data")
    variables = {
        "CLAUDE_PLUGIN_ROOT": plugin_root,
        "CLAUDE_PLUGIN_DATA": data_dir,
        "CLAUDE_CONFIG_DIR": str(tmp_path / "config"),
    }
    return types.SimpleNamespace(variables=variables, data_dir=data_dir, tmp_path=tmp_path)


def run_main(session, runner=None, clock=None, variables=None):
    """Run ``main`` with injected collaborators and return ``(exit_code, stdout_text)``."""
    stdout = io.StringIO()
    code = main(
        variables=session.variables if variables is None else variables,
        runner=runner or SpyRunner(),
        clock=clock or (lambda: NOW),
        stdout=stdout,
        stdin=io.StringIO(""),
    )
    return code, stdout.getvalue()


# ---------- build_output ----------


def test_build_output_contains_only_the_system_message():
    output = json.loads(build_output("0.1.0", "0.2.0"))

    assert output == {"systemMessage": EXPECTED_MESSAGE}


LEGACY_MARKETPLACE_NAME = "harness-marketplace"
EXPECTED_MARKETPLACE_NAME = "fabrica-marketplace"


def test_marketplace_name_is_the_one_of_the_factory():
    assert MARKETPLACE_NAME == EXPECTED_MARKETPLACE_NAME


def test_default_marketplace_path_ends_with_the_factory_marketplace():
    assert DEFAULT_MARKETPLACE_RELATIVE_PATH.endswith(os.path.join("marketplaces", EXPECTED_MARKETPLACE_NAME))


def test_main_stays_silent_when_only_the_legacy_marketplace_has_a_newer_version(session):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(
        session.tmp_path, "0.9.0", marketplace_name=LEGACY_MARKETPLACE_NAME
    )

    code, stdout = run_main(session)

    assert code == 0
    assert stdout == ""


# ---------- main: notice decisions ----------


def test_main_prints_notice_when_remote_is_newer(session):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(session.tmp_path, "0.2.0")

    code, stdout = run_main(session)

    assert code == 0
    assert json.loads(stdout)["systemMessage"] == EXPECTED_MESSAGE
    assert load_cache(session.data_dir) == {"checked_at": NOW, "remote_version": "0.2.0"}


@pytest.mark.parametrize("remote_version", ["0.1.0", "0.0.9"])
def test_main_stays_silent_when_remote_is_equal_or_lower(session, remote_version):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(session.tmp_path, remote_version)

    code, stdout = run_main(session)

    assert code == 0
    assert stdout == ""
    assert load_cache(session.data_dir) == {"checked_at": NOW, "remote_version": remote_version}


def test_main_notifies_from_fresh_cache_without_running_git(session):
    save_cache(session.data_dir, NOW - 60, "0.2.0")
    spy = SpyRunner()

    code, stdout = run_main(session, runner=spy)

    assert code == 0
    assert json.loads(stdout)["systemMessage"] == EXPECTED_MESSAGE
    assert spy.calls == []
    assert load_cache(session.data_dir)["checked_at"] == NOW - 60


def test_main_stays_silent_when_fresh_cache_equals_installed_version(session):
    save_cache(session.data_dir, NOW - 60, "0.1.0")
    spy = SpyRunner()

    code, stdout = run_main(session, runner=spy)

    assert code == 0
    assert stdout == ""
    assert spy.calls == []


def test_main_stays_silent_when_fresh_cache_records_a_failed_check(session):
    save_cache(session.data_dir, NOW - 60, None)
    spy = SpyRunner()

    code, stdout = run_main(session, runner=spy)

    assert code == 0
    assert stdout == ""
    assert spy.calls == []


def test_main_queries_again_and_refreshes_checked_at_when_cache_is_expired(session):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(session.tmp_path, "0.3.0")
    save_cache(session.data_dir, NOW - CHECK_INTERVAL_SECONDS, "0.2.0")

    code, stdout = run_main(session)

    assert code == 0
    assert "0.1.0 → 0.3.0" in json.loads(stdout)["systemMessage"]
    assert load_cache(session.data_dir) == {"checked_at": NOW, "remote_version": "0.3.0"}


def test_main_records_failed_check_as_null_and_stays_silent(session):
    code, stdout = run_main(session)

    assert code == 0
    assert stdout == ""
    assert load_cache(session.data_dir) == {"checked_at": NOW, "remote_version": None}


def test_main_records_null_when_git_is_missing(session):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(session.tmp_path, "0.2.0")

    code, stdout = run_main(session, runner=failing_runner(FileNotFoundError()))

    assert code == 0
    assert stdout == ""
    assert load_cache(session.data_dir) == {"checked_at": NOW, "remote_version": None}


def test_main_stays_silent_when_installed_version_is_unreadable(session):
    os.remove(os.path.join(session.variables["CLAUDE_PLUGIN_ROOT"], MANIFEST_RELATIVE_PATH))
    spy = SpyRunner()

    code, stdout = run_main(session, runner=spy)

    assert code == 0
    assert stdout == ""
    assert spy.calls == []


def test_main_uses_default_config_dir_under_home_when_variable_is_missing(session, tmp_path):
    del session.variables["CLAUDE_CONFIG_DIR"]
    home_config = create_marketplace(tmp_path, "0.2.0")
    os.rename(home_config, str(tmp_path / "home" / ".claude"))

    code, stdout = run_main(session)

    assert code == 0
    assert json.loads(stdout)["systemMessage"] == EXPECTED_MESSAGE


def test_main_ignores_relative_config_dir(session, tmp_path, monkeypatch):
    working_dir = tmp_path / "cwd"
    working_dir.mkdir()
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    os.rename(create_marketplace(source_dir, "0.2.0"), str(working_dir / "relative_config"))
    monkeypatch.chdir(working_dir)
    session.variables["CLAUDE_CONFIG_DIR"] = "relative_config"
    spy = SpyRunner()

    code, stdout = run_main(session, runner=spy)

    assert code == 0
    assert stdout == ""
    assert spy.calls == []
    assert load_cache(session.data_dir) == {"checked_at": NOW, "remote_version": None}


# ---------- main: required variables ----------


@pytest.mark.parametrize("missing", ["CLAUDE_PLUGIN_DATA", "CLAUDE_PLUGIN_ROOT"])
def test_main_stays_silent_without_querying_when_a_variable_is_missing(session, missing):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(session.tmp_path, "0.2.0")
    del session.variables[missing]
    spy = SpyRunner()

    code, stdout = run_main(session, runner=spy)

    assert code == 0
    assert stdout == ""
    assert spy.calls == []
    assert not os.path.exists(session.data_dir)


@pytest.mark.parametrize("value", ["relative_data", "", None, 7])
def test_main_ignores_plugin_data_that_is_not_an_absolute_path(session, tmp_path, monkeypatch, value):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(tmp_path, "0.2.0")
    working_dir = tmp_path / "cwd"
    working_dir.mkdir()
    monkeypatch.chdir(working_dir)
    session.variables["CLAUDE_PLUGIN_DATA"] = value
    spy = SpyRunner()

    code, stdout = run_main(session, runner=spy)

    assert code == 0
    assert stdout == ""
    assert spy.calls == []
    assert os.listdir(working_dir) == []


@pytest.mark.parametrize("value", ["relative_root", "", None, 7])
def test_main_ignores_plugin_root_that_is_not_an_absolute_path(session, tmp_path, monkeypatch, value):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(tmp_path, "0.2.0")
    working_dir = tmp_path / "cwd"
    working_dir.mkdir()
    write_plugin_root(working_dir / "relative_root")
    write_plugin_root(working_dir)
    monkeypatch.chdir(working_dir)
    session.variables["CLAUDE_PLUGIN_ROOT"] = value
    spy = SpyRunner()

    code, stdout = run_main(session, runner=spy)

    assert code == 0
    assert stdout == ""
    assert spy.calls == []
    assert not os.path.exists(session.data_dir)


# ---------- main: failures ----------


class BrokenVariables(dict):
    """Environment mapping whose lookups fail unexpectedly."""

    def get(self, key, default=None):
        raise RuntimeError("boom")


def test_main_swallows_unexpected_exception_from_the_environment(session):
    code, stdout = run_main(session, variables=BrokenVariables())

    assert code == 0
    assert stdout == ""


def test_main_swallows_unexpected_exception_from_the_clock(session):
    def broken_clock():
        raise RuntimeError("boom")

    code, stdout = run_main(session, clock=broken_clock)

    assert code == 0
    assert stdout == ""


def test_main_swallows_failure_when_writing_the_output(session):
    save_cache(session.data_dir, NOW - 60, "0.2.0")

    class BrokenStream:
        def write(self, text):
            raise OSError("closed")

    code = main(
        variables=session.variables,
        runner=SpyRunner(),
        clock=lambda: NOW,
        stdout=BrokenStream(),
        stdin=io.StringIO(""),
    )

    assert code == 0


@pytest.mark.parametrize("interruption", [KeyboardInterrupt, SystemExit])
def test_main_does_not_swallow_interruptions(session, interruption):
    def interrupted_clock():
        raise interruption()

    with pytest.raises(interruption):
        run_main(session, clock=interrupted_clock)


# ---------- main: stdin ----------


@pytest.mark.parametrize("payload", ["", "{not json", '{"hook_event_name": "SessionStart"}'])
def test_main_ignores_any_stdin_payload(session, payload):
    save_cache(session.data_dir, NOW - 60, "0.2.0")
    stdout = io.StringIO()

    code = main(
        variables=session.variables,
        runner=SpyRunner(),
        clock=lambda: NOW,
        stdout=stdout,
        stdin=io.StringIO(payload),
    )

    assert code == 0
    assert json.loads(stdout.getvalue())["systemMessage"] == EXPECTED_MESSAGE


def test_drain_input_consumes_the_stream():
    stream = io.StringIO("payload")

    drain_input(stream)

    assert stream.read() == ""


class FakeTerminal(io.StringIO):
    """Stream that claims to be an interactive terminal and fails if it is read."""

    def isatty(self):
        return True

    def read(self, size=-1):
        raise AssertionError("a terminal must not be read")


def test_drain_input_does_not_read_an_interactive_terminal():
    drain_input(FakeTerminal("payload"))


def test_silence_stream_redirects_the_descriptor_to_the_null_device(tmp_path):
    target_path = tmp_path / "target.txt"

    with open(target_path, "w", encoding="utf-8") as target:
        silence_stream(target)
        target.write("lost")
        target.flush()

    assert target_path.read_text(encoding="utf-8") == ""


def test_silence_stream_ignores_streams_without_a_descriptor():
    silence_stream(io.StringIO())


@pytest.mark.parametrize("stream", [None, io.StringIO()])
def test_drain_input_never_raises(stream):
    if stream is not None:
        stream.close()

    drain_input(stream)


# ---------- with_deadline ----------


class FakeMonotonic:
    """Controllable monotonic clock."""

    def __init__(self, start=100.0):
        self.value = start

    def __call__(self):
        return self.value


def recording_runner(clock, seconds_per_call=0.0):
    """Return ``(runner, timeouts)``; each call records its timeout and advances ``clock``."""
    timeouts = []

    def runner(command, **kwargs):
        timeouts.append(kwargs["timeout"])
        clock.value += seconds_per_call
        return "done"

    return runner, timeouts


def test_with_deadline_caps_each_command_at_its_own_limit_when_budget_is_large():
    clock = FakeMonotonic()
    runner, timeouts = recording_runner(clock)

    limited = with_deadline(runner, clock, 8)
    result = limited(["git"], timeout=5)

    assert result == "done"
    assert timeouts == [5]


def test_with_deadline_shrinks_timeout_to_remaining_budget():
    clock = FakeMonotonic()
    runner, timeouts = recording_runner(clock, seconds_per_call=4.0)

    limited = with_deadline(runner, clock, 8)
    limited(["git"], timeout=5)
    limited(["git"], timeout=5)
    with pytest.raises(subprocess.TimeoutExpired):
        limited(["git"], timeout=5)

    assert timeouts == [5, 4.0]


def test_with_deadline_defaults_to_five_seconds_when_no_timeout_is_given():
    clock = FakeMonotonic()
    runner, timeouts = recording_runner(clock)

    with_deadline(runner, clock, 8)(["git"])

    assert timeouts == [5]


def test_with_deadline_raises_and_skips_the_command_when_budget_is_spent():
    clock = FakeMonotonic()
    runner, timeouts = recording_runner(clock)
    limited = with_deadline(runner, clock, 8)
    clock.value += 8

    with pytest.raises(subprocess.TimeoutExpired):
        limited(["git"], timeout=5)

    assert timeouts == []


def test_main_aborts_as_failure_when_the_overall_budget_runs_out(session):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(session.tmp_path, "0.2.0")
    clock = FakeMonotonic()
    calls = []

    def slow_runner(command, **kwargs):
        calls.append(command)
        clock.value += 100
        return subprocess.run(command, **kwargs)

    stdout = io.StringIO()
    code = main(
        variables=session.variables,
        runner=slow_runner,
        clock=lambda: NOW,
        monotonic=clock,
        stdout=stdout,
        stdin=io.StringIO(""),
    )

    assert code == 0
    assert stdout.getvalue() == ""
    assert len(calls) == 1
    assert load_cache(session.data_dir) == {"checked_at": NOW, "remote_version": None}


def test_main_passes_remaining_time_as_timeout_to_every_git_command(session):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(session.tmp_path, "0.2.0")
    spy = SpyRunner()

    run_main(session, runner=spy)

    assert len(spy.calls) >= 3
    for _, kwargs in spy.calls:
        assert 0 < kwargs["timeout"] <= 5


# ---------- end to end ----------


def run_script(session, stdin_text="", variables=None):
    """Run the real script in a subprocess and return the completed process."""
    child_variables = dict(os.environ)
    child_variables.update(session.variables if variables is None else variables)
    return subprocess.run(
        [sys.executable, SCRIPT_PATH],
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=child_variables,
        timeout=60,
        check=False,
    )


def test_script_prints_notice_json_and_exits_zero_when_remote_is_newer(session):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(session.tmp_path, "0.2.0")

    result = run_script(session, stdin_text='{"hook_event_name": "SessionStart"}')

    assert result.returncode == 0
    assert result.stderr == ""
    output = json.loads(result.stdout)
    assert output == {"systemMessage": EXPECTED_MESSAGE}
    assert os.path.isdir(os.path.join(session.data_dir, BARE_REPOSITORY_NAME))


def test_script_with_fresh_cache_notifies_without_refreshing_it(session):
    seeded_at = time.time() - 60
    save_cache(session.data_dir, seeded_at, "0.2.0")

    result = run_script(session)

    assert json.loads(result.stdout)["systemMessage"] == EXPECTED_MESSAGE
    assert load_cache(session.data_dir) == {"checked_at": seeded_at, "remote_version": "0.2.0"}


def test_script_exits_zero_with_empty_stderr_when_stdout_is_a_closed_pipe(session):
    save_cache(session.data_dir, time.time() - 60, "0.2.0")
    child_variables = dict(os.environ)
    child_variables.update(session.variables)
    read_end, write_end = os.pipe()
    os.close(read_end)

    try:
        result = subprocess.run(
            [sys.executable, SCRIPT_PATH],
            input="",
            stdout=write_end,
            stderr=subprocess.PIPE,
            text=True,
            env=child_variables,
            timeout=60,
            check=False,
        )
    finally:
        os.close(write_end)

    assert result.returncode == 0
    assert result.stderr == ""


def test_script_is_silent_when_remote_is_not_newer(session):
    session.variables["CLAUDE_CONFIG_DIR"] = create_marketplace(session.tmp_path, "0.1.0")

    result = run_script(session)

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_script_is_silent_without_plugin_variables(session):
    result = run_script(session, variables={"CLAUDE_PLUGIN_ROOT": "", "CLAUDE_PLUGIN_DATA": ""})

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert not os.path.exists(session.data_dir)


def test_script_is_silent_with_invalid_stdin_and_no_marketplace(session):
    result = run_script(session, stdin_text="{not json")

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


# ---------- hooks.json ----------


@pytest.fixture(scope="module")
def hooks_config():
    """Return the parsed ``hooks/hooks.json``."""
    with open(HOOKS_JSON_PATH, "r", encoding="utf-8") as hooks_file:
        return json.load(hooks_file)


def test_hooks_json_keeps_both_pre_tool_use_scripts_unchanged(hooks_config):
    pre_tool_use = hooks_config["hooks"]["PreToolUse"]

    assert pre_tool_use[0]["matcher"] == "*"
    assert pre_tool_use[0]["hooks"][:2] == [
        {
            "type": "command",
            "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/protect_secrets.py"',
            "timeout": 10,
        },
        {
            "type": "command",
            "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/block_remote_databases.py"',
            "timeout": 10,
        },
    ]


def test_hooks_json_registers_session_start_on_startup_with_short_timeout(hooks_config):
    session_start = hooks_config["hooks"]["SessionStart"]

    assert session_start[0]["matcher"] == "startup"
    assert session_start[0]["hooks"] == [
        {
            "type": "command",
            "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/check_plugin_update.py"',
            "timeout": 10,
        }
    ]
