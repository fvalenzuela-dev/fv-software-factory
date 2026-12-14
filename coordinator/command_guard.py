"""The guard every launched command passes through, and the one text for a failed process.

This is a leaf module: it imports only ``process_runner`` and the standard library, so both ``git_client``
(the push) and ``closing`` (the pull request) can use it without an import cycle. ``check_arguments``
refuses any ``merge`` or force-like token before something is launched (D111): a merge is always a
person's decision. ``outcome_problem`` is the single translation of a ``ProcessOutcome`` into a message
(timeout, command not found, other exit code); the caller gives the texts and how to clean ``stderr``.
"""

from dataclasses import dataclass
from typing import Callable, Optional, Sequence

import process_runner

MERGE_TOKEN = "merge"
FORBIDDEN_OPTIONS = ("--force", "-f", "--auto", "--admin", "--mirror", "--all", "--tags", "--delete", "-d")
GH_COMMAND = "gh"
GH_SUBCOMMANDS = ["pr", "create"]
GH_COMMAND_PREFIX = [GH_COMMAND, *GH_SUBCOMMANDS]
GH_PR_LIST_PREFIX = [GH_COMMAND, "pr", "list"]
ALLOWED_GH_PREFIXES = (GH_COMMAND_PREFIX, GH_PR_LIST_PREFIX)
COMMAND_PREVIEW_TOKENS = 3
FORBIDDEN_TOKEN_MESSAGE = "forbidden argument: {token}"
NOT_PR_CREATE_MESSAGE = "only 'gh pr create' and 'gh pr list' are allowed, got: {command}"


def check_arguments(args: Sequence[str]) -> None:
    """Refuse a command that merges, forces, mirrors or deletes (D111). Tokens are compared, not substrings.

    A token fails if it is exactly ``merge`` or is, or starts with, a forbidden option. The words inside a
    value are fine: ``--title=fusionar merge`` and ``--head=feature/merge-x`` are accepted. A ``gh``
    command must be ``gh pr create`` or ``gh pr list`` (to look for the open pull request of a branch).

    Args:
        args: The command that is about to be launched.

    Raises:
        ValueError: If a token is forbidden or a ``gh`` command is neither ``gh pr create`` nor ``gh pr list``.
    """
    for token in args:
        if token == MERGE_TOKEN or token.startswith(FORBIDDEN_OPTIONS):
            raise ValueError(FORBIDDEN_TOKEN_MESSAGE.format(token=token))
    if args and args[0] == GH_COMMAND and not any(list(args[:len(prefix)]) == prefix for prefix in ALLOWED_GH_PREFIXES):
        raise ValueError(NOT_PR_CREATE_MESSAGE.format(command=" ".join(args[:COMMAND_PREVIEW_TOKENS])))


@dataclass(frozen=True)
class OutcomeMessages:
    """The texts that describe a failed process.

    Attributes:
        timeout: Text when the timeout expired.
        unavailable: Text when the command could not be started.
        failed: Template with ``{code}`` and ``{detail}`` for any other non-zero exit code.
    """

    timeout: str
    unavailable: str
    failed: str


def outcome_problem(
    outcome: process_runner.ProcessOutcome, messages: OutcomeMessages, clean: Callable[[str], str],
) -> Optional[str]:
    """Return why a process failed, or ``None`` if it ended with code 0 and no timeout.

    The timeout wins over any exit code, then the command-not-found code, then any other non-zero code.

    Args:
        outcome: What ``process_runner.run_process`` returned.
        messages: The texts for each failure.
        clean: Turns ``stderr`` into one masked, trimmed line; it is called only for the generic failure.

    Returns:
        The one-line problem, or ``None`` when the process succeeded.
    """
    if outcome.timed_out:
        return messages.timeout
    if outcome.returncode == process_runner.COMMAND_NOT_FOUND_CODE:
        return messages.unavailable
    if outcome.returncode != 0:
        return messages.failed.format(code=outcome.returncode, detail=clean(outcome.stderr))
    return None
