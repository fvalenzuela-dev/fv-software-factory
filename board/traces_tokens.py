"""Token usage read from Claude Code transcripts (JSONL files).

Transcripts have no public contract, so every field is optional: unknown shapes are
skipped and missing data is reported as zero or ``None``, never estimated. Two ideas are
kept apart:

* **Consumption** (``input_tokens``, ``output_tokens``, cache reads and writes): summed
  over the turns read, counting each ``message.id`` once because one response is split
  into several entries.
* **Occupation** (``context_tokens``): input + cache reads + cache writes of the last valid turn
  (the answer is not part of it), the size of the context window when the agent last answered.

The reading is incremental: ``read_usage`` starts at a byte offset and returns the new
offset, so a long main transcript is only read once.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ASSISTANT_TYPE = "assistant"
USER_TYPE = "user"
TOOL_USE_BLOCK = "tool_use"
TOOL_RESULT_BLOCK = "tool_result"
TEXT_BLOCK = "text"
TEXT_SEPARATOR = "\n"
META_SUFFIX = ".meta.json"
TRANSCRIPT_SUFFIX = ".jsonl"
NEWLINE = b"\n"
READ_MODE = "rb"
UTF8 = "utf-8"
USAGE_INPUT = "input_tokens"
USAGE_OUTPUT = "output_tokens"
USAGE_CACHE_READ = "cache_read_input_tokens"
USAGE_CACHE_CREATION = "cache_creation_input_tokens"
META_AGENT_TYPE = "agentType"
META_DESCRIPTION = "description"
META_TOOL_USE_ID = "toolUseId"
META_MODEL = "model"


@dataclass
class UsageSummary:
    """Totals read from a transcript.

    Attributes:
        input_tokens: Summed ``input_tokens``.
        output_tokens: Summed ``output_tokens``.
        cache_read_tokens: Summed ``cache_read_input_tokens``.
        cache_creation_tokens: Summed ``cache_creation_input_tokens``.
        context_tokens: Occupation at the last valid turn read; ``None`` when none was read.
        tool_uses: Number of distinct ``tool_use`` blocks.
        tool_use_ids: Their ids, in order of appearance.
        model: Model of the last assistant message read, if any.
        offset: Byte offset to pass to the next call; it stops before a half-written line.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    context_tokens: Optional[int] = None
    tool_uses: int = 0
    tool_use_ids: List[str] = field(default_factory=list)
    model: Optional[str] = None
    offset: int = 0


@dataclass
class AgentMeta:
    """Data of the ``agent-<id>.meta.json`` file next to a sub-agent transcript."""

    agent_type: Optional[str] = None
    description: Optional[str] = None
    tool_use_id: Optional[str] = None
    model: Optional[str] = None


def _count(value: Any) -> int:
    """Return ``value`` when it is a non-negative integer (not a bool), else 0."""
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return 0


def _text(value: Any) -> Optional[str]:
    """Return ``value`` when it is a non-empty text, else ``None``."""
    return value if isinstance(value, str) and value else None


def _parse_line(raw: bytes) -> Optional[Dict[str, Any]]:
    """Parse one transcript line; anything that is not a JSON object yields ``None``."""
    if not raw.strip():
        return None
    try:
        entry = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return entry if isinstance(entry, dict) else None


def _tool_use_ids(content: Any) -> List[str]:
    """Return the ids of the ``tool_use`` blocks in a message content."""
    if not isinstance(content, list):
        return []
    ids = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == TOOL_USE_BLOCK:
            block_id = _text(block.get("id"))
            if block_id is not None:
                ids.append(block_id)
    return ids


def read_usage(path: str, offset: int = 0, include_sidechain: bool = False) -> UsageSummary:
    """Read token usage from a transcript, starting at a byte offset.

    Args:
        path: Transcript JSONL file.
        offset: Byte offset to start from. An offset past the end of the file (rotated
            transcript) or a negative one restarts from 0.
        include_sidechain: Count ``isSidechain`` entries. Off for the main transcript
            (sub-agent entries are accounted by the sub-agent's own file); on when
            reading a sub-agent transcript, where every entry is a sidechain one.

    Returns:
        The summary of the complete lines read. A missing or unreadable file gives an
        empty summary. A last line without newline is not counted: ``offset`` stays
        before it so the next call reads it whole. A message split into several entries
        is counted once (the latest usage wins); a message repeated across two calls
        cannot be recognised and is counted again.
    """
    summary = UsageSummary()
    try:
        size = Path(path).stat().st_size
        start = offset if 0 <= offset <= size else 0
        with open(path, READ_MODE) as handle:
            handle.seek(start)
            data = handle.read()
    except OSError:
        return summary
    lines = data.split(NEWLINE)
    incomplete = lines.pop()
    summary.offset = start + len(data) - len(incomplete)
    usages: Dict[Any, Dict[str, int]] = {}
    tool_use_ids: Dict[str, None] = {}
    for index, raw in enumerate(lines):
        entry = _parse_line(raw)
        if entry is None or entry.get("type") != ASSISTANT_TYPE:
            continue
        if entry.get("isSidechain") is True and not include_sidechain:
            continue
        message = entry.get("message")
        if not isinstance(message, dict):
            continue
        summary.model = _text(message.get("model")) or summary.model
        for tool_use_id in _tool_use_ids(message.get("content")):
            tool_use_ids[tool_use_id] = None
        raw_usage = message.get("usage")
        if isinstance(raw_usage, dict):
            turn = {
                USAGE_INPUT: _count(raw_usage.get(USAGE_INPUT)),
                USAGE_OUTPUT: _count(raw_usage.get(USAGE_OUTPUT)),
                USAGE_CACHE_READ: _count(raw_usage.get(USAGE_CACHE_READ)),
                USAGE_CACHE_CREATION: _count(raw_usage.get(USAGE_CACHE_CREATION)),
            }
            usages[_text(message.get("id")) or index] = turn
            summary.context_tokens = (
                turn[USAGE_INPUT] + turn[USAGE_CACHE_READ] + turn[USAGE_CACHE_CREATION]
            )
    summary.input_tokens = sum(item[USAGE_INPUT] for item in usages.values())
    summary.output_tokens = sum(item[USAGE_OUTPUT] for item in usages.values())
    summary.cache_read_tokens = sum(item[USAGE_CACHE_READ] for item in usages.values())
    summary.cache_creation_tokens = sum(item[USAGE_CACHE_CREATION] for item in usages.values())
    summary.tool_use_ids = list(tool_use_ids)
    summary.tool_uses = len(tool_use_ids)
    return summary


def _result_text(content: Any) -> str:
    """Return the text of a ``tool_result`` content: a string, or the joined text blocks of a list."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = [
        block["text"]
        for block in content
        if isinstance(block, dict)
        and block.get("type") == TEXT_BLOCK
        and isinstance(block.get("text"), str)
    ]
    return TEXT_SEPARATOR.join(parts)


def _error_results(entry: Dict[str, Any]) -> Dict[str, str]:
    """Return the text of every ``tool_result`` flagged as an error in a ``user`` entry, by id."""
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if entry.get("type") != USER_TYPE or not isinstance(content, list):
        return {}
    errors = {}
    for block in content:
        if not isinstance(block, dict) or block.get("type") != TOOL_RESULT_BLOCK:
            continue
        tool_use_id = _text(block.get("tool_use_id"))
        if tool_use_id is not None and block.get("is_error") is True:
            errors[tool_use_id] = _result_text(block.get("content"))
    return errors


def read_tool_errors(path: str, tool_use_ids: Sequence[str]) -> Dict[str, str]:
    """Find the error results of some tool calls in a transcript.

    A call blocked by a ``PreToolUse`` hook never reaches ``PostToolUse``, but the
    transcript still carries its ``tool_result`` with ``is_error`` and the hook message.
    The file is read line by line and the reading stops once every id is found.

    Args:
        path: Transcript JSONL file.
        tool_use_ids: Ids of the calls to look for; none means the file is not opened.

    Returns:
        The raw (not redacted) error text by id, only for ids with an error result. A
        missing or unreadable file, broken lines and unknown shapes are skipped.
    """
    wanted = set(tool_use_ids)
    found: Dict[str, str] = {}
    if not wanted:
        return found
    try:
        with open(path, READ_MODE) as handle:
            for raw in handle:
                entry = _parse_line(raw)
                if entry is None:
                    continue
                for tool_use_id, text in _error_results(entry).items():
                    if tool_use_id in wanted:
                        found[tool_use_id] = text
                if len(found) == len(wanted):
                    break
    except OSError:
        return found
    return found


def read_agent_meta(path: str) -> Optional[AgentMeta]:
    """Read the ``.meta.json`` that sits next to a sub-agent transcript.

    Args:
        path: The sub-agent transcript (``agent-<id>.jsonl``) or the meta file itself.

    Returns:
        The agent data, or ``None`` when the file is missing, broken or not an object.
        Fields that are not text are left as ``None``.
    """
    if path.endswith(META_SUFFIX):
        meta_path = path
    elif path.endswith(TRANSCRIPT_SUFFIX):
        meta_path = path[: -len(TRANSCRIPT_SUFFIX)] + META_SUFFIX
    else:
        meta_path = path + META_SUFFIX
    try:
        with open(meta_path, encoding=UTF8) as handle:
            data = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    return AgentMeta(
        agent_type=_text(data.get(META_AGENT_TYPE)),
        description=_text(data.get(META_DESCRIPTION)),
        tool_use_id=_text(data.get(META_TOOL_USE_ID)),
        model=_text(data.get(META_MODEL)),
    )
