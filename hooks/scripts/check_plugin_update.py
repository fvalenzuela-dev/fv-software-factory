#!/usr/bin/env python3
"""SessionStart hook helpers that detect a newer published version of the plugin.

This module holds the pure version logic (reading the installed version from
``plugin.json``, parsing ``MAJOR.MINOR.PATCH`` strings and comparing them), the
daily check cache, the remote version lookup through ``git`` and the hook entry
point. It uses only the standard library and never raises on malformed input or
external failures: the hook always exits with code 0 and stays silent on errors.
"""

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

PLUGIN_MANIFEST_RELATIVE_PATH = os.path.join(".claude-plugin", "plugin.json")
VERSION_KEY = "version"
VERSION_PATTERN = re.compile(r"([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})")
CACHE_FILE_NAME = "update-check.json"
CACHE_TEMP_PREFIX = "update-check-"
CACHE_TEMP_SUFFIX = ".tmp"
CHECKED_AT_KEY = "checked_at"
REMOTE_VERSION_KEY = "remote_version"
CHECK_INTERVAL_SECONDS = 86400
PLUGIN_NAME = "fabrica"
MARKETPLACE_NAME = "fabrica-marketplace"
KNOWN_MARKETPLACES_RELATIVE_PATH = os.path.join("plugins", "known_marketplaces.json")
DEFAULT_MARKETPLACE_RELATIVE_PATH = os.path.join("plugins", "marketplaces", MARKETPLACE_NAME)
INSTALL_LOCATION_KEY = "installLocation"
GIT_EXECUTABLE = "git"
GIT_TIMEOUT_SECONDS = 5
GIT_SUCCESS_EXIT_CODE = 0
BARE_REPOSITORY_NAME = "update-check-repo"
PLUGIN_MANIFEST_GIT_PATH = ".claude-plugin/plugin.json"
OPTION_PREFIX = "-"
NO_PROMPT_VARIABLE = "GIT_TERMINAL_PROMPT"
NO_PROMPT_VALUE = "0"
SSH_COMMAND_VARIABLE = "GIT_SSH_COMMAND"
SSH_BATCH_MODE_COMMAND = "ssh -o BatchMode=yes"
TOTAL_CHECK_SECONDS = 8
PLUGIN_ROOT_VARIABLE = "CLAUDE_PLUGIN_ROOT"
PLUGIN_DATA_VARIABLE = "CLAUDE_PLUGIN_DATA"
CONFIG_DIR_VARIABLE = "CLAUDE_CONFIG_DIR"
DEFAULT_CONFIG_DIR_NAME = ".claude"
HOME_SHORTCUT = "~"
SUCCESS_EXIT_CODE = 0
SYSTEM_MESSAGE_KEY = "systemMessage"
UPDATE_MESSAGE_TEMPLATE = (
    "Hay una actualización de la fábrica disponible: {installed} → {remote}. "
    "Para instalarla: /plugin marketplace update " + MARKETPLACE_NAME + " "
    "y luego /plugin update " + PLUGIN_NAME + "@" + MARKETPLACE_NAME + ". "
    "Luego ejecute /reload-plugins o reinicie Claude Code."
)


def parse_version(text):
    """Convert a ``MAJOR.MINOR.PATCH`` string into a tuple of integers.

    Returns ``None`` when the value is not a string or does not match the
    accepted format (pre-releases and prefixes such as ``v`` are rejected).
    """
    if not isinstance(text, str):
        return None
    match = VERSION_PATTERN.fullmatch(text)
    if match is None:
        return None
    return tuple(int(part) for part in match.groups())


def is_newer(remote, installed):
    """Return True when ``remote`` is strictly newer than ``installed``.

    Both arguments are version strings; if either one is invalid the result is
    False so that no notice is shown on doubtful data.
    """
    remote_parts = parse_version(remote)
    installed_parts = parse_version(installed)
    if remote_parts is None or installed_parts is None:
        return False
    return remote_parts > installed_parts


def read_installed_version(plugin_root):
    """Read the installed plugin version from ``<plugin_root>/.claude-plugin/plugin.json``.

    Returns the version string, or ``None`` if the file is missing, unreadable,
    is not a JSON object, or has no valid ``version`` value.
    """
    manifest_path = os.path.join(plugin_root, PLUGIN_MANIFEST_RELATIVE_PATH)
    try:
        with open(manifest_path, "r", encoding="utf-8") as manifest_file:
            manifest = json.load(manifest_file)
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    version = manifest.get(VERSION_KEY)
    if parse_version(version) is None:
        return None
    return version


def load_cache(data_dir):
    """Read the check cache stored in ``<data_dir>/update-check.json``.

    Returns a dict with ``checked_at`` (number) and ``remote_version`` (string
    or ``None``), or ``None`` when the file is missing, unreadable, corrupt,
    has missing or wrongly typed keys or a non-finite timestamp, so callers treat it as "no cache".
    """
    cache_path = os.path.join(data_dir, CACHE_FILE_NAME)
    try:
        with open(cache_path, "r", encoding="utf-8") as cache_file:
            cache = json.load(cache_file)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(cache, dict):
        return None
    checked_at = cache.get(CHECKED_AT_KEY)
    if isinstance(checked_at, bool) or not isinstance(checked_at, (int, float)):
        return None
    if isinstance(checked_at, float) and not math.isfinite(checked_at):
        return None
    if REMOTE_VERSION_KEY not in cache:
        return None
    remote_version = cache[REMOTE_VERSION_KEY]
    if remote_version is not None and not isinstance(remote_version, str):
        return None
    return {CHECKED_AT_KEY: checked_at, REMOTE_VERSION_KEY: remote_version}


def save_cache(data_dir, checked_at, remote_version):
    """Persist the check result in ``<data_dir>/update-check.json``.

    Creates ``data_dir`` when needed and writes through a temporary file plus
    ``os.replace`` so readers never see a partial file. Write failures are
    swallowed: the cache is an optimisation and must never break the session.
    """
    cache = {CHECKED_AT_KEY: checked_at, REMOTE_VERSION_KEY: remote_version}
    temp_path = None
    try:
        os.makedirs(data_dir, exist_ok=True)
        descriptor, temp_path = tempfile.mkstemp(
            prefix=CACHE_TEMP_PREFIX, suffix=CACHE_TEMP_SUFFIX, dir=data_dir
        )
        try:
            temp_file = os.fdopen(descriptor, "w", encoding="utf-8")
        except OSError:
            os.close(descriptor)
            raise
        with temp_file:
            json.dump(cache, temp_file)
        os.replace(temp_path, os.path.join(data_dir, CACHE_FILE_NAME))
    except (OSError, TypeError, ValueError):
        remove_quietly(temp_path)


def remove_quietly(path):
    """Delete ``path`` if it is set and exists, ignoring any OS error."""
    if path is None:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def is_check_due(cache, now):
    """Return True when the remote version should be queried again.

    ``cache`` is the result of ``load_cache`` and ``now`` is the current epoch
    time in seconds, injected so callers and tests control the clock. A missing
    cache, a timestamp in the future or an age of at least
    ``CHECK_INTERVAL_SECONDS`` all make the check due. The age is compared
    without subtracting the cached value, so huge integers never overflow a float.
    """
    if cache is None:
        return True
    checked_at = cache[CHECKED_AT_KEY]
    if checked_at > now:
        return True
    return checked_at <= now - CHECK_INTERVAL_SECONDS


def find_marketplace_dir(config_dir):
    """Locate the marketplace clone that Claude Code keeps for this plugin.

    Uses ``installLocation`` from ``<config_dir>/plugins/known_marketplaces.json``
    when it points to an existing directory; otherwise falls back to the default
    ``<config_dir>/plugins/marketplaces/fabrica-marketplace``. Returns ``None``
    when neither exists or ``config_dir`` is not a string. The registry file is
    internal to Claude Code, so any unexpected content is ignored.
    """
    if not isinstance(config_dir, str):
        return None
    registry_path = os.path.join(config_dir, KNOWN_MARKETPLACES_RELATIVE_PATH)
    try:
        with open(registry_path, "r", encoding="utf-8") as registry_file:
            registry = json.load(registry_file)
    except (OSError, ValueError, RecursionError):
        registry = None
    entry = registry.get(MARKETPLACE_NAME) if isinstance(registry, dict) else None
    install_location = entry.get(INSTALL_LOCATION_KEY) if isinstance(entry, dict) else None
    if isinstance(install_location, str) and os.path.isdir(install_location):
        return install_location
    default_dir = os.path.join(config_dir, DEFAULT_MARKETPLACE_RELATIVE_PATH)
    if os.path.isdir(default_dir):
        return default_dir
    return None


def build_git_env():
    """Return the process environment adjusted so git never waits for input.

    Disables terminal prompts and, unless the user already defines
    ``GIT_SSH_COMMAND``, makes SSH fail instead of asking for a passphrase.
    """
    env = dict(os.environ)
    env[NO_PROMPT_VARIABLE] = NO_PROMPT_VALUE
    if SSH_COMMAND_VARIABLE not in env:
        env[SSH_COMMAND_VARIABLE] = SSH_BATCH_MODE_COMMAND
    return env


def run_git(arguments, runner):
    """Run ``git`` with ``arguments`` through ``runner``.

    Returns ``(exit_code, stdout_bytes)``, or ``None`` when the command could
    not be completed at all (git missing, timeout, invalid arguments or an
    unusable result from the runner). Every failure is absorbed on purpose: the
    update check must never break the session.
    """
    try:
        result = runner(
            [GIT_EXECUTABLE] + list(arguments),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=GIT_TIMEOUT_SECONDS,
            env=build_git_env(),
            check=False,
        )
        return result.returncode, bytes(result.stdout)
    except Exception:  # pylint: disable=broad-except
        return None


def run_git_for_output(arguments, runner):
    """Run git and return its stdout bytes, or ``None`` on any failure."""
    outcome = run_git(arguments, runner)
    if outcome is None:
        return None
    exit_code, stdout = outcome
    if exit_code != GIT_SUCCESS_EXIT_CODE:
        return None
    return stdout


def get_repository_url(marketplace_dir, runner=subprocess.run):
    """Return the ``origin`` URL of the marketplace clone, or ``None``.

    Only runs the read-only ``git remote get-url origin`` inside the clone.
    """
    stdout = run_git_for_output(["-C", marketplace_dir, "remote", "get-url", "origin"], runner)
    if stdout is None:
        return None
    try:
        url = stdout.decode("utf-8").strip()
    except UnicodeDecodeError:
        return None
    return url or None


def discard_if_invalid_repository(bare_dir, runner):
    """Delete ``bare_dir`` when git positively reports it is not a repository.

    Lets a damaged repository be recreated on the next daily check. Nothing is
    deleted when git could not run at all (missing binary, timeout), because
    that says nothing about the repository state.
    """
    outcome = run_git(["--git-dir", bare_dir, "rev-parse", "--git-dir"], runner)
    if outcome is None or outcome[0] == GIT_SUCCESS_EXIT_CODE:
        return
    if os.path.isdir(bare_dir):
        shutil.rmtree(bare_dir, ignore_errors=True)
    else:
        remove_quietly(bare_dir)


def extract_manifest_version(manifest_bytes):
    """Return the valid ``version`` found in raw ``plugin.json`` bytes, or ``None``."""
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(manifest, dict):
        return None
    version = manifest.get(VERSION_KEY)
    if parse_version(version) is None:
        return None
    return version


def fetch_remote_version(repository_url, data_dir, runner=subprocess.run):
    """Return the version published in the remote default branch, or ``None``.

    Fetches ``HEAD`` with ``--depth=1`` into a private bare repository inside
    ``data_dir`` (created on first use) and reads ``plugin.json`` from
    ``FETCH_HEAD``. If the fetch or read fails and the bare repository turns out
    to be invalid, it is deleted so the next check recreates it. Any failure,
    including a missing git, a timeout or malformed data, yields ``None``.
    """
    if not isinstance(repository_url, str) or not repository_url:
        return None
    if repository_url.startswith(OPTION_PREFIX) or not isinstance(data_dir, str):
        return None
    bare_dir = os.path.join(data_dir, BARE_REPOSITORY_NAME)
    if not os.path.isdir(bare_dir):
        init_result = run_git_for_output(["init", "--bare", "--quiet", "--", bare_dir], runner)
        if init_result is None:
            discard_if_invalid_repository(bare_dir, runner)
            return None
    git_dir_option = ["--git-dir", bare_dir]
    fetched = run_git_for_output(
        git_dir_option + ["fetch", "--quiet", "--depth=1", "--", repository_url, "HEAD"], runner
    )
    manifest_bytes = None
    if fetched is not None:
        manifest_bytes = run_git_for_output(
            git_dir_option + ["show", "FETCH_HEAD:" + PLUGIN_MANIFEST_GIT_PATH], runner
        )
    if manifest_bytes is None:
        discard_if_invalid_repository(bare_dir, runner)
        return None
    return extract_manifest_version(manifest_bytes)


def with_deadline(runner, monotonic, total_seconds):
    """Wrap ``runner`` so every call shares one overall time budget.

    Each command gets the remaining time as its timeout, never more than the
    per-command limit it asked for. Once the budget is spent the wrapper raises
    ``subprocess.TimeoutExpired`` without running anything, which callers treat
    as a failure. ``monotonic`` is injected so tests do not need real waits.
    """
    deadline = monotonic() + total_seconds

    def limited_runner(command, **kwargs):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, total_seconds)
        kwargs["timeout"] = min(kwargs.get("timeout", GIT_TIMEOUT_SECONDS), remaining)
        return runner(command, **kwargs)

    return limited_runner


def build_output(installed, remote):
    """Return the hook JSON text announcing that ``remote`` replaces ``installed``.

    Only ``systemMessage`` is emitted: it is shown to the user when the session
    opens, and adding ``additionalContext`` made Claude repeat the notice.
    """
    message = UPDATE_MESSAGE_TEMPLATE.format(installed=installed, remote=remote)
    output = {SYSTEM_MESSAGE_KEY: message}
    return json.dumps(output)


def get_absolute_path(variables, name):
    """Return ``variables[name]`` when it is an absolute path string, else ``None``."""
    value = variables.get(name)
    if isinstance(value, str) and os.path.isabs(value):
        return value
    return None


def resolve_config_dir(variables):
    """Return the Claude Code configuration directory for this session."""
    configured = get_absolute_path(variables, CONFIG_DIR_VARIABLE)
    if configured is not None:
        return configured
    return os.path.join(os.path.expanduser(HOME_SHORTCUT), DEFAULT_CONFIG_DIR_NAME)


def query_remote_version(variables, data_dir, runner, monotonic):
    """Look up the published version through git within the overall time budget."""
    marketplace_dir = find_marketplace_dir(resolve_config_dir(variables))
    if marketplace_dir is None:
        return None
    limited_runner = with_deadline(runner, monotonic, TOTAL_CHECK_SECONDS)
    repository_url = get_repository_url(marketplace_dir, limited_runner)
    if repository_url is None:
        return None
    return fetch_remote_version(repository_url, data_dir, limited_runner)


def run_update_check(variables, runner, clock, monotonic):
    """Return the hook output text, or ``None`` when no notice must be shown.

    Requires ``CLAUDE_PLUGIN_ROOT`` and ``CLAUDE_PLUGIN_DATA`` as absolute
    paths. Queries the network only when the daily cache is due and stores the
    outcome (including failures) so the next sessions can reuse it.
    """
    plugin_root = get_absolute_path(variables, PLUGIN_ROOT_VARIABLE)
    data_dir = get_absolute_path(variables, PLUGIN_DATA_VARIABLE)
    if plugin_root is None or data_dir is None:
        return None
    installed = read_installed_version(plugin_root)
    if installed is None:
        return None
    now = clock()
    cache = load_cache(data_dir)
    if is_check_due(cache, now):
        remote = query_remote_version(variables, data_dir, runner, monotonic)
        save_cache(data_dir, now, remote)
    else:
        remote = cache[REMOTE_VERSION_KEY]
    if remote is None or not is_newer(remote, installed):
        return None
    return build_output(installed, remote)


def drain_input(stream):
    """Read and discard the hook payload so the caller never blocks writing it.

    An interactive terminal is never read, so running the script by hand does
    not wait for input.
    """
    try:
        if stream.isatty():
            return
        stream.read()
    except (OSError, ValueError, AttributeError):
        pass


def silence_stream(stream):
    """Point the file descriptor behind ``stream`` at the null device.

    Used after a failed write (for example a closed pipe) so the final flush of
    the interpreter cannot fail and change the exit code. Failures are ignored.
    """
    try:
        null_descriptor = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(null_descriptor, stream.fileno())
        finally:
            os.close(null_descriptor)
    except (OSError, ValueError, AttributeError):
        pass


def write_output(stream, output):
    """Write and flush ``output`` to ``stream``, silencing the stream if that fails."""
    try:
        stream.write(output)
        stream.flush()
    except OSError:
        silence_stream(stream)


def main(
    variables=None,
    runner=subprocess.run,
    clock=time.time,
    monotonic=time.monotonic,
    stdout=None,
    stdin=None,
):
    """Hook entry point: print the update notice when one applies.

    ``variables`` is the process environment mapping (defaults to the real one).
    Always returns ``SUCCESS_EXIT_CODE`` and writes nothing on failure, so a
    broken check never disturbs the session. ``KeyboardInterrupt`` and
    ``SystemExit`` are deliberately not caught. All collaborators are injectable.
    """
    try:
        drain_input(sys.stdin if stdin is None else stdin)
        source = os.environ if variables is None else variables
        output = run_update_check(source, runner, clock, monotonic)
        if output is not None:
            write_output(sys.stdout if stdout is None else stdout, output)
    except Exception:  # pylint: disable=broad-except
        pass
    return SUCCESS_EXIT_CODE


if __name__ == "__main__":
    sys.exit(main())
