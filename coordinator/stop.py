#!/usr/bin/env python3
"""Cut a hung run from the outside: ``python3 coordinator/stop.py --repo <path> --id <id>``.

Run it where the coordinator runs (``docker exec`` in the container: pids belong to that pid
namespace). It writes the stop mark, signals only the process group of the registered agent when
that process is verifiably the same one, and never signals the coordinator, which ends by itself
when it sees the mark. If the coordinator is already dead it closes the job as ``stopped``, but
only if the job is still open. Exit codes: ``0`` cut requested, ``2`` usage or data error,
``3`` no run in progress. Messages are in Spanish.
"""

import argparse
import os
import sys
from typing import Callable, List, Optional

COORDINATOR_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(COORDINATOR_DIR)
for _folder in (COORDINATOR_DIR, os.path.join(ROOT_DIR, "board"), os.path.join(ROOT_DIR, "sandbox")):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

import board  # noqa: E402
import board_client  # noqa: E402
import run_control  # noqa: E402
import run_trace  # noqa: E402

EXIT_OK = 0
EXIT_ERROR = 2
EXIT_NO_RUN = 3
GRACE_S = 5.0
CHECKED = "pids.json y stop.json de la corrida"

NO_RUN_MESSAGE = "No hay una corrida en curso para este trabajo."
MANUAL_STOP_HINT = (
    "No se cortó nada. Corte la corrida a mano deteniendo el contenedor (docker stop)."
)
UNREADABLE_PIDS_MESSAGE = "No se pudo leer pids.json: {detail}. " + MANUAL_STOP_HINT
INVALID_REPO_MESSAGE = "La carpeta del repositorio no existe: {repo}"
INVALID_JOB_MESSAGE = "Identificador de trabajo inválido: {detail}"
MARK_ERROR_MESSAGE = "No se pudo escribir la marca de parada: {detail}"
CLOSE_ERROR_MESSAGE = "No se pudo cerrar el trabajo: {detail}"
SIGNALED_MESSAGE = "Se envió la señal de corte al grupo del agente."
NO_SIGNAL_MESSAGE = "No se envió ninguna señal: no hay un agente verificado en curso."
COORDINATOR_ALIVE_MESSAGE = "El coordinador sigue vivo y cerrará la corrida al ver la marca."
COORDINATOR_DEAD_MESSAGE = "El coordinador ya no está vivo."
CLOSED_MESSAGE = "El trabajo se cerró como 'stopped'."
NOT_CLOSED_MESSAGE = "El trabajo no se cerró: no está abierto o no se pudo leer el tablero."
MARK_WRITTEN_MESSAGE = "Marca de parada escrita."

ClientFactory = Callable[[str], board_client.BoardClient]
TraceFactory = Callable[[str, str], run_trace.RunTrace]


def parse_args(argv: List[str]) -> argparse.Namespace:
    """Parse the command line.

    Args:
        argv: Command line without the program name.

    Returns:
        The namespace with ``repo`` and ``id``.

    Raises:
        board.BoardError: On a usage error (message in Spanish).
    """
    parser = board.BoardArgumentParser(
        prog="stop.py", description="Corta una corrida de la fábrica desde fuera."
    )
    parser.add_argument("--repo", required=True, help="Carpeta del repositorio de la corrida.")
    parser.add_argument("--id", required=True, help="Identificador del trabajo.")
    return parser.parse_args(argv)


def job_is_open(root: str, job_id: str) -> bool:
    """Return whether ``board.json`` has the job with ``result`` null (reads, never writes)."""
    try:
        job = board.find_job(board.load_board(root), job_id, root)
    except board.BoardError:
        return False
    return job.get("result") is None


def main(
    argv: List[str],
    *,
    probe: Optional[run_control.ProcessProbe] = None,
    client_factory: ClientFactory = board_client.BoardClient,
    trace_factory: TraceFactory = run_trace.RunTrace,
    wait: run_control.Wait = run_control.wait_until,
    clock: Callable[[], str] = board.now_iso,
) -> int:
    """Cut the run of a job.

    Args:
        argv: Command line without the program name.
        probe: Operating system primitives (the real ones by default).
        client_factory: Builds the ``board.py`` client from the project root.
        trace_factory: Builds the event writer from the root and the job id.
        wait: Waiting function of the grace period.
        clock: Returns the current time as ISO text.

    Returns:
        ``0`` cut requested, ``2`` usage or data error, ``3`` no run in progress.
    """
    probe = probe or run_control.ProcessProbe()
    try:
        args = parse_args(argv)
        if not os.path.isdir(args.repo):
            raise board.BoardError(INVALID_REPO_MESSAGE.format(repo=args.repo))
        root = os.path.abspath(args.repo)
        try:
            run_control.job_dir(root, args.id)
        except run_control.RunControlError as error:
            raise board.BoardError(INVALID_JOB_MESSAGE.format(detail=error)) from error
    except board.BoardError as error:
        print(error, file=sys.stderr)
        return EXIT_ERROR
    try:
        record = run_control.read_pids(root, args.id)
    except run_control.RunControlError as error:
        print(UNREADABLE_PIDS_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_ERROR
    if record is None:
        print(NO_RUN_MESSAGE, file=sys.stderr)
        return EXIT_NO_RUN
    try:
        run_control.request_stop(root, args.id, record, clock())
    except run_control.RunControlError as error:
        print(MARK_ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_ERROR
    signaled = run_control.stop_agent_group(probe, record, GRACE_S, wait)
    alive = run_control.process_alive(
        probe, record.coordinator.pid, record.coordinator.start
    )
    closed = False
    code = EXIT_OK
    lines = [MARK_WRITTEN_MESSAGE, SIGNALED_MESSAGE if signaled else NO_SIGNAL_MESSAGE]
    if alive:
        lines.append(COORDINATOR_ALIVE_MESSAGE)
    else:
        lines.append(COORDINATOR_DEAD_MESSAGE)
        if job_is_open(root, args.id):
            try:
                client_factory(root).close(args.id, board.RESULT_STOPPED)
                closed = True
                lines.append(CLOSED_MESSAGE)
            except board_client.BoardCallError as error:
                print(CLOSE_ERROR_MESSAGE.format(detail=error), file=sys.stderr)
                code = EXIT_ERROR
        else:
            lines.append(NOT_CLOSED_MESSAGE)
    _record_gate(trace_factory, root, args.id, signaled, alive, closed)
    print("\n".join(lines))
    return code


def _record_gate(
    trace_factory: TraceFactory, root: str, job_id: str, signaled: bool, alive: bool, closed: bool
) -> None:
    """Leave the ``gate`` event of the cut; a failing trace never changes the outcome."""
    try:
        trace_factory(root, job_id).gate(
            run_control.GATE_EXTERNAL_STOP,
            passed=False,
            checked=CHECKED,
            reason=run_control.STOP_EXTERNAL,
            data={"agent_signaled": signaled, "coordinator_alive": alive, "closed": closed},
        )
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
