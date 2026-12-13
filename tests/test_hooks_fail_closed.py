"""Tests that the security hooks fail closed on any internal error."""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

import block_remote_databases
import protect_secrets

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "hooks" / "scripts"
BLOCK_CODE = 2
ALLOW_CODE = 0
ERROR_FRAGMENT = "no pudo evaluar la llamada"
TRACEBACK_FRAGMENT = "Traceback"

SCRIPT_NAMES = ["protect_secrets.py", "block_remote_databases.py"]
MODULES = [protect_secrets, block_remote_databases]
BREAKING_FUNCTIONS = {
    "protect_secrets": "is_secret_path",
    "block_remote_databases": "find_database_client",
}

INVALID_STDINS = [
    "no es json",
    "",
    "[]",
    "null",
    json.dumps({"tool_input": ["a"]}),
    json.dumps({"tool_input": "ls"}),
    json.dumps({"tool_input": []}),
    json.dumps({"tool_input": ""}),
]
VALID_STDINS = ["{}", json.dumps({"tool_input": None})]


def run_script(script_name, stdin_text):
    """Run a hook script as a subprocess with raw stdin."""
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script_name)],
        input=stdin_text,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("script_name", SCRIPT_NAMES)
@pytest.mark.parametrize("stdin_text", INVALID_STDINS)
def test_invalid_input_blocks_with_error_message(script_name, stdin_text):
    result = run_script(script_name, stdin_text)

    assert result.returncode == BLOCK_CODE
    assert ERROR_FRAGMENT in result.stderr
    assert TRACEBACK_FRAGMENT not in result.stderr


@pytest.mark.parametrize(
    "stdin_text", [json.dumps({"tool_name": 5}), json.dumps({"tool_name": []})]
)
def test_non_text_tool_name_blocks(stdin_text):
    result = run_script("block_remote_databases.py", stdin_text)

    assert result.returncode == BLOCK_CODE
    assert ERROR_FRAGMENT in result.stderr
    assert TRACEBACK_FRAGMENT not in result.stderr


@pytest.mark.parametrize("script_name", SCRIPT_NAMES)
@pytest.mark.parametrize("stdin_text", VALID_STDINS)
def test_valid_empty_input_still_allows(script_name, stdin_text):
    result = run_script(script_name, stdin_text)

    assert result.returncode == ALLOW_CODE
    assert result.stderr == ""


@pytest.mark.parametrize("module", MODULES)
def test_unexpected_exception_blocks_with_code_two(module, monkeypatch, capsys):
    function_name = BREAKING_FUNCTIONS[module.__name__]

    def explode(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(module, function_name, explode)
    payload = {"tool_input": {"command": "ls", "file_path": "a.txt"}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))

    with pytest.raises(SystemExit) as exit_info:
        module.main()

    assert exit_info.value.code == BLOCK_CODE
    assert ERROR_FRAGMENT in capsys.readouterr().err


def test_protect_secrets_keeps_original_message_for_env_file():
    payload = json.dumps({"tool_input": {"command": "cat .env"}})

    result = run_script("protect_secrets.py", payload)

    assert result.returncode == BLOCK_CODE
    assert "puede contener secretos" in result.stderr
    assert ERROR_FRAGMENT not in result.stderr
