"""The only module of the coordinator that talks to git.

It takes photos of the repository, creates the working branch and lists commits and changed
files; the decisions are made by the pure functions of ``gates.py``. Every call goes through
``board.run_git`` (no shell, timeout, ``-C <root>`` and a configuration that cannot run code:
the agent writes to the same repository), and any failure is a ``GitError`` with a message in
Spanish. A git error is never an approved gate: the caller ends the run as not accepted.
"""

import contextlib
import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from typing import Callable, Dict, Iterator, List, Optional, Sequence, Tuple, Union

import board
import command_guard
import process_runner

HEADS_PREFIX = "refs/heads/"
DETACHED_HEAD = "HEAD"
REF_FIELD_SEPARATOR = "\x00"
REF_FORMAT = "%(refname)%00%(objectname)"
RAW_ENTRY_PREFIX = ":"
RAW_FIELD_SEPARATOR = " "
RAW_FIELD_COUNT = 5
RAW_STATUS_DELETED = "D"
STATUS_PATH_OFFSET = 3
STATUS_PAIR_CODES = ("R", "C")
DIGEST_SEPARATOR = b"\x00"
CONFIG_FILE_NAME = "config"
HOOKS_DIR_NAME = "hooks"
STATUS_ARGUMENTS = ["--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=no"]
NO_PATHS_MESSAGE = "No hay rutas que commitear."
NO_COMMITS_MESSAGE = "El repositorio en {root} no tiene commits; no se puede fijar el SHA base."
DIRTY_TREE_MESSAGE = "Hay cambios versionados sin commitear ({paths}); no se puede crear la rama."
BRANCH_EXISTS_MESSAGE = "La rama '{branch}' ya existe; una corrida nueva no reutiliza ramas."
MALFORMED_DIFF_MESSAGE = "La salida de git diff no tiene el formato esperado: {detail}."
MALFORMED_REFS_MESSAGE = "La salida de git for-each-ref no tiene el formato esperado: {detail}."
PATH_LIST_SEPARATOR = ", "
LITERAL_PATHSPECS = "--literal-pathspecs"
COMMIT_ARGUMENTS = ["-c", "commit.gpgsign=false", "commit", "--only"]
BRANCH_FORBIDDEN_PATTERN = re.compile(r"\.\.|[:*^~?\[\\\s\x00-\x1f\x7f]|@\{")
OPTION_PREFIX = "-"
REMOTE_NAME = "origin"
REMOTES_PREFIX = "refs/remotes/"
BRANCH_MISSING_MESSAGE = "La rama '{branch}' no existe, ni local ni en origin; no hay nada que continuar."
PUSH_OPTIONS = ("-c", "push.followTags=false", "-c", "protocol.ext.allow=never", "push", "--porcelain", "--no-verify")
BRANCH_REFSPEC = "{prefix}{branch}:{prefix}{branch}"
PUSH_ERROR_LIMIT = 300
INVALID_BRANCH_MESSAGE = "La rama '{branch}' no es un nombre válido para publicar."
PROTECTED_BRANCH_MESSAGE = "La rama '{branch}' es protegida o no es una rama de trabajo; no se publica."
PUSH_UNAVAILABLE_MESSAGE = "git no está disponible."
PUSH_TIMEOUT_MESSAGE = "Se agotó el tiempo del push."
PUSH_FAILED_MESSAGE = "git push falló (código {code}): {detail}"
PUSH_NOT_LAUNCHED_MESSAGE = "git push no pudo lanzarse: {detail}"
PUSH_FORBIDDEN_MESSAGE = "El push tiene un argumento prohibido: {error}"
PUSH_OUTCOME_MESSAGES = command_guard.OutcomeMessages(
    timeout=PUSH_TIMEOUT_MESSAGE, unavailable=PUSH_UNAVAILABLE_MESSAGE, failed=PUSH_FAILED_MESSAGE,
)
BUNDLE_NOT_REGULAR_MESSAGE = "el bundle {path} no es un archivo regular"
BUNDLE_REJECTED_MESSAGE = "el bundle no pasó la verificación o el fetch: {detail}"
FSCK_OPTION = "transfer.fsckObjects=true"
BRANCH_REFSPEC_TEMPLATE = "{ref}:{ref}"
WORKTREE_DIR_NAME = "wt"
WORKTREE_TEMP_PREFIX = "factory-worktree-"


class GitError(RuntimeError):
    """Raised when git cannot be queried or the repository is not in the expected state.

    Attributes:
        rejected: Whether a bundle was refused (not a regular file or failed ``bundle verify``), as opposed
            to a git failure that says nothing about the bundle.
    """

    def __init__(self, message: str, rejected: bool = False) -> None:
        super().__init__(message)
        self.rejected = rejected


@dataclass(frozen=True)
class RepoSnapshot:
    """What an agent must not change: head, branch, every other ref and the git config digest."""

    head: str
    branch: Optional[str]
    refs: Dict[str, str]
    config_digest: str


@dataclass(frozen=True)
class BranchStart:
    """The working branch just created and the commit it started from."""

    branch: str
    base_sha: str


@dataclass(frozen=True)
class Commit:
    """One commit: full sha, subject line and the files it touched."""

    sha: str
    subject: str
    files: Tuple[str, ...]


@dataclass(frozen=True)
class ChangedPath:
    """One file changed in ``<base>..HEAD``: path, new file mode and whether it was deleted."""

    path: str
    mode: str
    deleted: bool


@dataclass(frozen=True)
class PushResult:
    """What ``push_branch`` did: whether the branch was published and, if not, why (Spanish, one line)."""

    pushed: bool
    reason: Optional[str]


@dataclass(frozen=True)
class Ancestry:
    """Commits that break a linear history: ``rewritten`` (lost) and ``merges`` (added)."""

    rewritten: Tuple[str, ...]
    merges: Tuple[str, ...]


def _git(root: str, args: List[str]) -> str:
    """Run git through ``board.run_git`` and turn its error into a ``GitError``."""
    try:
        return board.run_git(root, args)
    except board.BoardError as error:
        raise GitError(str(error))


def _resolve(root: str, sha: str) -> str:
    """Validate ``sha`` (pattern first, so it is never read as an option) and return the full sha."""
    try:
        return board.resolve_commit(root, sha)
    except board.BoardError as error:
        raise GitError(str(error))


def parse_refs(output: str) -> Dict[str, str]:
    """Parse ``for-each-ref --format=REF_FORMAT`` into ``{refname: objectname}``."""
    refs: Dict[str, str] = {}
    for line in output.splitlines():
        name, separator, sha = line.partition(REF_FIELD_SEPARATOR)
        if not separator or not name or not sha:
            raise GitError(MALFORMED_REFS_MESSAGE.format(detail=line))
        refs[name] = sha
    return refs


def parse_raw_diff(output: str) -> List[ChangedPath]:
    """Parse ``git diff --raw -z`` output (no renames) into ``ChangedPath`` entries."""
    entries = board.split_nul(output)
    changes = []
    for index in range(0, len(entries), 2):
        header = entries[index]
        fields = header[len(RAW_ENTRY_PREFIX):].split(RAW_FIELD_SEPARATOR)
        has_path = index + 1 < len(entries)
        if not header.startswith(RAW_ENTRY_PREFIX) or len(fields) != RAW_FIELD_COUNT or not has_path:
            raise GitError(MALFORMED_DIFF_MESSAGE.format(detail=header))
        changes.append(ChangedPath(
            path=entries[index + 1], mode=fields[1], deleted=fields[RAW_FIELD_COUNT - 1] == RAW_STATUS_DELETED,
        ))
    return changes


def is_harness_path(path: str) -> bool:
    """Return True when the first component of ``path`` is the harness folder (case-insensitive, macOS)."""
    first_component = path.split(board.PATH_SEPARATOR, 1)[0]
    return first_component.lower() == board.HARNESS_DIR_NAME


def parse_status(output: str) -> List[str]:
    """Parse ``git status --porcelain=v1 -z`` into the dirty tracked paths, without ``.harness/``.

    A rename or copy entry is followed by its origin path; both are kept.
    """
    entries = board.split_nul(output)
    paths: List[str] = []
    index = 0
    while index < len(entries):
        entry = entries[index]
        paths.append(entry[STATUS_PATH_OFFSET:])
        if entry[0] in STATUS_PAIR_CODES or entry[1] in STATUS_PAIR_CODES:
            index += 1
            paths.extend(entries[index:index + 1])
        index += 1
    return [path for path in paths if not is_harness_path(path)]


def _file_bytes(path: str) -> bytes:
    """Return the content of ``path``, or nothing if it is missing or unreadable."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return b""


def config_digest(root: str) -> str:
    """Return a sha256 over ``.git/config`` and every file of ``.git/hooks`` (names and contents).

    The folder is read directly, not through ``rev-parse --git-path hooks``, which would answer
    ``/dev/null`` because of the hardening of ``board.run_git``.
    """
    digest = hashlib.sha256()
    git_dir = os.path.join(root, _git(root, ["rev-parse", "--git-common-dir"]).strip())
    digest.update(_file_bytes(os.path.join(git_dir, CONFIG_FILE_NAME)))
    hooks_dir = os.path.join(git_dir, HOOKS_DIR_NAME)
    try:
        names = sorted(os.listdir(hooks_dir))
    except OSError:
        names = []
    for name in names:
        full_path = os.path.join(hooks_dir, name)
        if os.path.isfile(full_path):
            digest.update(DIGEST_SEPARATOR + name.encode("utf-8", "surrogateescape") + DIGEST_SEPARATOR)
            digest.update(_file_bytes(full_path))
    return digest.hexdigest()


def snapshot(root: str) -> RepoSnapshot:
    """Take a photo of the repository: head, current branch, every ref and the config digest."""
    head = _git(root, ["rev-parse", "HEAD"]).strip()
    symbolic = _git(root, ["rev-parse", "--symbolic-full-name", "HEAD"]).strip()
    branch = symbolic[len(HEADS_PREFIX):] if symbolic.startswith(HEADS_PREFIX) else None
    refs = parse_refs(_git(root, ["for-each-ref", f"--format={REF_FORMAT}"]))
    return RepoSnapshot(head=head, branch=branch, refs=refs, config_digest=config_digest(root))


def dirty_paths(root: str) -> List[str]:
    """Return the tracked paths with uncommitted changes (untracked files and ``.harness/`` are ignored)."""
    return parse_status(_git(root, STATUS_ARGUMENTS))


def start_branch(root: str, branch: str) -> BranchStart:
    """Create the working branch from the current ``HEAD`` and return the base sha.

    Args:
        root: Repository root.
        branch: Working branch name (never a protected one).

    Returns:
        The branch and the ``HEAD`` it started from.

    Raises:
        GitError: If the branch is protected or invalid, the repository has no commits, tracked
            files have uncommitted changes, the branch already exists or git fails.
    """
    try:
        board.plan_job_id(branch)
    except board.BoardError as error:
        raise GitError(str(error))
    try:
        base_sha = _git(root, ["rev-parse", "--verify", "HEAD"]).strip()
    except GitError:
        raise GitError(NO_COMMITS_MESSAGE.format(root=root))
    dirty = dirty_paths(root)
    if dirty:
        raise GitError(DIRTY_TREE_MESSAGE.format(paths=PATH_LIST_SEPARATOR.join(dirty)))
    existing = parse_refs(_git(root, ["for-each-ref", f"--format={REF_FORMAT}", HEADS_PREFIX + branch]))
    if HEADS_PREFIX + branch in existing:
        raise GitError(BRANCH_EXISTS_MESSAGE.format(branch=branch))
    _git(root, ["switch", "-c", branch])
    return BranchStart(branch=branch, base_sha=base_sha)


def _ref_exists(root: str, ref: str) -> bool:
    """Return whether the full ref name ``ref`` exists in the repository."""
    return ref in parse_refs(_git(root, ["for-each-ref", f"--format={REF_FORMAT}", ref]))


def _current_ref(root: str) -> str:
    """Return the full ref ``HEAD`` points to, or an empty text when ``HEAD`` is detached."""
    try:
        return _git(root, ["symbolic-ref", "--quiet", "HEAD"]).strip()
    except GitError:
        return ""


def continue_branch(root: str, branch: str) -> BranchStart:
    """Switch to an existing working branch and return its tip as the base sha of a correction run.

    Nothing is created except, when the branch only exists as ``origin/<branch>``, its local copy at that
    same commit (without upstream); an existing branch is never moved.

    Args:
        root: Repository root.
        branch: Existing working branch (``feature/<id>`` or ``fix/<id>``; never a protected one).

    Returns:
        The branch and its tip.

    Raises:
        GitError: If the branch is protected or malformed, tracked files have uncommitted changes, the
            branch exists neither locally nor in ``origin``, or git fails.
    """
    check_work_branch(branch)
    dirty = dirty_paths(root)
    if dirty:
        raise GitError(DIRTY_TREE_MESSAGE.format(paths=PATH_LIST_SEPARATOR.join(dirty)))
    local_ref = HEADS_PREFIX + branch
    remote_ref = f"{REMOTES_PREFIX}{REMOTE_NAME}/{branch}"
    if _ref_exists(root, local_ref):
        if _current_ref(root) != local_ref:
            _git(root, ["switch", branch])
    elif _ref_exists(root, remote_ref):
        _git(root, ["switch", "-c", branch, "--no-track", f"{REMOTE_NAME}/{branch}"])
    else:
        raise GitError(BRANCH_MISSING_MESSAGE.format(branch=branch))
    return BranchStart(branch=branch, base_sha=_git(root, ["rev-parse", "--verify", local_ref]).strip())


def is_ancestor(root: str, older: str, newer: str) -> bool:
    """Return whether ``older`` is an ancestor of (or the same commit as) ``newer``."""
    older_sha, newer_sha = _resolve(root, older), _resolve(root, newer)
    try:
        board.run_git(root, ["merge-base", "--is-ancestor", older_sha, newer_sha])
    except board.BoardError:
        return False
    return True


def commits(root: str, base: str) -> List[Commit]:
    """List the commits of ``<base>..HEAD``, oldest first, with their subjects and files."""
    base_sha = _resolve(root, base)
    output = _git(root, ["log", "--reverse", f"--format=%H{board.GIT_FIELD_SEPARATOR}%s", f"{base_sha}..HEAD"])
    result = []
    for line in output.splitlines():
        sha, _, subject = line.partition(board.GIT_FIELD_SEPARATOR)
        try:
            files = tuple(board.commit_files(root, sha))
        except board.BoardError as error:
            raise GitError(str(error))
        result.append(Commit(sha=sha, subject=subject, files=files))
    return result


def rewritten(root: str, before: str, after: str) -> List[str]:
    """Return the commits that were in ``before`` and are no longer reachable from ``after``."""
    return _git(root, ["rev-list", f"{_resolve(root, after)}..{_resolve(root, before)}"]).split()


def merges(root: str, before: str, after: str) -> List[str]:
    """Return the merge commits added between ``before`` and ``after``."""
    return _git(root, ["rev-list", "--merges", f"{_resolve(root, before)}..{_resolve(root, after)}"]).split()


def ancestry(root: str, before: str, after: str) -> Ancestry:
    """Return the rewritten commits and the merges between two heads."""
    return Ancestry(
        rewritten=tuple(rewritten(root, before, after)), merges=tuple(merges(root, before, after)),
    )


def changed_paths(root: str, base: str) -> List[ChangedPath]:
    """Return every file changed in ``<base>..HEAD`` with its new mode and whether it was deleted."""
    base_sha = _resolve(root, base)
    output = _git(root, ["diff", "--raw", "-z", "--no-abbrev", *board.DIFF_SAFE_ARGUMENTS, base_sha, "HEAD"])
    return parse_raw_diff(output)


def modified_existing_tests(root: str, base: str) -> List[str]:
    """Return the test files that existed in ``base`` and were modified or deleted in ``<base>..HEAD``.

    A new test file never appears; with ``--no-renames`` a renamed test shows as its old path (deleted).
    Test files are the ones ``board.classify_path`` calls ``test``.
    """
    base_sha = _resolve(root, base)
    output = _git(
        root, ["diff", "--name-only", "-z", "--diff-filter=MD", *board.DIFF_SAFE_ARGUMENTS, base_sha, "HEAD"],
    )
    return [path for path in board.split_nul(output) if board.classify_path(path) == board.KIND_TEST]


def commit_files(root: str, relative_paths: Sequence[str], message: str) -> str:
    """Commit the given files, and only them, in one commit on the current branch.

    The identity is the one configured in the repository (the same the ``implementer`` uses) and
    signing is off, so a missing identity is a ``GitError`` and never a prompt.

    Args:
        root: Repository root.
        relative_paths: Files to commit, relative to ``root``.
        message: Full commit message, passed as one argument (never read as an option).

    Returns:
        The full sha of the new commit.

    Raises:
        GitError: If there are no paths or git cannot add or commit them (nothing to commit, no
            identity, an ignored path). When ``commit`` fails after ``add``, the paths stay in the
            index: it is the working branch and the run ends, so they are not removed; a push only
            publishes commits.

    The paths are literal ones (``--literal-pathspecs``): ``[``, ``*`` or ``:(`` are never patterns.
    """
    if not relative_paths:
        raise GitError(NO_PATHS_MESSAGE)
    paths = list(relative_paths)
    _git(root, [LITERAL_PATHSPECS, "add", "--", *paths])
    _git(root, [LITERAL_PATHSPECS, *COMMIT_ARGUMENTS, f"--message={message}", "--", *paths])
    return _git(root, ["rev-parse", DETACHED_HEAD]).strip()


def commit_file(root: str, relative_path: str, message: str) -> str:
    """Commit one file, and only that file, on the current branch (see ``commit_files``)."""
    return commit_files(root, [relative_path], message)


def check_branch_name(branch: str) -> None:
    """Check the shape of a branch name that goes into a command: no option, no refspec or revision syntax.

    Args:
        branch: Branch name (a protected one is accepted here: only its shape is checked).

    Raises:
        GitError: If it is empty, starts with ``-``, or has ``..``, ``:``, ``*``, ``^``, ``~``, ``?``, ``[``,
            ``\\``, ``@{``, whitespace or a control character.
    """
    if not branch or branch.startswith(OPTION_PREFIX) or BRANCH_FORBIDDEN_PATTERN.search(branch):
        raise GitError(INVALID_BRANCH_MESSAGE.format(branch=branch))


def check_work_branch(branch: str) -> None:
    """Check that ``branch`` is a well-formed, unprotected ``feature/`` or ``fix/`` working branch.

    Raises:
        GitError: If the branch is protected, empty, malformed or has no ``feature/`` or ``fix/`` prefix.
    """
    check_branch_name(branch)
    try:
        board.plan_job_id(branch)
    except board.BoardError:
        raise GitError(PROTECTED_BRANCH_MESSAGE.format(branch=branch))
    if not branch.startswith(board.BRANCH_PREFIXES):
        raise GitError(PROTECTED_BRANCH_MESSAGE.format(branch=branch))


def push_args(root: str, branch: str) -> List[str]:
    """Return the command that publishes ``branch`` to ``origin`` and nothing else (pure; launches nothing).

    The refspec is explicit (``refs/heads/<branch>:refs/heads/<branch>``), so the command never carries
    ``HEAD``, ``--force``, ``--mirror``, ``--all``, ``--tags`` or ``--delete``. ``protocol.ext.allow=never``
    stops an ``ext::`` remote from running commands and ``--no-verify`` skips the ``pre-push`` hook.

    Args:
        root: Repository root.
        branch: Working branch (``feature/<id>`` or ``fix/<id>``).

    Returns:
        The argument list for ``process_runner.run_process``.

    Raises:
        GitError: If the branch is protected, empty, malformed or has no ``feature/`` or ``fix/`` prefix.
    """
    check_work_branch(branch)
    refspec = BRANCH_REFSPEC.format(prefix=HEADS_PREFIX, branch=branch)
    return ["git", "-C", root, *board.GIT_HARDENING_ARGS, *PUSH_OPTIONS, REMOTE_NAME, refspec]


def push_branch(
    root: str, branch: str, timeout_s: float, runner: process_runner.ProcessRunner = process_runner.run_process,
) -> PushResult:
    """Publish ``branch`` to ``origin``; the only function here that does not use ``board.run_git``.

    It runs through ``process_runner.run_process`` (no shell, a new session without terminal, the group is
    killed on timeout) and inherits the environment without reading any variable by name.

    Args:
        root: Repository root.
        branch: Working branch.
        timeout_s: Seconds before the push is stopped.
        runner: Process runner (replaced in tests).

    Returns:
        ``PushResult(True, None)``, or ``PushResult(False, reason)`` with a one-line masked reason.

    Raises:
        GitError: If the branch is protected or malformed, or the command has a forbidden token
            (nothing is launched).
    """
    import run_log  # Imported here: run_log imports gates, which imports this module.

    args = push_args(root, branch)
    try:
        command_guard.check_arguments(args)
    except ValueError as error:
        raise GitError(PUSH_FORBIDDEN_MESSAGE.format(error=error))
    try:
        outcome = runner(args, cwd=root, timeout_s=timeout_s, env=None)
    except ValueError as error:
        return PushResult(False, PUSH_NOT_LAUNCHED_MESSAGE.format(detail=run_log.one_line(error, PUSH_ERROR_LIMIT)))
    problem = command_guard.outcome_problem(
        outcome, PUSH_OUTCOME_MESSAGES, lambda text: run_log.one_line(text, PUSH_ERROR_LIMIT),
    )
    return PushResult(problem is None, problem)


def fetch_bundle(
    root: str, bundle: Union[str, "os.PathLike[str]"], branch: str, git: Callable[[str, List[str]], str] = board.run_git,
) -> None:
    """Verify a bundle that came from a container and fetch its branch into ``root`` without checkout (D170).

    The bundle is not trusted: it must be a regular file (never a link), pass ``bundle verify`` and its
    objects are checked while fetching (``transfer.fsckObjects``). The refspec is explicit, so nothing is
    checked out and neither the current branch nor the working tree change.

    Args:
        root: Repository that receives the branch.
        bundle: Bundle file.
        branch: Work branch contained in the bundle.
        git: Runs ``git -C <root> <args>`` and returns its output; defaults to ``board.run_git``.

    Raises:
        GitError: With ``rejected`` true if the bundle is not a regular file or fails ``bundle verify``;
            with ``rejected`` false if the branch name is malformed or the fetch fails.
    """
    path = os.fspath(bundle)
    check_branch_name(branch)
    if os.path.islink(path) or not os.path.isfile(path):
        raise GitError(BUNDLE_NOT_REGULAR_MESSAGE.format(path=path), rejected=True)
    ref = HEADS_PREFIX + branch
    try:
        git(root, ["bundle", "verify", path])
    except board.BoardError as error:
        raise GitError(BUNDLE_REJECTED_MESSAGE.format(detail=error), rejected=True) from error
    try:
        git(root, ["-c", FSCK_OPTION, "fetch", "--no-tags", path, BRANCH_REFSPEC_TEMPLATE.format(ref=ref)])
    except board.BoardError as error:
        raise GitError(BUNDLE_REJECTED_MESSAGE.format(detail=error)) from error


def _discard_worktree(root: str, worktree: str, temp_dir: str) -> None:
    """Remove a temporary worktree, its git entry and its folder; a failure here never hides another error."""
    for arguments in (["worktree", "remove", "--force", worktree], ["worktree", "prune"]):
        try:
            _git(root, arguments)
        except GitError:
            continue
    shutil.rmtree(temp_dir, ignore_errors=True)


@contextlib.contextmanager
def temporary_worktree(root: str, sha: str) -> Iterator[str]:
    """Check ``sha`` out in a temporary worktree outside the repository and remove it on exit.

    The worktree lives in a folder of ``tempfile.mkdtemp`` (the path handed over is ``<folder>/wt``) and is
    created detached, so no ref is created; git only writes to ``.git/worktrees/``, never to the config or
    the hooks (``board.run_git`` runs without hooks). A worktree left by a dead coordinator is pruned first.
    On exit, also if the block raises, the worktree, its git entry and its folder are removed.

    Args:
        root: Repository root.
        sha: Commit to check out (validated before anything is created).

    Yields:
        The absolute path of the worktree.

    Raises:
        GitError: If ``sha`` is invalid or unknown, or git cannot create the worktree.
    """
    full_sha = _resolve(root, sha)
    _git(root, ["worktree", "prune"])
    temp_dir = tempfile.mkdtemp(prefix=WORKTREE_TEMP_PREFIX)
    worktree = os.path.join(temp_dir, WORKTREE_DIR_NAME)
    try:
        _git(root, ["worktree", "add", "--detach", worktree, full_sha])
        yield worktree
    finally:
        _discard_worktree(root, worktree, temp_dir)
