"""Unit tests for ``coordinator/command_guard.py``: the shared guard of commands and ``ProcessOutcome`` text."""

import ast
from pathlib import Path

import pytest

import command_guard
import git_client
import process_runner

REPO = "/repo"
LEAF_FORBIDDEN_IMPORTS = {"run_log", "gates", "git_client", "closing"}
MESSAGES = command_guard.OutcomeMessages(
    timeout="timed out", unavailable="not available", failed="failed ({code}): {detail}",
)


def outcome(returncode=0, stderr="", timed_out=False):
    return process_runner.ProcessOutcome(returncode=returncode, stdout="", stderr=stderr, pid=1, timed_out=timed_out)


class Cleaner:
    """Records every text it cleans so a test can tell how many times it ran."""

    def __init__(self):
        self.calls = []

    def __call__(self, text):
        self.calls.append(text)
        return "clean:" + text


# ---------------------------------------------------------------- check_arguments


@pytest.mark.parametrize(
    "args",
    [
        ["gh", "pr", "merge", "12"],
        ["gh", "pr", "create", "merge"],
        ["gh", "pr", "create", "--auto"],
        ["gh", "pr", "create", "--admin"],
        ["gh", "pr", "create", "--force-with-lease"],
        ["gh", "pr", "create", "-f"],
        ["gh", "pr", "create", "-d"],
        ["gh", "pr", "create", "--delete"],
        ["gh", "pr", "create", "--mirror"],
        ["gh", "pr", "create", "--all"],
        ["gh", "pr", "create", "--tags"],
        ["gh", "repo", "delete"],
        ["gh", "pr"],
        ["gh"],
        ["git", "push", "--force", "origin"],
        ["git", "push", "-f", "origin"],
        ["git", "push", "--mirror"],
        ["git", "push", "--delete", "origin", "x"],
        ["git", "push", "--tags"],
        ["git", "push", "--force-if-includes"],
    ],
)
def test_check_arguments_rejects_forbidden_tokens_and_commands(args):
    with pytest.raises(ValueError):
        command_guard.check_arguments(args)


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["gh", "pr", "create", "--title=fusionar merge de listas"],
        ["gh", "pr", "create", "--head=feature/merge-x"],
        ["gh", "pr", "create", "--title=--force --admin --auto"],
        ["gh", "pr", "create", "--base=main", "--body-file", "-"],
    ],
)
def test_check_arguments_accepts_words_inside_values(args):
    command_guard.check_arguments(args)


def test_check_arguments_accepts_the_push_command_of_a_branch_that_says_merge():
    command_guard.check_arguments(git_client.push_args(REPO, "feature/merge-listas"))


def test_check_arguments_error_names_the_forbidden_token():
    with pytest.raises(ValueError, match="--admin"):
        command_guard.check_arguments(["gh", "pr", "create", "--admin"])


def test_check_arguments_messages_are_the_expected_texts():
    with pytest.raises(ValueError) as forbidden:
        command_guard.check_arguments(["gh", "pr", "create", "--admin"])
    with pytest.raises(ValueError) as wrong_command:
        command_guard.check_arguments(["gh", "pr", "view", "12", "extra"])

    assert str(forbidden.value) == "forbidden argument: --admin"
    assert str(wrong_command.value) == "only 'gh pr create' and 'gh pr list' are allowed, got: gh pr view"


def test_gh_command_prefix_is_gh_pr_create():
    assert command_guard.GH_COMMAND_PREFIX == ["gh", "pr", "create"]


# ---------------------------------------------------------------- leaf module


def test_command_guard_does_not_import_the_modules_that_would_make_a_cycle():
    tree = ast.parse(Path(command_guard.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])

    assert not imported & LEAF_FORBIDDEN_IMPORTS
    assert "process_runner" in imported


# ---------------------------------------------------------------- outcome_problem


def test_outcome_problem_is_none_for_a_clean_exit_and_does_not_clean_anything():
    clean = Cleaner()

    assert command_guard.outcome_problem(outcome(0, stderr="warning"), MESSAGES, clean) is None
    assert clean.calls == []


@pytest.mark.parametrize("code", [0, 1, process_runner.COMMAND_NOT_FOUND_CODE])
def test_outcome_problem_timeout_wins_over_any_exit_code(code):
    clean = Cleaner()

    problem = command_guard.outcome_problem(outcome(code, timed_out=True), MESSAGES, clean)

    assert problem == "timed out"
    assert clean.calls == []


def test_outcome_problem_says_unavailable_for_the_command_not_found_code():
    clean = Cleaner()

    problem = command_guard.outcome_problem(outcome(process_runner.COMMAND_NOT_FOUND_CODE), MESSAGES, clean)

    assert problem == "not available"
    assert clean.calls == []


def test_outcome_problem_formats_the_failure_with_the_code_and_the_cleaned_stderr_once():
    clean = Cleaner()

    problem = command_guard.outcome_problem(outcome(1, stderr="boom"), MESSAGES, clean)

    assert problem == "failed (1): clean:boom"
    assert clean.calls == ["boom"]


def test_outcome_problem_reports_a_negative_code_from_a_signal():
    problem = command_guard.outcome_problem(outcome(-9, stderr="killed"), MESSAGES, Cleaner())

    assert problem == "failed (-9): clean:killed"


def test_outcome_messages_are_frozen():
    with pytest.raises(Exception):
        MESSAGES.timeout = "other"


# ---------------------------------------------------------------- gh pr list


def test_check_arguments_accepts_gh_pr_list():
    command_guard.check_arguments(["gh", "pr", "list", "--head=feature/x", "--state=open", "--json=url", "--limit=1"])


@pytest.mark.parametrize(
    "args",
    [
        ["gh", "pr", "merge", "12"],
        ["gh", "api", "repos/o/r"],
        ["gh", "pr", "view", "12"],
        ["gh", "pr"],
        ["gh", "issue", "list"],
    ],
)
def test_check_arguments_still_rejects_any_other_gh_command(args):
    with pytest.raises(ValueError):
        command_guard.check_arguments(args)


def test_check_arguments_still_rejects_a_forbidden_token_in_gh_pr_list():
    with pytest.raises(ValueError):
        command_guard.check_arguments(["gh", "pr", "list", "--force"])
