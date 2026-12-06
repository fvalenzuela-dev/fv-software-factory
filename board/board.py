#!/usr/bin/env python3
"""Keep the durable state of the harness jobs in ``.harness/board.json``.

The orchestrator is the only writer and always goes through this script, which
validates every value, derives the phase of each job and writes the file
atomically (temporary file in the same folder plus ``os.replace``), so a reader
such as the dashboard never sees a half-written JSON. Any error exits with code
2, prints a Spanish message to ``stderr`` and leaves ``board.json`` untouched.
The first write adds ``.harness/`` to the git ``info/exclude`` file (never to
``.gitignore``) so the folder stays local.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import math
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import PurePosixPath
from datetime import datetime, timezone
from typing import Any, Dict, List, NoReturn, Optional, Tuple

import traces_store

SCHEMA_VERSION = 2
HARNESS_DIR_NAME = ".harness"
BOARD_FILE_NAME = "board.json"
BOARD_TEMP_PREFIX = "board-"
BOARD_FILE_MODE = 0o644
GIT_DIR_NAME = ".git"
GIT_INFO_DIR_NAME = "info"
GIT_EXCLUDE_FILE_NAME = "exclude"
GIT_EXCLUDE_GIT_PATH = GIT_INFO_DIR_NAME + "/" + GIT_EXCLUDE_FILE_NAME
EXCLUDE_ENTRY = HARNESS_DIR_NAME + "/"
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
STAGE_SEPARATOR = "|"
STAGE_FIELD_COUNT = 2
FIRST_STAGE_FIELD = 0
SECOND_STAGE_FIELD = 1
SINGLE_STAGE_COUNT = 1
FIRST_STAGE_INDEX = 0
JOBS_DIR_NAME = "trabajos"
VERDICTS_DIR_NAME = "veredictos"
NOTES_DIR_NAME = "notas"
NOTE_NAME_TEMPLATE = "nota-{stamp}.md"
NUMBERED_NOTE_NAME_TEMPLATE = "nota-{stamp}-{number}.md"
FIRST_NOTE_SUFFIX = 2
NOTE_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
PATH_SEPARATOR = "/"
PLANS_DIR_NAME = "planes"
PLAN_NAME_TEMPLATE = "{job_id}-{date}.md"
PLAN_FILE_PATTERN_TEMPLATE = r"{job_id}-([0-9]{{8}})\.md"
PLAN_DATE_PATTERN = re.compile(r"[0-9]{8}")
PLAN_DATE_FORMAT = "%Y%m%d"
BRANCH_PREFIXES = ("feature/", "fix/")
PROTECTED_BRANCHES = ("main", "master", "develop", "qa")
STAGE_VERDICT_NAME = "e{stage}-i{iteration}-{reviewer}.md"
DIRECT_VERDICT_NAME = "directo-i{iteration}-{reviewer}.md"
REVIEWER_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
JOB_ID_PATTERN = re.compile(r"[^\s\x00-\x1f\x7f/\\]+")
RESERVED_JOB_IDS = (".", "..")
MIN_CONFIDENCE = 0.0
MAX_CONFIDENCE = 1.0
REQUIRED_JOB_KEYS = ("id", "stages", "result", "pause")
REQUIRED_STAGE_KEYS = ("number", "status", "rejections")
LEGACY_JOB_KEYS = ("current_batch",)
LEGACY_STAGE_KEYS = ("batch",)
LEGACY_REVIEW_KEYS = ("batch", "stages", "scopes")

TRACE_SERVER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trace_server.py")
DASHBOARD_HOST = "127.0.0.1"
DEFAULT_DASHBOARD_PORT = 8765
MIN_DASHBOARD_PORT = 1024
MAX_DASHBOARD_PORT = 65535
SERVER_COMMAND_TEMPLATE = "python3 -I -u {script} --root {root} --port {port}"
DASHBOARD_URL_TEMPLATE = "http://{host}:{port}/"

SUCCESS_EXIT_CODE = 0
USAGE_EXIT_CODE = 2

PATH_COMPLETE = "completo"
PATH_DIRECT = "directo"
JOB_PATHS = (PATH_COMPLETE, PATH_DIRECT)

STATUS_PENDING = "pending"
STATUS_IMPLEMENTING = "implementing"
STATUS_REVIEWING = "reviewing"
STATUS_RETURNED = "returned"
STATUS_WAITING_HUMAN = "waiting_human"
STATUS_APPROVED = "approved"
STAGE_STATUSES = (
    STATUS_PENDING,
    STATUS_IMPLEMENTING,
    STATUS_REVIEWING,
    STATUS_RETURNED,
    STATUS_WAITING_HUMAN,
    STATUS_APPROVED,
)

PHASE_PLANNING = "planning"
PHASE_IMPLEMENTING = "implementing"
PHASE_REVIEWING = "reviewing"
PHASE_WAITING_HUMAN = "waiting_human"
PHASE_DONE = "done"
PHASE_STOPPED = "stopped"

RESULT_APPROVED = "approved"
RESULT_STOPPED = "stopped"
RESULT_ESCALATED = "escalated"
CLOSE_RESULTS = (RESULT_APPROVED, RESULT_STOPPED, RESULT_ESCALATED)

COMMAND_JOB_START = "job-start"
COMMAND_STAGE_SET = "stage-set"
COMMAND_CLOSE = "close"
COMMAND_REVIEW_START = "review-start"
COMMAND_VERDICT_PATH = "verdict-path"
COMMAND_VERDICT = "verdict"
COMMAND_PAUSE = "pause"
COMMAND_DASHBOARD = "dashboard"
COMMAND_NOTE_PATH = "note-path"
COMMAND_RESUME = "resume"
COMMAND_PLAN_PATH = "plan-path"

DECISION_APPROVE = "approve"
DECISION_RETURN = "return"
DECISIONS = (DECISION_APPROVE, DECISION_RETURN)
APPROVER_HUMAN = "human"

VERDICT_APPROVED = "APROBADA"
VERDICT_REJECTED = "RECHAZADA"
VERDICT_MANUAL_REVIEW = "REVISIÓN MANUAL"
VERDICT_RESULTS = (VERDICT_APPROVED, VERDICT_REJECTED, VERDICT_MANUAL_REVIEW)

TRACE_ACTOR_ORCHESTRATOR = "orchestrator"
TRACE_ACTOR_HUMAN = "human"
TRACE_ACTOR_REVIEWER_PREFIX = "reviewer:"
TRACE_KIND_JOB_START = "job_start"
TRACE_KIND_STAGE_SET = "stage_set"
TRACE_KIND_REVIEW_START = "review_start"
TRACE_KIND_VERDICT = "verdict"
TRACE_KIND_PAUSE = "pause"
TRACE_KIND_RESUME = "resume"
TRACE_KIND_CLOSE = "close"
TRACE_KIND_PLAN_PATH = "plan_path"

PAUSE_MANUAL_REVIEW = "manual_review"
PAUSE_LOW_CONFIDENCE = "low_confidence"
PAUSE_THREE_REJECTIONS = "three_rejections"
PAUSE_REASONS = (PAUSE_MANUAL_REVIEW, PAUSE_LOW_CONFIDENCE, PAUSE_THREE_REJECTIONS, "decision")

INVALID_PATH_MESSAGE = "El camino '{value}' no es válido; use uno de: {allowed}."
INVALID_STATUS_MESSAGE = "El estado '{value}' no es válido; use uno de: {allowed}."
INVALID_RESULT_MESSAGE = "El resultado '{value}' no es válido; use uno de: {allowed}."
INVALID_STAGE_MESSAGE = (
    "La etapa '{value}' no es válida; use el formato \"número|nombre\" con un número entero."
)
DUPLICATE_STAGE_MESSAGE = "Hay números de etapa repetidos en --stage; cada etapa debe tener un número distinto."
UNKNOWN_JOB_MESSAGE = "No existe el trabajo '{job_id}' en {path}."
UNKNOWN_STAGE_MESSAGE = "El trabajo '{job_id}' no tiene la etapa {number}."
INVALID_REASON_MESSAGE = "El motivo '{value}' no es válido; use uno de: {allowed}."
INVALID_REVIEWER_NAME_MESSAGE = (
    "El revisor '{value}' no es válido; use solo letras, números, guiones y guion bajo."
)
INVALID_JOB_ID_MESSAGE = (
    "El valor de --id no es válido: no puede estar vacío, ser \".\" o \"..\", ni tener espacios, "
    "separadores de ruta o caracteres de control."
)
INVALID_BRANCH_MESSAGE = (
    "La rama '{value}' no es válida para un plan: no puede ser una rama protegida ({protected}) "
    "y, sin el prefijo feature/ o fix/, debe servir como identificador (sin espacios ni '/')."
)
INVALID_PLAN_DATE_MESSAGE = "La fecha '{value}' no es válida; use el formato yyyymmdd (por ejemplo 20261129)."
INVALID_DECISION_MESSAGE = "La decisión '{value}' no es válida; use uno de: {allowed}."
NOT_PAUSED_MESSAGE = "El trabajo '{job_id}' no está pausado; no hay nada que retomar."
NOTE_REQUIRED_MESSAGE = "Para devolver hay que indicar --note-file con el archivo de la nota de la persona."
NOTE_NOT_ALLOWED_MESSAGE = "--note-file solo se usa con --decision return."
MISSING_NOTE_FILE_MESSAGE = (
    "No existe el archivo de nota '{file}' dentro de {folder}; guárdelo en la ruta que imprime note-path "
    "antes de retomar."
)
INVALID_CONFIDENCE_MESSAGE = "La confianza '{value}' no es válida; use un número entre 0 y 1."
NO_REVIEW_MESSAGE = "El trabajo '{job_id}' no tiene una ronda de revisión; use review-start primero."
UNEXPECTED_REVIEWER_MESSAGE = (
    "El revisor '{reviewer}' no está entre los revisores esperados de la ronda: {allowed}."
)
STAGE_NOT_IN_REVIEW_MESSAGE = "La etapa {stage} no forma parte de la ronda de revisión."
REVIEW_STAGE_REQUIRED_MESSAGE = "La ronda de un trabajo completo requiere --stage con el número de la etapa."
REVIEW_STAGE_DIRECT_MESSAGE = "El camino directo no usa --stage: no tiene etapas."
INVALID_LEGACY_STAGES_MESSAGE = "review.stages of a version 1 board must be null or a list."
REVIEW_ONE_STAGE_MESSAGE = "Una ronda revisa una sola etapa; use --stage una vez."
PAUSE_ONE_STAGE_MESSAGE = "Una pausa afecta a una sola etapa como máximo; use --stage una vez."
MISSING_VERDICT_FILE_MESSAGE = (
    "No existe el archivo de veredicto '{file}' dentro de {folder}; escríbalo antes de registrar el veredicto."
)
UNREADABLE_BOARD_MESSAGE = (
    "No se pudo leer {path} como un tablero válido. No se modificó nada; "
    "corrija o elimine el archivo y vuelva a intentarlo."
)
INVALID_PORT_MESSAGE = "El puerto {value} no es válido; use un número entre {min} y {max}."
DASHBOARD_SERVER_ERROR_MESSAGE = "No se encontró el servidor del tablero {script} (trace_server.py)."
DASHBOARD_FOLDER_ERROR_MESSAGE = "No se pudo crear la carpeta {folder}: {detail}."
USAGE_ERROR_MESSAGE = "Uso incorrecto: {detail}"
WRITE_ERROR_MESSAGE = "No se pudo escribir {path}: {detail}. No se modificó nada."
INVALID_SHA_MESSAGE = "El SHA '{value}' no es válido; use de 4 a 40 caracteres hexadecimales."
UNKNOWN_SHA_MESSAGE = "El SHA '{value}' no corresponde a ningún commit del repositorio."
GIT_ERROR_MESSAGE = "No se pudo consultar git en {root}: {detail}."

COMMAND_NEXT_K = "next-k"
COMMAND_DIFF_CHECK = "diff-check"
COMMAND_COMBINE = "combine"
MIN_APPROVAL_CONFIDENCE = 0.7
MAX_REJECTIONS = 3
ACTION_REJECT = "reject"
ACTION_RETURN = "return"
ACTION_APPROVE = "approve"
REJECT_PRECEDENCE = (PAUSE_MANUAL_REVIEW, PAUSE_LOW_CONFIDENCE, PAUSE_THREE_REJECTIONS)
REASON_MANUAL_MESSAGE = "{reviewer} pidió revisión manual."
REASON_LOW_CONFIDENCE_MESSAGE = "{reviewer} dio confianza {confidence}, menor que {minimum}."
REASON_OMITTED_MESSAGE = "{reviewer} omitió la etapa."
REASON_NO_REVIEWERS_MESSAGE = "Ningún revisor debía opinar sobre la etapa."
REASON_REJECTED_MESSAGE = "{reviewer} rechazó la etapa."
REASON_THIRD_REJECTION_MESSAGE = "Sería el rechazo número {count} desde la última decisión de una persona."
REJECT_DETAIL_STAGE_TEMPLATE = "etapa {stage}: {reason}"
REJECT_DETAIL_DIRECT_TEMPLATE = "ronda directa: {reason}"
REJECT_REASON_SEPARATOR = ", "
SHA_PATTERN = re.compile(r"[0-9a-fA-F]{4,40}")
GIT_TIMEOUT_SECONDS = 30
GIT_FIELD_SEPARATOR = "\x1f"
GIT_NUL = "\x00"
FIRST_STAGE_NUMBER = 1
DIRECT_SCOPE_TEMPLATE = "({job_id})"
STAGE_SCOPE_TEMPLATE = "({job_id}-E{stage})"
REVISION_PATTERN = re.compile(r"revisión (\d+):")
DIFF_SAFE_ARGUMENTS = ["--no-renames", "--no-ext-diff", "--no-textconv"]
MODE_DIRECT = "direct"
MODE_STAGE = "stage"
DIFF_MODES = (MODE_DIRECT, MODE_STAGE)
INVALID_MODE_MESSAGE = "El modo '{value}' no es válido; use uno de: {allowed}."
NUMSTAT_FIELD_SEPARATOR = "\t"
NUMSTAT_FIELD_COUNT = 3
NUMSTAT_BINARY_COUNT = "-"
MAX_DIRECT_CHANGE_FILES = 3
MAX_DIRECT_CHANGE_LINES = 100
MAX_DIRECT_TOTAL_LINES = 250
MAX_STAGE_LINES = 600
MAX_STAGE_FILES = 8
TEST_DIR_NAMES = frozenset(("tests", "test", "__tests__"))
TEST_FILE_PATTERNS = (
    "test_*.py", "*_test.*", "*.test.*", "*.spec.*", "conftest.py", "pytest.ini", ".coveragerc", "jest.config.*",
)
DOC_FILE_NAMES = frozenset(("README.md", "AGENTS.md", "CHANGELOG.md"))
KIND_TEST = "test"
KIND_DOC = "doc"
KIND_CHANGE = "change"

Job = Dict[str, Any]
Board = Dict[str, Any]


class BoardError(Exception):
    """Raised for any usage or data error; the message is shown to the user."""


class BoardArgumentParser(argparse.ArgumentParser):
    """Argument parser that raises ``BoardError`` instead of exiting on bad usage."""

    def error(self, message: str) -> NoReturn:
        """Raise a ``BoardError`` carrying the parser message.

        Args:
            message: Description of the usage problem found by ``argparse``.

        Raises:
            BoardError: Always, with the message in Spanish framing.
        """
        raise BoardError(USAGE_ERROR_MESSAGE.format(detail=message))


def current_time() -> datetime:
    """Return the current time in UTC; the only clock of this module, so tests can replace it."""
    return datetime.now(timezone.utc)


def now_iso() -> str:
    """Return the current UTC time as an ISO 8601 string without fractions."""
    return current_time().strftime(TIMESTAMP_FORMAT)


def resolve_root(root_option: Optional[str]) -> str:
    """Return the project root: ``--root``, the git top level, or the current folder.

    Args:
        root_option: Value given with ``--root``, if any.

    Returns:
        Absolute or user-given path of the project root.
    """
    if root_option:
        return root_option
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return os.getcwd()
    return completed.stdout.strip() or os.getcwd()


def board_file_path(root: str) -> str:
    """Return the path of ``board.json`` inside ``root``."""
    return os.path.join(root, HARNESS_DIR_NAME, BOARD_FILE_NAME)


def is_valid_job(job: Any) -> bool:
    """Return whether ``job`` has the keys and list of stages the commands rely on."""
    if not isinstance(job, dict) or any(key not in job for key in REQUIRED_JOB_KEYS):
        return False
    if not isinstance(job["stages"], list):
        return False
    return all(
        isinstance(stage, dict) and all(key in stage for key in REQUIRED_STAGE_KEYS)
        for stage in job["stages"]
    )


def normalize_legacy_job(job: Job) -> None:
    """Rewrite a job of schema version 1 (batches) into version 2 (one stage per round), in memory.

    Drops the batch keys and turns ``review.stages`` into ``review.stage``: a round of one
    stage keeps it, a direct round keeps ``None`` and a round of several stages is discarded
    (``review`` becomes ``None``; the orchestrator reopens it). ``pause.stages`` is kept as is.
    Jobs already in version 2 are left untouched.

    Args:
        job: A valid job; it is modified in place.

    Raises:
        ValueError: If ``review.stages`` is neither ``None`` nor a list.
    """
    for key in LEGACY_JOB_KEYS:
        job.pop(key, None)
    for stage in job["stages"]:
        for key in LEGACY_STAGE_KEYS:
            stage.pop(key, None)
    review = job.get("review")
    if not isinstance(review, dict) or "stages" not in review:
        return
    legacy_stages = review["stages"]
    if legacy_stages is not None and not isinstance(legacy_stages, list):
        raise ValueError(INVALID_LEGACY_STAGES_MESSAGE)
    for key in LEGACY_REVIEW_KEYS:
        review.pop(key, None)
    if legacy_stages is None:
        review["stage"] = None
    elif len(legacy_stages) == SINGLE_STAGE_COUNT:
        review["stage"] = legacy_stages[FIRST_STAGE_INDEX]
    else:
        job["review"] = None


def load_board(root: str) -> Board:
    """Read ``board.json``, or return an empty board when the file is missing.

    Args:
        root: Project root.

    Returns:
        The parsed board.

    Raises:
        BoardError: If the file exists but is not a JSON object with a ``jobs`` list
            of complete jobs.
    """
    path = board_file_path(root)
    if not os.path.exists(path):
        return {"schema_version": SCHEMA_VERSION, "updated_at": now_iso(), "jobs": []}
    try:
        with open(path, "r", encoding="utf-8") as board_file:
            board = json.load(board_file)
    except (OSError, ValueError, RecursionError):
        raise BoardError(UNREADABLE_BOARD_MESSAGE.format(path=path))
    if not isinstance(board, dict) or not isinstance(board.get("jobs"), list):
        raise BoardError(UNREADABLE_BOARD_MESSAGE.format(path=path))
    if not all(is_valid_job(job) for job in board["jobs"]):
        raise BoardError(UNREADABLE_BOARD_MESSAGE.format(path=path))
    try:
        for job in board["jobs"]:
            normalize_legacy_job(job)
    except ValueError:
        raise BoardError(UNREADABLE_BOARD_MESSAGE.format(path=path))
    return board


def git_exclude_path(root: str) -> Optional[str]:
    """Return the path of the git ``info/exclude`` file that applies to ``root``.

    Asks git first, so worktrees and submodules (where ``.git`` is a file) resolve
    to the shared ``info/exclude``; falls back to ``<root>/.git/info/exclude`` when
    git is unavailable and ``.git`` is a folder.

    Args:
        root: Project root.

    Returns:
        The path, or ``None`` when ``root`` is not a git checkout.
    """
    try:
        completed = subprocess.run(
            ["git", "-C", root, "rev-parse", "--git-path", GIT_EXCLUDE_GIT_PATH],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        completed = None
    reported = completed.stdout.strip() if completed else ""
    if reported:
        return os.path.join(root, reported)
    git_dir = os.path.join(root, GIT_DIR_NAME)
    if os.path.isdir(git_dir):
        return os.path.join(git_dir, GIT_INFO_DIR_NAME, GIT_EXCLUDE_FILE_NAME)
    return None


def ensure_git_exclude(root: str) -> None:
    """Add ``.harness/`` to the git ``info/exclude`` file once, when ``root`` is a git checkout.

    Args:
        root: Project root.
    """
    exclude_path = git_exclude_path(root)
    if exclude_path is None:
        return
    os.makedirs(os.path.dirname(exclude_path), exist_ok=True)
    content = ""
    if os.path.exists(exclude_path):
        with open(exclude_path, "r", encoding="utf-8") as exclude_file:
            content = exclude_file.read()
    if EXCLUDE_ENTRY in content.splitlines():
        return
    separator = "\n" if content and not content.endswith("\n") else ""
    with open(exclude_path, "a", encoding="utf-8") as exclude_file:
        exclude_file.write(separator + EXCLUDE_ENTRY + "\n")


def write_file_atomically(root: str, path: str, content: bytes, temp_prefix: str) -> None:
    """Write ``content`` to ``path`` atomically and make sure ``.harness/`` stays out of git.

    The bytes go to a temporary file in the same folder that then replaces ``path``,
    so a reader never sees a half-written file.

    Args:
        root: Project root.
        path: Destination file; its folder is created when missing.
        content: Exact bytes to store.
        temp_prefix: Prefix of the temporary file.

    Raises:
        BoardError: If the file cannot be written.
    """
    temp_path = None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        descriptor, temp_path = tempfile.mkstemp(prefix=temp_prefix, dir=os.path.dirname(path))
        with os.fdopen(descriptor, "wb") as temp_file:
            temp_file.write(content)
        os.chmod(temp_path, BOARD_FILE_MODE)
        ensure_git_exclude(root)
        os.replace(temp_path, path)
        temp_path = None
    except OSError as error:
        raise BoardError(WRITE_ERROR_MESSAGE.format(path=path, detail=error))
    finally:
        if temp_path is not None and os.path.exists(temp_path):
            os.remove(temp_path)


def save_board(root: str, board: Board) -> None:
    """Write ``board`` atomically and make sure ``.harness/`` stays out of git.

    Args:
        root: Project root.
        board: Board to store; its ``updated_at`` is refreshed.

    Raises:
        BoardError: If the file cannot be written.
    """
    board["schema_version"] = SCHEMA_VERSION
    board["updated_at"] = now_iso()
    text = json.dumps(board, ensure_ascii=False, indent=2) + "\n"
    write_file_atomically(root, board_file_path(root), text.encode("utf-8"), BOARD_TEMP_PREFIX)


def has_open_round(job: Job) -> bool:
    """Return whether the current review round still lacks a verdict from an expected reviewer."""
    review = job.get("review")
    if not review:
        return False
    answered = {verdict["reviewer"] for verdict in review["verdicts"]}
    return any(name not in answered for name in review["expected_reviewers"])


def derive_stageless_phase(job: Job) -> str:
    """Return the phase of an open job without stages (direct path) from its review round."""
    if has_open_round(job):
        return PHASE_REVIEWING
    if job.get("review"):
        return PHASE_IMPLEMENTING
    return PHASE_PLANNING


def derive_phase(job: Job) -> str:
    """Compute the phase of a job from its result, pause and stages.

    Args:
        job: Job dictionary.

    Returns:
        One of the ``PHASE_*`` values; the orchestrator never writes it.
    """
    if job["result"] == RESULT_APPROVED:
        return PHASE_DONE
    if job["result"] in (RESULT_STOPPED, RESULT_ESCALATED):
        return PHASE_STOPPED
    if job["pause"]:
        return PHASE_WAITING_HUMAN
    stages = job["stages"]
    if not stages:
        return derive_stageless_phase(job)
    statuses = [stage["status"] for stage in stages]
    if STATUS_REVIEWING in statuses or all(status == STATUS_APPROVED for status in statuses):
        return PHASE_REVIEWING
    return PHASE_IMPLEMENTING


def touch_job(job: Job) -> None:
    """Refresh the derived phase and the modification time of ``job``."""
    job["phase"] = derive_phase(job)
    job["updated_at"] = now_iso()


def choice(value: str, allowed: tuple, message: str) -> str:
    """Return ``value`` if it is one of ``allowed``.

    Args:
        value: Value given by the user.
        allowed: Accepted values.
        message: Error template with ``{value}`` and ``{allowed}``.

    Raises:
        BoardError: If ``value`` is not accepted.
    """
    if value not in allowed:
        raise BoardError(message.format(value=value, allowed=", ".join(allowed)))
    return value


def parse_stage(spec: str) -> Dict[str, Any]:
    """Build a pending stage from a ``"number|name"`` option value.

    Args:
        spec: Text given with ``--stage``.

    Returns:
        The stage dictionary of the schema.

    Raises:
        BoardError: If the text does not have two fields or the number is not an integer.
    """
    fields = spec.split(STAGE_SEPARATOR)
    if len(fields) != STAGE_FIELD_COUNT:
        raise BoardError(INVALID_STAGE_MESSAGE.format(value=spec))
    try:
        number = int(fields[FIRST_STAGE_FIELD])
    except ValueError:
        raise BoardError(INVALID_STAGE_MESSAGE.format(value=spec))
    return {
        "number": number,
        "name": fields[SECOND_STAGE_FIELD],
        "status": STATUS_PENDING,
        "rejections": 0,
        "rejection_base": 0,
        "approved_by": None,
    }


def check_job_id(job_id: str) -> str:
    """Return ``job_id`` when it is safe as a folder name and inside a backlog line.

    Args:
        job_id: Identifier given with ``--id``.

    Raises:
        BoardError: If the id is empty, is ``.`` or ``..``, or has whitespace, path
            separators or control characters.
    """
    if job_id in RESERVED_JOB_IDS or not JOB_ID_PATTERN.fullmatch(job_id):
        raise BoardError(INVALID_JOB_ID_MESSAGE)
    return job_id


def find_stage(job: Job, number: int) -> Dict[str, Any]:
    """Return the stage ``number`` of ``job``.

    Args:
        job: Job dictionary.
        number: Stage number.

    Raises:
        BoardError: If the job has no such stage.
    """
    for stage in job["stages"]:
        if stage["number"] == number:
            return stage
    raise BoardError(UNKNOWN_STAGE_MESSAGE.format(job_id=job["id"], number=number))


def find_job(board: Board, job_id: str, root: str) -> Job:
    """Return the job with ``job_id``.

    Args:
        board: Loaded board.
        job_id: Identifier of the job.
        root: Project root, used only in the error message.

    Raises:
        BoardError: If the board has no job with ``job_id``.
    """
    for job in board["jobs"]:
        if job.get("id") == job_id:
            return job
    raise BoardError(UNKNOWN_JOB_MESSAGE.format(job_id=job_id, path=board_file_path(root)))


def record_trace_event(root: str, kind: str, create_store: bool = False, **fields: Any) -> None:
    """Append one harness event to ``.harness/traces.db``; a failure is ignored.

    The database is only created when ``create_store`` is true (``plan-path``, the first
    call of a job); otherwise a missing database is left missing, so a state change does
    not add files to ``.harness/`` on its own.

    The trace is visibility, not a control: ``board.json`` stays the source of the current
    state, so any database problem (missing, corrupt, locked) must not change the exit code
    or the output of the subcommand.

    Args:
        root: Project root.
        kind: Event kind (``job_start``, ``verdict``...).
        create_store: Whether the database may be created when it does not exist yet.
        **fields: ``job_id``, ``batch``, ``stage``, ``iteration``, ``actor`` and ``detail``
            as accepted by ``traces_store.append_event``; ``actor`` defaults to the orchestrator.
    """
    fields.setdefault("actor", TRACE_ACTOR_ORCHESTRATOR)
    store_path = os.path.join(root, HARNESS_DIR_NAME, traces_store.DB_FILE_NAME)
    if not create_store and not os.path.exists(store_path):
        return
    try:
        conn = traces_store.open_store(root)
        if conn is None:
            return
        try:
            traces_store.append_event(conn, kind, at=traces_store.utc_now_iso(), **fields)
        finally:
            conn.close()
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return


def job_start(root: str, args: argparse.Namespace) -> None:
    """Create a job, or update ``path``, ``plan`` and ``stages`` of an existing one.

    Args:
        root: Project root.
        args: Parsed options of ``job-start``.

    Raises:
        BoardError: On invalid options, repeated stage numbers or an unreadable board.
    """
    job_id = args.id
    job_path = choice(args.path, JOB_PATHS, INVALID_PATH_MESSAGE)
    stages = [parse_stage(spec) for spec in args.stage]
    numbers = [stage["number"] for stage in stages]
    if len(set(numbers)) != len(numbers):
        raise BoardError(DUPLICATE_STAGE_MESSAGE)
    board = load_board(root)
    existing = [job for job in board["jobs"] if job.get("id") == job_id]
    if existing:
        job = existing[0]
    else:
        job = {
            "id": job_id,
            "title": args.title,
            "branch": args.branch,
            "base_sha": None,
            "created_at": now_iso(),
            "result": None,
            "review": None,
            "pause": None,
            "notes": [],
        }
        board["jobs"].append(job)
    job.update({"path": job_path, "plan": args.plan, "stages": stages})
    touch_job(job)
    save_board(root, board)
    record_trace_event(
        root, TRACE_KIND_JOB_START, job_id=job_id,
        detail={"path": job_path, "title": job["title"], "branch": job["branch"], "stages": numbers},
    )


def stage_set(root: str, args: argparse.Namespace) -> None:
    """Set the status of one stage, counting a rejection when it leaves review as returned.

    Args:
        root: Project root.
        args: Parsed options of ``stage-set``.

    Raises:
        BoardError: On an unknown job or stage, an invalid status or an unreadable board.
    """
    status = choice(args.status, STAGE_STATUSES, INVALID_STATUS_MESSAGE)
    board = load_board(root)
    job = find_job(board, args.id, root)
    stage = find_stage(job, args.stage)
    if stage["status"] == STATUS_REVIEWING and status == STATUS_RETURNED:
        stage["rejections"] += 1
    stage["status"] = status
    touch_job(job)
    save_board(root, board)
    record_trace_event(
        root, TRACE_KIND_STAGE_SET, job_id=job["id"], stage=stage["number"],
        detail={"status": status},
    )


def close_job(root: str, args: argparse.Namespace) -> None:
    """Record the final result of a job.

    Args:
        root: Project root.
        args: Parsed options of ``close``.

    Raises:
        BoardError: On an unknown job, an invalid result or an unreadable board.
    """
    result = choice(args.result, CLOSE_RESULTS, INVALID_RESULT_MESSAGE)
    board = load_board(root)
    job = find_job(board, args.id, root)
    job["result"] = result
    touch_job(job)
    save_board(root, board)
    record_trace_event(root, TRACE_KIND_CLOSE, job_id=job["id"], detail={"result": result})


def check_reviewer_name(name: str) -> str:
    """Return ``name`` if it is safe to use inside a file name.

    Raises:
        BoardError: If ``name`` has characters other than letters, digits, ``-`` and ``_``.
    """
    if not REVIEWER_NAME_PATTERN.match(name):
        raise BoardError(INVALID_REVIEWER_NAME_MESSAGE.format(value=name))
    return name


def ensure_dir(folder: str) -> None:
    """Create ``folder`` and its parents when missing.

    Args:
        folder: Path of the folder to create.

    Raises:
        BoardError: If the folder cannot be created.
    """
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as error:
        raise BoardError(WRITE_ERROR_MESSAGE.format(path=folder, detail=error))


def verdicts_dir(root: str, job_id: str) -> str:
    """Return the folder where the verdict files of ``job_id`` are stored."""
    return os.path.join(root, HARNESS_DIR_NAME, JOBS_DIR_NAME, job_id, VERDICTS_DIR_NAME)


def round_stage_number(job: Job, stages: List[int]) -> Optional[int]:
    """Return the single stage a review round covers, or ``None`` on the direct path.

    Args:
        job: Job that opens the round.
        stages: Values given with ``--stage``.

    Returns:
        The stage number, or ``None`` for a direct job.

    Raises:
        BoardError: If a complete job gets no stage, a direct job gets one, or more than one is given.
    """
    if len(stages) > SINGLE_STAGE_COUNT:
        raise BoardError(REVIEW_ONE_STAGE_MESSAGE)
    if job["path"] == PATH_DIRECT:
        if stages:
            raise BoardError(REVIEW_STAGE_DIRECT_MESSAGE)
        return None
    if not stages:
        raise BoardError(REVIEW_STAGE_REQUIRED_MESSAGE)
    return find_stage(job, stages[FIRST_STAGE_INDEX])["number"]


def review_start(root: str, args: argparse.Namespace) -> None:
    """Start a review round of one stage, replacing the previous one.

    Args:
        root: Project root.
        args: Parsed options of ``review-start``.

    Raises:
        BoardError: On an unknown job or stage, an invalid reviewer name, a wrong number of
            stages for the job path, or an unreadable board.
    """
    reviewers = [check_reviewer_name(name) for name in args.reviewer]
    board = load_board(root)
    job = find_job(board, args.id, root)
    stage = round_stage_number(job, args.stage)
    job["base_sha"] = args.base_sha
    job["review"] = {
        "stage": stage,
        "iteration": args.iteration,
        "expected_reviewers": reviewers,
        "verdicts": [],
    }
    touch_job(job)
    save_board(root, board)
    detail_stages = [] if stage is None else [stage]
    record_trace_event(
        root, TRACE_KIND_REVIEW_START, job_id=job["id"], stage=stage, iteration=args.iteration,
        detail={"reviewers": reviewers, "stages": detail_stages, "base_sha": args.base_sha},
    )


def verdict_path(root: str, args: argparse.Namespace) -> None:
    """Print the absolute path where a reviewer answer must be written, creating its folder.

    This is the only place that builds the verdict file name.

    Args:
        root: Project root.
        args: Parsed options of ``verdict-path``.

    Raises:
        BoardError: On an unknown job or stage, an invalid reviewer name, a stage that does not
            fit the job path, or an unreadable board.
    """
    reviewer = check_reviewer_name(args.reviewer)
    job = find_job(load_board(root), args.id, root)
    stage = round_stage_number(job, [] if args.stage is None else [args.stage])
    template = DIRECT_VERDICT_NAME if stage is None else STAGE_VERDICT_NAME
    name = template.format(stage=stage, iteration=args.iteration, reviewer=reviewer)
    folder = verdicts_dir(root, args.id)
    ensure_dir(folder)
    print(os.path.join(folder, name))


def plan_job_id(branch: str) -> str:
    """Return the job id of ``branch``: the branch without its ``feature/`` or ``fix/`` prefix.

    Args:
        branch: Working branch name.

    Raises:
        BoardError: If the branch is protected or the remaining id is not a valid job id.
    """
    job_id = branch
    for prefix in BRANCH_PREFIXES:
        if branch.startswith(prefix):
            job_id = branch[len(prefix):]
            break
    invalid = BoardError(INVALID_BRANCH_MESSAGE.format(value=branch, protected=", ".join(PROTECTED_BRANCHES)))
    if branch in PROTECTED_BRANCHES or job_id in PROTECTED_BRANCHES:
        raise invalid
    try:
        return check_job_id(job_id)
    except BoardError:
        raise invalid


def check_plan_date(date: str) -> str:
    """Return ``date`` when it is a real calendar date written as ``yyyymmdd``.

    Raises:
        BoardError: If the text is not exactly eight digits forming a valid date.
    """
    invalid = BoardError(INVALID_PLAN_DATE_MESSAGE.format(value=date))
    if not PLAN_DATE_PATTERN.fullmatch(date):
        raise invalid
    try:
        datetime.strptime(date, PLAN_DATE_FORMAT)
    except ValueError:
        raise invalid
    return date


def latest_plan_name(folder: str, job_id: str) -> Optional[str]:
    """Return the file name of the most recent plan of ``job_id`` in ``folder``, if any."""
    pattern = re.compile(PLAN_FILE_PATTERN_TEMPLATE.format(job_id=re.escape(job_id)))
    dated_names = [
        (match.group(1), name)
        for name in os.listdir(folder)
        for match in [pattern.fullmatch(name)]
        if match
    ]
    return max(dated_names)[1] if dated_names else None


def plan_path(root: str, args: argparse.Namespace) -> None:
    """Print the absolute path of the plan of a branch, creating only its folder.

    This is the only place that builds the plan file name. When a plan of the same
    branch already exists, its path is printed so the creation date never changes.
    The plan file itself and ``board.json`` are not created or touched.

    Args:
        root: Project root.
        args: Parsed options of ``plan-path``.

    Raises:
        BoardError: On a protected or invalid branch, an invalid date or an unwritable folder.
    """
    job_id = plan_job_id(args.branch)
    date = check_plan_date(args.date)
    folder = os.path.join(root, HARNESS_DIR_NAME, PLANS_DIR_NAME)
    ensure_dir(folder)
    ensure_git_exclude(root)
    name = latest_plan_name(folder, job_id) or PLAN_NAME_TEMPLATE.format(job_id=job_id, date=date)
    print(os.path.join(folder, name))
    record_trace_event(
        root, TRACE_KIND_PLAN_PATH, create_store=True, job_id=job_id, detail={"branch": args.branch, "plan": name},
    )


def evaluate_stage(
    review: Dict[str, Any], stage: Optional[int], job_stage: Optional[Dict[str, Any]]
) -> Tuple[Dict[str, Any], List[str]]:
    """Decide the stage of a round from the verdicts of the reviewers that had to answer it.

    A rejection wins: a stage with any rejection returns and never ends the run for the
    doubts of another reviewer, which stay in ``reasons`` as context for the correction;
    the only exception is a rejection that would be the third since ``rejection_base``,
    which ends the run as not accepted. Without rejections, a manual review, a confidence
    below the minimum, an omission or a round without reviewers also ends the run as not
    accepted (``reject``); otherwise the stage is approved.

    Args:
        review: The current round of the job.
        stage: Stage number, or ``None`` on the direct path.
        job_stage: The stage entry of the job, or ``None`` when there is none.

    Returns:
        The decision (``action``, ``reasons`` and ``rejections_so_far``) and its reject
        reasons in precedence order (empty unless it rejects).
    """
    answers = {
        verdict["reviewer"]: verdict for verdict in review["verdicts"] if verdict["stage"] == stage
    }
    reviewers = review["expected_reviewers"]
    reasons: List[str] = []
    manual = low = rejected = False
    for reviewer in reviewers:
        answer = answers.get(reviewer)
        if answer is None:
            low = True
            reasons.append(REASON_OMITTED_MESSAGE.format(reviewer=reviewer))
            continue
        if answer["result"] == VERDICT_MANUAL_REVIEW:
            manual = True
            reasons.append(REASON_MANUAL_MESSAGE.format(reviewer=reviewer))
        if answer["confidence"] < MIN_APPROVAL_CONFIDENCE:
            low = True
            reasons.append(REASON_LOW_CONFIDENCE_MESSAGE.format(
                reviewer=reviewer, confidence=answer["confidence"], minimum=MIN_APPROVAL_CONFIDENCE,
            ))
        if answer["result"] == VERDICT_REJECTED:
            rejected = True
            reasons.append(REASON_REJECTED_MESSAGE.format(reviewer=reviewer))
    if not reviewers:
        low = True
        reasons.append(REASON_NO_REVIEWERS_MESSAGE)
    rejections_so_far = 0
    if job_stage is not None:
        rejections_so_far = job_stage["rejections"] - job_stage.get("rejection_base", 0)
    third = rejected and rejections_so_far + 1 >= MAX_REJECTIONS
    if third:
        reasons.append(REASON_THIRD_REJECTION_MESSAGE.format(count=rejections_so_far + 1))
    if rejected:
        reject_reasons = [PAUSE_THREE_REJECTIONS] if third else []
    else:
        doubts = ((PAUSE_MANUAL_REVIEW, manual), (PAUSE_LOW_CONFIDENCE, low))
        reject_reasons = [reason for reason, found in doubts if found]
    if reject_reasons:
        action = ACTION_REJECT
    elif rejected:
        action = ACTION_RETURN
    else:
        action = ACTION_APPROVE
    decision = {"action": action, "reasons": reasons, "rejections_so_far": rejections_so_far}
    return decision, reject_reasons


def combine_round(job: Job) -> Dict[str, Any]:
    """Combine the verdicts of the current round into the action the coordinator must take.

    Pure function: it reads ``job`` and returns a new dictionary. The round has one
    stage (``review.stage``) or none on the direct path, where ``stage`` is ``None``.
    The reject reason follows ``REJECT_PRECEDENCE`` and every reason found is listed in
    ``reject.detail``.

    Args:
        job: A job with an open review round.

    Returns:
        ``id``, ``path``, ``stage``, ``iteration``, ``action`` (``approve``, ``return`` or
        ``reject``), ``reasons``, ``rejections_so_far`` and ``reject`` (``None`` or
        ``{reason, detail}``).
    """
    review = job["review"]
    stage = review["stage"]
    job_stage = next((entry for entry in job["stages"] if entry["number"] == stage), None)
    decision, reject_reasons = evaluate_stage(review, stage, job_stage)
    reject = None
    if reject_reasons:
        template = REJECT_DETAIL_DIRECT_TEMPLATE if stage is None else REJECT_DETAIL_STAGE_TEMPLATE
        reject = {
            "reason": next(reason for reason in REJECT_PRECEDENCE if reason in reject_reasons),
            "detail": template.format(stage=stage, reason=REJECT_REASON_SEPARATOR.join(reject_reasons)),
        }
    return {
        "id": job["id"],
        "path": job["path"],
        "stage": stage,
        "iteration": review["iteration"],
        "action": decision["action"],
        "reasons": decision["reasons"],
        "rejections_so_far": decision["rejections_so_far"],
        "reject": reject,
    }


def combine_verdicts(root: str, args: argparse.Namespace) -> None:
    """Print the combined outcome of the current review round of a job.

    Read-only: writes no ``board.json``, creates no ``.harness/`` and leaves no trace event.

    Args:
        root: Project root.
        args: Parsed options of ``combine``.

    Raises:
        BoardError: On an unknown job, a job without a review round or an unreadable board.
    """
    job = find_job(load_board(root), args.id, root)
    if not job.get("review"):
        raise BoardError(NO_REVIEW_MESSAGE.format(job_id=args.id))
    print(json.dumps(combine_round(job), ensure_ascii=False))


def run_git(root: str, args: List[str]) -> str:
    """Run ``git -C root <args>`` without a shell and return its standard output.

    This is the only place that starts git for the read-only queries, so every call
    gets the same safety: argument list, timeout, and no external diff programs.

    Args:
        root: Project root used as the git working directory.
        args: Arguments after ``git -C <root> -c core.quotepath=off``.

    Returns:
        The standard output of git.

    Raises:
        BoardError: If git is missing, times out or fails (for example, not a repository).
    """
    command = ["git", "-C", root, "-c", "core.quotepath=off", *args]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, check=True, timeout=GIT_TIMEOUT_SECONDS,
        )
    except subprocess.CalledProcessError as error:
        raise BoardError(GIT_ERROR_MESSAGE.format(root=root, detail=error.stderr.strip()))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BoardError(GIT_ERROR_MESSAGE.format(root=root, detail=error))
    return completed.stdout


def resolve_commit(root: str, value: str) -> str:
    """Validate ``value`` as a hexadecimal SHA and return the full SHA of that commit.

    The pattern is checked before git sees the value, so it can never be read as an option.

    Raises:
        BoardError: If the format is invalid or no such commit exists.
    """
    if not SHA_PATTERN.fullmatch(value):
        raise BoardError(INVALID_SHA_MESSAGE.format(value=value))
    try:
        return run_git(root, ["rev-parse", "--verify", "--quiet", f"{value}^{{commit}}"]).strip()
    except BoardError:
        raise BoardError(UNKNOWN_SHA_MESSAGE.format(value=value))


def scope_markers(job_id: str, stage: Optional[int]) -> List[str]:
    """Return the commit scopes of a stage; stage 1 also owns the direct scope (escalation, ``T-12``)."""
    if stage is None:
        return [DIRECT_SCOPE_TEMPLATE.format(job_id=job_id)]
    markers = [STAGE_SCOPE_TEMPLATE.format(job_id=job_id, stage=stage)]
    if stage == FIRST_STAGE_NUMBER:
        markers.append(DIRECT_SCOPE_TEMPLATE.format(job_id=job_id))
    return markers


def stage_scope_commits(root: str, job_id: str, stage: Optional[int], revision_range: str) -> List[Dict[str, str]]:
    """List the commits of a stage (or of the direct path) inside ``revision_range``.

    The scope is searched as a fixed string and then checked against the subject, so a
    scope quoted in a message body or an id with regex characters never matches by accident.

    Args:
        root: Project root.
        job_id: Job id (the commit scope without ``-E<N>``).
        stage: Stage number, or ``None`` for the direct path.
        revision_range: Git revision range, or ``HEAD`` for the whole history.

    Returns:
        Dictionaries with ``sha`` and ``subject``, newest first.
    """
    markers = scope_markers(job_id, stage)
    arguments = ["log", "--fixed-strings", f"--format=%H{GIT_FIELD_SEPARATOR}%s"]
    arguments += [f"--grep={marker}" for marker in markers] + [revision_range]
    commits = []
    for line in run_git(root, arguments).splitlines():
        sha, _, subject = line.partition(GIT_FIELD_SEPARATOR)
        if any(marker in subject for marker in markers):
            commits.append({"sha": sha, "subject": subject})
    return commits


def split_nul(output: str) -> List[str]:
    """Split NUL-separated git output into its non-empty entries."""
    return [entry for entry in output.split(GIT_NUL) if entry]


def commit_files(root: str, sha: str) -> List[str]:
    """Return the files touched by one commit, without rename detection."""
    output = run_git(root, ["diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "-z", "--no-renames", sha])
    return split_nul(output)


def next_k(root: str, args: argparse.Namespace) -> None:
    """Print the number of the next correction round (``revisión <k>:``) of a stage.

    Read-only: writes no ``board.json``, creates no ``.harness/`` and leaves no trace event.

    Args:
        root: Project root.
        args: Parsed options of ``next-k``.

    Raises:
        BoardError: If git cannot be queried.
    """
    commits = stage_scope_commits(root, args.id, args.stage, "HEAD")
    previous = sorted(
        {int(match.group(1)) for commit in commits for match in [REVISION_PATTERN.search(commit["subject"])] if match}
    )
    result = {"id": args.id, "stage": args.stage, "k": max(previous, default=0) + 1, "previous": previous}
    print(json.dumps(result, ensure_ascii=False))


def classify_path(path: str) -> str:
    """Classify a changed file as ``test``, ``doc`` (``R-09`` files) or ``change``.

    Tests are the "only tests" list of ``T-12``; documentation is ``README.md``,
    ``AGENTS.md`` or ``CHANGELOG.md`` in any folder; everything else is a change file.
    """
    parts = PurePosixPath(path).parts
    name = parts[-1]
    in_test_dir = any(folder in TEST_DIR_NAMES for folder in parts[:-1])
    if in_test_dir or any(fnmatch.fnmatchcase(name, pattern) for pattern in TEST_FILE_PATTERNS):
        return KIND_TEST
    if name in DOC_FILE_NAMES:
        return KIND_DOC
    return KIND_CHANGE


def changed_line_counts(root: str, base: str) -> List[Dict[str, Any]]:
    """Return ``path`` and ``lines`` (added plus deleted) of every file changed in ``<base>..HEAD``.

    Renames count as a deletion and an addition; a binary file counts as zero lines.
    """
    output = run_git(root, ["diff", "--numstat", "-z", *DIFF_SAFE_ARGUMENTS, base, "HEAD"])
    changes = []
    for entry in split_nul(output):
        added, deleted, path = entry.split(NUMSTAT_FIELD_SEPARATOR, NUMSTAT_FIELD_COUNT - 1)
        counted = NUMSTAT_BINARY_COUNT not in (added, deleted)
        changes.append({"path": path, "lines": int(added) + int(deleted) if counted else 0})
    return changes


def exceeded_limits(measured: Dict[str, int], limits: Dict[str, int]) -> List[str]:
    """Return the names of the ``limits`` that ``measured`` goes over, in the order of ``limits``."""
    return [name for name, limit in limits.items() if measured[name] > limit]


def diff_check(root: str, args: argparse.Namespace) -> None:
    """Print the size of ``<base>..HEAD`` against the thresholds of the direct path or of a stage.

    The stage mode does not count test files (``classify_path``) in ``files`` or ``lines``;
    their lines are reported apart as ``test_lines``. Documentation does count.

    Read-only: writes no ``board.json``, creates no ``.harness/`` and leaves no trace event.

    Args:
        root: Project root.
        args: Parsed options of ``diff-check``.

    Raises:
        BoardError: On an invalid mode or SHA, or if git cannot be queried.
    """
    mode = choice(args.mode, DIFF_MODES, INVALID_MODE_MESSAGE)
    changes = changed_line_counts(root, resolve_commit(root, args.base))
    files_of = {KIND_CHANGE: 0, KIND_TEST: 0, KIND_DOC: 0}
    lines_of = dict(files_of)
    for change in changes:
        kind = classify_path(change["path"])
        files_of[kind] += 1
        lines_of[kind] += change["lines"]
    if mode == MODE_STAGE:
        limits = {"files": MAX_STAGE_FILES, "lines": MAX_STAGE_LINES}
        measured = {
            "files": files_of[KIND_CHANGE] + files_of[KIND_DOC],
            "lines": lines_of[KIND_CHANGE] + lines_of[KIND_DOC],
        }
        result = {"mode": mode, **measured, "test_lines": lines_of[KIND_TEST], "limits": limits}
    else:
        limits = {
            "change_files": MAX_DIRECT_CHANGE_FILES,
            "change_lines": MAX_DIRECT_CHANGE_LINES,
            "total_lines": MAX_DIRECT_TOTAL_LINES,
        }
        total_lines = sum(change["lines"] for change in changes)
        measured = {
            "change_files": files_of[KIND_CHANGE], "change_lines": lines_of[KIND_CHANGE],
            "total_lines": total_lines,
        }
        result = {
            "mode": mode, "change_files": measured["change_files"], "change_lines": measured["change_lines"],
            "test_lines": lines_of[KIND_TEST], "doc_lines": lines_of[KIND_DOC], "total_lines": total_lines,
            "limits": limits,
        }
    result["exceeded"] = exceeded_limits(measured, limits)
    print(json.dumps(result, ensure_ascii=False))


def parse_confidence(text: str) -> float:
    """Return ``text`` as a number between 0 and 1.

    Raises:
        BoardError: If ``text`` is not a number in that range.
    """
    try:
        value = float(text)
    except ValueError:
        raise BoardError(INVALID_CONFIDENCE_MESSAGE.format(value=text))
    if math.isnan(value) or not MIN_CONFIDENCE <= value <= MAX_CONFIDENCE:
        raise BoardError(INVALID_CONFIDENCE_MESSAGE.format(value=text))
    return value


def relative_file_inside(base_dir: str, file_path: str) -> Optional[str]:
    """Return ``file_path`` relative to ``base_dir`` when it is an existing file inside it.

    Both paths are resolved first, so a symbolic link that points outside ``base_dir`` is rejected.

    Args:
        base_dir: Folder the file must live in.
        file_path: Absolute path, or path already joined to a folder.

    Returns:
        The path relative to ``base_dir`` with ``/`` separators, or ``None`` when the file
        does not exist or lies outside ``base_dir``.
    """
    real_file = os.path.realpath(file_path)
    relative = os.path.relpath(real_file, os.path.realpath(base_dir))
    outside = relative == os.pardir or relative.startswith(os.pardir + os.sep)
    if outside or not os.path.isfile(real_file):
        return None
    return relative.replace(os.sep, PATH_SEPARATOR)


def relative_job_file(
    root: str, job_id: str, folder: str, folder_name: str, file_option: str, missing_message: str
) -> str:
    """Return a file relative to ``.harness/``, checking it exists in one folder of a job.

    Shared by the verdict and note files, so both are bounded the same way.

    Args:
        root: Project root.
        job_id: Identifier of the job that owns the file.
        folder: Absolute path of the folder of the job the file must live in.
        folder_name: Name of that folder inside ``trabajos/<job_id>/``.
        file_option: Absolute path (as printed by the ``*-path`` commands) or path relative to ``.harness/``.
        missing_message: Message template with ``{file}`` and ``{folder}`` for a file that is not valid.

    Raises:
        BoardError: If the file does not exist or lies outside ``folder``.
    """
    file_path = os.path.join(root, HARNESS_DIR_NAME, file_option)
    relative = relative_file_inside(folder, file_path)
    if relative is None:
        raise BoardError(missing_message.format(file=file_option, folder=folder))
    return PATH_SEPARATOR.join((JOBS_DIR_NAME, job_id, folder_name, relative))


def relative_verdict_file(root: str, job_id: str, file_option: str) -> str:
    """Return the verdict file relative to ``.harness/``, checking it exists in the verdicts folder of the job.

    Args:
        root: Project root.
        job_id: Identifier of the job that owns the verdict.
        file_option: Absolute path (as printed by ``verdict-path``) or path relative to ``.harness/``.

    Raises:
        BoardError: If the file does not exist or lies outside the verdicts folder of the job.
    """
    return relative_job_file(
        root, job_id, verdicts_dir(root, job_id), VERDICTS_DIR_NAME, file_option, MISSING_VERDICT_FILE_MESSAGE
    )


def record_verdict(root: str, args: argparse.Namespace) -> None:
    """Register a reviewer verdict in the current round, replacing the same reviewer and stage.

    Args:
        root: Project root.
        args: Parsed options of ``verdict``.

    Raises:
        BoardError: On an invalid result or confidence, a missing round, a reviewer or stage
            outside the round, a missing file or an unreadable board.
    """
    result = choice(args.result, VERDICT_RESULTS, INVALID_RESULT_MESSAGE)
    confidence = parse_confidence(args.confidence)
    board = load_board(root)
    job = find_job(board, args.id, root)
    review = job.get("review")
    if not review:
        raise BoardError(NO_REVIEW_MESSAGE.format(job_id=args.id))
    if args.reviewer not in review["expected_reviewers"]:
        raise BoardError(
            UNEXPECTED_REVIEWER_MESSAGE.format(
                reviewer=args.reviewer, allowed=", ".join(review["expected_reviewers"])
            )
        )
    if args.stage is None and review["stage"] is not None:
        raise BoardError(REVIEW_STAGE_REQUIRED_MESSAGE)
    if args.stage != review["stage"]:
        raise BoardError(STAGE_NOT_IN_REVIEW_MESSAGE.format(stage=args.stage))
    verdict = {
        "reviewer": args.reviewer,
        "stage": args.stage,
        "result": result,
        "confidence": confidence,
        "file": relative_verdict_file(root, job["id"], args.file),
        "reviewed_sha": args.reviewed_sha,
    }
    review["verdicts"] = [
        existing
        for existing in review["verdicts"]
        if (existing["reviewer"], existing["stage"]) != (args.reviewer, args.stage)
    ] + [verdict]
    touch_job(job)
    save_board(root, board)
    record_trace_event(
        root, TRACE_KIND_VERDICT, job_id=job["id"], stage=args.stage,
        iteration=review["iteration"], actor=TRACE_ACTOR_REVIEWER_PREFIX + args.reviewer,
        detail={"result": result, "confidence": confidence, "file": verdict["file"]},
    )


def pause_job(root: str, args: argparse.Namespace) -> None:
    """Pause a job until a person decides, marking the given stage (at most one) as waiting for a human.

    Args:
        root: Project root.
        args: Parsed options of ``pause``.

    Raises:
        BoardError: On an invalid reason, more than one stage, an unknown job or stage, or an unreadable board.
    """
    reason = choice(args.reason, PAUSE_REASONS, INVALID_REASON_MESSAGE)
    board = load_board(root)
    job = find_job(board, args.id, root)
    if len(args.stage) > 1:
        raise BoardError(PAUSE_ONE_STAGE_MESSAGE)
    stages = [find_stage(job, number) for number in args.stage]
    for stage in stages:
        stage["status"] = STATUS_WAITING_HUMAN
    job["pause"] = {"reason": reason, "stages": list(args.stage), "since": now_iso(), "detail": args.detail}
    touch_job(job)
    save_board(root, board)
    record_trace_event(
        root, TRACE_KIND_PAUSE, job_id=job["id"],
        detail={"reason": reason, "stages": list(args.stage), "detail": args.detail},
    )


def notes_dir(root: str, job_id: str) -> str:
    """Return the folder where the notes of a person for ``job_id`` are stored."""
    return os.path.join(root, HARNESS_DIR_NAME, JOBS_DIR_NAME, job_id, NOTES_DIR_NAME)


def note_path(root: str, args: argparse.Namespace) -> None:
    """Print the absolute path where a person's note must be written, creating its folder.

    The name carries the UTC time; when that name is taken (even by a link) a numeric
    suffix is added, so a note never overwrites a file or follows a link.

    Args:
        root: Project root.
        args: Parsed options of ``note-path``.

    Raises:
        BoardError: On an unknown job, an unreadable board or a folder that cannot be created.
    """
    job = find_job(load_board(root), args.id, root)
    folder = notes_dir(root, job["id"])
    ensure_dir(folder)
    stamp = current_time().strftime(NOTE_STAMP_FORMAT)
    print(free_note_path(folder, stamp))


def free_note_path(folder: str, stamp: str) -> str:
    """Return a path in ``folder`` for the note of ``stamp`` that does not exist yet.

    Args:
        folder: Notes folder of the job.
        stamp: UTC time used in the file name.

    Returns:
        The plain name when free, otherwise the first free name with a numeric suffix.
    """
    path = os.path.join(folder, NOTE_NAME_TEMPLATE.format(stamp=stamp))
    number = FIRST_NOTE_SUFFIX
    while os.path.lexists(path):
        path = os.path.join(folder, NUMBERED_NOTE_NAME_TEMPLATE.format(stamp=stamp, number=number))
        number += 1
    return path


def relative_note_file(root: str, job_id: str, file_option: str) -> str:
    """Return the note file relative to ``.harness/``, checking it exists in the notes folder of the job.

    Args:
        root: Project root.
        job_id: Identifier of the job that owns the note.
        file_option: Absolute path (as printed by ``note-path``) or path relative to ``.harness/``.

    Raises:
        BoardError: If the file does not exist or lies outside the notes folder of the job.
    """
    return relative_job_file(
        root, job_id, notes_dir(root, job_id), NOTES_DIR_NAME, file_option, MISSING_NOTE_FILE_MESSAGE
    )


def resume_job(root: str, args: argparse.Namespace) -> None:
    """Clear the pause of a job with the decision of a person.

    ``approve`` leaves the paused stages approved by a human. ``return`` leaves them
    returned without counting a rejection, restarts the limit of rejections from their
    current count and records the note. Only the stages listed in the pause change.
    Once saved, the pause that was removed is printed as one JSON line with ``since``,
    ``reason``, ``detail``, ``stages`` and ``decision``, because the board no longer has it.

    Args:
        root: Project root.
        args: Parsed options of ``resume``.

    Raises:
        BoardError: On an invalid decision, an unknown or unpaused job, a missing note when
            returning or a note given when approving, a note file that is not in the notes
            folder of the job, a stage of the pause that no longer exists or an unreadable board.
    """
    decision = choice(args.decision, DECISIONS, INVALID_DECISION_MESSAGE)
    board = load_board(root)
    job = find_job(board, args.id, root)
    if not job["pause"]:
        raise BoardError(NOT_PAUSED_MESSAGE.format(job_id=args.id))
    note = None
    if decision == DECISION_RETURN:
        if args.note_file is None:
            raise BoardError(NOTE_REQUIRED_MESSAGE)
        note = relative_note_file(root, job["id"], args.note_file)
    elif args.note_file is not None:
        raise BoardError(NOTE_NOT_ALLOWED_MESSAGE)
    pause = job["pause"]
    stages = [find_stage(job, number) for number in pause["stages"]]
    for stage in stages:
        if decision == DECISION_APPROVE:
            stage["status"] = STATUS_APPROVED
            stage["approved_by"] = APPROVER_HUMAN
        else:
            stage["status"] = STATUS_RETURNED
            stage["rejection_base"] = stage["rejections"]
    if note is not None:
        job["notes"].append(note)
    job["pause"] = None
    touch_job(job)
    save_board(root, board)
    removed = {
        "since": pause["since"],
        "reason": pause["reason"],
        "detail": pause["detail"],
        "stages": pause["stages"],
        "decision": decision,
    }
    record_trace_event(root, TRACE_KIND_RESUME, job_id=job["id"], actor=TRACE_ACTOR_HUMAN, detail=removed)
    print(json.dumps(removed, ensure_ascii=False))


def publish_dashboard(root: str, args: argparse.Namespace) -> None:
    """Prepare ``.harness`` and print how to start the board server.

    The printed command runs ``trace_server.py``, which binds to loopback and serves only a
    whitelist of files of ``.harness`` plus the trace API, so the project sources, the
    database and the plans are never exposed over HTTP.

    Args:
        root: Project root.
        args: Parsed options of ``dashboard``.

    Raises:
        BoardError: If the port is out of range, the server script is missing or ``.harness``
            cannot be created.
    """
    if not MIN_DASHBOARD_PORT <= args.port <= MAX_DASHBOARD_PORT:
        raise BoardError(
            INVALID_PORT_MESSAGE.format(value=args.port, min=MIN_DASHBOARD_PORT, max=MAX_DASHBOARD_PORT)
        )
    if not os.path.isfile(TRACE_SERVER_PATH):
        raise BoardError(DASHBOARD_SERVER_ERROR_MESSAGE.format(script=TRACE_SERVER_PATH))
    harness_dir = os.path.join(root, HARNESS_DIR_NAME)
    try:
        os.makedirs(harness_dir, exist_ok=True)
    except OSError as error:
        raise BoardError(DASHBOARD_FOLDER_ERROR_MESSAGE.format(folder=harness_dir, detail=error))
    ensure_git_exclude(root)
    print(
        SERVER_COMMAND_TEMPLATE.format(
            script=shlex.quote(TRACE_SERVER_PATH), root=shlex.quote(root), port=args.port
        )
    )
    print(DASHBOARD_URL_TEMPLATE.format(host=DASHBOARD_HOST, port=args.port))


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser with the subcommands of this stage."""
    parser = BoardArgumentParser(description="Estado de trabajos del harness (.harness/board.json).")
    parser.add_argument("--root", default=None, help="Raíz del proyecto.")
    subparsers = parser.add_subparsers(dest="command", required=True, parser_class=BoardArgumentParser)

    start = subparsers.add_parser(COMMAND_JOB_START, help="Crea o actualiza un trabajo.")
    start.add_argument("--id", required=True)
    start.add_argument("--title", required=True)
    start.add_argument("--path", required=True)
    start.add_argument("--branch", required=True)
    start.add_argument("--plan", default=None)
    start.add_argument("--stage", action="append", default=[], help='"número|nombre"')

    stage = subparsers.add_parser(COMMAND_STAGE_SET, help="Cambia el estado de una etapa.")
    stage.add_argument("--id", required=True)
    stage.add_argument("--stage", required=True, type=int)
    stage.add_argument("--status", required=True)

    close = subparsers.add_parser(COMMAND_CLOSE, help="Cierra un trabajo.")
    close.add_argument("--id", required=True)
    close.add_argument("--result", required=True)

    review = subparsers.add_parser(COMMAND_REVIEW_START, help="Abre una ronda de revisión.")
    review.add_argument("--id", required=True)
    review.add_argument("--iteration", required=True, type=int)
    review.add_argument("--base-sha", required=True)
    review.add_argument("--reviewer", required=True, action="append")
    review.add_argument("--stage", type=int, action="append", default=[])

    path = subparsers.add_parser(COMMAND_VERDICT_PATH, help="Imprime la ruta del archivo de un veredicto.")
    path.add_argument("--id", required=True)
    path.add_argument("--iteration", required=True, type=int)
    path.add_argument("--reviewer", required=True)
    path.add_argument("--stage", type=int, default=None)

    verdict = subparsers.add_parser(COMMAND_VERDICT, help="Registra el veredicto de un revisor.")
    verdict.add_argument("--id", required=True)
    verdict.add_argument("--reviewer", required=True)
    verdict.add_argument("--result", required=True)
    verdict.add_argument("--confidence", required=True)
    verdict.add_argument("--file", required=True)
    verdict.add_argument("--reviewed-sha", required=True)
    verdict.add_argument("--stage", type=int, default=None)

    pause = subparsers.add_parser(COMMAND_PAUSE, help="Pausa un trabajo a la espera de una persona.")
    pause.add_argument("--id", required=True)
    pause.add_argument("--reason", required=True)
    pause.add_argument("--detail", required=True)
    pause.add_argument("--stage", type=int, action="append", default=[])

    note = subparsers.add_parser(COMMAND_NOTE_PATH, help="Imprime la ruta donde guardar la nota de una persona.")
    note.add_argument("--id", required=True)

    resume = subparsers.add_parser(COMMAND_RESUME, help="Retoma un trabajo pausado con la decisión de una persona.")
    resume.add_argument("--id", required=True)
    resume.add_argument("--decision", required=True)
    resume.add_argument("--note-file", default=None)

    plan = subparsers.add_parser(COMMAND_PLAN_PATH, help="Imprime la ruta del plan de una rama.")
    plan.add_argument("--branch", required=True)
    plan.add_argument("--date", required=True)

    next_k_parser = subparsers.add_parser(
        COMMAND_NEXT_K, help="Imprime el número de la próxima ronda de corrección."
    )
    next_k_parser.add_argument("--id", required=True)
    next_k_parser.add_argument("--stage", type=int, default=None)

    diff = subparsers.add_parser(COMMAND_DIFF_CHECK, help="Mide <base>..HEAD contra los umbrales de tamaño.")
    diff.add_argument("--base", required=True)
    diff.add_argument("--mode", required=True)

    combine = subparsers.add_parser(COMMAND_COMBINE, help="Combina los veredictos de la ronda actual en approve, return o reject.")
    combine.add_argument("--id", required=True)

    dashboard = subparsers.add_parser(COMMAND_DASHBOARD, help="Publica el tablero en la carpeta .harness.")
    dashboard.add_argument("--port", type=int, default=DEFAULT_DASHBOARD_PORT)
    return parser


HANDLERS = {
    COMMAND_JOB_START: job_start,
    COMMAND_STAGE_SET: stage_set,
    COMMAND_CLOSE: close_job,
    COMMAND_REVIEW_START: review_start,
    COMMAND_VERDICT_PATH: verdict_path,
    COMMAND_VERDICT: record_verdict,
    COMMAND_PAUSE: pause_job,
    COMMAND_NOTE_PATH: note_path,
    COMMAND_RESUME: resume_job,
    COMMAND_PLAN_PATH: plan_path,
    COMMAND_NEXT_K: next_k,
    COMMAND_DIFF_CHECK: diff_check,
    COMMAND_COMBINE: combine_verdicts,
    COMMAND_DASHBOARD: publish_dashboard,
}


def main(argv: Optional[List[str]] = None) -> int:
    """Run the command line interface.

    Args:
        argv: Arguments without the program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success and ``2`` on any usage or data error.
    """
    try:
        args = build_parser().parse_args(argv)
        if getattr(args, "id", None) is not None:
            check_job_id(args.id)
        HANDLERS[args.command](resolve_root(args.root), args)
    except BoardError as error:
        print(error, file=sys.stderr)
        return USAGE_EXIT_CODE
    return SUCCESS_EXIT_CODE


if __name__ == "__main__":
    sys.exit(main())
