"""See the branch of a run working on the machine of the person: ``launch.py probar`` (local mode).

The local mode is the default of ``probar``. It never touches the folder of the person: it adds a
detached git worktree of the branch in ``../<repo>.probar/<safe-branch>``, links there the ignored
regular files of the repo root (never opened, never named), runs ``install`` and starts ``command``
in the background in that folder, in its own process group, with its output in
``.harness/probar/local.log``, and waits until ``ready_path`` answers on ``127.0.0.1``. The app reads
its own environment: no command names the environment file of the person. Nothing runs in
isolation: the code of the branch runs with the access of the person, which the command says
before it starts.

The state of the running probe lives in ``.harness/probar/local.json`` (written only by this
module). ``--terminar`` (``run_terminate``) stops that process group, after checking that the PID
still has the start fingerprint saved, and removes the worktree. Neither mode ever makes a commit,
merge, push, stash or reset, nor changes the branch or the files of the folder of the person.

Exit codes: ``0`` the app answered (or ``--terminar`` finished), ``2`` usage or invalid contract
(nothing started), ``5`` the install failed or the app never answered (everything is undone).
"""

import json
import os
import re
import stat
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import board
import git_client
import probar
import run_control

GitRunner = Callable[[str, List[str]], str]
RunBranchOf = Callable[[str], Optional[str]]

EXIT_OK = probar.EXIT_OK
EXIT_USAGE = probar.EXIT_USAGE
EXIT_INFRA = probar.EXIT_INFRA
STATE_FILE_NAME = "local.json"
LOG_FILE_NAME = "local.log"
STATE_TEMP_PREFIX = "local-"
ORIGIN = "origin"
LOCAL_REF_TEMPLATE = "refs/heads/{branch}"
REMOTE_REF_TEMPLATE = "refs/remotes/origin/{branch}"
REMOTE_CONTRACT_REF_TEMPLATE = "refs/remotes/origin/{branch}:{path}"
LOOPBACK = "127.0.0.1"
GH_TIMEOUT_S = 60.0
INSTALL_TIMEOUT_S = 1800.0
INSTALL_TIMEOUT_CODE = 124
HTTP_TIMEOUT_S = 2.0
READY_ATTEMPTS = probar.READY_ATTEMPTS
READY_RETRY_S = probar.READY_RETRY_S
LOG_TAIL_LINES = probar.LOG_TAIL_LINES
TERMINATE_ATTEMPTS = 20
TERMINATE_POLL_S = 0.5
PR_HEAD_KEY = "headRefName"
WORKTREE_FOLDER_SUFFIX = ".probar"
WORKTREE_LIST_PREFIX = "worktree "
PATH_SEPARATOR = "/"
STATE_KEYS = ("branch", "worktree", "pid", "pgid", "start", "port", "log", "url")

ERROR_MESSAGE = probar.ERROR_MESSAGE
PROBE_RUNNING_MESSAGE = (
    "ya hay una prueba local en curso ({path}); termínela con: python3 sandbox/launch.py probar --terminar"
)
BRANCH_NOT_FOUND_MESSAGE = "la rama {branch} no existe ni en este repo ni en {origin}"
PR_FAILED_MESSAGE = "no se pudo resolver el PR {number} con gh: {detail}"
PR_NO_BRANCH_MESSAGE = "gh no devolvió la rama del PR {number}"
BAD_BRANCH_MESSAGE = "{detail}"
PORT_BUSY_MESSAGE = "el puerto {port} de 127.0.0.1 ya está ocupado; libérelo o cambie port en el contrato"
INSTALL_FAILED_MESSAGE = "el paso 'install' falló con el código {code}; se borró el worktree"
NOT_READY_MESSAGE = "la aplicación no respondió en {url} tras {attempts} intentos; se apagó y se borró el worktree"
WORKTREE_FAILED_MESSAGE = "no se pudo crear el worktree en {path}: {detail}"
WORKTREE_FOREIGN_MESSAGE = (
    "la carpeta {path} no es un worktree de probar; muévala o bórrela y repita (no se tocó nada)"
)
WORKTREE_REMOVE_FAILED_MESSAGE = (
    "no se pudo borrar el worktree {path}: {detail}; bórrelo con 'git worktree remove --force' y repita --terminar"
)
WORKTREE_MISMATCH_MESSAGE = (
    "el estado apunta a {path}, que no es el worktree de la rama {branch}; no se borró nada, revise {state}"
)
STATE_UNREADABLE_MESSAGE = "no se pudo leer el estado de la prueba local ({path}): {detail}; bórrelo si ya no hay prueba"
STATE_WRITE_MESSAGE = "no se pudo guardar el estado de la prueba local: {detail}"
GH_FAILED_DETAIL = "gh terminó con error o no está disponible"
LOG_HEADER_LINE = probar.LOG_HEADER_LINE
LOG_TEXT_LINE = probar.LOG_TEXT_LINE
READY_LINE = "Prueba local lista en la rama {branch} (worktree: {worktree})"
URL_LINE = probar.URL_LINE
LOG_PATH_LINE = "Registro: {log}"
WARNING_LINE = (
    "Atención: la aplicación corre en su equipo sin aislamiento y con sus credenciales; "
    "el código de la rama no es de confianza."
)
LINKED_LINE = "Archivos ignorados enlazados en el worktree: {count}"
TERMINATE_HINT_LINE = "Para apagarla y borrar el worktree: python3 sandbox/launch.py probar --terminar"
NO_PROBE_LINE = "No hay una prueba local en curso."
STOPPED_LINE = "Prueba local detenida (rama {branch})."
NOT_KILLED_LINE = (
    "El proceso {pid} ya no es el de la prueba (o no se pudo verificar); no se apagó nada."
)
REMOVED_LINE = "Se borró el worktree {path}."


class LocalError(Exception):
    """A request that cannot continue; the message says why and ``code`` is the exit code."""

    def __init__(self, message: str, code: int = EXIT_USAGE) -> None:
        super().__init__(message)
        self.code = code


def system_gh(args: List[str], cwd: str) -> str:
    """Run ``gh <args>`` in ``cwd`` without a shell and return its output.

    Args:
        args: Arguments after ``gh``.
        cwd: Project folder.

    Returns:
        The standard output of ``gh``.

    Raises:
        probar.ProbeError: If ``gh`` is missing, times out or fails.
    """
    try:
        completed = subprocess.run(
            ["gh", *args], cwd=cwd, capture_output=True, text=True, check=True, timeout=GH_TIMEOUT_S
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise probar.ProbeError(GH_FAILED_DETAIL) from error
    return completed.stdout


def system_install(script: str, cwd: str, log: Path) -> int:
    """Run ``sh -c <script>`` in ``cwd`` with its output appended to ``log``; return its exit code."""
    with open(log, "ab") as handle:
        try:
            completed = subprocess.run(
                ["sh", "-c", script],
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                timeout=INSTALL_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            return INSTALL_TIMEOUT_CODE
    return completed.returncode


def system_spawn(script: str, cwd: str, log: Path) -> int:
    """Start ``sh -c <script>`` in the background in its own process group; return its PID.

    The environment of the person is inherited as is, and the output is appended to ``log``.
    """
    with open(log, "ab") as handle:
        process = subprocess.Popen(
            ["sh", "-c", script],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    return process.pid


def system_http_ready(url: str) -> bool:
    """Return ``True`` if ``url`` answers with any HTTP status (proxies are not used)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=HTTP_TIMEOUT_S):
            return True
    except urllib.error.HTTPError:
        return True
    except (OSError, ValueError):
        return False


def system_port_is_free(port: int) -> bool:
    """Return ``True`` if nothing listens on ``127.0.0.1:<port>``."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((LOOPBACK, port))
        except OSError:
            return False
    return True


def system_kill_group(pgid: int, sig: int) -> None:
    """Send ``sig`` to the process group ``pgid``; a group that is already gone is not an error."""
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        return


def system_group_alive(pgid: int) -> bool:
    """Tell whether the process group ``pgid`` still has a process (a finished child is reaped first)."""
    try:
        os.waitpid(pgid, os.WNOHANG)
    except ChildProcessError:
        pass
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@dataclass(frozen=True)
class LocalBorders:
    """The borders of the local mode, injected so no test starts a process, opens a port or waits."""

    git: GitRunner = board.run_git
    run_gh: Callable[[List[str], str], str] = system_gh
    run_install: Callable[[str, str, Path], int] = system_install
    spawn: Callable[[str, str, Path], int] = system_spawn
    http_ready: Callable[[str], bool] = system_http_ready
    port_is_free: Callable[[int], bool] = system_port_is_free
    kill_group: Callable[[int, int], None] = system_kill_group
    group_alive: Callable[[int], bool] = system_group_alive
    sleep: Callable[[float], None] = time.sleep
    read_start_token: Callable[[int], Optional[str]] = run_control.read_start_token
    symlink: Callable[[str, str], None] = os.symlink


def probe_folder(repo: Path) -> Path:
    """Return ``<repo>/.harness/probar``, where the state and the log of the local probe live."""
    return repo / board.HARNESS_DIR_NAME / probar.PROBE_DIR_NAME


def state_path(repo: Path) -> Path:
    """Return the file that exists only while a local probe is in progress."""
    return probe_folder(repo) / STATE_FILE_NAME


def remove_state(repo: Path) -> None:
    """Delete the state file (it is fine if it is already gone)."""
    try:
        os.remove(state_path(repo))
    except FileNotFoundError:
        return


def write_state(repo: Path, state: Dict[str, Any]) -> None:
    """Write the state file atomically.

    Raises:
        LocalError: If it cannot be written.
    """
    content = (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        board.write_file_atomically(str(repo), str(state_path(repo)), content, STATE_TEMP_PREFIX)
    except board.BoardError as error:
        raise LocalError(STATE_WRITE_MESSAGE.format(detail=error), EXIT_INFRA) from error


def read_state(repo: Path) -> Dict[str, Any]:
    """Read and check the state file.

    Raises:
        LocalError: If it is not valid JSON of the expected shape.
    """
    path = state_path(repo)
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LocalError(STATE_UNREADABLE_MESSAGE.format(path=path, detail=error)) from error
    valid = (
        isinstance(state, dict)
        and all(key in state for key in STATE_KEYS)
        and isinstance(state["pid"], int)
        and isinstance(state["pgid"], int)
        and isinstance(state["worktree"], str)
    )
    if not valid:
        raise LocalError(STATE_UNREADABLE_MESSAGE.format(path=path, detail=STATE_KEYS))
    return state


def probe_branch(repo: Path) -> Optional[str]:
    """Return the branch of the local probe in progress, or ``None`` when there is no probe.

    Raises:
        LocalError: If the state file exists but is unreadable.
    """
    if not state_path(repo).exists():
        return None
    return str(read_state(repo)["branch"])


def check_name(name: str) -> None:
    """Check the shape of a branch name before it goes into a command.

    Raises:
        LocalError: If it is malformed.
    """
    try:
        git_client.check_branch_name(name)
    except git_client.GitError as error:
        raise LocalError(BAD_BRANCH_MESSAGE.format(detail=error)) from error


def resolve_pr_branch(number: str, repo: Path, borders: LocalBorders) -> str:
    """Return the head branch of pull request ``number`` with ``gh pr view``.

    Raises:
        LocalError: If ``gh`` fails or does not report a branch.
    """
    try:
        output = borders.run_gh(["pr", "view", number, "--json", PR_HEAD_KEY], str(repo))
    except probar.ProbeError as error:
        raise LocalError(PR_FAILED_MESSAGE.format(number=number, detail=error)) from error
    try:
        branch = json.loads(output).get(PR_HEAD_KEY)
    except (ValueError, AttributeError):
        branch = None
    if not isinstance(branch, str) or not branch:
        raise LocalError(PR_NO_BRANCH_MESSAGE.format(number=number))
    return branch


def resolve_local_branch(target: str, repo: Path, borders: LocalBorders, run_branch_of: RunBranchOf) -> str:
    """Turn the target (run id with a result, PR number or branch name) into a branch name.

    Args:
        target: What the person typed.
        repo: Project folder.
        borders: Borders of the local mode.
        run_branch_of: Gives the branch of a run id that has a ``resultado.json``, or ``None``.

    Returns:
        A branch name with a safe shape (it may still not exist).

    Raises:
        LocalError: If it cannot be resolved or is malformed.
    """
    branch = run_branch_of(target)
    if branch is None:
        branch = resolve_pr_branch(target, repo, borders) if target.isdigit() else target
    check_name(branch)
    return branch


def ref_exists(repo: Path, reference: str, git: GitRunner) -> bool:
    """Tell whether ``reference`` resolves in the repo."""
    try:
        git(str(repo), ["rev-parse", "--verify", "--quiet", reference])
    except board.BoardError:
        return False
    return True


def locate_branch(repo: Path, branch: str, git: GitRunner) -> bool:
    """Fetch ``branch`` from origin when there is one, and say where it can be switched to from.

    A failed fetch is not an error: the local branch is used.

    Returns:
        ``True`` if the branch exists only in origin (it must be created tracking it).

    Raises:
        LocalError: If it exists nowhere.
    """
    try:
        has_origin = ORIGIN in git(str(repo), ["remote"]).split()
    except board.BoardError:
        has_origin = False
    if has_origin:
        try:
            git(str(repo), ["fetch", ORIGIN, branch])
        except board.BoardError:
            pass
    if ref_exists(repo, LOCAL_REF_TEMPLATE.format(branch=branch), git):
        return False
    if has_origin and ref_exists(repo, REMOTE_REF_TEMPLATE.format(branch=branch), git):
        return True
    raise LocalError(BRANCH_NOT_FOUND_MESSAGE.format(branch=branch, origin=ORIGIN))


def read_branch_contract(
    repo: Path, branch: str, only_remote: bool, contract_path: Optional[Path], git: GitRunner
) -> Dict[str, Any]:
    """Read the contract from ``--contract`` or from the branch, without changing the tree.

    Raises:
        LocalError: If it is missing or invalid.
    """
    try:
        if contract_path is not None:
            return probar.read_local_contract(repo, contract_path)
        template = REMOTE_CONTRACT_REF_TEMPLATE if only_remote else probar.CONTRACT_REF_TEMPLATE
        return probar.read_contract(repo, branch, git, template)
    except probar.ProbeError as error:
        raise LocalError(str(error)) from error


def worktree_folder(repo: Path) -> Path:
    """Return ``<parent of repo>/<repo name>.probar``, the folder that holds the worktrees of the probes."""
    return repo.parent / f"{repo.name}{WORKTREE_FOLDER_SUFFIX}"


def worktree_path(repo: Path, branch: str) -> Path:
    """Return the folder of the worktree of ``branch``: one level under ``worktree_folder``.

    Raises:
        LocalError: If the branch leaves no safe folder name.
    """
    slug = probar.branch_slug(branch)
    if not slug:
        raise LocalError(BAD_BRANCH_MESSAGE.format(detail=branch))
    return worktree_folder(repo) / slug


def registered_worktrees(repo: Path, git: GitRunner) -> List[Path]:
    """Return the resolved paths that ``git worktree list`` reports for the repo (the repo included)."""
    output = git(str(repo), ["worktree", "list", "--porcelain"])
    return [
        Path(line[len(WORKTREE_LIST_PREFIX) :]).resolve()
        for line in output.splitlines()
        if line.startswith(WORKTREE_LIST_PREFIX)
    ]


def remove_worktree(repo: Path, path: Path, git: GitRunner) -> None:
    """Remove the worktree at ``path`` (its folder may already be gone) and prune the stale entries.

    Raises:
        LocalError: If git refuses.
    """
    try:
        if path.exists():
            git(str(repo), ["worktree", "remove", "--force", str(path)])
        git(str(repo), ["worktree", "prune"])
    except board.BoardError as error:
        raise LocalError(WORKTREE_REMOVE_FAILED_MESSAGE.format(path=path, detail=error)) from error


def prepare_worktree_folder(repo: Path, path: Path, git: GitRunner) -> None:
    """Free ``path`` for a new worktree: a worktree of this repo left there is removed, anything else is kept.

    Raises:
        LocalError: With code 2 if the folder exists and is not a worktree of this repo under the
            ``.probar`` folder, or if git refuses.
    """
    try:
        git(str(repo), ["worktree", "prune"])
    except board.BoardError as error:
        raise LocalError(WORKTREE_FAILED_MESSAGE.format(path=path, detail=error)) from error
    if not os.path.lexists(path):
        return
    own = (
        not path.is_symlink()
        and path.parent.resolve() == worktree_folder(repo).resolve()
        and path.resolve() in registered_worktrees(repo, git)
    )
    if not own:
        raise LocalError(WORKTREE_FOREIGN_MESSAGE.format(path=path))
    remove_worktree(repo, path, git)


def create_worktree(repo: Path, path: Path, branch: str, only_remote: bool, git: GitRunner) -> None:
    """Add a detached worktree at ``path`` on the tip of the branch (of ``origin`` if it exists only there).

    Raises:
        LocalError: If git refuses (for example, the parent folder is not writable).
    """
    reference = f"{ORIGIN}/{branch}" if only_remote else branch
    try:
        git(str(repo), ["worktree", "add", "--detach", str(path), reference])
    except board.BoardError as error:
        raise LocalError(WORKTREE_FAILED_MESSAGE.format(path=path, detail=error)) from error


def ignored_root_files(repo: Path, git: GitRunner) -> List[str]:
    """Return the names of the regular files in the repo root that git ignores.

    Folders, nested paths, links and special files are left out. Only ``git`` and ``lstat`` are used:
    no file is opened.
    """
    try:
        output = git(str(repo), ["ls-files", "--others", "--ignored", "--exclude-standard", "--directory"])
    except board.BoardError:
        return []
    names = []
    for entry in output.splitlines():
        if not entry or PATH_SEPARATOR in entry:
            continue
        try:
            mode = os.lstat(repo / entry).st_mode
        except OSError:
            continue
        if stat.S_ISREG(mode):
            names.append(entry)
    return names


def link_ignored_files(repo: Path, path: Path, git: GitRunner, borders: "LocalBorders") -> int:
    """Link in the root of the worktree each ignored root file of the repo that the branch does not bring.

    Returns:
        How many links were made (the names are never printed).
    """
    count = 0
    for name in ignored_root_files(repo, git):
        link = path / name
        if os.path.lexists(link):
            continue
        try:
            borders.symlink(str(repo / name), str(link))
        except OSError:
            continue
        count += 1
    return count


def stop_group(pgid: int, borders: LocalBorders) -> None:
    """Ask the process group to finish (SIGTERM), wait for it and then force it (SIGKILL)."""
    borders.kill_group(pgid, signal.SIGTERM)
    if wait_gone(pgid, borders):
        return
    borders.kill_group(pgid, signal.SIGKILL)
    wait_gone(pgid, borders)


def wait_gone(pgid: int, borders: LocalBorders) -> bool:
    """Wait up to ``TERMINATE_ATTEMPTS`` polls for the group to disappear."""
    for _ in range(TERMINATE_ATTEMPTS):
        if not borders.group_alive(pgid):
            return True
        borders.sleep(TERMINATE_POLL_S)
    return not borders.group_alive(pgid)


def wait_ready(url: str, pgid: int, borders: LocalBorders) -> bool:
    """Poll ``url`` until any HTTP answer, the end of the process or the end of the attempts."""
    for attempt in range(READY_ATTEMPTS):
        if borders.http_ready(url):
            return True
        if not borders.group_alive(pgid):
            return False
        if attempt < READY_ATTEMPTS - 1:
            borders.sleep(READY_RETRY_S)
    return False


def log_tail(log: Path) -> List[str]:
    """Return the last lines of the log, or none if it cannot be read."""
    try:
        return log.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_TAIL_LINES:]
    except OSError:
        return []


def print_error(message: Any) -> None:
    """Print an error line on the standard error."""
    print(ERROR_MESSAGE.format(detail=message), file=sys.stderr)


def print_log_tail(log: Path) -> None:
    """Print the last lines of the log on the standard error, if there are any."""
    lines = log_tail(log)
    if lines:
        print(LOG_HEADER_LINE, file=sys.stderr)
        for line in lines:
            print(LOG_TEXT_LINE.format(line=line), file=sys.stderr)


def discard_worktree(repo: Path, path: Path, git: GitRunner) -> None:
    """Remove the worktree; if git refuses, say so and go on."""
    try:
        remove_worktree(repo, path, git)
    except LocalError as error:
        print_error(error)


def undo_start(repo: Path, state: Dict[str, Any], borders: LocalBorders, log: Path) -> None:
    """Stop the app, remove the worktree, show the log and drop the state."""
    stop_group(state["pgid"], borders)
    discard_worktree(repo, Path(state["worktree"]), borders.git)
    remove_state(repo)
    print_log_tail(log)


def start_local(
    target: str, repo: Path, contract_path: Optional[Path], borders: LocalBorders, run_branch_of: RunBranchOf
) -> int:
    """Check, add the worktree, install, start and wait; see ``run_local``.

    Raises:
        LocalError: With the exit code to return.
    """
    if state_path(repo).exists():
        raise LocalError(PROBE_RUNNING_MESSAGE.format(path=state_path(repo)))
    branch = resolve_local_branch(target, repo, borders, run_branch_of)
    only_remote = locate_branch(repo, branch, borders.git)
    contract = read_branch_contract(repo, branch, only_remote, contract_path, borders.git)
    port = contract[probar.PORT_KEY]
    if not borders.port_is_free(port):
        raise LocalError(PORT_BUSY_MESSAGE.format(port=port))
    board.ensure_git_exclude(str(repo))
    worktree = worktree_path(repo, branch)
    prepare_worktree_folder(repo, worktree, borders.git)
    create_worktree(repo, worktree, branch, only_remote, borders.git)
    linked = link_ignored_files(repo, worktree, borders.git, borders)
    log = probe_folder(repo) / LOG_FILE_NAME
    probe_folder(repo).mkdir(parents=True, exist_ok=True)
    log.write_bytes(b"")
    install = contract.get(probar.INSTALL_KEY)
    if install:
        code = borders.run_install(install, str(worktree), log)
        if code != EXIT_OK:
            discard_worktree(repo, worktree, borders.git)
            print_log_tail(log)
            raise LocalError(INSTALL_FAILED_MESSAGE.format(code=code), EXIT_INFRA)
    pid = borders.spawn(contract[probar.COMMAND_KEY], str(worktree), log)
    url = probar.URL_TEMPLATE.format(port=port, path=contract.get(probar.READY_PATH_KEY, probar.DEFAULT_READY_PATH))
    state = {
        "branch": branch,
        "worktree": str(worktree),
        "pid": pid,
        "pgid": pid,
        "start": borders.read_start_token(pid),
        "port": port,
        "log": str(log),
        "url": url,
    }
    try:
        write_state(repo, state)
    except LocalError:
        undo_start(repo, state, borders, log)
        raise
    if not wait_ready(url, pid, borders):
        undo_start(repo, state, borders, log)
        raise LocalError(NOT_READY_MESSAGE.format(url=url, attempts=READY_ATTEMPTS), EXIT_INFRA)
    print(READY_LINE.format(branch=branch, worktree=worktree))
    print(LINKED_LINE.format(count=linked))
    print(URL_LINE.format(url=url))
    print(LOG_PATH_LINE.format(log=log))
    print(WARNING_LINE)
    print(TERMINATE_HINT_LINE)
    return EXIT_OK


def run_local(
    target: str, repo: Path, contract_path: Optional[Path], borders: LocalBorders, run_branch_of: RunBranchOf
) -> int:
    """Start the app of a PR, branch or run on this machine and print its URL.

    Args:
        target: Pull request number, branch name or run id.
        repo: Project folder (it is never switched: the branch runs in a worktree next to it).
        contract_path: Contract file inside ``<repo>/.harness/probar/`` that replaces the
            ``.fabrica/probar.json`` of the branch; ``None`` reads the one of the branch.
        borders: Borders of the local mode.
        run_branch_of: Gives the branch of a run id that has a ``resultado.json``, or ``None``.

    Returns:
        ``0`` if the app answered, ``2`` for a usage or contract error (nothing changed), ``5`` if
        the install failed or the app never answered (the process is stopped and the worktree removed).
    """
    try:
        return start_local(target, repo, contract_path, borders, run_branch_of)
    except LocalError as error:
        print_error(error)
        return error.code


def run_terminate(repo: Path, borders: LocalBorders) -> int:
    """Stop the local probe in progress and remove its worktree.

    Only the process group saved in the state is signalled, and only if the PID still has the
    start fingerprint saved. Only the worktree of the branch (``worktree_path``) is removed, never
    another path; the folder of the person is not touched.

    Args:
        repo: Project folder.
        borders: Borders of the local mode.

    Returns:
        ``0`` when done or when there was no probe, ``2`` if the state is unreadable or the
        worktree could not be removed (the state is kept).
    """
    if not state_path(repo).exists():
        print(NO_PROBE_LINE)
        return EXIT_OK
    try:
        state = read_state(repo)
    except LocalError as error:
        print_error(error)
        return error.code
    if state["start"] is not None and borders.read_start_token(state["pid"]) == state["start"]:
        stop_group(state["pgid"], borders)
        print(STOPPED_LINE.format(branch=state["branch"]))
    else:
        print(NOT_KILLED_LINE.format(pid=state["pid"]))
    worktree = Path(state["worktree"])
    try:
        if worktree != worktree_path(repo, str(state["branch"])):
            raise LocalError(
                WORKTREE_MISMATCH_MESSAGE.format(path=worktree, branch=state["branch"], state=state_path(repo))
            )
        remove_worktree(repo, worktree, borders.git)
    except LocalError as error:
        print_error(error)
        return error.code
    remove_state(repo)
    print(REMOVED_LINE.format(path=worktree))
    return EXIT_OK
