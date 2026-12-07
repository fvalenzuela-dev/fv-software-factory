"""Reads the final text of the agents: the verdict block of a reviewer and the report of the explorer.

"The agent proposes, the code disposes." The text is free-form; this module only compares lines and
runs anchored regular expressions on it (never executes or evaluates it) and returns what it found.
It is tolerant in the shape (bullets, ``**``, key case, NFC, ``\\r\\n``) and strict in the values:
the result must be exactly one of ``board.VERDICT_RESULTS`` and the confidence a number with a dot.

The ``explorer`` report is readable when it has non-empty ``## Respuesta corta`` and ``## Hallazgos``
sections.

Only the last ``## Veredicto`` section outside code blocks is read, so a ``Resultado:`` line in the
body or a quoted contract never counts. Nothing here calls git, ``board.py`` or a process.

The messages a person reads are in Spanish; identifiers and docstrings are in English.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import board

HEADING_VERDICT = "veredicto"
HEADING_OBSERVATIONS = "observaciones"
HEADING_DOUBTS = "dudas"
HEADING_SHORT_ANSWER = "respuesta"
HEADING_FINDINGS = "hallazgos"
EXPLORER_SECTION_TITLES = {HEADING_SHORT_ANSWER: "Respuesta corta", HEADING_FINDINGS: "Hallazgos"}
KEY_RESULT = "resultado"
KEY_CONFIDENCE = "confianza"
KEY_REVIEWER = "revisor"
FIELD_LABELS = {KEY_RESULT: "Resultado", KEY_CONFIDENCE: "Confianza", KEY_REVIEWER: "Revisor"}
REQUIRED_KEYS = (KEY_RESULT, KEY_CONFIDENCE)
TAG_BLOCKING = "bloqueante"
TAG_MINOR = "menor"
TAG_SEPARATOR = ","
CODE_FENCES = ("```", "~~~")
FENCE_LENGTH = 3
KEY_SEPARATOR = ":"
LIST_SEPARATOR = ", "
LINE_BREAK = "\n"
WINDOWS_LINE_BREAK = "\r\n"
OLD_MAC_LINE_BREAK = "\r"
BOLD_MARK = "**"
NORMAL_FORM = "NFC"

HEADING_PATTERN = re.compile(r"^##[ \t]+(?:\*\*)?(?P<word>\w+)")
BULLET_PATTERN = re.compile(r"^(?:[-*+]|\d{1,9}[.)])[ \t]+(?P<rest>.*)$")
OBSERVATION_PATTERN = re.compile(r"^(?:\*\*)?\[(?P<label>[^\]\n]*)\](?:\*\*)?[ \t]*(?P<text>.*)$")
CONFIDENCE_PATTERN = re.compile(r"\d+(?:\.\d+)?")

NO_TEXT_MESSAGE = "El revisor no entregó texto."
NO_BLOCK_MESSAGE = "El texto del revisor no tiene una sección '## Veredicto'."
MISSING_FIELD_MESSAGE = "El bloque de veredicto no tiene el campo {field}."
REPEATED_FIELD_MESSAGE = "El campo {field} del bloque de veredicto está repetido: es ambiguo."
INVALID_CONFIDENCE_MESSAGE = "La Confianza '{value}' no es un número con punto entre 0 y 1."
NO_EXPLORER_TEXT_MESSAGE = "El explorer no entregó texto."
EXPLORER_MISSING_SECTION_MESSAGE = "El informe del explorer no tiene la sección '## {title}'."
EXPLORER_EMPTY_SECTION_MESSAGE = "La sección '## {title}' del informe del explorer está vacía."


@dataclass(frozen=True)
class Observation:
    """One observation of the reviewer: its lowercase tag and its text (continuation lines included)."""

    tag: str
    text: str


@dataclass(frozen=True)
class Verdict:
    """What a readable verdict block says; ``reviewer`` and ``doubts`` are ``None`` when absent."""

    result: str
    confidence: float
    reviewer: Optional[str]
    observations: Tuple[Observation, ...]
    doubts: Optional[str]

    @property
    def blocking(self) -> Tuple[Observation, ...]:
        """Return the ``[bloqueante]`` observations."""
        return tuple(item for item in self.observations if item.tag == TAG_BLOCKING)

    @property
    def minor(self) -> Tuple[Observation, ...]:
        """Return the ``[menor]`` observations."""
        return tuple(item for item in self.observations if item.tag == TAG_MINOR)


@dataclass(frozen=True)
class VerdictReading:
    """The outcome of reading a text: the verdict, or ``None`` with every problem found (Spanish)."""

    verdict: Optional[Verdict]
    problems: Tuple[str, ...]


@dataclass(frozen=True)
class ExplorerReport:
    """The report of the explorer: the whole text when readable, or ``None`` with every problem (Spanish)."""

    text: Optional[str]
    problems: Tuple[str, ...]


def normalize_line_breaks(text: str) -> str:
    """Return ``text`` with ``\\r\\n`` and lone ``\\r`` turned into ``\\n``."""
    return text.replace(WINDOWS_LINE_BREAK, LINE_BREAK).replace(OLD_MAC_LINE_BREAK, LINE_BREAK)


def _sections(text: str) -> Dict[str, List[str]]:
    """Return the lines of the last ``## <Title>`` section for each first word of a title.

    Lines inside fenced code blocks (``` or ~~~, closed only by the same fence) are skipped; a ``###`` heading is not a section.
    """
    normalized = normalize_line_breaks(unicodedata.normalize(NORMAL_FORM, text))
    sections: Dict[str, List[str]] = {}
    current: Optional[List[str]] = None
    fence: Optional[str] = None
    for line in normalized.split(LINE_BREAK):
        opening = line.lstrip()[:FENCE_LENGTH]
        if opening in CODE_FENCES and fence in (None, opening):
            fence = None if fence else opening
            continue
        if fence:
            continue
        heading = HEADING_PATTERN.match(line)
        if heading:
            current = []
            sections[heading.group("word").lower()] = current
        elif current is not None:
            current.append(line)
    return sections


def _fields(lines: List[str]) -> Tuple[Dict[str, str], List[str]]:
    """Return the known ``- Key: value`` fields of the block and the keys that appear twice."""
    found: Dict[str, str] = {}
    repeated: List[str] = []
    for line in lines:
        bullet = BULLET_PATTERN.match(line)
        if not bullet:
            continue
        raw_key, separator, raw_value = bullet.group("rest").partition(KEY_SEPARATOR)
        key = raw_key.replace(BOLD_MARK, "").strip().lower()
        if not separator or key not in FIELD_LABELS:
            continue
        if key in found:
            if key not in repeated:
                repeated.append(key)
            continue
        found[key] = raw_value.replace(BOLD_MARK, "").strip()
    return found, repeated


def _observations(lines: List[str]) -> Tuple[Observation, ...]:
    """Return the observations: each top-level ``- [tag] text`` bullet (``-``, ``*``, ``+`` or ``1.``) plus the lines that follow it."""
    labels: List[str] = []
    texts: List[List[str]] = []
    for line in lines:
        bullet = BULLET_PATTERN.match(line)
        match = OBSERVATION_PATTERN.match(bullet.group("rest")) if bullet else None
        if match:
            labels.append(match.group("label").split(TAG_SEPARATOR)[0].strip().lower())
            texts.append([match.group("text").strip()])
        elif texts and line.strip():
            texts[-1].append(line.rstrip())
    return tuple(Observation(label, LINE_BREAK.join(parts)) for label, parts in zip(labels, texts))


def _parse_confidence(value: str) -> Optional[float]:
    """Return ``value`` as a confidence, or ``None`` if it is not a dotted number between 0 and 1."""
    if not CONFIDENCE_PATTERN.fullmatch(value):
        return None
    try:
        return board.parse_confidence(value)
    except board.BoardError:
        return None


def parse_verdict(text: Optional[str]) -> VerdictReading:
    """Read the verdict block, observations and doubts of a reviewer's final text.

    Args:
        text: Final text of the reviewer, or ``None`` if it returned none.

    Returns:
        A ``VerdictReading``: the ``Verdict`` when the block is readable, or ``verdict=None`` and
        every problem found. It never raises.
    """
    if text is None or not text.strip():
        return VerdictReading(None, (NO_TEXT_MESSAGE,))
    sections = _sections(text)
    if HEADING_VERDICT not in sections:
        return VerdictReading(None, (NO_BLOCK_MESSAGE,))
    fields, repeated = _fields(sections[HEADING_VERDICT])
    problems = [REPEATED_FIELD_MESSAGE.format(field=FIELD_LABELS[key]) for key in FIELD_LABELS if key in repeated]
    for key in REQUIRED_KEYS:
        if key not in fields:
            problems.append(MISSING_FIELD_MESSAGE.format(field=FIELD_LABELS[key]))
    result = fields.get(KEY_RESULT)
    if result is not None and KEY_RESULT not in repeated and result not in board.VERDICT_RESULTS:
        allowed = LIST_SEPARATOR.join(board.VERDICT_RESULTS)
        problems.append(board.INVALID_RESULT_MESSAGE.format(value=result, allowed=allowed))
    raw_confidence = fields.get(KEY_CONFIDENCE)
    confidence = None if raw_confidence is None else _parse_confidence(raw_confidence)
    if raw_confidence is not None and KEY_CONFIDENCE not in repeated and confidence is None:
        problems.append(INVALID_CONFIDENCE_MESSAGE.format(value=raw_confidence))
    if problems or result is None or confidence is None:
        return VerdictReading(None, tuple(problems))
    doubts = LINE_BREAK.join(sections.get(HEADING_DOUBTS, [])).strip() or None
    observations = _observations(sections.get(HEADING_OBSERVATIONS, []))
    reviewer = fields.get(KEY_REVIEWER) or None
    return VerdictReading(Verdict(result, confidence, reviewer, observations, doubts), ())


def read_explorer(text: Optional[str]) -> ExplorerReport:
    """Check that the explorer's final text has non-empty ``## Respuesta corta`` and ``## Hallazgos``.

    Args:
        text: Final text of the explorer, or ``None`` if it returned none.

    Returns:
        An ``ExplorerReport`` with the whole text when both sections (outside code blocks) have at
        least one non-blank line, or ``text=None`` and every problem found. It never raises.
    """
    if text is None or not text.strip():
        return ExplorerReport(None, (NO_EXPLORER_TEXT_MESSAGE,))
    sections = _sections(text)
    problems: List[str] = []
    for heading, title in EXPLORER_SECTION_TITLES.items():
        if heading not in sections:
            problems.append(EXPLORER_MISSING_SECTION_MESSAGE.format(title=title))
        elif not any(line.strip() for line in sections[heading]):
            problems.append(EXPLORER_EMPTY_SECTION_MESSAGE.format(title=title))
    return ExplorerReport(None if problems else text, tuple(problems))
