"""Unit and end-to-end tests for the status line installer of the harness.

Unit tests call ``install_statusline`` and ``main`` against temporary
configuration folders. The end-to-end test runs the real script in a subprocess.
"""

import io
import json
import os
import stat
import subprocess
import sys

import pytest

from install_statusline import (
    CONFLICT_EXIT_CODE,
    INVALID_SETTINGS_EXIT_CODE,
    SUCCESS_EXIT_CODE,
    TARGET_SCRIPT_NAME,
    install_statusline,
    main,
)

REPOSITORY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALLER_PATH = os.path.join(REPOSITORY_ROOT, "statusline", "install_statusline.py")
BUNDLED_SCRIPT_PATH = os.path.join(REPOSITORY_ROOT, "statusline", "statusline.sh")
COMMAND_PATH = os.path.join(REPOSITORY_ROOT, "commands", "statusline.md")
SOURCE_CONTENT = "#!/bin/bash\necho status\n"
OTHER_COMMAND = "~/.claude/other-statusline.sh"


@pytest.fixture
def source_script(tmp_path):
    """Write a small status line script to install."""
    path = tmp_path / "source" / "statusline.sh"
    path.parent.mkdir()
    path.write_text(SOURCE_CONTENT, encoding="utf-8")
    return str(path)


@pytest.fixture
def config_dir(tmp_path):
    """Return an empty Claude Code configuration folder."""
    path = tmp_path / "config"
    path.mkdir()
    return str(path)


def read_settings(config_dir):
    with open(os.path.join(config_dir, "settings.json"), encoding="utf-8") as settings_file:
        return json.load(settings_file)


def write_settings(config_dir, content):
    with open(os.path.join(config_dir, "settings.json"), "w", encoding="utf-8") as settings_file:
        settings_file.write(content)


def target_path(config_dir):
    return os.path.join(config_dir, TARGET_SCRIPT_NAME)


def test_fresh_install_copies_an_executable_script_and_creates_the_settings(config_dir, source_script):
    exit_code, _ = install_statusline(config_dir, source_script, force=False)

    assert exit_code == SUCCESS_EXIT_CODE
    with open(target_path(config_dir), encoding="utf-8") as installed:
        assert installed.read() == SOURCE_CONTENT
    assert os.stat(target_path(config_dir)).st_mode & stat.S_IXUSR
    assert read_settings(config_dir)["statusLine"] == {
        "type": "command",
        "command": target_path(config_dir),
        "padding": 0,
    }


def test_install_keeps_the_other_settings(config_dir, source_script):
    write_settings(config_dir, json.dumps({"model": "opus", "enabledPlugins": {"x@y": True}}))

    exit_code, _ = install_statusline(config_dir, source_script, force=False)

    settings = read_settings(config_dir)
    assert exit_code == SUCCESS_EXIT_CODE
    assert settings["model"] == "opus"
    assert settings["enabledPlugins"] == {"x@y": True}
    assert settings["statusLine"]["command"] == target_path(config_dir)


def test_a_different_status_line_is_not_replaced_without_force(config_dir, source_script):
    original = json.dumps({"statusLine": {"type": "command", "command": OTHER_COMMAND}})
    write_settings(config_dir, original)

    exit_code, message = install_statusline(config_dir, source_script, force=False)

    assert exit_code == CONFLICT_EXIT_CODE
    assert OTHER_COMMAND in message
    assert "--force" in message
    with open(os.path.join(config_dir, "settings.json"), encoding="utf-8") as settings_file:
        assert settings_file.read() == original
    assert not os.path.exists(target_path(config_dir))


def test_force_replaces_a_different_status_line(config_dir, source_script):
    write_settings(config_dir, json.dumps({"statusLine": {"type": "command", "command": OTHER_COMMAND}}))

    exit_code, _ = install_statusline(config_dir, source_script, force=True)

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_settings(config_dir)["statusLine"]["command"] == target_path(config_dir)


def test_reinstalling_over_the_harness_status_line_updates_the_script(config_dir, source_script):
    install_statusline(config_dir, source_script, force=False)
    with open(source_script, "w", encoding="utf-8") as source_file:
        source_file.write("#!/bin/bash\necho new\n")

    exit_code, _ = install_statusline(config_dir, source_script, force=False)

    assert exit_code == SUCCESS_EXIT_CODE
    with open(target_path(config_dir), encoding="utf-8") as installed:
        assert installed.read() == "#!/bin/bash\necho new\n"


@pytest.mark.parametrize("content", ["{not json", "[1, 2]"])
def test_unreadable_settings_are_left_untouched(config_dir, source_script, content):
    write_settings(config_dir, content)

    exit_code, message = install_statusline(config_dir, source_script, force=True)

    assert exit_code == INVALID_SETTINGS_EXIT_CODE
    assert "settings.json" in message
    with open(os.path.join(config_dir, "settings.json"), encoding="utf-8") as settings_file:
        assert settings_file.read() == content
    assert not os.path.exists(target_path(config_dir))


def test_success_message_says_where_it_was_installed(config_dir, source_script):
    _, message = install_statusline(config_dir, source_script, force=False)

    assert target_path(config_dir) in message


def test_a_symlinked_settings_file_stays_a_link_and_its_target_is_updated(tmp_path, config_dir, source_script):
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir()
    real_settings = dotfiles / "settings.json"
    real_settings.write_text(json.dumps({"model": "opus"}), encoding="utf-8")
    link = os.path.join(config_dir, "settings.json")
    os.symlink(str(real_settings), link)

    exit_code, _ = install_statusline(config_dir, source_script, force=False)

    assert exit_code == SUCCESS_EXIT_CODE
    assert os.path.islink(link)
    updated = json.loads(real_settings.read_text(encoding="utf-8"))
    assert updated["model"] == "opus"
    assert updated["statusLine"]["command"] == target_path(config_dir)


def test_existing_settings_keep_their_permissions(config_dir, source_script):
    write_settings(config_dir, json.dumps({"model": "opus"}))
    settings_path = os.path.join(config_dir, "settings.json")
    os.chmod(settings_path, 0o640)

    install_statusline(config_dir, source_script, force=False)

    assert stat.S_IMODE(os.stat(settings_path).st_mode) == 0o640


def test_new_settings_are_readable_by_others(config_dir, source_script):
    install_statusline(config_dir, source_script, force=False)

    mode = stat.S_IMODE(os.stat(os.path.join(config_dir, "settings.json")).st_mode)
    assert mode == 0o644


def test_a_status_line_without_command_is_described_in_the_conflict(config_dir, source_script):
    write_settings(config_dir, json.dumps({"statusLine": {"type": "static"}}))

    exit_code, message = install_statusline(config_dir, source_script, force=False)

    assert exit_code == CONFLICT_EXIT_CODE
    assert "None" not in message
    assert '"type": "static"' in message


def test_the_harness_path_written_with_home_shortcut_is_not_a_conflict(tmp_path, monkeypatch, source_script):
    monkeypatch.setenv("HOME", str(tmp_path))
    config_dir = tmp_path / ".claude"
    config_dir.mkdir()
    shortcut = "~/.claude/" + TARGET_SCRIPT_NAME
    write_settings(str(config_dir), json.dumps({"statusLine": {"type": "command", "command": shortcut}}))

    exit_code, _ = install_statusline(str(config_dir), source_script, force=False)

    assert exit_code == SUCCESS_EXIT_CODE


def test_success_message_warns_when_jq_is_missing(config_dir, source_script):
    _, message = install_statusline(config_dir, source_script, force=False, find_executable=lambda name: None)

    assert "jq" in message


def test_success_message_does_not_mention_jq_when_installed(config_dir, source_script):
    _, message = install_statusline(
        config_dir, source_script, force=False, find_executable=lambda name: "/usr/bin/" + name
    )

    assert "jq" not in message


def test_main_uses_the_configured_folder_and_the_bundled_script(config_dir):
    output = io.StringIO()

    exit_code = main([], variables={"CLAUDE_CONFIG_DIR": config_dir}, stdout=output)

    assert exit_code == SUCCESS_EXIT_CODE
    with open(target_path(config_dir), encoding="utf-8") as installed, open(
        BUNDLED_SCRIPT_PATH, encoding="utf-8"
    ) as bundled:
        assert installed.read() == bundled.read()
    assert target_path(config_dir) in output.getvalue()


def test_main_falls_back_to_the_home_claude_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".claude").mkdir()

    exit_code = main([], variables={}, stdout=io.StringIO())

    assert exit_code == SUCCESS_EXIT_CODE
    assert os.path.exists(tmp_path / ".claude" / TARGET_SCRIPT_NAME)


def test_main_ignores_a_relative_config_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".claude").mkdir()

    main([], variables={"CLAUDE_CONFIG_DIR": "relative/dir"}, stdout=io.StringIO())

    assert os.path.exists(tmp_path / ".claude" / TARGET_SCRIPT_NAME)


def test_main_passes_force_and_reports_conflicts(config_dir):
    write_settings(config_dir, json.dumps({"statusLine": {"type": "command", "command": OTHER_COMMAND}}))
    variables = {"CLAUDE_CONFIG_DIR": config_dir}

    assert main([], variables=variables, stdout=io.StringIO()) == CONFLICT_EXIT_CODE
    assert main(["--force"], variables=variables, stdout=io.StringIO()) == SUCCESS_EXIT_CODE


def test_script_runs_end_to_end(config_dir):
    environment = dict(os.environ, CLAUDE_CONFIG_DIR=config_dir)

    result = subprocess.run(
        [sys.executable, INSTALLER_PATH],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )

    assert result.returncode == SUCCESS_EXIT_CODE
    assert read_settings(config_dir)["statusLine"]["command"] == target_path(config_dir)


def test_slash_command_runs_the_installer():
    with open(COMMAND_PATH, encoding="utf-8") as command_file:
        content = command_file.read()

    assert content.startswith("---\n")
    assert "description:" in content.split("---")[1]
    assert "install_statusline.py" in content
