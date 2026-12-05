#!/usr/bin/env python3
"""Install the harness status line into the Claude Code user settings.

Copies ``statusline.sh`` (next to this file) to a stable path inside the Claude
Code configuration folder, so plugin updates do not break the setting, and
points ``statusLine`` in ``settings.json`` at it. A different status line is
only replaced with ``--force``; an unreadable ``settings.json`` is never touched.
"""

import json
import os
import shutil
import stat
import sys
import tempfile

TARGET_SCRIPT_NAME = "harness-statusline.sh"
SETTINGS_FILE_NAME = "settings.json"
BUNDLED_SCRIPT_NAME = "statusline.sh"
STATUS_LINE_KEY = "statusLine"
COMMAND_KEY = "command"
COMMAND_TYPE = "command"
STATUS_LINE_PADDING = 0
FORCE_OPTION = "--force"
CONFIG_DIR_VARIABLE = "CLAUDE_CONFIG_DIR"
DEFAULT_CONFIG_DIR_NAME = ".claude"
HOME_SHORTCUT = "~"
SETTINGS_TEMP_PREFIX = "settings-"
NEW_SETTINGS_MODE = 0o644
JQ_EXECUTABLE = "jq"
EXECUTABLE_BITS = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
SUCCESS_EXIT_CODE = 0
CONFLICT_EXIT_CODE = 1
INVALID_SETTINGS_EXIT_CODE = 2
INSTALLED_MESSAGE = (
    "Status line del harness instalada en {target}. "
    "Se verá en la próxima respuesta o al reiniciar Claude Code."
)
CONFLICT_MESSAGE = (
    "Ya existe otra status line configurada ({current}). "
    "No se modificó nada. Para reemplazarla, ejecute el instalador con " + FORCE_OPTION + "."
)
INVALID_SETTINGS_MESSAGE = (
    "No se pudo leer {path} como un objeto JSON. No se modificó nada; "
    "corrija el archivo y vuelva a intentarlo."
)
JQ_MISSING_NOTE = (
    " Atención: no se encontró jq, que la status line necesita; instálelo "
    "(por ejemplo, brew install jq) para que muestre los datos."
)


def read_settings(settings_path):
    """Return the settings dict, ``{}`` when the file is missing, or ``None`` if unreadable."""
    if not os.path.exists(settings_path):
        return {}
    try:
        with open(settings_path, "r", encoding="utf-8") as settings_file:
            settings = json.load(settings_file)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(settings, dict):
        return None
    return settings


def write_settings(settings_path, settings):
    """Write ``settings`` atomically through a temporary file and ``os.replace``.

    A symlinked ``settings.json`` (for example, kept in a dotfiles repository)
    stays a link: its target is replaced. The file keeps its permissions; a new
    one gets ``NEW_SETTINGS_MODE`` instead of the private mode of ``mkstemp``.
    """
    real_path = os.path.realpath(settings_path)
    try:
        mode = stat.S_IMODE(os.stat(real_path).st_mode)
    except OSError:
        mode = NEW_SETTINGS_MODE
    descriptor, temp_path = tempfile.mkstemp(prefix=SETTINGS_TEMP_PREFIX, dir=os.path.dirname(real_path))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as temp_file:
            json.dump(settings, temp_file, indent=2, ensure_ascii=False)
            temp_file.write("\n")
        os.chmod(temp_path, mode)
        os.replace(temp_path, real_path)
    except BaseException:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


def describe_status_line(current):
    """Return the configured command, or the whole value as JSON when it has none."""
    command = current.get(COMMAND_KEY) if isinstance(current, dict) else None
    if isinstance(command, str):
        return command
    return json.dumps(current, ensure_ascii=False)


def is_same_path(command, target_path):
    """Return True when ``command`` names ``target_path``, ``~`` shortcut included."""
    return os.path.normpath(os.path.expanduser(command)) == os.path.normpath(target_path)


def install_statusline(config_dir, source_path, force, find_executable=shutil.which):
    """Install ``source_path`` as the status line of ``config_dir``.

    Returns ``(exit_code, message)``. Nothing is written when the settings are
    unreadable or, without ``force``, when another status line is configured.
    ``find_executable`` is injected so tests decide whether jq is installed.
    """
    settings_path = os.path.join(config_dir, SETTINGS_FILE_NAME)
    target_path = os.path.join(config_dir, TARGET_SCRIPT_NAME)
    settings = read_settings(settings_path)
    if settings is None:
        message = INVALID_SETTINGS_MESSAGE.format(path=settings_path)
        return INVALID_SETTINGS_EXIT_CODE, message
    current = settings.get(STATUS_LINE_KEY)
    current_command = describe_status_line(current)
    if current is not None and not is_same_path(current_command, target_path) and not force:
        message = CONFLICT_MESSAGE.format(current=current_command)
        return CONFLICT_EXIT_CODE, message
    os.makedirs(config_dir, exist_ok=True)
    shutil.copyfile(source_path, target_path)
    os.chmod(target_path, os.stat(target_path).st_mode | EXECUTABLE_BITS)
    settings[STATUS_LINE_KEY] = {
        "type": COMMAND_TYPE,
        COMMAND_KEY: target_path,
        "padding": STATUS_LINE_PADDING,
    }
    write_settings(settings_path, settings)
    message = INSTALLED_MESSAGE.format(target=target_path)
    if find_executable(JQ_EXECUTABLE) is None:
        message += JQ_MISSING_NOTE
    return SUCCESS_EXIT_CODE, message


def resolve_config_dir(variables):
    """Return ``CLAUDE_CONFIG_DIR`` when it is absolute, else ``~/.claude``."""
    configured = variables.get(CONFIG_DIR_VARIABLE)
    if isinstance(configured, str) and os.path.isabs(configured):
        return configured
    return os.path.join(os.path.expanduser(HOME_SHORTCUT), DEFAULT_CONFIG_DIR_NAME)


def main(argv=None, variables=None, stdout=None):
    """Command line entry point; ``--force`` replaces another status line."""
    arguments = sys.argv[1:] if argv is None else argv
    source = os.environ if variables is None else variables
    output = sys.stdout if stdout is None else stdout
    source_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), BUNDLED_SCRIPT_NAME)
    exit_code, message = install_statusline(
        resolve_config_dir(source), source_path, force=FORCE_OPTION in arguments
    )
    output.write(message + "\n")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
