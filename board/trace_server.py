#!/usr/bin/env python3
"""Local read-only HTTP server of the harness board: JSON API over ``traces.db`` plus a route whitelist.

It replaces the static ``http.server`` of the first board: a plain file server cannot query
SQLite and would expose the whole ``.harness`` folder. This server:

* listens only on ``127.0.0.1`` (``--bind all`` is an opt-in for the sandbox container: it listens on
  ``0.0.0.0`` and prints a warning, with the same ``Host`` check and whitelist) and accepts only ``GET``;
* rejects any ``Host`` header that is not ``127.0.0.1:<port>`` or ``localhost:<port>``
  (protection against DNS rebinding);
* serves **only** a whitelist of files: the plugin page ``/``, ``/traces.js``, ``/stats.js``,
  ``/board.json`` and ``/trabajos/<id>/veredictos/<file>.md``. Never ``traces.db*``
  (nor its WAL files), the plans or anything outside ``.harness``;
* opens the database read-only and never creates it;
* with ``--traces <path>`` (host only) serves just one rescued ``traces.db``: the API, the page and its
  scripts, and nothing from ``.harness`` (``board.json`` and the verdicts are ``404``); it never listens
  outside loopback.

Run it as ``python3 -I -u trace_server.py --root <project> --port <port>`` or
``python3 -I -u trace_server.py --traces <traces.db> --port <port>`` (``S-01``).
"""

import argparse
import json
import os
import re
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, quote, unquote, urlsplit

BOARD_DIR = os.path.dirname(os.path.abspath(__file__))
if BOARD_DIR not in sys.path:
    sys.path.insert(0, BOARD_DIR)

import traces_query  # noqa: E402
import traces_stats  # noqa: E402
import traces_store  # noqa: E402

HOST = "127.0.0.1"
LOCAL_HOST_NAMES = (HOST, "localhost")
ALL_INTERFACES_ADDRESS = "0.0.0.0"
BIND_LOOPBACK = "loopback"
BIND_ALL = "all"
BIND_ADDRESSES = {BIND_LOOPBACK: HOST, BIND_ALL: ALL_INTERFACES_ADDRESS}
DEFAULT_BIND = BIND_LOOPBACK
DEFAULT_PORT = 8765
DB_TIMEOUT_SECONDS = 1
READ_ONLY_URI_TEMPLATE = "file:{path}?mode=ro"

STATUS_OK = 200
STATUS_BAD_REQUEST = 400
STATUS_FORBIDDEN = 403
STATUS_NOT_FOUND = 404
STATUS_METHOD_NOT_ALLOWED = 405
STATUS_SERVER_ERROR = 500
EXIT_OK = 0
EXIT_BIND_ERROR = 2
ALLOWED_METHOD = "GET"

INVALID_CURSOR_MESSAGE = "The 'after' parameter must be a non-negative integer"
FORBIDDEN_HOST_MESSAGE = "Host not allowed"
NOT_FOUND_MESSAGE = "Not found"
METHOD_NOT_ALLOWED_MESSAGE = "Only GET is allowed"
INTERNAL_ERROR_MESSAGE = "Internal server error"
BIND_ERROR_MESSAGE = "Cannot listen on {address}:{port}: {detail}"
UNKNOWN_BIND_MESSAGE = "bind must be one of {modes}, got: {value}"
INVALID_TRACES_MESSAGE = "--traces must be an existing regular file named {name}, got: {path}"
TRACES_WITH_ROOT_MESSAGE = "--traces and --root cannot be used together"
TRACES_WITH_BIND_ALL_MESSAGE = "--traces never listens outside loopback; it cannot be used with --bind all"
BIND_ALL_WARNING = (
    "warning: listening on " + ALL_INTERFACES_ADDRESS + " (every interface); use --bind all only inside the "
    "sandbox container and publish its port on " + HOST + " of the host; the Host check stops DNS rebinding "
    "from a browser but not a client that connects directly over the network, so never use it on the host"
)

JSON_TYPE = "application/json; charset=utf-8"
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": JSON_TYPE,
    ".md": "text/markdown; charset=utf-8",
}
DEFAULT_CONTENT_TYPE = "application/octet-stream"
SECURITY_HEADERS = (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"))

API_SEGMENT = "api"
API_JOBS_SEGMENT = "jobs"
LIVE_KEY = "live"
PAGE_FILE = "dashboard.html"
WEB_FILES = frozenset(("traces.js", "stats.js"))
BOARD_FILE = "board.json"
JOBS_SEGMENT = "trabajos"
JOB_SUBDIRS = frozenset(("veredictos",))
JOB_FILE_SUFFIX = ".md"
JOB_PATH_LENGTH = 4
SINGLE_SEGMENT_LENGTH = 1
NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
CURSOR_PATTERN = re.compile(r"[0-9]{1,18}")
CURSOR_PARAM = "after"
DEFAULT_CURSOR = "0"
FORBIDDEN_SEGMENT_CHARS = ("/", "\\", "\x00")
RELATIVE_SEGMENTS = (".", "..")
PATH_SEPARATOR = "/"
ROOT_SEGMENT = ""

PARAM = None
Row = Dict[str, Any]
Segments = List[str]
ApiCall = Callable[[sqlite3.Connection, Sequence[str], int], Any]


def host_allowed(host: Optional[str], port: int) -> bool:
    """Tell whether a ``Host`` header names this server on loopback.

    Args:
        host: Value of the ``Host`` header (``None`` when absent).
        port: Port the server listens on.

    Returns:
        ``True`` only for ``127.0.0.1:<port>`` and ``localhost:<port>`` (case-insensitive);
        anything else, including a missing port or header, is rejected.
    """
    if not isinstance(host, str):
        return False
    return host.lower() in ["%s:%d" % (name, port) for name in LOCAL_HOST_NAMES]


def request_segments(path: str) -> Optional[Segments]:
    """Split a request path into decoded segments, refusing anything that could climb folders.

    Args:
        path: Path of the request, without query string (still percent-encoded).

    Returns:
        ``[]`` for ``/``; otherwise the decoded segments. ``None`` when the path does not
        start with ``/``, has an empty, ``.`` or ``..`` segment (also when encoded), or a
        decoded segment contains a separator or a NUL.
    """
    if not path.startswith(PATH_SEPARATOR):
        return None
    parts = path[len(PATH_SEPARATOR):].split(PATH_SEPARATOR)
    if parts == [ROOT_SEGMENT]:
        return []
    segments = [unquote(part) for part in parts]
    for segment in segments:
        if not segment or segment in RELATIVE_SEGMENTS:
            return None
        if any(char in segment for char in FORBIDDEN_SEGMENT_CHARS):
            return None
    return segments


def _inside(real_path: str, allowed: str) -> bool:
    """Tell whether ``real_path`` is ``allowed`` or lies under it (both already resolved)."""
    return real_path == allowed or real_path.startswith(allowed + os.sep)


def _safe_file(candidate: str, allowed: str) -> Optional[str]:
    """Return ``candidate`` when it is a regular file whose real path stays inside ``allowed``.

    Only ``candidate`` is resolved. ``allowed`` must already be a resolved base path that the
    caller built from the real ``.harness`` or web folder: it is never resolved again, so a
    link standing in for the allowed folder or file itself (``trabajos`` or ``board.json``)
    is refused instead of redefining the limit.
    """
    if not os.path.isfile(candidate):
        return None
    if _inside(os.path.realpath(candidate), allowed):
        return candidate
    return None


def _job_file(segments: Segments, harness_dir: str) -> Optional[str]:
    """Resolve ``trabajos/<id>/veredictos/<file>.md`` below ``harness_dir``."""
    folder, job_id, subdir, name = segments
    if folder != JOBS_SEGMENT or subdir not in JOB_SUBDIRS:
        return None
    if not NAME_PATTERN.fullmatch(job_id) or not NAME_PATTERN.fullmatch(name):
        return None
    if not name.endswith(JOB_FILE_SUFFIX):
        return None
    jobs_root = os.path.join(os.path.realpath(harness_dir), JOBS_SEGMENT)
    return _safe_file(os.path.join(jobs_root, job_id, subdir, name), jobs_root)


def resolve_static(path: str, harness_dir: Optional[str], web_dir: str) -> Optional[str]:
    """Map a request path to a file of the whitelist, or ``None`` when it is not allowed.

    Args:
        path: Request path without query string.
        harness_dir: The project ``.harness`` folder, or ``None`` to serve no file of it (``--traces``).
        web_dir: Folder of the plugin that holds ``dashboard.html``, ``traces.js`` and ``stats.js``.

    Returns:
        The absolute file to serve. ``None`` for any path outside the whitelist, for a missing
        file and for a file whose real path (after links) leaves its allowed folder.
    """
    segments = request_segments(path)
    if segments is None:
        return None
    web_root = os.path.realpath(web_dir)
    if not segments:
        return _safe_file(os.path.join(web_root, PAGE_FILE), web_root)
    if len(segments) == JOB_PATH_LENGTH:
        return None if harness_dir is None else _job_file(segments, harness_dir)
    if len(segments) != SINGLE_SEGMENT_LENGTH:
        return None
    name = segments[0]
    if name in WEB_FILES:
        return _safe_file(os.path.join(web_root, name), web_root)
    if name == BOARD_FILE and harness_dir is not None:
        board_path = os.path.join(os.path.realpath(harness_dir), BOARD_FILE)
        return _safe_file(board_path, board_path)
    return None


def traces_db_path(root: str) -> str:
    """Return the path of ``<root>/.harness/traces.db``."""
    return os.path.join(root, traces_store.HARNESS_DIR_NAME, traces_store.DB_FILE_NAME)


def check_traces_file(path: str) -> str:
    """Resolve the file of ``--traces`` and require a regular file named ``traces.db``.

    Args:
        path: Path given on the command line.

    Returns:
        The real path (after links) of the database.

    Raises:
        ValueError: If the real path is not a regular file named ``traces.db``.
    """
    real_path = os.path.realpath(path)
    if os.path.basename(real_path) != traces_store.DB_FILE_NAME or not os.path.isfile(real_path):
        raise ValueError(INVALID_TRACES_MESSAGE.format(name=traces_store.DB_FILE_NAME, path=path))
    return real_path


def open_database(db_path: str) -> Optional[sqlite3.Connection]:
    """Open a ``traces.db`` read-only, without creating anything.

    Args:
        db_path: Path of the database file.

    Returns:
        A connection with ``sqlite3.Row`` rows, or ``None`` when the file does not exist or
        cannot be opened.
    """
    if not os.path.isfile(db_path):
        return None
    try:
        conn = sqlite3.connect(
            READ_ONLY_URI_TEMPLATE.format(path=quote(db_path)), uri=True, timeout=DB_TIMEOUT_SECONDS
        )
    except sqlite3.Error:
        return None
    conn.row_factory = sqlite3.Row
    return conn


def open_readonly(root: str) -> Optional[sqlite3.Connection]:
    """Open ``<root>/.harness/traces.db`` read-only, without creating anything.

    Args:
        root: Project root.

    Returns:
        A connection with ``sqlite3.Row`` rows, or ``None`` when the file does not exist or
        cannot be opened.
    """
    return open_database(traces_db_path(root))


def _list_jobs(conn: sqlite3.Connection, params: Sequence[str], after: int) -> Any:
    return traces_query.list_jobs(conn)


def _timeline(conn: sqlite3.Connection, params: Sequence[str], after: int) -> Any:
    return traces_query.job_timeline(conn, params[0])


def _events(conn: sqlite3.Connection, params: Sequence[str], after: int) -> Any:
    return traces_query.job_events(conn, params[0], after)


def _job_stats(conn: sqlite3.Connection, params: Sequence[str], after: int) -> Any:
    return traces_stats.job_stats(conn, params[0])


def _agent_tools(conn: sqlite3.Connection, params: Sequence[str], after: int) -> Any:
    return traces_stats.agent_tool_calls(conn, params[0], after)


def _overall_stats(conn: sqlite3.Connection, params: Sequence[str], after: int) -> Any:
    return traces_stats.overall_stats(conn)


# (path template, payload key, value without database, call). ``PARAM`` is a path parameter.
API_ROUTES: Tuple[Tuple[Tuple[Optional[str], ...], str, Any, ApiCall], ...] = (
    (("jobs",), "jobs", [], _list_jobs),
    (("jobs", PARAM, "timeline"), "timeline", [], _timeline),
    (("jobs", PARAM, "events"), "events", [], _events),
    (("jobs", PARAM, "stats"), "stats", {}, _job_stats),
    (("agents", PARAM, "tools"), "tools", [], _agent_tools),
    (("stats",), "stats", {}, _overall_stats),
)
CURSOR_KEYS = frozenset(("events", "tools"))


def _match_route(segments: Segments) -> Optional[Tuple[Tuple[Any, ...], List[str]]]:
    """Find the API route of ``segments`` and the values of its path parameters."""
    for route in API_ROUTES:
        template = route[0]
        if len(template) != len(segments):
            continue
        if all(want is PARAM or want == got for want, got in zip(template, segments)):
            return route, [got for want, got in zip(template, segments) if want is PARAM]
    return None


def parse_cursor(query: str) -> Optional[int]:
    """Return the ``after`` cursor of a query string (0 when absent); ``None`` when invalid."""
    values = parse_qs(query, keep_blank_values=True).get(CURSOR_PARAM, [DEFAULT_CURSOR])
    if not CURSOR_PATTERN.fullmatch(values[0]):
        return None
    return int(values[0])


def api_response(db_path: str, segments: Segments, query: str) -> Tuple[int, Row]:
    """Answer an ``/api/...`` request.

    Args:
        db_path: Path of the ``traces.db`` to query.
        segments: Decoded path segments after ``api``.
        query: Raw query string.

    Returns:
        ``(status, payload)``. The payload always has ``traces`` (``False`` when there is no
        database, in which case the data is empty) and the data under its own key.
    """
    matched = _match_route(segments)
    if matched is None:
        return STATUS_NOT_FOUND, {"error": NOT_FOUND_MESSAGE}
    (_, key, empty, call), params = matched
    after = parse_cursor(query)
    if after is None and key in CURSOR_KEYS:
        return STATUS_BAD_REQUEST, {"error": INVALID_CURSOR_MESSAGE}
    conn = open_database(db_path)
    if conn is None:
        return STATUS_OK, {"traces": False, key: empty}
    try:
        return STATUS_OK, {"traces": True, key: call(conn, params, after or 0)}
    finally:
        conn.close()


def encode_json(payload: Row) -> bytes:
    """Serialize a payload as UTF-8 JSON."""
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


class TraceRequestHandler(BaseHTTPRequestHandler):
    """Handler that serves the whitelist and the API; any other method is refused."""

    server_version = "HarnessBoard"

    def log_message(self, format: str, *args: Any) -> None:
        """Keep the console quiet: the process runs in the background of a session."""

    def _send(self, status: int, content_type: str, body: bytes, extra: Sequence[Tuple[str, str]] = ()) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in tuple(SECURITY_HEADERS) + tuple(extra):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: Row, extra: Sequence[Tuple[str, str]] = ()) -> None:
        self._send(status, JSON_TYPE, encode_json(payload), extra)

    def _host_is_valid(self) -> bool:
        """Answer 403 and return ``False`` when the ``Host`` header is not loopback."""
        if host_allowed(self.headers.get("Host"), self.server.server_address[1]):
            return True
        self._send_json(STATUS_FORBIDDEN, {"error": FORBIDDEN_HOST_MESSAGE})
        return False

    def _reject_method(self) -> None:
        if self._host_is_valid():
            self._send_json(
                STATUS_METHOD_NOT_ALLOWED, {"error": METHOD_NOT_ALLOWED_MESSAGE}, (("Allow", ALLOWED_METHOD),)
            )

    do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_TRACE = do_CONNECT = _reject_method

    def do_GET(self) -> None:
        """Serve one ``GET``: ``Host`` check, then the API or a whitelisted file."""
        if not self._host_is_valid():
            return
        target = urlsplit(self.path)
        segments = request_segments(target.path)
        if segments and segments[0] == API_SEGMENT:
            self._serve_api(segments[1:], target.query)
        else:
            self._serve_file(target.path)

    def _serve_api(self, segments: Segments, query: str) -> None:
        try:
            status, payload = api_response(self.server.db_path, segments, query)
            if self.server.live and segments == [API_JOBS_SEGMENT]:
                payload[LIVE_KEY] = True
            body = encode_json(payload)
        except Exception:
            status = STATUS_SERVER_ERROR
            body = encode_json({"error": INTERNAL_ERROR_MESSAGE})
        self._send(status, JSON_TYPE, body)

    def _serve_file(self, path: str) -> None:
        file_path = resolve_static(path, self.server.harness_dir, self.server.web_dir)
        body = None
        if file_path is not None:
            try:
                with open(file_path, "rb") as handle:
                    body = handle.read()
            except OSError:
                body = None
        if body is None:
            self._send_json(STATUS_NOT_FOUND, {"error": NOT_FOUND_MESSAGE})
            return
        content_type = CONTENT_TYPES.get(os.path.splitext(file_path)[1], DEFAULT_CONTENT_TYPE)
        self._send(STATUS_OK, content_type, body)


def create_server(
    root: Optional[str],
    port: int,
    web_dir: Optional[str] = None,
    bind: str = DEFAULT_BIND,
    traces: Optional[str] = None,
) -> ThreadingHTTPServer:
    """Create the server (not started), bound to loopback unless ``bind`` says otherwise.

    Args:
        root: Project root; the database and the board live in its ``.harness`` folder. Ignored
            (may be ``None``) when ``traces`` is given.
        port: Port to listen on (``0`` picks a free one).
        web_dir: Folder with the plugin web files; the folder of this module by default.
        bind: ``loopback`` (``127.0.0.1``) or ``all`` (``0.0.0.0``); never a free address.
        traces: A rescued ``traces.db`` to serve alone, read-only, with no board and no verdicts.

    Returns:
        The server with ``db_path``, ``harness_dir`` (``None`` with ``traces``) and ``web_dir``
        attached for the handler.

    Raises:
        ValueError: If ``bind`` is not one of the two modes, ``traces`` is combined with
            ``bind="all"`` or ``traces`` is not a regular file named ``traces.db``.
        OSError: If the port cannot be bound.
    """
    if bind not in BIND_ADDRESSES:
        raise ValueError(UNKNOWN_BIND_MESSAGE.format(modes=", ".join(BIND_ADDRESSES), value=bind))
    if traces is not None and bind == BIND_ALL:
        raise ValueError(TRACES_WITH_BIND_ALL_MESSAGE)
    db_path = traces_db_path(root) if traces is None else check_traces_file(traces)
    server = ThreadingHTTPServer((BIND_ADDRESSES[bind], port), TraceRequestHandler)
    server.db_path = db_path
    server.harness_dir = None if traces is not None else os.path.join(root, traces_store.HARNESS_DIR_NAME)
    server.web_dir = web_dir or BOARD_DIR
    server.live = bind == BIND_ALL
    return server


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Start the server and block until interrupted.

    Returns:
        0 on a clean stop, 2 when the port cannot be bound.
    """
    parser = argparse.ArgumentParser(description="Local read-only server of the harness board.")
    parser.add_argument("--root", default=None, help="Project root (default: the current folder).")
    parser.add_argument("--traces", default=None, help="Serve only this rescued traces.db (host only; not with --root).")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--bind",
        choices=tuple(BIND_ADDRESSES),
        default=DEFAULT_BIND,
        help="Listen on loopback only (default) or on every interface (sandbox container only).",
    )
    args = parser.parse_args(argv)
    if args.traces is not None and args.root is not None:
        print(TRACES_WITH_ROOT_MESSAGE, file=sys.stderr)
        return EXIT_BIND_ERROR
    try:
        server = create_server(
            os.path.abspath(args.root or os.getcwd()), args.port, bind=args.bind, traces=args.traces
        )
    except ValueError as error:
        print(error, file=sys.stderr)
        return EXIT_BIND_ERROR
    except OSError as error:
        print(
            BIND_ERROR_MESSAGE.format(address=BIND_ADDRESSES[args.bind], port=args.port, detail=error),
            file=sys.stderr,
        )
        return EXIT_BIND_ERROR
    if args.bind == BIND_ALL:
        print(BIND_ALL_WARNING, file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
