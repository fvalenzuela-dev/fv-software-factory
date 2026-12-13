"""Tests for the normal behaviour of the ``block_remote_databases`` hook."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import block_remote_databases

HOOK_PATH = (
    Path(__file__).resolve().parent.parent
    / "hooks"
    / "scripts"
    / "block_remote_databases.py"
)
BLOCK_CODE = 2
ALLOW_CODE = 0


def run_hook(payload):
    """Run the hook as a subprocess with the given payload."""
    return subprocess.run(
        [sys.executable, str(HOOK_PATH)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("command", "client"),
    [
        ("psql -h db.example.com", "psql"),
        ("mysql -u root", "mysql"),
        ("redis-cli -h x", "redis-cli"),
    ],
)
def test_remote_clients_are_blocked(command, client):
    result = run_hook({"tool_input": {"command": command}})

    assert result.returncode == BLOCK_CODE
    assert result.stderr.strip() == block_remote_databases.BLOCKED_CLIENT_MESSAGE.format(
        client=client
    )


def test_connection_string_is_blocked():
    command = "echo postgresql://user:pass@host/db"

    result = run_hook({"tool_input": {"command": command}})

    assert result.returncode == BLOCK_CODE
    assert result.stderr.strip() == block_remote_databases.BLOCKED_CONNECTION_MESSAGE


def test_mcp_database_tool_is_blocked():
    tool = "mcp__postgres__query"

    result = run_hook({"tool_name": tool, "tool_input": {}})

    assert result.returncode == BLOCK_CODE
    assert result.stderr.strip() == block_remote_databases.BLOCKED_TOOL_MESSAGE.format(
        tool=tool
    )


@pytest.mark.parametrize("command", ["sqlite3 local.db", "ls -la"])
def test_local_and_harmless_commands_are_allowed(command):
    result = run_hook({"tool_input": {"command": command}})

    assert result.returncode == ALLOW_CODE
    assert result.stderr == ""


def test_empty_payload_is_allowed():
    result = run_hook({})

    assert result.returncode == ALLOW_CODE
    assert result.stderr == ""
