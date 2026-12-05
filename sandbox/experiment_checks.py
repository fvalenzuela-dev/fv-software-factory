"""Pure evaluators of the sandbox experiments (Phase 0).

Each ``evaluate_*`` function reads an already parsed Claude result and returns an
``Outcome`` with one of three states: ``passed``, ``failed`` or ``partial`` (the
experiment ran but the evidence is not conclusive). Nothing here talks to Docker or
Claude, and nothing is estimated: a value that is missing is reported as missing.
"""

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from claude_command import AgentResult

PASSED = "passed"
FAILED = "failed"
PARTIAL = "partial"
SEVERITY = (PASSED, PARTIAL, FAILED)

EXPECTED_UID = "1000"
BUDGET_SUBTYPE = "error_max_budget_usd"
BUDGET_NOT_ENFORCED_NOTE = "the cap stays only in Python"
ROOT_PATH = "$"

TYPE_CHECKS = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "array": lambda value: isinstance(value, list),
    "object": lambda value: isinstance(value, dict),
}

AUTH_OK_DETAIL = "Claude answered without error"
AUTH_ERROR_DETAIL = "Claude reported an error (subtype: {subtype})"
AUTH_EMPTY_DETAIL = "Claude finished without error but the result is empty"
UID_OK_DETAIL = "the container user is uid {uid}"
UID_WRONG_DETAIL = "the container user is uid '{uid}', expected {expected}"
JSON_OK_DETAIL = "session_id, tokens and cost are present"
JSON_MISSING_DETAIL = "missing fields: {fields}"
JSON_NO_COST_DETAIL = "missing fields: total_cost_usd (session_id and tokens are present)"
SCHEMA_OK_DETAIL = "the structured output matches the schema"
SCHEMA_INVALID_DETAIL = "the structured output does not match the schema: {errors}"
SCHEMA_TEXT_ONLY_DETAIL = "the text result matches the schema but structured_output is missing"
SCHEMA_ERROR_DETAIL = "Claude reported an error (subtype: {subtype})"
SCHEMA_NONE_DETAIL = "there is no structured output and the text is not a matching JSON object"
RESUME_OK_DETAIL = "the resumed session answered with the word"
RESUME_ERROR_DETAIL = "the resumed call reported an error (subtype: {subtype})"
RESUME_FORGOT_DETAIL = "the resumed session did not answer with the word"
RESUME_FORKED_DETAIL = "the answer has the word but the session id changed: {session_id}"
BUDGET_OK_DETAIL = "the call was cut by the budget cap ({subtype})"
BUDGET_OTHER_DETAIL = "the call failed for another reason (subtype: {subtype})"
BUDGET_FINISHED_DETAIL = "the call finished normally: " + BUDGET_NOT_ENFORCED_NOTE
ROLE_OK_DETAIL = "the agent answered with its role"
ROLE_UNCONFIRMED_DETAIL = "the agent answered but did not name its role; the plugin load is not confirmed"
ROLE_ERROR_DETAIL = "Claude reported an error (subtype: {subtype})"

MISSING_KEY_ERROR = "{path}: missing required key '{key}'"
WRONG_TYPE_ERROR = "{path}: expected {expected}"
UNKNOWN_TYPE_ERROR = "{path}: unsupported schema type '{expected}'"


@dataclass(frozen=True)
class Outcome:
    """Verdict of one evaluator.

    Attributes:
        status: ``passed``, ``failed`` or ``partial``.
        detail: One line that explains the status.
    """

    status: str
    detail: str


def worst_status(statuses: Sequence[str]) -> str:
    """Return the most severe of several statuses.

    Args:
        statuses: Statuses to combine; must not be empty.

    Returns:
        ``failed`` if any failed, else ``partial`` if any is partial, else ``passed``.
    """
    return max(statuses, key=SEVERITY.index)


def evaluate_auth(result: AgentResult) -> Outcome:
    """Evaluate E1: Claude Code answered with the subscription token.

    Args:
        result: Parsed result of the call.

    Returns:
        ``passed`` for a non-empty result without error, ``failed`` (naming the
        subtype) on error, ``partial`` if the result is empty.
    """
    if result.is_error:
        return Outcome(FAILED, AUTH_ERROR_DETAIL.format(subtype=result.subtype))
    if not (result.result or "").strip():
        return Outcome(PARTIAL, AUTH_EMPTY_DETAIL)
    return Outcome(PASSED, AUTH_OK_DETAIL)


def evaluate_uid(output: str) -> Outcome:
    """Evaluate that the container runs as the unprivileged user.

    Args:
        output: Standard output of ``id -u`` inside the container.

    Returns:
        ``passed`` for uid 1000, ``failed`` otherwise.
    """
    uid = output.strip()
    if uid == EXPECTED_UID:
        return Outcome(PASSED, UID_OK_DETAIL.format(uid=uid))
    return Outcome(FAILED, UID_WRONG_DETAIL.format(uid=uid, expected=EXPECTED_UID))


def evaluate_json_output(result: AgentResult) -> Outcome:
    """Evaluate E5: the JSON output carries the session, the tokens and the cost.

    Args:
        result: Parsed result of the call.

    Returns:
        ``failed`` naming the missing field if the session id or a token counter is
        absent, ``partial`` if only the cost is absent, ``passed`` otherwise.
    """
    missing = [
        name
        for name, value in (
            ("session_id", result.session_id),
            ("input_tokens", result.input_tokens),
            ("output_tokens", result.output_tokens),
        )
        if value is None or value == ""
    ]
    if missing:
        return Outcome(FAILED, JSON_MISSING_DETAIL.format(fields=", ".join(missing)))
    if result.total_cost_usd is None:
        return Outcome(PARTIAL, JSON_NO_COST_DETAIL)
    return Outcome(PASSED, JSON_OK_DETAIL)


def validate_schema(value: Any, schema: Dict[str, Any], path: str = ROOT_PATH) -> List[str]:
    """Validate a value against a minimal JSON schema.

    Supports ``type`` (string, integer, number, boolean, array, object),
    ``properties``, ``required`` and ``items``; extra keys are accepted.

    Args:
        value: Value to check.
        schema: Schema fragment that applies to ``value``.
        path: Location of ``value`` used in the error messages.

    Returns:
        The list of problems; empty when the value is valid.
    """
    expected = schema.get("type")
    if expected is not None:
        check = TYPE_CHECKS.get(expected)
        if check is None:
            return [UNKNOWN_TYPE_ERROR.format(path=path, expected=expected)]
        if not check(value):
            return [WRONG_TYPE_ERROR.format(path=path, expected=expected)]
    errors: List[str] = []
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(MISSING_KEY_ERROR.format(path=path, key=key))
        for key, sub_schema in schema.get("properties", {}).items():
            if key in value:
                errors += validate_schema(value[key], sub_schema, f"{path}.{key}")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors += validate_schema(item, schema["items"], f"{path}[{index}]")
    return errors


def _parse_json_text(text: Optional[str]) -> Optional[Any]:
    """Return the JSON value inside a text, or ``None`` if it is not JSON."""
    try:
        return json.loads(text or "")
    except json.JSONDecodeError:
        return None


def evaluate_schema(result: AgentResult, schema: Dict[str, Any]) -> Outcome:
    """Evaluate E6: ``--json-schema`` returns a valid structured output.

    Args:
        result: Parsed result of the call.
        schema: Schema that was sent to Claude.

    Returns:
        ``passed`` for a valid ``structured_output``; ``failed`` naming the problem
        if it is invalid, absent or the call errored; ``partial`` if only the text
        result is valid JSON for the schema.
    """
    if result.is_error:
        return Outcome(FAILED, SCHEMA_ERROR_DETAIL.format(subtype=result.subtype))
    if result.structured_output is not None:
        errors = validate_schema(result.structured_output, schema)
        if errors:
            return Outcome(FAILED, SCHEMA_INVALID_DETAIL.format(errors="; ".join(errors)))
        return Outcome(PASSED, SCHEMA_OK_DETAIL)
    text_value = _parse_json_text(result.result)
    if text_value is not None and not validate_schema(text_value, schema):
        return Outcome(PARTIAL, SCHEMA_TEXT_ONLY_DETAIL)
    return Outcome(FAILED, SCHEMA_NONE_DETAIL)


def evaluate_resume(first: AgentResult, second: AgentResult, word: str) -> Outcome:
    """Evaluate E7: ``--resume`` keeps the context of the session.

    Args:
        first: Result of the call that was told the word.
        second: Result of the call that resumed the session.
        word: The word the first call was asked to remember.

    Returns:
        ``passed`` if the answer has the word and the session id is the same,
        ``partial`` if it has the word under another session id, ``failed``
        otherwise.
    """
    if second.is_error:
        return Outcome(FAILED, RESUME_ERROR_DETAIL.format(subtype=second.subtype))
    if word.casefold() not in (second.result or "").casefold():
        return Outcome(FAILED, RESUME_FORGOT_DETAIL)
    if second.session_id != first.session_id:
        return Outcome(PARTIAL, RESUME_FORKED_DETAIL.format(session_id=second.session_id))
    return Outcome(PASSED, RESUME_OK_DETAIL)


def evaluate_budget(result: AgentResult) -> Outcome:
    """Evaluate E8: ``--max-budget-usd`` cuts the call.

    Args:
        result: Parsed result of a call made with a very low budget.

    Returns:
        ``passed`` for the budget error, ``partial`` for any other error,
        ``failed`` (with a note that the cap lives only in Python) if the call
        finished normally.
    """
    if result.is_error and result.subtype == BUDGET_SUBTYPE:
        return Outcome(PASSED, BUDGET_OK_DETAIL.format(subtype=result.subtype))
    if result.is_error:
        return Outcome(PARTIAL, BUDGET_OTHER_DETAIL.format(subtype=result.subtype))
    return Outcome(FAILED, BUDGET_FINISHED_DETAIL)


def evaluate_agent_role(result: AgentResult, role: str) -> Outcome:
    """Evaluate E2: the plugin loads and the chosen agent answers.

    Args:
        result: Parsed result of a call made with ``--agent harness:<role>``.
        role: Role name the agent should mention, for example ``implementer``.

    Returns:
        ``passed`` if the answer names the role, ``partial`` if it answered without
        naming it (the load is not confirmed), ``failed`` on error.
    """
    if result.is_error:
        return Outcome(FAILED, ROLE_ERROR_DETAIL.format(subtype=result.subtype))
    if role.casefold() in (result.result or "").casefold():
        return Outcome(PASSED, ROLE_OK_DETAIL)
    return Outcome(PARTIAL, ROLE_UNCONFIRMED_DETAIL)
