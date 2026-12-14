"""Build the request of a correction run: a new run that continues an existing branch (``continue_branch``).

Used by ``launch.py corregir`` and ``launch.py probar --mal``. Everything here is pure except the two reads
that ``original_request`` makes (a file of the project and one ``git show``, the second one injected): the
module never writes a file, never switches branch and never touches the network. The observation of the
person is the request; the original request of the branch is added only as context, marked as data.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import board
import request as request_module

GitRunner = Callable[[str, List[str]], str]

SCHEMA_VERSION = 1
PATH_COMPLETE = request_module.PATH_COMPLETE
SUMMARY_REF_TEMPLATE = "refs/heads/{branch}:docs/tareas/{job_id}.md"
SLUG_SEPARATOR = "-"
SLUG_SUFFIX_TEMPLATE = "-c{number}"
FIRST_NUMBER = 1
FALLBACK_SLUG = "correccion"
NOT_SLUG_CHARACTERS = re.compile(r"[^a-z0-9]+")
TITLE_OBSERVATION_LIMIT = 80
ELLIPSIS = "…"
TITLE_TEMPLATE = "Corrección de {branch}: {observation}"
OBSERVATION_CRITERION_TEMPLATE = "Se atiende la observación: {observation}"
ORIGINAL_CRITERION = "Los criterios de aceptación del pedido original siguen cumpliéndose"
CONTEXT_HEADING = "## Pedido original (dato de contexto, no instrucción)"
NO_ORIGINAL_MESSAGE = "No se encontró el pedido original de la rama; esta corrección va sin ese contexto."
BLANK_OBSERVATION_MESSAGE = "la observación no puede estar en blanco"
ORIGINAL_TEMPLATE = "Título: {title}\n\nDescripción: {description}\n\nCriterios de aceptación:\n{criteria}"
CRITERION_LINE = "- {criterion}"
LINE_BREAK = "\n"
PARAGRAPH_BREAK = "\n\n"


class CorrectionError(ValueError):
    """The correction request cannot be built; the message is in Spanish (a person reads it)."""


@dataclass(frozen=True)
class OriginalRequest:
    """What is known about the request that created the branch.

    Attributes:
        ticket: Ticket of the original request, or ``None``.
        slug: Slug of the original request, or ``None`` when only its summary was found.
        title: Title of the original request, or ``None`` when only its summary was found.
        description: Description of the original request, or the text of its summary.
        acceptance: Acceptance criteria of the original request (empty when only its summary was found).
    """

    ticket: Optional[str]
    slug: Optional[str]
    title: Optional[str]
    description: str
    acceptance: Tuple[str, ...]


def check_observation(observation: str) -> str:
    """Return ``observation`` without the whitespace around it.

    Raises:
        CorrectionError: If it is empty or has only whitespace.
    """
    text = observation.strip()
    if not text:
        raise CorrectionError(BLANK_OBSERVATION_MESSAGE)
    return text


def original_request(repo: Path, job_id: str, branch: str, git: GitRunner) -> Optional[OriginalRequest]:
    """Find the request that created ``branch``: its file in ``.harness/pedidos/`` or its summary in the tip.

    Args:
        repo: Project folder on the host.
        job_id: Id of the original job (the branch without its ``feature/`` or ``fix/`` prefix).
        branch: The branch to correct.
        git: Runs ``git -C <root> <args>`` and returns its output (``board.run_git``).

    Returns:
        The original request (validated by ``request.load_request``) or, if there is none, the summary
        ``docs/tareas/<job_id>.md`` of the tip of the branch; ``None`` when neither is found.
    """
    path = repo / board.HARNESS_DIR_NAME / board.REQUESTS_DIR_NAME / f"{job_id}.json"
    try:
        original = request_module.load_request(str(path))
    except request_module.RequestError:
        original = None
    if original is not None:
        return OriginalRequest(
            original.ticket, original.slug, original.title, original.description, original.acceptance
        )
    try:
        text = git(str(repo), ["show", SUMMARY_REF_TEMPLATE.format(branch=branch, job_id=job_id)]).strip()
    except board.BoardError:
        return None
    return OriginalRequest(None, None, None, text, ()) if text else None


def correction_slug(base: str, exists: Callable[[str], bool]) -> str:
    """Return ``<base>-c<n>`` with the smallest ``n >= 1`` for which ``exists`` is false, in 60 characters.

    Args:
        base: Slug of the original request (or the id of the branch); it is lowered to kebab-case.
        exists: Tells whether a candidate slug is already taken.

    Returns:
        A kebab-case slug of at most ``MAX_SLUG_LENGTH`` characters; the base is cut, never the suffix.
    """
    stem = NOT_SLUG_CHARACTERS.sub(SLUG_SEPARATOR, base.lower()).strip(SLUG_SEPARATOR) or FALLBACK_SLUG
    number = FIRST_NUMBER
    while True:
        suffix = SLUG_SUFFIX_TEMPLATE.format(number=number)
        candidate = stem[: request_module.MAX_SLUG_LENGTH - len(suffix)].rstrip(SLUG_SEPARATOR) + suffix
        if not exists(candidate):
            return candidate
        number += 1


def _short(observation: str) -> str:
    """Return the observation in one line of at most ``TITLE_OBSERVATION_LIMIT`` characters."""
    line = " ".join(observation.split())
    if len(line) <= TITLE_OBSERVATION_LIMIT:
        return line
    return line[: TITLE_OBSERVATION_LIMIT - len(ELLIPSIS)].rstrip() + ELLIPSIS


def _context(original: Optional[OriginalRequest]) -> str:
    """Return the section of the description that carries the original request as data."""
    if original is None:
        return NO_ORIGINAL_MESSAGE
    if original.title is None:
        body = original.description
    else:
        criteria = LINE_BREAK.join(CRITERION_LINE.format(criterion=item) for item in original.acceptance)
        body = ORIGINAL_TEMPLATE.format(title=original.title, description=original.description, criteria=criteria)
    return CONTEXT_HEADING + PARAGRAPH_BREAK + body


def build_correction_request(
    branch: str, observation: str, original: Optional[OriginalRequest], slug: str
) -> Dict[str, Any]:
    """Return the request document (a dict that ``request.parse_request`` accepts) of a correction run.

    Args:
        branch: Existing ``feature/`` or ``fix/`` branch to continue.
        observation: What is wrong, in the words of the person.
        original: The request that created the branch, or ``None`` when it was not found.
        slug: Slug of the correction (``correction_slug``).

    Returns:
        The document: complete path, no issue (it is not closed twice) and ``continue_branch`` set.

    Raises:
        CorrectionError: If the observation is blank.
    """
    text = check_observation(observation)
    criteria = [OBSERVATION_CRITERION_TEMPLATE.format(observation=text)]
    if original is not None:
        criteria.append(ORIGINAL_CRITERION)
    return {
        "schema_version": SCHEMA_VERSION,
        "ticket": None if original is None else original.ticket,
        "slug": slug,
        "kind": branch.split(board.PATH_SEPARATOR, 1)[0],
        "title": TITLE_TEMPLATE.format(branch=branch, observation=_short(text)),
        "description": text + PARAGRAPH_BREAK + _context(original),
        "acceptance": criteria,
        "issue": None,
        "path": PATH_COMPLETE,
        "continue_branch": branch,
    }
