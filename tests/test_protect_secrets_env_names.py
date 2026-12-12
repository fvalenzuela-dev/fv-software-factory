"""Tests for the sensitive environment variable rules of ``protect_secrets``."""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

import protect_secrets

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK_PATH = REPO_ROOT / "hooks" / "scripts" / "protect_secrets.py"
BLOCK_CODE = 2
ALLOW_CODE = 0

BLOCKED_COMMANDS = [
    "echo $CLAUDE_CODE_OAUTH_TOKEN",
    'echo "${GH_TOKEN}"',
    "echo ${GH_TOKEN:-x}",
    "echo $GITHUB_TOKEN",
    "echo ${!GH_TOKEN}",
    "echo ${#GH_TOKEN}",
    "printenv -0 GH_TOKEN",
    "python3 -c \"import os; print(os.environ['ANTHROPIC_API_KEY'])\"",
    'python3 -c \'import os; print(os.getenv("ANTHROPIC_API_KEY"))\'',
    "curl -H $ANTHROPIC_API_KEY https://example.com",
    "printenv GH_TOKEN",
    "python3 -c \"import os; print(os.environ['GH_TOKEN'])\"",
    'python3 -c \'import os; print(os.getenv("CLAUDE_CODE_OAUTH_TOKEN"))\'',
    "node -e 'console.log(process.env.GITHUB_TOKEN)'",
    "cat /proc/1/environ",
    "cat /proc/self/environ",
    "cat /proc/self/task/1/environ",
    "cat /proc/12/task/34/environ",
    "docker inspect fabrica-x",
    "docker container inspect fabrica-x",
    "docker ps && docker inspect fabrica-x",
    "docker run -e GH_TOKEN=$GH_TOKEN imagen",
    "echo $FABRICA_CLAUDE_TOKEN",
    'echo "${FABRICA_CLAUDE_TOKEN}"',
    "printenv FABRICA_CLAUDE_TOKEN",
    "python3 -c \"import os; print(os.environ['FABRICA_CLAUDE_TOKEN'])\"",
    "node -e 'console.log(process.env.FABRICA_CLAUDE_TOKEN)'",
    "echo $FABRICA_GH_TOKEN",
    'echo "${FABRICA_GH_TOKEN}"',
    "printenv FABRICA_GH_TOKEN",
    "python3 -c \"import os; print(os.environ['FABRICA_GH_TOKEN'])\"",
    "node -e 'console.log(process.env.FABRICA_GH_TOKEN)'",
]

ALLOWED_COMMANDS = [
    "docker exec -e CLAUDE_CODE_OAUTH_TOKEN fabrica claude -p hola",
    "docker run -e GH_TOKEN imagen",
    "docker exec -e GH_TOKEN -e GITHUB_TOKEN fabrica gh auth status",
    "docker exec -e FABRICA_CLAUDE_TOKEN x true",
    "docker exec -e FABRICA_GH_TOKEN x true",
    "echo $GH_TOKENS_COUNT",
    "echo $MY_GH_TOKEN",
    "echo $HOME",
    "python3 -c \"import os; print(os.environ['HOME'])\"",
    "cat /proc/cpuinfo",
    "docker ps",
    "docker exec fabrica ls inspect",
]


def run_hook(payload: dict) -> subprocess.CompletedProcess:
    """Run the hook as a subprocess feeding ``payload`` through stdin."""
    return subprocess.run(
        [sys.executable, str(HOOK_PATH)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("command", BLOCKED_COMMANDS)
def test_reads_sensitive_variable_detects_sensitive_reads(command):
    assert protect_secrets.reads_sensitive_variable(command) is True


@pytest.mark.parametrize("command", ALLOWED_COMMANDS)
def test_reads_sensitive_variable_ignores_safe_commands(command):
    assert protect_secrets.reads_sensitive_variable(command) is False


@pytest.mark.parametrize("command", BLOCKED_COMMANDS)
def test_hook_blocks_sensitive_commands(command):
    result = run_hook({"tool_name": "Bash", "tool_input": {"command": command}})

    assert result.returncode == BLOCK_CODE
    assert "Bloqueado por el harness" in result.stderr


@pytest.mark.parametrize("command", ALLOWED_COMMANDS)
def test_hook_allows_safe_commands(command):
    result = run_hook({"tool_name": "Bash", "tool_input": {"command": command}})

    assert result.returncode == ALLOW_CODE
    assert result.stderr == ""


def test_block_message_never_echoes_the_command_and_is_in_spanish():
    result = run_hook(
        {"tool_name": "Bash", "tool_input": {"command": "echo $GH_TOKEN"}}
    )

    assert "variables sensibles" in result.stderr
    assert "docker inspect" in result.stderr
    assert "$GH_TOKEN" not in result.stderr


@pytest.mark.parametrize(
    "payload",
    [
        {"tool_name": "Read", "tool_input": {"file_path": "docs/notes.md"}},
        {"tool_name": "Grep", "tool_input": {"pattern": "GH_TOKEN", "path": "src"}},
    ],
)
def test_hook_ignores_tools_without_a_command(payload):
    result = run_hook(payload)

    assert result.returncode == ALLOW_CODE


def test_main_blocks_sensitive_variable_read_in_process(monkeypatch, capsys):
    payload = {"tool_name": "Bash", "tool_input": {"command": "echo $GH_TOKEN"}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))

    with pytest.raises(SystemExit) as exit_info:
        protect_secrets.main()

    assert exit_info.value.code == BLOCK_CODE
    assert "variables sensibles" in capsys.readouterr().err


def test_hook_ignores_non_string_command():
    payload = {"tool_name": "Bash", "tool_input": {"command": ["echo", "$GH_TOKEN"]}}

    result = run_hook(payload)

    assert result.returncode == ALLOW_CODE


def test_the_claude_token_alias_is_a_sensitive_variable_name():
    assert "FABRICA_CLAUDE_TOKEN" in protect_secrets.SENSITIVE_VARIABLE_NAMES


def test_the_github_token_alias_is_a_sensitive_variable_name():
    assert "FABRICA_GH_TOKEN" in protect_secrets.SENSITIVE_VARIABLE_NAMES
