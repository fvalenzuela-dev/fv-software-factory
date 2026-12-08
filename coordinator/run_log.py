"""Cleaning of text that goes into a brief, and the short log of a run that Python passes along.

``clean_text`` is the only place that cleans and trims text that comes from a person or from another
agent before it reaches a brief or the log: it strips control characters, normalizes line breaks and
delegates masking and trimming to ``traces_redact.redact_text`` (rule ``S-01``). ``RunLog`` lives in
memory and only the coordinator writes to it: what happens in a run is already in ``traces.db``.

The messages a person reads are in Spanish; identifiers and docstrings are in English.
"""

import re
from dataclasses import dataclass
from typing import Any, List, Tuple

import agent_runner
import gates
import traces_redact
import verdicts

CONTROL_PATTERN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
LINE_BREAK_PATTERN = re.compile("\r\n|[\r\n\u2028\u2029\x0b\x0c\x85]")
LINE_SEPARATOR_PATTERN = re.compile("[\u2028\u2029]")
LINE_BREAK = verdicts.LINE_BREAK
MAX_RENDERED_ENTRIES = 20
ENTRY_LIMIT = traces_redact.PROMPT_LIMIT
WORD_SEPARATOR = " "
ENTRY_FORMAT = "- {actor}: {text}"
GATE_ACTOR = "compuerta {name}"
GATE_TEXT = "{outcome}"
GATE_REASONS_TEXT = "{outcome} — {reasons}"
VERDICT_TEXT = "{result} ({confidence:.2f}), {blocking_tag}: {blocking}, {minor_tag}: {minor}"
VERDICT_UNREADABLE = "veredicto ilegible"
AGENT_FAILED = "falló ({error})"
AGENT_FINISHED = "terminó"
OMITTED_MESSAGE = "Se omitieron {count} entradas anteriores."


def clean_text(text: Any, limit: int) -> str:
    """Return ``text`` without control characters, with ``\\n`` line breaks, masked and trimmed.

    Args:
        text: Text to clean; ``None`` gives an empty string.
        limit: Maximum number of characters kept (see ``traces_redact.redact_text``).

    Returns:
        The cleaned text. Tabs and line breaks are kept (U+2028 and U+2029 become line breaks);
        secrets are masked and a text longer than ``limit`` ends with the ``traces_redact`` trim marker.
    """
    if text is None:
        return ""
    unified = verdicts.normalize_line_breaks(str(text))
    unified = LINE_SEPARATOR_PATTERN.sub(LINE_BREAK, unified)
    return traces_redact.redact_text(CONTROL_PATTERN.sub("", unified), limit)


def one_line(text: Any, limit: int) -> str:
    """Return ``text`` cleaned, trimmed to ``limit`` and on a single line.

    Args:
        text: Text copied from a person, an agent or git; ``None`` gives an empty string.
        limit: Maximum number of characters kept (see ``clean_text``).

    Returns:
        The text with every line break (also ``\\x0b``, ``\\x0c`` and ``\\x85``) and every run of whitespace
        turned into one space, so it cannot start a line of its own wherever it is written.
    """
    if text is None:
        return ""
    spaced = LINE_BREAK_PATTERN.sub(WORD_SEPARATOR, str(text))
    return WORD_SEPARATOR.join(clean_text(spaced, limit).split())


@dataclass(frozen=True)
class LogEntry:
    """One line of the log: who it is about and what happened (already clean)."""

    actor: str
    text: str


class RunLog:
    """The short log of a run: what happened so far, written only by the coordinator."""

    def __init__(self) -> None:
        """Start an empty log."""
        self._entries: List[LogEntry] = []

    @property
    def entries(self) -> Tuple[LogEntry, ...]:
        """Return every entry, oldest first."""
        return tuple(self._entries)

    def add(self, actor: str, text: str) -> None:
        """Add an entry; both parts are cleaned and kept on one line of at most 300 characters."""
        self._entries.append(LogEntry(one_line(actor, ENTRY_LIMIT), one_line(text, ENTRY_LIMIT)))

    def add_gate(self, result: gates.GateResult) -> None:
        """Add the outcome of a gate and its reasons."""
        actor = GATE_ACTOR.format(name=result.name)
        if result.reasons:
            reasons = gates.REASON_SEPARATOR.join(result.reasons)
            self.add(actor, GATE_REASONS_TEXT.format(outcome=result.outcome, reasons=reasons))
        else:
            self.add(actor, GATE_TEXT.format(outcome=result.outcome))

    def add_verdict(self, reviewer: str, check: gates.VerdictCheck) -> None:
        """Add the effective verdict of the launched reviewer, with figures and never its text."""
        verdict = check.effective
        if verdict is None:
            self.add(reviewer, VERDICT_UNREADABLE)
            return
        text = VERDICT_TEXT.format(
            result=verdict.result,
            confidence=verdict.confidence,
            blocking_tag=verdicts.TAG_BLOCKING,
            blocking=len(verdict.blocking),
            minor_tag=verdicts.TAG_MINOR,
            minor=len(verdict.minor),
        )
        self.add(reviewer, text)

    def add_agent(self, run: agent_runner.AgentRun) -> None:
        """Add whether an agent finished or failed (the error code only)."""
        self.add(run.agent, AGENT_FINISHED if run.error is None else AGENT_FAILED.format(error=run.error))

    def render(self) -> str:
        """Return one line per entry (the last 20), with a line saying how many were omitted."""
        omitted = max(len(self._entries) - MAX_RENDERED_ENTRIES, 0)
        lines = [ENTRY_FORMAT.format(actor=entry.actor, text=entry.text) for entry in self._entries[omitted:]]
        if omitted:
            lines.insert(0, OMITTED_MESSAGE.format(count=omitted))
        return LINE_BREAK.join(lines)
