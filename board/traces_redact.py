"""Redaction and trimming applied to everything the traces store (rule ``S-01``).

Nothing reaches ``.harness/traces.db`` without passing through this module:

* The body of ``Write``/``Edit``/``MultiEdit``/``NotebookEdit`` and the result of
  ``Read`` are never kept, only the path and a size.
* Texts are masked for secrets by content (keys and tokens of AWS, GitHub, OpenAI,
  Slack, Stripe, Google, npm and GitLab, JWTs, ``Bearer`` and ``Authorization: Basic``
  values, passwords, connection strings and private keys) and then trimmed to a limit.
* The work done per call is bounded for any input (pre-cut texts, linear patterns and a
  total budget per tool input).

Every public function is pure and never raises, whatever shape the hook payload has.
"""

import json
import math
import re
from typing import Any, Dict, List, Optional

REDACTED = "[REDACTADO]"
INPUT_LIMIT = 1000
RESULT_LIMIT = 2000
PROMPT_LIMIT = 300
MAX_DEPTH = 10
TRUNCATED_DEPTH_VALUE = "[anidamiento recortado]"
TRUNCATION_MARKER = "…[recortado {count}]"
PRE_CUT_MARGIN = 4096
NAME_CHARS = r"[A-Za-z0-9_\-]"
NAME_START = r"(?<![A-Za-z0-9_\-])"
INPUT_BUDGET = 20_000
BUDGET_EXCEEDED_VALUE = "[omitido por tamaño]"

CONTENT_TOOLS = frozenset({"Write", "Edit", "NotebookEdit", "MultiEdit"})
READ_TOOL = "Read"
PATH_KEYS = ("file_path", "notebook_path")
CONTENT_KEYS = ("content", "new_string", "new_source")
EDITS_KEY = "edits"
EDIT_CONTENT_KEY = "new_string"
PATH_OUTPUT_KEY = "file_path"
SIZE_OUTPUT_KEY = "content_chars"
RESPONSE_CONTENT_KEY = "content"
RESPONSE_FILE_KEY = "file"
LINES_RESULT = "lines: {count}"
CHARS_RESULT = "chars: {count}"

KEYWORD_NAMES = r"(?:password|passwd|pwd|secret|api[_-]?key|token)"
SECRET_NAME = NAME_START + "(?=" + NAME_CHARS + "*?" + KEYWORD_NAMES + ")" + NAME_CHARS + "+"
SECRET_KEY_PATTERN = re.compile(KEYWORD_NAMES, re.IGNORECASE)
SECRET_PATTERNS = (
    (
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
            re.DOTALL,
        ),
        REDACTED,
    ),
    (re.compile(r"(?:AKIA|ASIA)[0-9A-Z]{16}"), REDACTED),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"), REDACTED),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), REDACTED),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), REDACTED),
    (re.compile(r"\bxox[bpa]-[A-Za-z0-9\-]{10,}"), REDACTED),
    (re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"), REDACTED),
    (re.compile(r"\bAIza[A-Za-z0-9_\-]{35}"), REDACTED),
    (re.compile(r"\bnpm_[A-Za-z0-9]{36}"), REDACTED),
    (re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}"), REDACTED),
    (
        re.compile(r"(\bAuthorization:\s*Basic\s+)[A-Za-z0-9+/=]+", re.IGNORECASE),
        r"\g<1>" + REDACTED,
    ),
    (
        re.compile(r"(\bBearer\s+)[A-Za-z0-9._~+/=\-]+", re.IGNORECASE),
        r"\g<1>" + REDACTED,
    ),
    (
        re.compile(
            r"(" + SECRET_NAME + r"[\"']?\s*[=:]\s*[\"']?)[^\s\"'&;,}]+",
            re.IGNORECASE,
        ),
        r"\g<1>" + REDACTED,
    ),
    (
        re.compile(r"((?<![A-Za-z0-9+.\-])[A-Za-z][A-Za-z0-9+.\-]*://[^\s:/@]+:)[^\s@/]+(?=@)"),
        r"\g<1>" + REDACTED,
    ),
)


def _safe_str(value: Any) -> str:
    """Convert a value with ``str`` without ever raising.

    Args:
        value: Any object.

    Returns:
        ``str(value)``, or an empty string when the conversion fails.
    """
    try:
        return str(value)
    except Exception:
        return ""


def _to_text(value: Any) -> str:
    """Convert any value to text without ever raising.

    Args:
        value: Any object; ``None`` becomes an empty string.

    Returns:
        The value itself when it is text, its JSON form for containers and numbers,
        or ``str(value)`` as the last resort.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        return _safe_str(value)


def redact_text(text: Any, limit: int) -> str:
    """Mask secrets in a text and trim it to a limit.

    Secrets are masked before trimming so that a cut can never leave the start of a
    secret behind.

    Args:
        text: Text to process; non-text values are converted first.
        limit: Maximum number of characters kept.

    Returns:
        The masked text; when longer than ``limit`` it is cut and ends with
        ``…[recortado N]``, where ``N`` is the total number of characters removed.

    The text is cut to ``limit`` plus a fixed margin before masking, which keeps the
    cost of the patterns bounded for huge or hostile inputs.
    """
    full_text = _to_text(text)
    cap = limit + PRE_CUT_MARGIN
    masked = full_text[:cap]
    for pattern, replacement in SECRET_PATTERNS:
        masked = pattern.sub(replacement, masked)
    removed = max(len(full_text) - cap, 0) + max(len(masked) - limit, 0)
    if removed == 0:
        return masked
    return masked[:limit] + TRUNCATION_MARKER.format(count=removed)


def _spend(budget: List[int], cost: int) -> bool:
    """Take ``cost`` from the shared budget.

    Args:
        budget: One-item list holding the characters left for the whole tool input.
        cost: Amount to take.

    Returns:
        ``True`` when the budget covered the cost; ``False`` (leaving it empty) otherwise.
    """
    if budget[0] < cost:
        budget[0] = 0
        return False
    budget[0] -= cost
    return True


def _redact_value(value: Any, depth: int, budget: List[int]) -> Any:
    """Walk a value recursively, redacting every text found.

    Args:
        value: Any JSON-like value.
        depth: Current nesting level; deeper than ``MAX_DEPTH`` is cut.
        budget: Shared one-item list with the characters left for the whole input;
            once it runs out, every remaining value becomes ``BUDGET_EXCEEDED_VALUE``.

    Returns:
        A copy with texts redacted; finite numbers, booleans and ``None`` are kept as they
        are, and ``NaN`` or infinite floats become ``None`` (they are not valid JSON).
    """
    if depth > MAX_DEPTH:
        return TRUNCATED_DEPTH_VALUE
    if not _spend(budget, 1):
        return BUDGET_EXCEEDED_VALUE
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, dict):
        return {
            redact_text(key_text, INPUT_LIMIT): _redact_entry(key_text, item, depth, budget)
            for key_text, item in (
                (_safe_str(key)[:INPUT_LIMIT], item) for key, item in value.items()
            )
        }
    if isinstance(value, (list, tuple)):
        return [_redact_value(item, depth + 1, budget) for item in value]
    text = _to_text(value)
    if not _spend(budget, min(len(text), INPUT_LIMIT + PRE_CUT_MARGIN)):
        return BUDGET_EXCEEDED_VALUE
    return redact_text(text, INPUT_LIMIT)


def _redact_entry(key_text: str, item: Any, depth: int, budget: List[int]) -> Any:
    """Redact one dictionary entry.

    Args:
        key_text: The key, already converted to text and trimmed.
        item: The value stored under the key.
        depth: Nesting level of the dictionary.
        budget: Shared budget, see ``_redact_value``.

    Returns:
        ``REDACTED`` when the key names a secret and the value is text or a number;
        otherwise the value walked recursively.
    """
    is_scalar = isinstance(item, (str, int, float)) and not isinstance(item, bool)
    if is_scalar and SECRET_KEY_PATTERN.search(key_text):
        return REDACTED
    return _redact_value(item, depth + 1, budget)


def _first_text(source: Dict[str, Any], keys: tuple) -> Optional[str]:
    """Return the first value under ``keys`` in ``source`` that is a text, if any."""
    for key in keys:
        candidate = source.get(key)
        if isinstance(candidate, str):
            return candidate
    return None


def _content_size(tool_input: Dict[str, Any]) -> int:
    """Count the characters a write-like tool would store.

    Args:
        tool_input: The ``tool_input`` of ``Write``/``Edit``/``MultiEdit``/``NotebookEdit``.

    Returns:
        The length of ``content``/``new_string``/``new_source`` plus every edit's
        ``new_string``.
    """
    size = len(_first_text(tool_input, CONTENT_KEYS) or "")
    edits = tool_input.get(EDITS_KEY)
    if isinstance(edits, list):
        for edit in edits:
            if isinstance(edit, dict):
                size += len(_first_text(edit, (EDIT_CONTENT_KEY,)) or "")
    return size


def redact_tool_input(tool_name: Any, tool_input: Any) -> Dict[str, Any]:
    """Redact the input of a tool call before it is stored.

    Args:
        tool_name: Name of the tool (``Write``, ``Bash``, ``mcp__x__y``...).
        tool_input: The ``tool_input`` object of the hook payload.

    Returns:
        For ``Write``/``Edit``/``MultiEdit``/``NotebookEdit``, only the path and
        ``content_chars``; for any other tool, the input with every text masked and
        trimmed (dictionary keys included). The whole input shares a budget of about
        ``INPUT_BUDGET`` (20 000) characters: once it runs out, the remaining values
        become ``[omitido por tamaño]``. A value that is not a dictionary yields an
        empty dictionary.
    """
    if not isinstance(tool_input, dict):
        return {}
    if tool_name in CONTENT_TOOLS:
        summary: Dict[str, Any] = {}
        path = _first_text(tool_input, PATH_KEYS)
        if path is not None:
            summary[PATH_OUTPUT_KEY] = redact_text(path, INPUT_LIMIT)
        summary[SIZE_OUTPUT_KEY] = _content_size(tool_input)
        return summary
    result = _redact_value(tool_input, 0, [INPUT_BUDGET])
    return result if isinstance(result, dict) else {}


def redact_detail(value: Any) -> Dict[str, Any]:
    """Redact the ``detail`` of an event before it is stored.

    Args:
        value: The detail dictionary; it shares one budget of about ``INPUT_BUDGET``
            characters, like a tool input.

    Returns:
        The dictionary with every text masked and trimmed, secret-named keys redacted and
        non-finite floats turned into ``None``; an empty dictionary if ``value`` is not a
        dictionary.
    """
    result = _redact_value(value, 0, [INPUT_BUDGET]) if isinstance(value, dict) else {}
    return result if isinstance(result, dict) else {}


def _response_body(tool_response: Any) -> str:
    """Return the file body carried by a ``Read``/``Write`` response, or ``""``."""
    if isinstance(tool_response, str):
        return tool_response
    if not isinstance(tool_response, dict):
        return ""
    body = _first_text(tool_response, (RESPONSE_CONTENT_KEY,))
    if body is not None:
        return body
    nested = tool_response.get(RESPONSE_FILE_KEY)
    if isinstance(nested, dict):
        return _first_text(nested, (RESPONSE_CONTENT_KEY,)) or ""
    return ""


def redact_tool_result(tool_name: Any, tool_response: Any) -> str:
    """Redact the result of a tool call before it is stored.

    Args:
        tool_name: Name of the tool.
        tool_response: The ``tool_response`` of the hook payload.

    Returns:
        ``lines: N`` for ``Read`` and ``chars: N`` for ``Write``/``Edit``/
        ``MultiEdit``/``NotebookEdit`` (never their content); for any other tool, its text masked
        and trimmed to the result limit.
    """
    if tool_name == READ_TOOL:
        return LINES_RESULT.format(count=len(_response_body(tool_response).splitlines()))
    if tool_name in CONTENT_TOOLS:
        return CHARS_RESULT.format(count=len(_response_body(tool_response)))
    return redact_text(tool_response, RESULT_LIMIT)
