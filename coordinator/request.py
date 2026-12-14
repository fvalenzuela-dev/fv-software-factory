"""Read the request of a run and reject an incomplete one before anything starts.

``parse_request`` is pure: it validates a decoded JSON document and derives the job id, the
branch, the path and the limits. ``load_request`` adds reading the file and locating the
schema. Nothing here touches git, ``.harness/``, ``board.json`` or processes. A rejected
request raises ``RequestError`` carrying every reason, in Spanish (they are read by a
person), while internal ``ValueError`` messages stay in English.
"""

import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import board
import git_client
import schema_check
from sandbox_config import check_positive_number

SCHEMA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "schemas", "request.schema.json"
)

DEFAULT_BUDGET_USD = 20
DEFAULT_AGENT_TIMEOUT_S = 900
DEFAULT_TOTAL_TIMEOUT_S = 3600

PATH_DIRECT = "directo"
PATH_COMPLETE = "completo"
DIFF_MODE_DIRECT = "direct"
DIFF_MODE_STAGE = "stage"

TICKET_PATTERN = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_SLUG_LENGTH = 60
PARENT_COMPONENT = ".."

FIELD_TICKET = "ticket"
FIELD_SLUG = "slug"
FIELD_KIND = "kind"
FIELD_TITLE = "title"
FIELD_DESCRIPTION = "description"
FIELD_ACCEPTANCE = "acceptance"
FIELD_PATH = "path"
FIELD_ISSUE = "issue"
FIELD_ALLOW_PROTECTED_PATHS = "allow_protected_paths"
FIELD_CONTINUE_BRANCH = "continue_branch"
FIELD_LIMITS = "limits"
FIELD_BUDGET = "budget_usd"
FIELD_AGENT_TIMEOUT = "agent_timeout_s"
FIELD_TOTAL_TIMEOUT = "total_timeout_s"
TEXT_FIELDS = (FIELD_TITLE, FIELD_DESCRIPTION)

BLANK_TEXT_MESSAGE = "{field}: no puede estar en blanco"
INVALID_TICKET_MESSAGE = "ticket: debe tener la forma LLT-101 (letras mayúsculas, guion y número), no '{value}'"
INVALID_SLUG_MESSAGE = (
    "slug: debe estar en kebab-case ASCII (minúsculas, números y guiones simples) "
    "y tener como máximo {limit} caracteres, no '{value}'"
)
INVALID_ALLOWED_PATH_MESSAGE = (
    "allow_protected_paths: '{value}' no puede estar en blanco, ser una ruta absoluta ni tener un componente '..'"
)
CONTINUE_PROTECTED_MESSAGE = "continue_branch: '{value}' es una rama protegida; solo se continúa una rama de trabajo"
CONTINUE_BAD_SHAPE_MESSAGE = "continue_branch: '{value}' tiene una forma inválida o un id protegido; no es una rama de trabajo"
CONTINUE_BAD_PREFIX_MESSAGE = "continue_branch: '{value}' debe empezar por feature/ o fix/"
CONTINUE_KIND_MISMATCH_MESSAGE = "continue_branch: el prefijo de '{value}' no coincide con kind ('{kind}')"
CONTINUE_SAME_ID_MESSAGE = (
    "continue_branch: el id del pedido ('{job_id}') debe ser distinto del de la rama continuada; "
    "use otro slug para no pisar el resumen y el trabajo originales"
)
INVALID_LIMIT_MESSAGE = "limits.{name}: debe ser un número finito mayor que 0"
AGENT_TIMEOUT_TOO_LONG_MESSAGE = (
    "limits.agent_timeout_s: no puede superar limits.total_timeout_s ({agent} > {total})"
)
SCHEMA_UNAVAILABLE_MESSAGE = "No se pudo usar el esquema del pedido {path}: {detail}"
INVALID_LIMIT_INTERNAL_MESSAGE = "limit must be a finite number greater than 0"


class RequestError(ValueError):
    """A request was rejected.

    Attributes:
        errors: Every reason for the rejection, in Spanish, one per problem.
    """

    def __init__(self, errors: List[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors: Tuple[str, ...] = tuple(errors)


@dataclass(frozen=True)
class Limits:
    """Caps of one run.

    Attributes:
        budget_usd: Maximum spend of the run in USD.
        agent_timeout_s: Maximum seconds per agent.
        total_timeout_s: Maximum seconds of the whole run.
    """

    budget_usd: float
    agent_timeout_s: float
    total_timeout_s: float


@dataclass(frozen=True)
class Request:
    """A validated request with the values derived from it.

    Attributes:
        id: Job id: ``<ticket>-<slug>`` or ``<slug>``.
        branch: Working branch: ``<kind>/<id>``.
        kind: ``feature`` or ``fix``.
        ticket: Ticket code as given, or ``None``.
        slug: Short kebab-case description.
        title: Short title.
        description: What is asked and why.
        acceptance: Acceptance criteria, in order.
        path: Resolved path, ``completo`` or ``directo``.
        path_declared: Whether the request declared the path itself.
        limits: Caps, with the defaults applied.
        issue: Number of the GitHub issue that originated the request, or ``None``.
        allow_protected_paths: Protected paths or folders the request allows to change; empty if none.
        continue_branch: Existing branch that a correction run continues (then ``branch`` is that branch),
            or ``None`` when the run creates its own branch.
    """

    id: str
    branch: str
    kind: str
    ticket: Optional[str]
    slug: str
    title: str
    description: str
    acceptance: Tuple[str, ...]
    path: str
    path_declared: bool
    limits: Limits
    issue: Optional[int] = None
    allow_protected_paths: Tuple[str, ...] = ()
    continue_branch: Optional[str] = None

    @property
    def is_correction(self) -> bool:
        """Whether the run continues an existing branch instead of creating one."""
        return self.continue_branch is not None

    @property
    def diff_mode(self) -> str:
        """Mode of ``board.py diff-check`` that matches the path."""
        return DIFF_MODE_DIRECT if self.path == PATH_DIRECT else DIFF_MODE_STAGE


def is_blank(value: Any) -> bool:
    """Return whether ``value`` is a string with only whitespace."""
    return isinstance(value, str) and not value.strip()


def check_texts(data: Dict[str, Any]) -> List[str]:
    """Reject blank ``title``, ``description`` and ``acceptance`` items."""
    errors = [BLANK_TEXT_MESSAGE.format(field=name) for name in TEXT_FIELDS if is_blank(data.get(name))]
    criteria = data.get(FIELD_ACCEPTANCE)
    if isinstance(criteria, list):
        errors.extend(
            BLANK_TEXT_MESSAGE.format(field=f"{FIELD_ACCEPTANCE}[{index}]")
            for index, item in enumerate(criteria)
            if is_blank(item)
        )
    return errors


def check_names(data: Dict[str, Any]) -> List[str]:
    """Check the shape of ``ticket`` and ``slug``."""
    errors = []
    ticket = data.get(FIELD_TICKET)
    if isinstance(ticket, str) and not TICKET_PATTERN.fullmatch(ticket):
        errors.append(INVALID_TICKET_MESSAGE.format(value=ticket))
    slug = data.get(FIELD_SLUG)
    if isinstance(slug, str) and (len(slug) > MAX_SLUG_LENGTH or not SLUG_PATTERN.fullmatch(slug)):
        errors.append(INVALID_SLUG_MESSAGE.format(limit=MAX_SLUG_LENGTH, value=slug))
    return errors


def check_allowed_paths(data: Dict[str, Any]) -> List[str]:
    """Check each text of ``allow_protected_paths``: not blank, not absolute and without a ``..`` component.

    Values that are not text, or a field that is not a list, are the schema's to report.
    """
    given = data.get(FIELD_ALLOW_PROTECTED_PATHS)
    if not isinstance(given, list):
        return []
    errors = []
    for value in given:
        if not isinstance(value, str):
            continue
        parts = value.split(board.PATH_SEPARATOR)
        if not value.strip() or value.startswith(board.PATH_SEPARATOR) or PARENT_COMPONENT in parts:
            errors.append(INVALID_ALLOWED_PATH_MESSAGE.format(value=value))
    return errors


def resolve_limits(data: Dict[str, Any], errors: List[str]) -> Limits:
    """Return the limits with defaults applied, appending any rejection to ``errors``.

    A limit that fails is replaced by its default so the other checks can still run.
    """
    given = data.get(FIELD_LIMITS)
    given = given if isinstance(given, dict) else {}
    defaults = {
        FIELD_BUDGET: DEFAULT_BUDGET_USD,
        FIELD_AGENT_TIMEOUT: DEFAULT_AGENT_TIMEOUT_S,
        FIELD_TOTAL_TIMEOUT: DEFAULT_TOTAL_TIMEOUT_S,
    }
    values = dict(defaults)
    for name in defaults:
        if name not in given or isinstance(given[name], bool) or not isinstance(given[name], (int, float)):
            continue
        try:
            check_positive_number(given[name], INVALID_LIMIT_INTERNAL_MESSAGE)
        except ValueError:
            errors.append(INVALID_LIMIT_MESSAGE.format(name=name))
            continue
        values[name] = given[name]
    if values[FIELD_AGENT_TIMEOUT] > values[FIELD_TOTAL_TIMEOUT]:
        errors.append(
            AGENT_TIMEOUT_TOO_LONG_MESSAGE.format(
                agent=values[FIELD_AGENT_TIMEOUT], total=values[FIELD_TOTAL_TIMEOUT]
            )
        )
    return Limits(values[FIELD_BUDGET], values[FIELD_AGENT_TIMEOUT], values[FIELD_TOTAL_TIMEOUT])


def check_continue_branch(branch: str, kind: str, job_id: str) -> List[str]:
    """Return why ``branch`` cannot be continued by a request of ``kind`` and ``job_id`` (pure; no git).

    Args:
        branch: The ``continue_branch`` of the request.
        kind: ``feature`` or ``fix``.
        job_id: Id derived from the ticket and the slug of the request.

    Returns:
        One reason in Spanish per problem; empty when the branch can be continued.
    """
    try:
        git_client.check_branch_name(branch)
    except git_client.GitError:
        return [CONTINUE_BAD_SHAPE_MESSAGE.format(value=branch)]
    if branch in board.PROTECTED_BRANCHES:
        return [CONTINUE_PROTECTED_MESSAGE.format(value=branch)]
    if not branch.startswith(board.BRANCH_PREFIXES):
        return [CONTINUE_BAD_PREFIX_MESSAGE.format(value=branch)]
    try:
        branch_id = board.plan_job_id(branch)
    except board.BoardError:
        return [CONTINUE_BAD_SHAPE_MESSAGE.format(value=branch)]
    if not branch.startswith(f"{kind}/"):
        return [CONTINUE_KIND_MISMATCH_MESSAGE.format(value=branch, kind=kind)]
    if job_id == branch_id:
        return [CONTINUE_SAME_ID_MESSAGE.format(job_id=job_id)]
    return []


def derive_ids(data: Dict[str, Any]) -> Tuple[str, str]:
    """Return ``(id, branch)`` of a request already checked by the schema and the name rules.

    With ``continue_branch`` the branch is that existing branch and the id still comes from ticket and slug.

    Raises:
        RequestError: If the branch is protected, the id is not valid for ``board.py`` or the
            ``continue_branch`` cannot be continued (``check_continue_branch``).
    """
    ticket = data.get(FIELD_TICKET)
    job_id = data[FIELD_SLUG] if ticket is None else f"{ticket}-{data[FIELD_SLUG]}"
    continued = data.get(FIELD_CONTINUE_BRANCH)
    if continued is not None:
        reasons = check_continue_branch(continued, data[FIELD_KIND], job_id)
        if reasons:
            raise RequestError(reasons)
    own_branch = f"{data[FIELD_KIND]}/{job_id}"
    try:
        return board.plan_job_id(own_branch), own_branch if continued is None else continued
    except board.BoardError as error:
        raise RequestError([str(error)]) from error


def parse_request(data: Any, schema: Optional[Any] = None) -> Request:
    """Validate a decoded request and derive its id, branch, path and limits.

    Args:
        data: Decoded JSON document.
        schema: Decoded request schema; read from ``SCHEMA_PATH`` when ``None``.

    Returns:
        The validated request.

    Raises:
        RequestError: With every reason when the request is incomplete or invalid.
    """
    if schema is None:
        schema = read_schema()
    errors = schema_check.check_json(schema, data)
    limits = Limits(DEFAULT_BUDGET_USD, DEFAULT_AGENT_TIMEOUT_S, DEFAULT_TOTAL_TIMEOUT_S)
    if isinstance(data, dict):
        errors.extend(check_texts(data))
        errors.extend(check_names(data))
        errors.extend(check_allowed_paths(data))
        limits = resolve_limits(data, errors)
    if errors:
        raise RequestError(errors)
    job_id, branch = derive_ids(data)
    declared = data.get(FIELD_PATH)
    return Request(
        id=job_id,
        branch=branch,
        kind=data[FIELD_KIND],
        ticket=data.get(FIELD_TICKET),
        slug=data[FIELD_SLUG],
        title=data[FIELD_TITLE],
        description=data[FIELD_DESCRIPTION],
        acceptance=tuple(data[FIELD_ACCEPTANCE]),
        path=PATH_COMPLETE if declared is None else declared,
        path_declared=declared is not None,
        limits=limits,
        issue=data.get(FIELD_ISSUE),
        allow_protected_paths=tuple(data.get(FIELD_ALLOW_PROTECTED_PATHS) or ()),
        continue_branch=data.get(FIELD_CONTINUE_BRANCH),
    )


def read_schema() -> Any:
    """Read the request schema.

    Raises:
        RequestError: If the schema is missing or unreadable (an installation problem).
    """
    try:
        return schema_check.read_json(SCHEMA_PATH)
    except ValueError as error:
        raise RequestError([SCHEMA_UNAVAILABLE_MESSAGE.format(path=SCHEMA_PATH, detail=error)]) from error


def merge_limits(data: Any, limits_override: Optional[Dict[str, Any]]) -> Any:
    """Return ``data`` with ``limits_override`` written over its ``limits`` (the override wins).

    Args:
        data: Decoded request.
        limits_override: Limits given outside the file (the command line); ``None`` or empty changes nothing.

    Returns:
        ``data`` itself, or a copy whose ``limits`` has the keys of the override; the validation of the
        limits is the usual one (``resolve_limits``).
    """
    if not limits_override or not isinstance(data, dict):
        return data
    given = data.get(FIELD_LIMITS)
    merged = dict(given) if isinstance(given, dict) else {}
    merged.update(limits_override)
    return dict(data, **{FIELD_LIMITS: merged})


def load_request(file: str, limits_override: Optional[Dict[str, Any]] = None) -> Request:
    """Read a request file and validate it.

    Args:
        file: Path of the JSON file.
        limits_override: Limits that replace the ones of the file (the caps of the command line).

    Returns:
        The validated request.

    Raises:
        RequestError: If the schema or the file cannot be read, or the request is invalid.
    """
    schema = read_schema()
    try:
        data = schema_check.read_json(file)
    except ValueError as error:
        raise RequestError([str(error)]) from error
    return parse_request(merge_limits(data, limits_override), schema)
