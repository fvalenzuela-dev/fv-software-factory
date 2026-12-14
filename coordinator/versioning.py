"""Pure SemVer bump of a project: the manifest version, its lockfile and the ``CHANGELOG.md`` (no git, no processes).

``plan_bump`` takes the text of the files and returns what each one must contain after the bump, or the
reason nothing can be bumped. The manifests and the lockfiles (``uv.lock`` next to ``pyproject.toml`` and
``package-lock.json`` next to ``package.json``) are edited as text (only the value of ``version``), so the
rest of each file keeps its formatting. A lockfile must already carry the project with the version of its
manifest; otherwise nothing is bumped. A ``MAJOR`` bump is never automatic.
"""

import json
import re
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Tuple, Union

PLUGIN_MANIFEST = ".claude-plugin/plugin.json"
PYPROJECT_MANIFEST = "pyproject.toml"
PACKAGE_MANIFEST = "package.json"
MANIFESTS = (PLUGIN_MANIFEST, PYPROJECT_MANIFEST, PACKAGE_MANIFEST)
UV_LOCK_PATH = "uv.lock"
PACKAGE_LOCK_PATH = "package-lock.json"
LOCKFILES = (UV_LOCK_PATH, PACKAGE_LOCK_PATH)
CHANGELOG_PATH = "CHANGELOG.md"
KIND_FIX = "fix"
KIND_FEATURE = "feature"
BUMP_PATCH = "patch"
BUMP_MINOR = "minor"
BUMP_BY_KIND = {KIND_FIX: BUMP_PATCH, KIND_FEATURE: BUMP_MINOR}
VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)\Z")
VERSION_KEY = "version"
UNRELEASED_PATTERN = re.compile(r"^## \[Sin publicar\][ \t]*\r?$", re.MULTILINE)
NEXT_HEADING_PATTERN = re.compile(r"^## ", re.MULTILINE)
ENTRY_PATTERN = re.compile(r"^[ \t]*[-*] ", re.MULTILINE)
RELEASED_TEMPLATE = r"^## \[{version}\]"
RELEASE_HEADING_TEMPLATE = "\n## [{version}] - {date}\n"
TABLE_PATTERN = re.compile(r"^\s*\[+[^\]\n]+\]+\s*(#.*)?$")
PROJECT_TABLE_PATTERN = re.compile(r"^\s*\[\s*project\s*\]\s*(#.*)?$")
VERSION_ASSIGNMENT_PATTERN = re.compile(r"^\s*version\s*=")
NAME_ASSIGNMENT_PATTERN = re.compile(r"^\s*name\s*=")
NAME_LITERAL_PATTERN = re.compile(r"""^(\s*name\s*=\s*)(["'])([^"'\n]*)\2(.*)$""", re.DOTALL)
PACKAGE_TABLE_PATTERN = re.compile(r"^\s*\[\[\s*package\s*\]\]\s*(#.*)?$")
LOCAL_SOURCE_PATTERN = re.compile(r"""^\s*source\s*=\s*\{[^}\n]*\b(?:editable|virtual)\s*=\s*["']\.["']""")
NAME_SEPARATORS_PATTERN = re.compile(r"[-_.]+")
NAME_SEPARATOR = "-"
PACKAGES_KEY = "packages"
ROOT_PACKAGE_KEY = ""
VERSION_LITERAL_PATTERN = re.compile(r"""^(\s*version\s*=\s*)(["'])([^"'\n]*)\2(.*)$""", re.DOTALL)
EMPTY_TEXT = ""
NEWLINE = "\n"
JSON_OBJECT_START = "{"
JSON_OBJECT_END = "}"
JSON_KEY_SEPARATOR = ":"
JSON_ITEM_SEPARATOR = ","
PATH_SEPARATOR = ", "

NO_VERSION_MESSAGE = "Ningún manifiesto (plugin.json, pyproject.toml o package.json) trae una versión."
CONFLICT_MESSAGE = "Los manifiestos traen versiones distintas: {paths}."
INVALID_VERSION_MESSAGE = "La versión '{version}' no es MAYOR.MENOR.PARCHE de enteros."
UNKNOWN_KIND_MESSAGE = "El tipo de cambio '{kind}' no tiene una subida de versión."
FILE_PROBLEM_MESSAGE = "{path}: {reason}"
INVALID_JSON_MESSAGE = "no es un JSON válido"
NOT_AN_OBJECT_MESSAGE = "no es un objeto JSON"
VERSION_NOT_TEXT_MESSAGE = "la clave version no es texto"
VERSION_NOT_FOUND_MESSAGE = "no se encontró la clave version"
PYPROJECT_FORM_MESSAGE = "la clave version de [project] no es un texto entre comillas"
PYPROJECT_NAME_MESSAGE = "[project].name no es un texto entre comillas o no existe (el lock se busca por ese nombre)"
LOCK_NO_PROJECT_MESSAGE = "no trae el bloque del proyecto con una versión"
LOCK_STALE_MESSAGE = "trae la versión '{found}' y el manifiesto la '{expected}'"
NO_UNRELEASED_MESSAGE = "no tiene exactamente un encabezado '## [Sin publicar]'"
ALREADY_RELEASED_MESSAGE = "ya tiene una sección '## [{version}]'"
NO_ENTRIES_MESSAGE = "no tiene entradas bajo '## [Sin publicar]'"


class VersionError(ValueError):
    """A file or a value that cannot be read or bumped; the message is in Spanish."""


@dataclass(frozen=True)
class VersionBump:
    """What to write after a bump.

    Attributes:
        version: The new version.
        files: New text of each file to write, by path relative to the repository (manifests, lockfiles, changelog).
    """

    version: str
    files: Dict[str, str]


@dataclass(frozen=True)
class VersionProblem:
    """Why nothing was bumped.

    Attributes:
        reason: The motive, in Spanish.
    """

    reason: str


def parse_version(text: str) -> Optional[Tuple[int, int, int]]:
    """Return ``(major, minor, patch)`` of a ``MAJOR.MINOR.PATCH`` text of integers, or ``None``."""
    match = VERSION_PATTERN.match(text)
    if match is None:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def bump(version: str, kind: str) -> str:
    """Return the next version: a ``fix`` raises the patch and a ``feature`` the minor (never the major).

    Args:
        version: Current version, ``MAJOR.MINOR.PATCH``.
        kind: ``fix`` or ``feature``.

    Raises:
        VersionError: If the version is not valid or the kind has no bump.
    """
    parts = parse_version(version)
    if parts is None:
        raise VersionError(INVALID_VERSION_MESSAGE.format(version=version))
    level = BUMP_BY_KIND.get(kind)
    if level is None:
        raise VersionError(UNKNOWN_KIND_MESSAGE.format(kind=kind))
    major, minor, patch = parts
    if level == BUMP_MINOR:
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def _reject_constant(name: str) -> None:
    """Refuse ``NaN`` and ``Infinity``: they are not JSON."""
    raise ValueError(name)


def _skip_spaces(text: str, index: int) -> int:
    """Return the index of the first character at or after ``index`` that is not whitespace."""
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _object_member_span(text: str, start: int, key: str) -> Optional[Tuple[int, int]]:
    """Return the ``(start, end)`` of the value of the last ``key`` of the JSON object that begins at ``start``."""
    decoder = json.JSONDecoder()
    span = None
    index = start + len(JSON_OBJECT_START)
    while True:
        index = _skip_spaces(text, index)
        if text[index] == JSON_OBJECT_END:
            return span
        name, index = decoder.raw_decode(text, index)
        index = _skip_spaces(text, index) + len(JSON_KEY_SEPARATOR)
        value_start = _skip_spaces(text, index)
        _, index = decoder.raw_decode(text, value_start)
        if name == key:
            span = (value_start, index)
        index = _skip_spaces(text, index)
        if text[index] == JSON_ITEM_SEPARATOR:
            index += len(JSON_ITEM_SEPARATOR)


def _json_root_start(text: str) -> int:
    """Return the index of the ``{`` of a JSON object text.

    Raises:
        VersionError: If the text is not valid JSON or is not an object.
    """
    try:
        document = json.loads(text, parse_constant=_reject_constant)
    except ValueError as error:
        raise VersionError(INVALID_JSON_MESSAGE) from error
    if not isinstance(document, dict):
        raise VersionError(NOT_AN_OBJECT_MESSAGE)
    return _skip_spaces(text, 0)


def _json_version_span(text: str) -> Optional[Tuple[int, int]]:
    """Return the ``(start, end)`` of the value of the top-level ``version`` key, or ``None`` without it."""
    return _object_member_span(text, _json_root_start(text), VERSION_KEY)


def read_json_version(text: str) -> Optional[str]:
    """Return the top-level ``version`` of a JSON manifest, or ``None`` if it has none.

    Raises:
        VersionError: If the text is not a JSON object or ``version`` is not a string.
    """
    span = _json_version_span(text)
    if span is None:
        return None
    value = json.loads(text[span[0] : span[1]])
    if not isinstance(value, str):
        raise VersionError(VERSION_NOT_TEXT_MESSAGE)
    return value


def write_json_version(text: str, version: str) -> str:
    """Return ``text`` with the value of the top-level ``version`` replaced and nothing else changed.

    Raises:
        VersionError: If the text is not valid or has no ``version`` key.
    """
    span = _json_version_span(text)
    if span is None:
        raise VersionError(VERSION_NOT_FOUND_MESSAGE)
    return text[: span[0]] + json.dumps(version) + text[span[1] :]


def _project_key_line(lines: List[str], assignment: "re.Pattern[str]") -> Optional[int]:
    """Return the index of the line of the ``[project]`` table that matches ``assignment``, or ``None``."""
    inside = False
    for index, line in enumerate(lines):
        if TABLE_PATTERN.match(line):
            inside = PROJECT_TABLE_PATTERN.match(line) is not None
        elif inside and assignment.match(line):
            return index
    return None


def read_pyproject_version(text: str) -> Optional[str]:
    """Return ``[project].version`` of a ``pyproject.toml``, or ``None`` if the table has no such key.

    Raises:
        VersionError: If the key is not a plain quoted string (a table, a file reference, a multi-line value).
    """
    lines = text.splitlines(keepends=True)
    index = _project_key_line(lines, VERSION_ASSIGNMENT_PATTERN)
    if index is None:
        return None
    match = VERSION_LITERAL_PATTERN.match(lines[index])
    if match is None:
        raise VersionError(PYPROJECT_FORM_MESSAGE)
    return match.group(3)


def write_pyproject_version(text: str, version: str) -> str:
    """Return ``text`` with ``[project].version`` replaced and nothing else changed.

    Raises:
        VersionError: If the key is missing or is not a plain quoted string.
    """
    lines = text.splitlines(keepends=True)
    index = _project_key_line(lines, VERSION_ASSIGNMENT_PATTERN)
    if index is None:
        raise VersionError(VERSION_NOT_FOUND_MESSAGE)
    match = VERSION_LITERAL_PATTERN.match(lines[index])
    if match is None:
        raise VersionError(PYPROJECT_FORM_MESSAGE)
    prefix, quote, _, rest = match.groups()
    lines[index] = f"{prefix}{quote}{version}{quote}{rest}"
    return EMPTY_TEXT.join(lines)


def normalize_name(name: str) -> str:
    """Return the PEP 503 normalized form of a Python project name (runs of ``-_.`` become ``-``, lowercase)."""
    return NAME_SEPARATORS_PATTERN.sub(NAME_SEPARATOR, name).lower()


def read_pyproject_name(text: str) -> str:
    """Return ``[project].name`` of a ``pyproject.toml``.

    Raises:
        VersionError: If the table has no name or it is not a plain quoted string.
    """
    lines = text.splitlines(keepends=True)
    index = _project_key_line(lines, NAME_ASSIGNMENT_PATTERN)
    match = None if index is None else NAME_LITERAL_PATTERN.match(lines[index])
    if match is None:
        raise VersionError(PYPROJECT_NAME_MESSAGE)
    return match.group(3)


def _uv_project_version_line(lines: List[str], project_name: str) -> Optional[int]:
    """Return the index of the ``version`` line of the local ``[[package]]`` block named like the project."""
    target = normalize_name(project_name)
    name = local = version_line = None
    found = None
    for index, line in enumerate(lines + [EMPTY_TEXT]):
        if TABLE_PATTERN.match(line) or index == len(lines):
            if local and name == target and version_line is not None:
                found = version_line
            name = local = version_line = None
            local = False if PACKAGE_TABLE_PATTERN.match(line) else None
        elif local is not None:
            name_match = NAME_LITERAL_PATTERN.match(line)
            if name_match is not None:
                name = normalize_name(name_match.group(3))
            elif VERSION_ASSIGNMENT_PATTERN.match(line):
                version_line = index
            elif LOCAL_SOURCE_PATTERN.match(line):
                local = True
    return found


def read_uv_lock_versions(text: str, pyproject_text: str) -> List[str]:
    """Return the version of the project block of a ``uv.lock`` (an empty list if it has no such block).

    Raises:
        VersionError: If ``pyproject_text`` has no usable name or the version is not a quoted string.
    """
    lines = text.splitlines(keepends=True)
    index = _uv_project_version_line(lines, read_pyproject_name(pyproject_text))
    if index is None:
        return []
    match = VERSION_LITERAL_PATTERN.match(lines[index])
    if match is None:
        raise VersionError(PYPROJECT_FORM_MESSAGE)
    return [match.group(3)]


def write_uv_lock_version(text: str, pyproject_text: str, version: str) -> str:
    """Return ``text`` with the version of the project block replaced and nothing else changed.

    Raises:
        VersionError: If the block is missing or its version is not a quoted string.
    """
    lines = text.splitlines(keepends=True)
    index = _uv_project_version_line(lines, read_pyproject_name(pyproject_text))
    match = None if index is None else VERSION_LITERAL_PATTERN.match(lines[index])
    if index is None or match is None:
        raise VersionError(LOCK_NO_PROJECT_MESSAGE)
    prefix, quote, _, rest = match.groups()
    lines[index] = f"{prefix}{quote}{version}{quote}{rest}"
    return EMPTY_TEXT.join(lines)


def _package_lock_spans(text: str) -> List[Tuple[int, int]]:
    """Return the spans of the root ``version`` and of ``packages[""].version`` that exist, last first."""
    root = _json_root_start(text)
    spans = []
    root_version = _object_member_span(text, root, VERSION_KEY)
    if root_version is not None:
        spans.append(root_version)
    packages = _object_member_span(text, root, PACKAGES_KEY)
    if packages is not None and text[packages[0]] == JSON_OBJECT_START:
        entry = _object_member_span(text, packages[0], ROOT_PACKAGE_KEY)
        if entry is not None and text[entry[0]] == JSON_OBJECT_START:
            entry_version = _object_member_span(text, entry[0], VERSION_KEY)
            if entry_version is not None:
                spans.append(entry_version)
    return sorted(spans, reverse=True)


def read_package_lock_versions(text: str, _manifest_text: str) -> List[str]:
    """Return the root ``version`` and the ``packages[""].version`` of a ``package-lock.json`` that exist.

    Raises:
        VersionError: If the text is not a JSON object or a version is not a string.
    """
    versions = [json.loads(text[start:end]) for start, end in _package_lock_spans(text)]
    if not all(isinstance(version, str) for version in versions):
        raise VersionError(VERSION_NOT_TEXT_MESSAGE)
    return versions


def write_package_lock_version(text: str, _manifest_text: str, version: str) -> str:
    """Return ``text`` with the root and the ``packages[""]`` versions replaced and nothing else changed.

    Raises:
        VersionError: If the text is not valid or has neither version.
    """
    spans = _package_lock_spans(text)
    if not spans:
        raise VersionError(LOCK_NO_PROJECT_MESSAGE)
    for start, end in spans:
        text = text[:start] + json.dumps(version) + text[end:]
    return text


def release_changelog(text: str, version: str, date: str) -> str:
    """Move the content of ``## [Sin publicar]`` under a new ``## [<version>] - <date>`` heading.

    Args:
        text: Content of ``CHANGELOG.md``.
        version: The version being released.
        date: Release date, ``YYYY-MM-DD``.

    Returns:
        The text with an empty ``## [Sin publicar]`` followed by the new section.

    Raises:
        VersionError: If there is not exactly one ``## [Sin publicar]``, it has no bullet entry or the version
            is already released.
    """
    headings = list(UNRELEASED_PATTERN.finditer(text))
    if len(headings) != 1:
        raise VersionError(NO_UNRELEASED_MESSAGE)
    released = re.compile(RELEASED_TEMPLATE.format(version=re.escape(version)), re.MULTILINE)
    if released.search(text):
        raise VersionError(ALREADY_RELEASED_MESSAGE.format(version=version))
    end = headings[0].end()
    next_heading = NEXT_HEADING_PATTERN.search(text, end)
    if ENTRY_PATTERN.search(text[end : next_heading.start() if next_heading else len(text)]) is None:
        raise VersionError(NO_ENTRIES_MESSAGE)
    if text[end : end + len(NEWLINE)] == NEWLINE:
        end += len(NEWLINE)
    heading = RELEASE_HEADING_TEMPLATE.format(version=version, date=date)
    return text[:end] + heading + text[end:]


READERS = {
    PLUGIN_MANIFEST: (read_json_version, write_json_version),
    PYPROJECT_MANIFEST: (read_pyproject_version, write_pyproject_version),
    PACKAGE_MANIFEST: (read_json_version, write_json_version),
}


LOCKS = {
    UV_LOCK_PATH: (PYPROJECT_MANIFEST, read_uv_lock_versions, write_uv_lock_version),
    PACKAGE_LOCK_PATH: (PACKAGE_MANIFEST, read_package_lock_versions, write_package_lock_version),
}


def _check_lockfiles(
    files: Mapping[str, Optional[str]], versions: Mapping[str, str],
) -> Optional[VersionProblem]:
    """Return the problem of the first lockfile that lacks the project or has another version, or ``None``."""
    for path in LOCKFILES:
        manifest, read, _ = LOCKS[path]
        text = files.get(path)
        if text is None or manifest not in versions:
            continue
        try:
            found = read(text, files[manifest] or EMPTY_TEXT)
            if not found:
                raise VersionError(LOCK_NO_PROJECT_MESSAGE)
            stale = [version for version in found if version != versions[manifest]]
            if stale:
                raise VersionError(LOCK_STALE_MESSAGE.format(found=stale[0], expected=versions[manifest]))
        except VersionError as error:
            return VersionProblem(FILE_PROBLEM_MESSAGE.format(path=path, reason=error))
    return None


def _read_manifests(files: Mapping[str, Optional[str]]) -> Union[Dict[str, str], VersionProblem]:
    """Return the version of each manifest that has one, or the problem of the first one that is invalid."""
    versions: Dict[str, str] = {}
    for path in MANIFESTS:
        text = files.get(path)
        if text is None:
            continue
        try:
            version = READERS[path][0](text)
            if version is not None and parse_version(version) is None:
                raise VersionError(INVALID_VERSION_MESSAGE.format(version=version))
        except VersionError as error:
            return VersionProblem(FILE_PROBLEM_MESSAGE.format(path=path, reason=error))
        if version is not None:
            versions[path] = version
    return versions


def plan_bump(files: Mapping[str, Optional[str]], kind: str, date: str) -> Union[VersionBump, VersionProblem]:
    """Decide the new version and the new text of every file that changes, or why nothing changes.

    Args:
        files: Text of each manifest, lockfile and ``CHANGELOG.md`` by path, ``None`` (or absent) if it does not exist.
        kind: ``fix`` or ``feature`` (the request kind).
        date: Date of the release, ``YYYY-MM-DD``.

    Returns:
        A ``VersionBump``, or a ``VersionProblem`` when there is no version, the manifests disagree, a lockfile
        of a manifest with version lacks the project or has another version, a version
        is not ``MAJOR.MINOR.PATCH`` or ``CHANGELOG.md`` exists without exactly one ``## [Sin publicar]`` or with no entries in it.
        Nothing is changed in that case.
    """
    versions = _read_manifests(files)
    if isinstance(versions, VersionProblem):
        return versions
    if not versions:
        return VersionProblem(NO_VERSION_MESSAGE)
    if len(set(versions.values())) > 1:
        return VersionProblem(CONFLICT_MESSAGE.format(paths=PATH_SEPARATOR.join(versions)))
    lock_problem = _check_lockfiles(files, versions)
    if lock_problem is not None:
        return lock_problem
    try:
        new_version = bump(next(iter(versions.values())), kind)
        result = {path: READERS[path][1](files[path] or EMPTY_TEXT, new_version) for path in versions}
        for path in LOCKFILES:
            manifest, _, write = LOCKS[path]
            if files.get(path) is not None and manifest in versions:
                result[path] = write(files[path] or EMPTY_TEXT, files[manifest] or EMPTY_TEXT, new_version)
    except VersionError as error:
        return VersionProblem(str(error))
    changelog = files.get(CHANGELOG_PATH)
    if changelog is not None:
        try:
            result[CHANGELOG_PATH] = release_changelog(changelog, new_version, date)
        except VersionError as error:
            return VersionProblem(FILE_PROBLEM_MESSAGE.format(path=CHANGELOG_PATH, reason=error))
    return VersionBump(version=new_version, files=result)
