"""Unit tests for the pure Docker command builders."""

from pathlib import Path
from typing import List, Tuple

import pytest

import docker_command
import sandbox_config

CLAUDE_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
GITHUB_TOKEN = "GH_TOKEN"
TOKEN_NAMES = (CLAUDE_TOKEN, GITHUB_TOKEN)


@pytest.fixture
def dirs(tmp_path: Path) -> Tuple[Path, Path]:
    """Create an existing host repo directory and plugin snapshot directory."""
    repo = tmp_path / "repo"
    snapshot = tmp_path / "plugin"
    repo.mkdir()
    snapshot.mkdir()
    return repo, snapshot


def make_config(dirs: Tuple[Path, Path], **overrides) -> "sandbox_config.SandboxConfig":
    """Build a config over ``dirs`` with optional field overrides."""
    return sandbox_config.SandboxConfig(
        repo_path=dirs[0], plugin_snapshot=dirs[1], **overrides
    )


def values_after(args: List[str], flag: str) -> List[str]:
    """Return every value that directly follows ``flag`` in ``args``."""
    return [args[i + 1] for i, item in enumerate(args) if item == flag]


def test_run_args_is_detached_docker_run_with_image_last(dirs):
    config = make_config(dirs)

    args = docker_command.run_args(config)

    assert args[:3] == ["docker", "run", "-d"]
    assert args[-1] == config.image
    assert values_after(args, "--name") == [config.container_name]


def test_run_args_is_a_list_of_strings(dirs):
    args = docker_command.run_args(make_config(dirs, viewer_port=8765))

    assert isinstance(args, list)
    assert all(isinstance(item, str) for item in args)


def test_run_args_mounts_repo_and_plugin_read_only(dirs):
    args = docker_command.run_args(make_config(dirs))

    mounts = values_after(args, "-v")
    assert f"{dirs[0]}:/src:ro" in mounts
    assert f"{dirs[1]}:/factory:ro" in mounts
    assert all(mount.endswith(":ro") for mount in mounts)
    assert len(mounts) == 2


def test_run_args_sets_resource_limits_with_equal_swap(dirs):
    args = docker_command.run_args(make_config(dirs, cpus=1.5, memory="512m"))

    assert values_after(args, "--cpus") == ["1.5"]
    assert values_after(args, "--memory") == ["512m"]
    assert values_after(args, "--memory-swap") == ["512m"]
    assert values_after(args, "--pids-limit") == [str(docker_command.PIDS_LIMIT)]


def test_run_args_uses_init_to_reap_zombies(dirs):
    config = make_config(dirs)

    args = docker_command.run_args(config)

    assert args.count("--init") == 1
    assert args.index("--init") < len(args) - 1
    assert args[-1] == config.image


def test_run_args_drops_all_capabilities_and_adds_only_network_ones(dirs):
    args = docker_command.run_args(make_config(dirs))

    assert values_after(args, "--cap-drop") == ["ALL"]
    assert values_after(args, "--cap-add") == ["NET_ADMIN", "NET_RAW"]
    assert values_after(args, "--security-opt") == ["no-new-privileges"]


def test_run_args_publishes_viewer_port_on_loopback_only(dirs):
    args = docker_command.run_args(make_config(dirs, viewer_port=8765))

    assert values_after(args, "-p") == ["127.0.0.1:8765:8765"]


def test_run_args_viewer_port_follows_the_configured_value(dirs):
    args = docker_command.run_args(make_config(dirs, viewer_port=9000))

    assert values_after(args, "-p") == ["127.0.0.1:9000:9000"]


def test_run_args_without_viewer_publishes_nothing(dirs):
    args = docker_command.run_args(make_config(dirs))

    assert "-p" not in args
    assert "--publish" not in args


def test_run_args_has_no_rm_privileged_or_token_names(dirs):
    args = docker_command.run_args(make_config(dirs, viewer_port=8765))

    assert "--rm" not in args
    assert "--privileged" not in args
    for item in args:
        for name in TOKEN_NAMES:
            assert name not in item


def test_run_args_passes_only_non_secret_environment(dirs):
    args = docker_command.run_args(make_config(dirs))

    assert values_after(args, "-e") == ["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1"]


def test_exec_args_passes_token_by_name_without_value(dirs):
    config = make_config(dirs)

    args = docker_command.exec_args(
        config, ["claude", "--version"], secret_names=[CLAUDE_TOKEN]
    )

    assert values_after(args, "-e") == [CLAUDE_TOKEN]
    assert not any("=" in item for item in args[: args.index(config.container_name)])


def test_exec_args_passes_several_tokens_in_order(dirs):
    config = make_config(dirs)

    args = docker_command.exec_args(
        config, ["gh", "pr", "list"], secret_names=[GITHUB_TOKEN, CLAUDE_TOKEN]
    )

    assert values_after(args, "-e") == [GITHUB_TOKEN, CLAUDE_TOKEN]


def test_exec_args_command_follows_container_name(dirs):
    config = make_config(dirs)

    args = docker_command.exec_args(config, ["echo", "hi"])

    assert args == ["docker", "exec", config.container_name, "echo", "hi"]


@pytest.mark.parametrize(
    "bad_name", ["GH_TOKEN=abc", f"{CLAUDE_TOKEN}=x", "PATH", "HOME", "", "gh_token"]
)
def test_exec_args_rejects_names_outside_the_allowed_list(dirs, bad_name):
    with pytest.raises(ValueError, match="secret"):
        docker_command.exec_args(make_config(dirs), ["true"], secret_names=[bad_name])


def test_exec_args_adds_user_flag_when_given(dirs):
    config = make_config(dirs)

    args = docker_command.exec_args(config, ["iptables", "-L"], user="root")

    assert args == [
        "docker",
        "exec",
        "-u",
        "root",
        config.container_name,
        "iptables",
        "-L",
    ]


@pytest.mark.parametrize("user", ["root", "1000", "app:app", "1000:1000"])
def test_exec_args_accepts_user_and_group_forms(dirs, user):
    args = docker_command.exec_args(make_config(dirs), ["true"], user=user)

    assert values_after(args, "-u") == [user]


@pytest.mark.parametrize(
    "bad_user", ["-privileged", "--rm", "a=b", "root;id", "has space", "root:"]
)
def test_exec_args_rejects_invalid_user(dirs, bad_user):
    with pytest.raises(ValueError, match="user"):
        docker_command.exec_args(make_config(dirs), ["true"], user=bad_user)


def test_exec_args_has_no_stdin_flag_by_default(dirs):
    args = docker_command.exec_args(make_config(dirs), ["true"])

    assert "-i" not in args


def test_exec_args_adds_stdin_flag_before_the_container_name(dirs):
    config = make_config(dirs)

    args = docker_command.exec_args(config, ["claude", "-p"], interactive=True)

    assert args == ["docker", "exec", "-i", config.container_name, "claude", "-p"]


def test_exec_args_with_stdin_and_tokens_still_forwards_names_only(dirs):
    args = docker_command.exec_args(
        make_config(dirs),
        ["claude", "-p"],
        user="root",
        secret_names=TOKEN_NAMES,
        interactive=True,
    )

    assert "-i" in args
    assert values_after(args, "-e") == list(TOKEN_NAMES)
    assert not any("=" in item for item in args)


def test_exec_args_has_no_detach_flag_by_default(dirs):
    args = docker_command.exec_args(make_config(dirs), ["true"])

    assert "-d" not in args


def test_exec_args_adds_the_detach_flag_before_the_user_and_the_container_name(dirs):
    config = make_config(dirs)

    args = docker_command.exec_args(config, ["python3", "server.py"], user="factory", detach=True)

    assert args == ["docker", "exec", "-d", "-u", "factory", config.container_name, "python3", "server.py"]


def test_exec_args_without_user_has_no_user_flag(dirs):
    args = docker_command.exec_args(make_config(dirs), ["true"])

    assert "-u" not in args


def test_exec_args_rejects_empty_command(dirs):
    with pytest.raises(ValueError, match="command"):
        docker_command.exec_args(make_config(dirs), [])


def test_exec_args_is_a_list_of_strings(dirs):
    args = docker_command.exec_args(
        make_config(dirs), ["true"], user="factory", secret_names=[GITHUB_TOKEN]
    )

    assert isinstance(args, list)
    assert all(isinstance(item, str) for item in args)


def test_stop_args_targets_the_container(dirs):
    config = make_config(dirs)

    assert docker_command.stop_args(config) == ["docker", "stop", config.container_name]


def test_remove_args_targets_the_container(dirs):
    config = make_config(dirs)

    assert docker_command.remove_args(config) == ["docker", "rm", config.container_name]


def test_clone_args_clones_src_as_factory_with_safe_directory_only_for_src(dirs):
    config = make_config(dirs)

    clone, _ = docker_command.clone_args(config)

    assert clone == [
        "docker",
        "exec",
        "-u",
        "factory",
        config.container_name,
        "git",
        "-c",
        "safe.directory=/src",
        "clone",
        "/src",
        "/workspace/repo",
    ]


def test_clone_args_then_creates_the_harness_folder_as_factory(dirs):
    config = make_config(dirs)

    _, make_harness = docker_command.clone_args(config)

    assert make_harness == [
        "docker",
        "exec",
        "-u",
        "factory",
        config.container_name,
        "mkdir",
        "-p",
        "/workspace/repo/.harness",
    ]


def test_clone_args_are_lists_of_strings_without_tokens_or_root(dirs):
    commands = docker_command.clone_args(make_config(dirs))

    for command in commands:
        assert all(isinstance(item, str) for item in command)
        assert "-e" not in command
        assert "root" not in command
        assert not any(name in command for name in TOKEN_NAMES)


def test_build_args_builds_the_image_from_the_sandbox_folder(dirs):
    config = make_config(dirs, image="mi-imagen")

    args = docker_command.build_args(config)

    assert args == ["docker", "build", "-t", "mi-imagen", "sandbox/"]


def test_probe_run_args_publishes_the_app_port_only_on_loopback(dirs):
    config = make_config(dirs, container_name="fabrica-probar-x")

    args = docker_command.probe_run_args(config, 40000, 8000)

    assert values_after(args, "-p") == ["127.0.0.1:40000:8000"]
    assert not any("0.0.0.0" in item for item in args)
    assert args[-1] == config.image
    assert values_after(args, "--name") == ["fabrica-probar-x"]


def test_probe_run_args_keeps_the_limits_of_run_args_and_names_no_token(dirs):
    config = make_config(dirs)

    args = docker_command.probe_run_args(config, 40000, 8000)

    base = docker_command.run_args(config)
    assert set(base) <= set(args)
    assert not any(name in item for item in args for name in TOKEN_NAMES)


def test_clone_branch_args_clones_the_given_branch_as_factory(dirs):
    config = make_config(dirs)

    args = docker_command.clone_branch_args(config, "feature/mi-app")

    assert args[:2] == ["docker", "exec"]
    assert values_after(args, "-u") == ["factory"]
    clone = args[args.index("clone") :]
    assert clone[:4] == ["clone", "--branch", "feature/mi-app", "--single-branch"]
    assert clone[-2:] == ["/src", "/workspace/repo"]
    assert not any(name in item for item in args for name in TOKEN_NAMES)
