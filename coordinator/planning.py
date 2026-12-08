"""Read the plan the ``planner`` wrote and run the planning phase of the complete path.

``read_plan`` is the Python side of "the agent proposes, the code disposes" for the plan (D118, D119):
it reads the file the ``planner`` wrote, never follows a link, never reads more than
``MAX_PLAN_BYTES``, checks that the file is not the one that was there before the ``planner`` ran,
validates it with the plan schema and checks that its ``id`` and ``branch`` are the request's. It
collects every problem, never raises and never executes anything of the plan (it is text written by a
model). The messages a person reads are in Spanish; internal errors stay in English.
"""

import hashlib
import os
import stat
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

import request as request_module
import run_log
import schema_check

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAN_SCHEMA_PATH = os.path.join(ROOT_DIR, "schemas", "plan.schema.json")
SCHEMA_CHECK_PATH = os.path.join(ROOT_DIR, "board", "schema_check.py")
MAX_PLAN_BYTES = 200_000
VALUE_LIMIT = 100

KEY_ID = "id"
KEY_BRANCH = "branch"
KEY_STAGE = "stage"
KEY_NAME = "name"
KEY_FILES = "files"
KEY_PATH = "path"
KEY_TESTS = "tests"
KEY_TDD = "tdd"
KEY_CRITICAL = "critical"
KEY_VERIFICATION = "verification"
KEY_BLOCKERS = "blockers"

MISSING_PLAN_MESSAGE = "El plan {path} no existe: el planner no lo escribió."
NOT_REGULAR_PLAN_MESSAGE = "El plan {path} no es un archivo regular (puede ser un enlace o una carpeta)."
PLAN_TOO_BIG_MESSAGE = "El plan {path} pesa más de {limit} bytes."
NOT_REWRITTEN_MESSAGE = "El planner no escribió el plan: {path} es el mismo archivo que había antes."
SCHEMA_UNAVAILABLE_MESSAGE = "No se pudo validar el plan: esquema no disponible ({detail})."
ID_MISMATCH_MESSAGE = "El id del plan es '{found}' y el del pedido es '{expected}'."
BRANCH_MISMATCH_MESSAGE = "La rama del plan es '{found}' y la del pedido es '{expected}'."
DIGEST_CHUNK = 65_536


@dataclass(frozen=True)
class Plan:
    """What the run needs from a valid plan.

    Attributes:
        path: Absolute path of the plan file.
        stage_name: ``stage.name``.
        files: Paths of ``stage.files``, in order.
        tdd: ``stage.tests.tdd``.
        critical: ``stage.tests.critical``.
        verification: ``stage.verification``.
        blockers: ``blockers`` of the plan; if not empty the run cannot start.
    """

    path: str
    stage_name: str
    files: Tuple[str, ...]
    tdd: bool
    critical: bool
    verification: Tuple[str, ...]
    blockers: Tuple[str, ...]


@dataclass(frozen=True)
class PlanReading:
    """What ``read_plan`` found: the plan, or every reason why there is none."""

    plan: Optional[Plan]
    errors: Tuple[str, ...]


def _regular_size(path: str) -> Optional[int]:
    """Return the size of a regular file that is not a link, or ``None`` for anything else."""
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return info.st_size if stat.S_ISREG(info.st_mode) else None


def file_digest(path: str) -> Optional[str]:
    """Return the sha256 of a regular file that is not a link and not larger than ``MAX_PLAN_BYTES``.

    Args:
        path: File to hash.

    Returns:
        The hexadecimal digest, or ``None`` if the file is missing, a link, a folder, too big or
        unreadable. It never raises.
    """
    size = _regular_size(path)
    if size is None or size > MAX_PLAN_BYTES:
        return None
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_PLAN_BYTES + 1)
    except OSError:
        return None
    if len(data) > MAX_PLAN_BYTES:
        return None
    return hashlib.sha256(data).hexdigest()


def _file_problem(path: str) -> Optional[str]:
    """Return why the file cannot be read as a plan (missing, not regular or too big), or ``None``."""
    try:
        info = os.lstat(path)
    except OSError:
        return MISSING_PLAN_MESSAGE.format(path=path)
    if not stat.S_ISREG(info.st_mode):
        return NOT_REGULAR_PLAN_MESSAGE.format(path=path)
    if info.st_size > MAX_PLAN_BYTES:
        return PLAN_TOO_BIG_MESSAGE.format(path=path, limit=MAX_PLAN_BYTES)
    return None


def _identity_errors(data: Any, request: request_module.Request) -> List[str]:
    """Return the errors for an ``id`` or a ``branch`` that are not the request's."""
    if not isinstance(data, dict):
        return []
    errors = []
    for key, expected, message in (
        (KEY_ID, request.id, ID_MISMATCH_MESSAGE),
        (KEY_BRANCH, request.branch, BRANCH_MISMATCH_MESSAGE),
    ):
        found = data.get(key)
        if found != expected:
            errors.append(message.format(found=run_log.one_line(found, VALUE_LIMIT), expected=expected))
    return errors


def _build_plan(path: str, data: Any) -> Plan:
    """Build the ``Plan`` of a document that the schema already accepted."""
    stage = data[KEY_STAGE]
    tests = stage[KEY_TESTS]
    return Plan(
        path=path,
        stage_name=stage[KEY_NAME],
        files=tuple(item[KEY_PATH] for item in stage[KEY_FILES]),
        tdd=tests[KEY_TDD],
        critical=tests[KEY_CRITICAL],
        verification=tuple(stage[KEY_VERIFICATION]),
        blockers=tuple(data[KEY_BLOCKERS]),
    )


def read_plan(
    path: str,
    request: request_module.Request,
    before_digest: Optional[str],
    schema: Optional[Any] = None,
) -> PlanReading:
    """Read and validate the plan the ``planner`` wrote.

    Args:
        path: Where the plan must be.
        request: The validated request: the plan must carry its ``id`` and ``branch``.
        before_digest: ``file_digest`` of ``path`` before the ``planner`` ran, or ``None``; an equal
            digest means the ``planner`` did not write the plan in this run (D119).
        schema: Decoded plan schema; read from ``PLAN_SCHEMA_PATH`` when ``None``.

    Returns:
        The plan, or ``plan=None`` with every reason (Spanish). It never raises.
    """
    problem = _file_problem(path)
    if problem is not None:
        return PlanReading(None, (problem,))
    if before_digest is not None and file_digest(path) == before_digest:
        return PlanReading(None, (NOT_REWRITTEN_MESSAGE.format(path=path),))
    try:
        data = schema_check.read_json(path)
        if schema is None:
            schema = _read_schema()
    except ValueError as error:
        return PlanReading(None, (str(error),))
    errors = schema_check.check_plan(schema, data) + _identity_errors(data, request)
    if errors:
        return PlanReading(None, tuple(errors))
    return PlanReading(_build_plan(path, data), ())


def _read_schema() -> Any:
    """Read the plan schema; a failure is a ``ValueError`` in Spanish."""
    try:
        return schema_check.read_json(PLAN_SCHEMA_PATH)
    except ValueError as error:
        raise ValueError(SCHEMA_UNAVAILABLE_MESSAGE.format(detail=error)) from error
