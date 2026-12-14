"""Client of ``board.py``: the coordinator talks to the board only through this process call.

``board.py`` stays the only writer of ``board.json``. Every call runs
``<python> -I board.py --root=<repo> <subcommand> --option=value ...`` with
``process_runner.run_process``; options always travel glued to their value so a value that
starts with ``-`` is never read as an option. Any failure (exit code other than 0, timeout,
missing binary, argument with a NUL character, unreadable output or a gate answer with an
unknown shape) is a ``BoardCallError``: the board is the source of the gates, so the caller
decides what to do and nothing is retried or swallowed here. The messages a person reads are
in Spanish.
"""

import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence

import board
import process_runner
import schema_check
from traces_redact import RESULT_LIMIT, redact_text

BOARD_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "board", "board.py"
)
BOARD_TIMEOUT_S = 120
DEFAULT_PYTHON = "python3"
ISOLATED_FLAG = "-I"
NUL = "\0"

ERROR_MESSAGE = "board.py {subcommand} falló: {detail}"
TIMEOUT_DETAIL = "tiempo agotado tras {seconds} s"
NOT_STARTED_DETAIL = "no se pudo lanzar: {reason}"
NUL_DETAIL = "un argumento contiene un carácter nulo"
EXIT_DETAIL = "código de salida {code}"
UNREADABLE_DETAIL = "salida ilegible: {reason}"
NOT_ONE_LINE_REASON = "se esperaba una sola línea"
NOT_OBJECT_REASON = "se esperaba un objeto JSON"
NOT_PATH_REASON = "se esperaba una ruta absoluta"
BAD_JSON_REASON = "JSON inválido"
BAD_ACTION_REASON = "acción desconocida {action!r}"
BAD_K_REASON = "k inválido {k!r}"
BAD_MODE_REASON = "modo inesperado {mode!r}"
BAD_EXCEEDED_REASON = "exceeded debe ser una lista de textos"

ACTIONS = (board.ACTION_APPROVE, board.ACTION_RETURN, board.ACTION_REJECT)
MIN_K = 1


class BoardCallError(Exception):
    """A call to ``board.py`` failed.

    Attributes:
        subcommand: Subcommand that was called.
        returncode: Exit code, or ``None`` if the process did not run.
        timed_out: Whether the call was stopped by the timeout.
        detail: Reason, masked and trimmed (the ``stderr`` of ``board.py`` when it has one).
    """

    def __init__(
        self, subcommand: str, returncode: Optional[int], timed_out: bool, detail: str
    ) -> None:
        """Build the error; ``detail`` is masked and trimmed before it is kept.

        Args:
            subcommand: Subcommand that was called.
            returncode: Exit code, or ``None`` if the process did not run.
            timed_out: Whether the call was stopped by the timeout.
            detail: Reason of the failure.
        """
        self.subcommand = subcommand
        self.returncode = returncode
        self.timed_out = timed_out
        self.detail = redact_text(detail, RESULT_LIMIT)
        super().__init__(ERROR_MESSAGE.format(subcommand=subcommand, detail=self.detail))


def _option(name: str, value: Any) -> str:
    """Return ``--name=value`` with the value as text."""
    return "--{name}={value}".format(name=name, value=value)


def _optional(name: str, value: Any) -> List[str]:
    """Return ``--name=value`` in a list, or an empty list if ``value`` is ``None``."""
    return [] if value is None else [_option(name, value)]


class BoardClient:
    """Runs ``board.py`` subcommands as processes.

    Args:
        root: Project root (also the working directory of the call).
        runner: Process runner, ``process_runner.run_process`` by default.
        timeout_s: Seconds each call may last.
        python: Interpreter; ``sys.executable`` (or ``python3`` if empty) by default.
    """

    def __init__(
        self,
        root: str,
        runner: process_runner.ProcessRunner = process_runner.run_process,
        timeout_s: float = BOARD_TIMEOUT_S,
        python: Optional[str] = None,
    ) -> None:
        self._root = root
        self._runner = runner
        self._timeout_s = timeout_s
        self._python = python or sys.executable or DEFAULT_PYTHON

    def _fail(self, subcommand: str, detail: str, returncode: Optional[int] = None) -> BoardCallError:
        """Return the error for ``subcommand`` that did not get an exit code or timed out."""
        return BoardCallError(subcommand, returncode, False, detail)

    def _call(self, subcommand: str, options: Sequence[str]) -> str:
        """Run one subcommand and return its standard output.

        Args:
            subcommand: ``board.py`` subcommand.
            options: Already built ``--name=value`` arguments.

        Returns:
            The standard output of the process.

        Raises:
            BoardCallError: On any failure of the call.
        """
        args = [self._python, ISOLATED_FLAG, BOARD_SCRIPT, _option("root", self._root), subcommand, *options]
        if any(NUL in arg for arg in args):
            raise self._fail(subcommand, NUL_DETAIL)
        try:
            outcome = self._runner(args, cwd=self._root, stdin=None, timeout_s=self._timeout_s)
        except (ValueError, OSError) as error:
            raise self._fail(subcommand, NOT_STARTED_DETAIL.format(reason=error)) from error
        if outcome.timed_out:
            raise BoardCallError(
                subcommand, outcome.returncode, True, TIMEOUT_DETAIL.format(seconds=self._timeout_s)
            )
        if outcome.returncode != 0:
            detail = outcome.stderr.strip() or EXIT_DETAIL.format(code=outcome.returncode)
            raise self._fail(subcommand, detail, outcome.returncode)
        return outcome.stdout

    def _unreadable(self, subcommand: str, reason: str) -> BoardCallError:
        """Return the error for an output that cannot be read."""
        return self._fail(subcommand, UNREADABLE_DETAIL.format(reason=reason))

    def _read_json(self, subcommand: str, stdout: str) -> Dict[str, Any]:
        """Read one line of JSON that must be an object (``NaN`` and ``Infinity`` refused)."""
        lines = stdout.splitlines()
        if len(lines) != 1:
            raise self._unreadable(subcommand, NOT_ONE_LINE_REASON)
        try:
            data = json.loads(lines[0], parse_constant=schema_check.reject_constant)
        except (ValueError, RecursionError) as error:
            raise self._unreadable(subcommand, BAD_JSON_REASON) from error
        if not isinstance(data, dict):
            raise self._unreadable(subcommand, NOT_OBJECT_REASON)
        return data

    def _read_path(self, subcommand: str, stdout: str) -> str:
        """Read one non-empty line that is an absolute path without NUL characters."""
        lines = stdout.splitlines()
        if len(lines) != 1:
            raise self._unreadable(subcommand, NOT_ONE_LINE_REASON)
        path = lines[0]
        if not path.strip() or NUL in path or not os.path.isabs(path):
            raise self._unreadable(subcommand, NOT_PATH_REASON)
        return path

    def job_start(
        self,
        job_id: str,
        title: str,
        path: str,
        branch: str,
        plan: Optional[str] = None,
        stages: Sequence[str] = (),
    ) -> None:
        """Create or update a job (``job-start``); ``stages`` are ``"number|name"`` texts."""
        options = [
            _option("id", job_id), _option("title", title), _option("path", path),
            _option("branch", branch), *_optional("plan", plan),
            *[_option("stage", stage) for stage in stages],
        ]
        self._call(board.COMMAND_JOB_START, options)

    def stage_set(self, job_id: str, stage: int, status: str) -> None:
        """Change the status of a stage (``stage-set``)."""
        self._call(
            board.COMMAND_STAGE_SET,
            [_option("id", job_id), _option("stage", stage), _option("status", status)],
        )

    def review_start(
        self,
        job_id: str,
        iteration: int,
        base_sha: str,
        reviewers: Sequence[str],
        stage: Optional[int] = None,
    ) -> None:
        """Open a review round (``review-start``)."""
        options = [
            _option("id", job_id), _option("iteration", iteration), _option("base-sha", base_sha),
            *[_option("reviewer", reviewer) for reviewer in reviewers], *_optional("stage", stage),
        ]
        self._call(board.COMMAND_REVIEW_START, options)

    def verdict_path(
        self, job_id: str, iteration: int, reviewer: str, stage: Optional[int] = None
    ) -> str:
        """Return the absolute path where a verdict file is written (``verdict-path``)."""
        options = [
            _option("id", job_id), _option("iteration", iteration), _option("reviewer", reviewer),
            *_optional("stage", stage),
        ]
        return self._read_path(
            board.COMMAND_VERDICT_PATH, self._call(board.COMMAND_VERDICT_PATH, options)
        )

    def verdict(
        self,
        job_id: str,
        reviewer: str,
        result: str,
        confidence: float,
        file: str,
        reviewed_sha: str,
        stage: Optional[int] = None,
    ) -> None:
        """Register the verdict of a reviewer (``verdict``); ``board.py`` validates every value."""
        options = [
            _option("id", job_id), _option("reviewer", reviewer), _option("result", result),
            _option("confidence", confidence), _option("file", file),
            _option("reviewed-sha", reviewed_sha), *_optional("stage", stage),
        ]
        self._call(board.COMMAND_VERDICT, options)

    def plan_path(self, branch: str, date: str, job_id: Optional[str] = None) -> str:
        """Return the absolute path of the plan of ``branch`` (``plan-path``); ``job_id`` replaces the id of the branch."""
        options = [_option("branch", branch), _option("date", date), *_optional("id", job_id)]
        return self._read_path(
            board.COMMAND_PLAN_PATH, self._call(board.COMMAND_PLAN_PATH, options)
        )

    def next_k(self, job_id: str, stage: Optional[int] = None) -> Dict[str, Any]:
        """Return the number of the next correction round (``next-k``); ``k`` is an int >= 1."""
        options = [_option("id", job_id), *_optional("stage", stage)]
        data = self._read_json(board.COMMAND_NEXT_K, self._call(board.COMMAND_NEXT_K, options))
        k = data.get("k")
        if isinstance(k, bool) or not isinstance(k, int) or k < MIN_K:
            raise self._unreadable(board.COMMAND_NEXT_K, BAD_K_REASON.format(k=k))
        return data

    def diff_check(self, base: str, mode: str) -> Dict[str, Any]:
        """Measure ``<base>..HEAD`` against the size limits (``diff-check``).

        Raises:
            BoardCallError: If the answer is for another mode or ``exceeded`` is not a list
                of texts.
        """
        options = [_option("base", base), _option("mode", mode)]
        data = self._read_json(
            board.COMMAND_DIFF_CHECK, self._call(board.COMMAND_DIFF_CHECK, options)
        )
        if data.get("mode") != mode:
            raise self._unreadable(board.COMMAND_DIFF_CHECK, BAD_MODE_REASON.format(mode=data.get("mode")))
        exceeded = data.get("exceeded")
        if not isinstance(exceeded, list) or not all(isinstance(item, str) for item in exceeded):
            raise self._unreadable(board.COMMAND_DIFF_CHECK, BAD_EXCEEDED_REASON)
        return data

    def combine(self, job_id: str) -> Dict[str, Any]:
        """Combine the verdicts of the current round (``combine``); ``action`` is a known one."""
        data = self._read_json(
            board.COMMAND_COMBINE, self._call(board.COMMAND_COMBINE, [_option("id", job_id)])
        )
        if data.get("action") not in ACTIONS:
            raise self._unreadable(board.COMMAND_COMBINE, BAD_ACTION_REASON.format(action=data.get("action")))
        return data

    def close(self, job_id: str, result: str) -> None:
        """Close a job (``close``)."""
        self._call(board.COMMAND_CLOSE, [_option("id", job_id), _option("result", result)])
