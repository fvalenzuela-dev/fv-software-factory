"""Unit and integration tests for the git based remote lookup of check_plugin_update.

Integration tests run the real ``git`` binary against local repositories created
under ``tmp_path`` and served through ``file://`` URLs; no network is used.
"""

import json
import os
import subprocess
import types

import pytest

from check_plugin_update import (
    BARE_REPOSITORY_NAME,
    MARKETPLACE_NAME,
    fetch_remote_version,
    find_marketplace_dir,
    get_repository_url,
)

MANIFEST_RELATIVE_PATH = os.path.join(".claude-plugin", "plugin.json")


@pytest.fixture(autouse=True)
def isolated_git_environment(tmp_path, monkeypatch):
    """Keep git away from the user's global configuration and SSH settings."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)


def run_real_git(*arguments, cwd=None):
    """Run the real git with a local identity and fail loudly on errors."""
    command = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *arguments]
    subprocess.run(command, cwd=cwd, check=True, capture_output=True)


def create_origin(path, manifest_text):
    """Create a local git repository whose only commit holds ``manifest_text``."""
    path.mkdir(parents=True)
    run_real_git("init", "--quiet", cwd=path)
    if manifest_text is not None:
        manifest_path = path / MANIFEST_RELATIVE_PATH
        manifest_path.parent.mkdir()
        if isinstance(manifest_text, str):
            manifest_text = manifest_text.encode("utf-8")
        manifest_path.write_bytes(manifest_text)
    else:
        (path / "README.md").write_text("no manifest", encoding="utf-8")
    run_real_git("add", ".", cwd=path)
    run_real_git("commit", "--quiet", "-m", "initial", cwd=path)
    return path.as_uri()


def manifest_with(version):
    """Return a ``plugin.json`` text declaring ``version``."""
    return json.dumps({"name": "harness", "version": version})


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


def fixed_runner(returncode, stdout=b""):
    """Return a runner that answers every command with a fixed result."""

    def runner(command, **kwargs):
        return types.SimpleNamespace(returncode=returncode, stdout=stdout)

    return runner


# ---------- find_marketplace_dir ----------


def write_registry(config_dir, content):
    """Write ``content`` (text or bytes) as the internal marketplaces registry."""
    plugins_dir = config_dir / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    data = content if isinstance(content, bytes) else content.encode("utf-8")
    (plugins_dir / "known_marketplaces.json").write_bytes(data)


def test_find_marketplace_dir_uses_install_location_from_registry(tmp_path):
    install_dir = tmp_path / "elsewhere"
    install_dir.mkdir()
    write_registry(tmp_path / "cfg", json.dumps({MARKETPLACE_NAME: {"installLocation": str(install_dir)}}))

    assert find_marketplace_dir(str(tmp_path / "cfg")) == str(install_dir)


def test_find_marketplace_dir_falls_back_to_default_when_registry_is_missing(tmp_path):
    default_dir = tmp_path / "cfg" / "plugins" / "marketplaces" / MARKETPLACE_NAME
    default_dir.mkdir(parents=True)

    assert find_marketplace_dir(str(tmp_path / "cfg")) == str(default_dir)


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        b"\xff\xfe\x00bad",
        "[]",
        "null",
        json.dumps({"other": {"installLocation": "/x"}}),
        json.dumps({MARKETPLACE_NAME: "text"}),
        json.dumps({MARKETPLACE_NAME: {"installLocation": 42}}),
        json.dumps({MARKETPLACE_NAME: {"installLocation": "/does/not/exist"}}),
        json.dumps({MARKETPLACE_NAME: {}}),
        "[" * 100000,
    ],
)
def test_find_marketplace_dir_falls_back_to_default_on_unusable_registry(tmp_path, content):
    default_dir = tmp_path / "cfg" / "plugins" / "marketplaces" / MARKETPLACE_NAME
    default_dir.mkdir(parents=True)
    write_registry(tmp_path / "cfg", content)

    assert find_marketplace_dir(str(tmp_path / "cfg")) == str(default_dir)


def test_find_marketplace_dir_falls_back_when_registry_is_a_directory(tmp_path):
    default_dir = tmp_path / "cfg" / "plugins" / "marketplaces" / MARKETPLACE_NAME
    default_dir.mkdir(parents=True)
    (tmp_path / "cfg" / "plugins" / "known_marketplaces.json").mkdir()

    assert find_marketplace_dir(str(tmp_path / "cfg")) == str(default_dir)


def test_find_marketplace_dir_returns_none_when_nothing_exists(tmp_path):
    assert find_marketplace_dir(str(tmp_path / "missing")) is None


def test_find_marketplace_dir_returns_none_when_registry_points_nowhere_and_no_default(tmp_path):
    write_registry(tmp_path, json.dumps({MARKETPLACE_NAME: {"installLocation": "/does/not/exist"}}))

    assert find_marketplace_dir(str(tmp_path)) is None


@pytest.mark.parametrize("config_dir", [None, 5, ""])
def test_find_marketplace_dir_returns_none_for_invalid_config_dir(config_dir):
    assert find_marketplace_dir(config_dir) is None


def test_find_marketplace_dir_returns_none_for_path_with_null_byte():
    assert find_marketplace_dir("bad\x00path") is None


# ---------- get_repository_url ----------


def test_get_repository_url_returns_origin_of_a_real_clone(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    clone_dir = tmp_path / "clone"
    run_real_git("clone", "--quiet", origin_url, str(clone_dir))

    assert get_repository_url(str(clone_dir)) == origin_url


def test_get_repository_url_only_runs_read_only_remote_get_url(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    clone_dir = tmp_path / "clone"
    run_real_git("clone", "--quiet", origin_url, str(clone_dir))
    spy = SpyRunner()

    get_repository_url(str(clone_dir), spy)

    assert [call[0] for call in spy.calls] == [
        ["git", "-C", str(clone_dir), "remote", "get-url", "origin"]
    ]


def test_get_repository_url_returns_none_when_directory_is_not_a_repository(tmp_path):
    assert get_repository_url(str(tmp_path)) is None


def test_get_repository_url_returns_none_when_directory_does_not_exist(tmp_path):
    assert get_repository_url(str(tmp_path / "missing")) is None


@pytest.mark.parametrize(
    "runner",
    [
        failing_runner(FileNotFoundError()),
        failing_runner(subprocess.TimeoutExpired(cmd="git", timeout=5)),
        fixed_runner(128),
        fixed_runner(0, b"\xff\xfe"),
        fixed_runner(0, b"   \n"),
        fixed_runner(0, None),
    ],
)
def test_get_repository_url_returns_none_on_any_failure(runner):
    assert get_repository_url("/some/dir", runner) is None


def test_get_repository_url_returns_none_for_path_with_null_byte():
    assert get_repository_url("bad\x00path") is None


# ---------- fetch_remote_version ----------


def test_fetch_remote_version_returns_published_version(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))

    assert fetch_remote_version(origin_url, str(tmp_path / "data")) == "0.2.0"


def test_fetch_remote_version_reuses_existing_bare_repository(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    data_dir = str(tmp_path / "data")
    fetch_remote_version(origin_url, data_dir)
    spy = SpyRunner()

    version = fetch_remote_version(origin_url, data_dir, spy)

    assert version == "0.2.0"
    assert all("init" not in call[0] for call in spy.calls)


def test_fetch_remote_version_sees_a_new_commit_on_second_call(tmp_path):
    origin_dir = tmp_path / "origin"
    origin_url = create_origin(origin_dir, manifest_with("0.2.0"))
    data_dir = str(tmp_path / "data")
    fetch_remote_version(origin_url, data_dir)
    (origin_dir / MANIFEST_RELATIVE_PATH).write_text(manifest_with("0.3.0"), encoding="utf-8")
    run_real_git("commit", "--quiet", "-am", "bump", cwd=origin_dir)

    assert fetch_remote_version(origin_url, data_dir) == "0.3.0"


@pytest.mark.parametrize(
    "manifest_text",
    [
        None,
        "{broken json",
        b"\xff\xfe\x00",
        "[]",
        json.dumps({"name": "harness"}),
        manifest_with("1.0"),
        manifest_with("1.0.0-beta"),
        json.dumps({"version": 3}),
        "[" * 100000,
    ],
)
def test_fetch_remote_version_returns_none_for_unusable_manifest(tmp_path, manifest_text):
    origin_url = create_origin(tmp_path / "origin", manifest_text)

    assert fetch_remote_version(origin_url, str(tmp_path / "data")) is None


def test_fetch_remote_version_returns_none_for_missing_origin(tmp_path):
    missing_url = (tmp_path / "missing").as_uri()

    assert fetch_remote_version(missing_url, str(tmp_path / "data")) is None


def test_fetch_remote_version_keeps_valid_bare_repository_after_network_failure(tmp_path):
    data_dir = tmp_path / "data"
    fetch_remote_version((tmp_path / "missing").as_uri(), str(data_dir))

    assert (data_dir / BARE_REPOSITORY_NAME / "HEAD").is_file()


@pytest.mark.parametrize(
    "error",
    [FileNotFoundError(), subprocess.TimeoutExpired(cmd="git", timeout=5), PermissionError(), OSError()],
)
def test_fetch_remote_version_returns_none_when_runner_raises(tmp_path, error):
    assert fetch_remote_version("file:///any", str(tmp_path / "data"), failing_runner(error)) is None


def test_fetch_remote_version_returns_none_when_git_exits_with_error(tmp_path):
    assert fetch_remote_version("file:///any", str(tmp_path / "data"), fixed_runner(1)) is None


def test_fetch_remote_version_returns_none_when_runner_result_is_unusable(tmp_path):
    def runner(command, **kwargs):
        return object()

    assert fetch_remote_version("file:///any", str(tmp_path / "data"), runner) is None


@pytest.mark.parametrize("url", [None, "", 7, "--upload-pack=touch /tmp/pwned"])
def test_fetch_remote_version_rejects_invalid_urls_without_running_git(tmp_path, url):
    spy = SpyRunner()

    assert fetch_remote_version(url, str(tmp_path / "data"), spy) is None
    assert spy.calls == []


def test_fetch_remote_version_returns_none_for_invalid_data_dir():
    assert fetch_remote_version("file:///any", None) is None


def test_fetch_remote_version_returns_none_for_data_dir_with_null_byte():
    assert fetch_remote_version("file:///any", "bad\x00dir") is None


def test_fetch_remote_version_passes_timeout_and_non_interactive_env(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    spy = SpyRunner()

    fetch_remote_version(origin_url, str(tmp_path / "data"), spy)

    assert len(spy.calls) >= 3
    for _, kwargs in spy.calls:
        assert kwargs["timeout"] == 5
        assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"


def test_fetch_remote_version_fetches_with_depth_one_and_only_head(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    spy = SpyRunner()

    fetch_remote_version(origin_url, str(tmp_path / "data"), spy)

    fetch_commands = [call[0] for call in spy.calls if "fetch" in call[0]]
    assert len(fetch_commands) == 1
    assert "--depth=1" in fetch_commands[0]
    assert fetch_commands[0][-3:] == ["--", origin_url, "HEAD"]


def test_fetch_remote_version_enables_ssh_batch_mode_when_user_has_none(tmp_path):
    spy = SpyRunner()

    fetch_remote_version("file:///any", str(tmp_path / "data"), spy)

    assert spy.calls[0][1]["env"]["GIT_SSH_COMMAND"] == "ssh -o BatchMode=yes"


def test_fetch_remote_version_keeps_the_users_ssh_command(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_SSH_COMMAND", "ssh -i custom_key")
    spy = SpyRunner()

    fetch_remote_version("file:///any", str(tmp_path / "data"), spy)

    assert spy.calls[0][1]["env"]["GIT_SSH_COMMAND"] == "ssh -i custom_key"


def test_fetch_remote_version_never_runs_git_inside_a_marketplace_clone(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    spy = SpyRunner()

    data_dir = str(tmp_path / "data")

    fetch_remote_version(origin_url, data_dir, spy)

    for command, kwargs in spy.calls:
        assert "-C" not in command
        assert "cwd" not in kwargs
        used_paths = [argument for argument in command if os.path.isabs(argument)]
        assert used_paths
        assert all(path.startswith(data_dir + os.sep) for path in used_paths)


def test_fetch_remote_version_deletes_damaged_bare_repository_and_recreates_it_next_time(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    data_dir = tmp_path / "data"
    fetch_remote_version(origin_url, str(data_dir))
    bare_dir = data_dir / BARE_REPOSITORY_NAME
    (bare_dir / "HEAD").write_text("garbage", encoding="utf-8")

    first = fetch_remote_version(origin_url, str(data_dir))
    deleted = not bare_dir.exists()
    second = fetch_remote_version(origin_url, str(data_dir))

    assert first is None
    assert deleted is True
    assert second == "0.2.0"


def test_fetch_remote_version_recovers_when_bare_path_is_an_empty_directory(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    data_dir = tmp_path / "data"
    (data_dir / BARE_REPOSITORY_NAME).mkdir(parents=True)

    first = fetch_remote_version(origin_url, str(data_dir))
    second = fetch_remote_version(origin_url, str(data_dir))

    assert first is None
    assert second == "0.2.0"


def test_fetch_remote_version_recovers_when_bare_path_is_a_file(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    bare_path = data_dir / BARE_REPOSITORY_NAME
    bare_path.write_text("not a repository", encoding="utf-8")

    first = fetch_remote_version(origin_url, str(data_dir))
    second = fetch_remote_version(origin_url, str(data_dir))

    assert first is None
    assert bare_path.is_dir()
    assert second == "0.2.0"


def test_fetch_remote_version_keeps_bare_repository_when_git_cannot_run(tmp_path):
    origin_url = create_origin(tmp_path / "origin", manifest_with("0.2.0"))
    data_dir = tmp_path / "data"
    fetch_remote_version(origin_url, str(data_dir))
    timeout = failing_runner(subprocess.TimeoutExpired(cmd="git", timeout=5))

    result = fetch_remote_version(origin_url, str(data_dir), timeout)

    assert result is None
    assert (data_dir / BARE_REPOSITORY_NAME / "HEAD").is_file()
