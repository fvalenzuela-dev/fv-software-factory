"""Pure builders of the ``docker`` argument lists used by the sandbox.

Every function returns a list of strings meant for ``subprocess`` without a
shell. Nothing here runs Docker, and no token value ever appears in the
arguments: secrets are passed to ``docker exec`` by name only.
"""

import re
from typing import List, Optional, Sequence

from sandbox_config import SandboxConfig

PIDS_LIMIT = 512
INIT_FLAG = "--init"
REPO_MOUNT_POINT = "/src"
PLUGIN_MOUNT_POINT = "/factory"
READ_ONLY_SUFFIX = "ro"
VIEWER_BIND_ADDRESS = "127.0.0.1"
NETWORK_CAPABILITIES = ("NET_ADMIN", "NET_RAW")
NO_NEW_PRIVILEGES = "no-new-privileges"
PLAIN_ENVIRONMENT = ("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",)
ALLOWED_SECRET_NAMES = ("CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN")
FACTORY_USER = "factory"
WORKSPACE_REPO = "/workspace/repo"
HARNESS_DIR = f"{WORKSPACE_REPO}/.harness"
SAFE_DIRECTORY_OPTION = f"safe.directory={REPO_MOUNT_POINT}"
BUILD_CONTEXT = "sandbox/"

USER_PATTERN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(:[A-Za-z0-9_][A-Za-z0-9_.-]*)?")

EMPTY_COMMAND_MESSAGE = "command must not be empty"
INVALID_SECRET_MESSAGE = "secret name is not allowed: {name}"
INVALID_USER_MESSAGE = "user must look like 'root', '1000' or 'user:group'"


def run_args(config: SandboxConfig) -> List[str]:
    """Build the ``docker run`` arguments that start the sandbox container.

    The container is detached, has no ``--rm`` (so a failed rescue leaves it
    alive), runs Docker's init as PID 1 so orphaned processes are reaped (a
    bare ``sleep infinity`` would leave zombies until the pids limit is hit),
    mounts the repo and the plugin snapshot read-only, drops every
    capability except the network ones the firewall needs, and receives no
    tokens.

    Args:
        config: Validated sandbox settings.

    Returns:
        The argument list, starting with ``docker run -d`` and ending with the
        image name.
    """
    args = [
        "docker",
        "run",
        "-d",
        "--name",
        config.container_name,
        "--cpus",
        str(config.cpus),
        "--memory",
        config.memory,
        "--memory-swap",
        config.memory,
        "--pids-limit",
        str(PIDS_LIMIT),
        INIT_FLAG,
        "--cap-drop",
        "ALL",
    ]
    for capability in NETWORK_CAPABILITIES:
        args += ["--cap-add", capability]
    args += ["--security-opt", NO_NEW_PRIVILEGES]
    args += [
        "-v",
        f"{config.repo_path}:{REPO_MOUNT_POINT}:{READ_ONLY_SUFFIX}",
        "-v",
        f"{config.plugin_snapshot}:{PLUGIN_MOUNT_POINT}:{READ_ONLY_SUFFIX}",
    ]
    for assignment in PLAIN_ENVIRONMENT:
        args += ["-e", assignment]
    if config.viewer_port is not None:
        port = config.viewer_port
        args += ["-p", f"{VIEWER_BIND_ADDRESS}:{port}:{port}"]
    args.append(config.image)
    return args


def probe_run_args(config: SandboxConfig, host_port: int, app_port: int) -> List[str]:
    """Build the ``docker run`` arguments of a probe container: ``run_args`` plus the app port.

    The app port is published only on the loopback of the host (``127.0.0.1``), never on every
    interface. Like ``run_args`` it receives no token.

    Args:
        config: Validated sandbox settings (the container name already is the probe one).
        host_port: Free port of the host.
        app_port: Port the application listens on inside the container.

    Returns:
        The argument list, ending with the image name.
    """
    args = run_args(config)
    publish = ["-p", f"{VIEWER_BIND_ADDRESS}:{host_port}:{app_port}"]
    return args[:-1] + publish + args[-1:]


def exec_args(
    config: SandboxConfig,
    command: Sequence[str],
    user: Optional[str] = None,
    secret_names: Sequence[str] = (),
    interactive: bool = False,
    detach: bool = False,
) -> List[str]:
    """Build the ``docker exec`` arguments that run a command in the container.

    Secrets are forwarded by name only (``-e NAME``): Docker reads the value
    from the caller's environment, so it never appears in the arguments.

    Args:
        config: Validated sandbox settings.
        command: Command and arguments to run inside the container.
        user: Optional user for ``-u`` (for example ``root`` or ``1000:1000``);
            it must not start with ``-`` nor contain ``=``.
        secret_names: Names of the secrets to forward; each must be in
            ``ALLOWED_SECRET_NAMES`` and must not contain ``=``.
        interactive: Keep stdin open (``-i``) so the caller can pipe input,
            such as the prompt of a ``claude -p`` call.
        detach: Return as soon as the command starts (``-d``), for a server that keeps
            running inside the container.

    Returns:
        The argument list.

    Raises:
        ValueError: If the command is empty, a secret name is not allowed or
            the user is malformed.
    """
    if not command:
        raise ValueError(EMPTY_COMMAND_MESSAGE)
    for name in secret_names:
        if name not in ALLOWED_SECRET_NAMES:
            raise ValueError(INVALID_SECRET_MESSAGE.format(name=name))
    if user and not USER_PATTERN.fullmatch(user):
        raise ValueError(INVALID_USER_MESSAGE)
    args = ["docker", "exec"]
    if interactive:
        args.append("-i")
    if detach:
        args.append("-d")
    if user:
        args += ["-u", user]
    for name in secret_names:
        args += ["-e", name]
    args.append(config.container_name)
    args += list(command)
    return args


def stop_args(config: SandboxConfig) -> List[str]:
    """Build the ``docker stop`` arguments for the sandbox container.

    Args:
        config: Validated sandbox settings.

    Returns:
        The argument list.
    """
    return ["docker", "stop", config.container_name]


def remove_args(config: SandboxConfig) -> List[str]:
    """Build the ``docker rm`` arguments for the sandbox container.

    Args:
        config: Validated sandbox settings.

    Returns:
        The argument list.
    """
    return ["docker", "rm", config.container_name]


def clone_args(config: SandboxConfig) -> List[List[str]]:
    """Build the commands that prepare the working clone inside the container.

    Both run as the unprivileged factory user. ``safe.directory`` is set only
    for the read-only ``/src`` mount (it belongs to another owner, so git would
    refuse to read it), never globally. The second command creates the
    ``.harness/`` folder that the trace hook needs before any agent runs.

    Args:
        config: Validated sandbox settings.

    Returns:
        Two argument lists to run in order: the clone and the ``mkdir``.
    """
    clone = exec_args(
        config,
        ["git", "-c", SAFE_DIRECTORY_OPTION, "clone", REPO_MOUNT_POINT, WORKSPACE_REPO],
        user=FACTORY_USER,
    )
    make_harness = exec_args(config, ["mkdir", "-p", HARNESS_DIR], user=FACTORY_USER)
    return [clone, make_harness]


def clone_branch_args(config: SandboxConfig, branch: str) -> List[str]:
    """Build the command that clones one branch of the repo inside the container.

    It runs as the unprivileged factory user, with ``safe.directory`` only for the read-only
    ``/src`` mount, like ``clone_args``.

    Args:
        config: Validated sandbox settings.
        branch: Branch to clone (the value of ``--branch``, so it cannot act as an option).

    Returns:
        The ``docker exec`` argument list.
    """
    command = [
        "git",
        "-c",
        SAFE_DIRECTORY_OPTION,
        "clone",
        "--branch",
        branch,
        "--single-branch",
        REPO_MOUNT_POINT,
        WORKSPACE_REPO,
    ]
    return exec_args(config, command, user=FACTORY_USER)


def build_args(config: SandboxConfig) -> List[str]:
    """Build the ``docker build`` arguments for the sandbox image.

    Args:
        config: Validated sandbox settings.

    Returns:
        The argument list; the build context is ``sandbox/`` only.
    """
    return ["docker", "build", "-t", config.image, BUILD_CONTEXT]
