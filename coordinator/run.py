#!/usr/bin/env python3
"""Run one job of the factory: ``python3 -I coordinator/run.py --repo <path> --request <request.json>``.

Loads the request, creates the working branch, runs the planning (complete path), the review cycle
and the closing, and prints the report. Exit codes: ``0`` accepted, ``1`` not accepted (also a spending
or time cap), ``2`` usage error or a failure before the branch exists, ``3`` cut from outside or
interrupted, ``4`` accepted but the push or the pull request is missing. Messages are in Spanish.
"""

import argparse
import os
import sys
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Sequence

COORDINATOR_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(COORDINATOR_DIR)
for _folder in (
    COORDINATOR_DIR,
    os.path.join(ROOT_DIR, "board"),
    os.path.join(ROOT_DIR, "sandbox"),
    os.path.join(ROOT_DIR, "hooks", "scripts"),
):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

import board_client  # noqa: E402
import git_client  # noqa: E402
import launch_steps  # noqa: E402
import launcher as launcher_module  # noqa: E402
import pricing  # noqa: E402
import request as request_module  # noqa: E402
import run_control  # noqa: E402
import run_flow  # noqa: E402
import run_log  # noqa: E402
import run_trace  # noqa: E402
import spending  # noqa: E402

EXIT_USAGE = run_flow.EXIT_USAGE
EXIT_STOPPED = run_flow.EXIT_STOPPED

DESCRIPTION = "Corre un trabajo de la fábrica de software: pedido, rama, plan, revisión y cierre."
REPO_HELP = "Carpeta del repositorio donde se trabaja."
REQUEST_HELP = "Archivo JSON del pedido (schemas/request.schema.json)."
PLUGIN_DIR_HELP = "Carpeta del plugin (por defecto, la carpeta padre de coordinator/)."
BUDGET_HELP = "Gasto máximo de la corrida en USD (pisa el del pedido)."
AGENT_TIMEOUT_HELP = "Segundos máximos por agente (pisa el del pedido)."
TOTAL_TIMEOUT_HELP = "Segundos máximos de toda la corrida (pisa el del pedido)."
LAUNCHER_STEPS_HELP = "Archivo JSON con los pasos de preparación que midió el lanzador (visibilidad: si no sirve se ignora)."
NO_PUBLISH_HELP = "No publica la rama ni abre el pull request: todo queda local."

INVALID_REPO_MESSAGE = "La carpeta del repositorio no existe: {repo}"
REQUEST_ERROR_MESSAGE = "Pedido inválido: {reason}"
PRICES_ERROR_MESSAGE = "No se pudo leer la tabla de precios: {detail}"
START_FAILED_MESSAGE = "No se pudo empezar la corrida: {detail}"
INTERRUPTED_MESSAGE = "La corrida se interrumpió desde la terminal."


@dataclass(frozen=True)
class Factories:
    """How each piece of the run is built; the tests replace them so nothing real runs.

    Attributes:
        board: ``BoardClient(root)``.
        trace: ``RunTrace(root, job_id)``.
        meter: ``RunMeter(limits, table)``.
        control: ``RunControl(root, job_id)``.
        launcher: ``Launcher(meter, control, trace, log, plugin_dir, cwd)``.
        price_table: ``pricing.load_price_table()``.
        flow: ``run_flow.run_flow(setup, tools)``.
    """

    board: Callable[..., Any] = board_client.BoardClient
    trace: Callable[..., Any] = run_trace.RunTrace
    meter: Callable[..., Any] = spending.RunMeter
    control: Callable[..., Any] = run_control.RunControl
    launcher: Callable[..., Any] = launcher_module.Launcher
    price_table: Callable[..., Any] = pricing.load_price_table
    flow: Callable[..., Any] = run_flow.run_flow


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line.

    Args:
        argv: Command line without the program name.

    Returns:
        The options; the caps and ``--plugin-dir`` are ``None`` when they are not given.
    """
    parser = argparse.ArgumentParser(prog="run.py", description=DESCRIPTION)
    parser.add_argument("--repo", required=True, help=REPO_HELP)
    parser.add_argument("--request", required=True, help=REQUEST_HELP)
    parser.add_argument("--plugin-dir", default=None, help=PLUGIN_DIR_HELP)
    parser.add_argument("--budget-usd", type=float, default=None, help=BUDGET_HELP)
    parser.add_argument("--agent-timeout", type=float, default=None, help=AGENT_TIMEOUT_HELP)
    parser.add_argument("--total-timeout", type=float, default=None, help=TOTAL_TIMEOUT_HELP)
    parser.add_argument("--no-publish", action="store_true", help=NO_PUBLISH_HELP)
    parser.add_argument("--launcher-steps", default=None, help=LAUNCHER_STEPS_HELP)
    return parser.parse_args(list(argv))


def _fail(message: str) -> int:
    """Print ``message`` in ``stderr`` and return the usage code."""
    print(message, file=sys.stderr)
    return EXIT_USAGE


def _limits_override(args: argparse.Namespace) -> Dict[str, float]:
    """Return the caps the command line gave, with the names the request uses."""
    given = {
        request_module.FIELD_BUDGET: args.budget_usd,
        request_module.FIELD_AGENT_TIMEOUT: args.agent_timeout,
        request_module.FIELD_TOTAL_TIMEOUT: args.total_timeout,
    }
    return {name: value for name, value in given.items() if value is not None}


def _record_launcher_steps(trace: Any, path: Optional[str]) -> None:
    """Record the preparation steps the launcher measured; anything wrong with them is ignored."""
    if path is None:
        return
    for step in launch_steps.read_steps(path):
        try:
            trace.launcher_step(step.step, step.started_at, step.ended_at, step.duration_s, step.result)
        except Exception:  # noqa: BLE001 - visibility only: it never changes the run
            return


def main(argv: Sequence[str], factories: Optional[Factories] = None) -> int:
    """Run the job the command line describes and return the exit code.

    Args:
        argv: Command line without the program name.
        factories: How each piece is built; the real ones by default.

    Returns:
        ``0`` accepted, ``1`` not accepted, ``2`` usage error or failure before the branch, ``3``
        cut from outside or interrupted, ``4`` accepted with problems in the closing.
    """
    factories = factories or Factories()
    args = parse_args(argv)
    repo = os.path.abspath(args.repo)
    if not os.path.isdir(repo):
        return _fail(INVALID_REPO_MESSAGE.format(repo=repo))
    try:
        request = request_module.load_request(args.request, _limits_override(args))
    except request_module.RequestError as error:
        return _fail("\n".join(REQUEST_ERROR_MESSAGE.format(reason=reason) for reason in error.errors))
    try:
        table = factories.price_table()
    except pricing.PriceTableError as error:
        return _fail(PRICES_ERROR_MESSAGE.format(detail=run_log.one_line(error, run_flow.ERROR_LIMIT)))
    plugin_dir = ROOT_DIR if args.plugin_dir is None else os.path.abspath(args.plugin_dir)
    trace = factories.trace(repo, request.id)
    meter = factories.meter(request.limits, table)
    _record_launcher_steps(trace, args.launcher_steps)
    control = factories.control(repo, request.id)
    log = run_log.RunLog()
    launcher = factories.launcher(meter, control, trace, log, plugin_dir, repo)
    tools = run_flow.FlowTools(factories.board(repo), trace, meter, control, log, launcher)
    setup = run_flow.FlowSetup(request, repo, not args.no_publish)
    try:
        outcome = factories.flow(setup, tools)
    except git_client.GitError as error:
        return _fail(START_FAILED_MESSAGE.format(detail=run_log.one_line(error, run_flow.ERROR_LIMIT)))
    except (KeyboardInterrupt, SystemExit):
        print(INTERRUPTED_MESSAGE, file=sys.stderr)
        return EXIT_STOPPED
    for line in outcome.report():
        print(line)
    return run_flow.exit_code(outcome)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
