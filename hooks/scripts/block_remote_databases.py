#!/usr/bin/env python3
"""PreToolUse hook that blocks access to databases other than local SQLite.

Covers shell database clients, connection URIs in commands and MCP tools that
expose database engines. SQLite is allowed because it is a local file without
user or password. Exits with code 2 (block) and a message on stderr when the
call is not allowed; exits with code 0 otherwise.
"""

import json
import re
import shlex
import sys
from typing import Any, Dict, Tuple

BLOCK_EXIT_CODE = 2
ALLOW_EXIT_CODE = 0

DATABASE_CLIENTS = [
    "psql",
    "pg_dump",
    "pg_dumpall",
    "pg_restore",
    "mysql",
    "mysqldump",
    "mysqlsh",
    "mariadb",
    "mariadb-dump",
    "mongo",
    "mongosh",
    "mongodump",
    "mongorestore",
    "mongoexport",
    "mongoimport",
    "sqlcmd",
    "bcp",
    "sqlplus",
    "rman",
    "redis-cli",
    "cqlsh",
    "clickhouse-client",
    "influx",
    "cockroach",
    "usql",
    "bq",
    "snowsql",
    "dynamodb",
]

REMOTE_CONNECTION_PATTERNS = [
    r"\b(postgres|postgresql|mysql|mariadb|mongodb(\+srv)?|redis|rediss|"
    r"sqlserver|mssql|oracle|cockroachdb|clickhouse|cassandra)://",
    r"\bjdbc:(?!sqlite:)",
    r"\b(Server|Data Source|Host)\s*=\s*[^;]+;.*\b(User Id|Uid|Password|Pwd)\s*=",
    r"\baws\s+(dynamodb|rds|rds-data|redshift|redshift-data)\b",
    r"\bgcloud\s+(sql|spanner|bigtable|firestore)\b",
    r"\baz\s+(sql|cosmosdb|postgres|mysql)\b",
]

DATABASE_TOOL_KEYWORDS = [
    "postgres",
    "mysql",
    "mariadb",
    "mongo",
    "mssql",
    "sqlserver",
    "oracle",
    "redis",
    "bigquery",
    "snowflake",
    "dynamodb",
    "cosmos",
    "supabase",
    "firestore",
    "cassandra",
    "clickhouse",
    "database",
]

ALLOWED_TOOL_KEYWORDS = ["sqlite"]

MCP_TOOL_PREFIX = "mcp__"

COMMAND_WRAPPERS = ["exec", "time", "nohup", "command", "env"]

COMMAND_LAUNCHERS = [
    "sudo",
    "xargs",
    "watch",
    "docker",
    "docker-compose",
    "podman",
    "kubectl",
    "oc",
    "ssh",
]

SEGMENT_SEPARATORS = re.compile(r"\|\||&&|[;|&\n`]|\$\(")
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
COMPILED_CONNECTION_PATTERNS = [
    re.compile(pattern, re.IGNORECASE) for pattern in REMOTE_CONNECTION_PATTERNS
]

BLOCKED_CLIENT_MESSAGE = (
    "Bloqueado por el harness: el cliente de base de datos '{client}' no está "
    "permitido. Los agentes solo pueden usar bases locales sin credenciales "
    "(SQLite). Si necesitas datos, pide al usuario una muestra o un esquema."
)
BLOCKED_CONNECTION_MESSAGE = (
    "Bloqueado por el harness: el comando intenta conectarse a una base de datos "
    "con credenciales o remota. Solo se permite SQLite local."
)
BLOCKED_TOOL_MESSAGE = (
    "Bloqueado por el harness: la herramienta '{tool}' accede a un motor de base "
    "de datos. Solo se permite SQLite local."
)
HOOK_ERROR_MESSAGE = (
    "Bloqueado por el harness: el hook de seguridad no pudo evaluar la llamada "
    "(entrada inválida o error interno), así que se bloquea por precaución. "
    "Reintente la acción; si el problema persiste, avise al usuario."
)
INVALID_PAYLOAD_MESSAGE = "Hook payload must be a JSON object"
INVALID_TOOL_INPUT_MESSAGE = "tool_input must be a JSON object"
INVALID_TOOL_NAME_MESSAGE = "tool_name must be a string"


def program_name(token):
    """Return the executable name of a token, without its directory."""
    return token.strip("()'\"").split("/")[-1]


def segment_tokens(segment):
    """Split a command segment into tokens, tolerating unbalanced quotes."""
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


def find_client_in_segment(tokens):
    """Return the blocked client executed by one command segment, if any.

    Only the program in command position is checked, so arguments such as
    `grep -r mysql src/` are allowed. Launchers (sudo, containers, remote
    shells) are inspected entirely because the client runs as one of their
    arguments.
    """
    remaining = [token for token in tokens if token]
    while remaining and (
        ENV_ASSIGNMENT.match(remaining[0])
        or program_name(remaining[0]) in COMMAND_WRAPPERS
    ):
        remaining = remaining[1:]
    if not remaining:
        return None

    program = program_name(remaining[0])
    if program in DATABASE_CLIENTS:
        return program
    if program in COMMAND_LAUNCHERS:
        for token in remaining[1:]:
            if program_name(token) in DATABASE_CLIENTS:
                return program_name(token)
    return None


def find_database_client(command):
    """Return the name of a blocked database client used in the command, if any."""
    for segment in SEGMENT_SEPARATORS.split(command):
        client = find_client_in_segment(segment_tokens(segment))
        if client:
            return client
    return None


def uses_remote_connection(command):
    """Return True when the command contains a non-SQLite connection string."""
    return any(pattern.search(command) for pattern in COMPILED_CONNECTION_PATTERNS)


def is_database_tool(tool_name):
    """Return True when an MCP tool name points to a non-SQLite database."""
    normalized = tool_name.lower()
    if not normalized.startswith(MCP_TOOL_PREFIX):
        return False
    if any(keyword in normalized for keyword in ALLOWED_TOOL_KEYWORDS):
        return False
    return any(keyword in normalized for keyword in DATABASE_TOOL_KEYWORDS)


def block(message):
    """Print the reason for Claude and stop the tool call."""
    print(message, file=sys.stderr)
    sys.exit(BLOCK_EXIT_CODE)


def read_call() -> Tuple[str, Dict[str, Any]]:
    """Read the hook payload from stdin and return the tool name and input.

    Returns:
        The tool name and the ``tool_input`` dictionary; absent or null values
        count as an empty name and an empty input.

    Raises:
        ValueError: If the payload or ``tool_input`` is not a JSON object, or
            ``tool_name`` is not text.
    """
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        raise ValueError(INVALID_PAYLOAD_MESSAGE)
    tool_name = payload.get("tool_name")
    if tool_name is None:
        tool_name = ""
    if not isinstance(tool_name, str):
        raise ValueError(INVALID_TOOL_NAME_MESSAGE)
    tool_input = payload.get("tool_input")
    if tool_input is None:
        tool_input = {}
    if not isinstance(tool_input, dict):
        raise ValueError(INVALID_TOOL_INPUT_MESSAGE)
    return tool_name, tool_input


def evaluate_call() -> None:
    """Inspect the tool call and block it if it reaches a non-local database."""
    tool_name, tool_input = read_call()

    if is_database_tool(tool_name):
        block(BLOCKED_TOOL_MESSAGE.format(tool=tool_name))

    command = tool_input.get("command")
    if isinstance(command, str):
        client = find_database_client(command)
        if client:
            block(BLOCKED_CLIENT_MESSAGE.format(client=client))
        if uses_remote_connection(command):
            block(BLOCKED_CONNECTION_MESSAGE)

    sys.exit(ALLOW_EXIT_CODE)


def main() -> None:
    """Run the evaluation and fail closed: any internal error blocks the call.

    ``SystemExit`` is not an ``Exception``, so the block and allow exits of
    ``evaluate_call`` pass through untouched.
    """
    try:
        evaluate_call()
    except Exception:
        block(HOOK_ERROR_MESSAGE)


if __name__ == "__main__":
    main()
