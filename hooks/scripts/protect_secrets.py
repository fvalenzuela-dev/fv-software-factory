#!/usr/bin/env python3
"""PreToolUse hook that blocks tool calls that may expose secrets.

Blocks calls touching files that may contain secrets, commands that dump the
environment, and commands that read sensitive variables by name (tokens and API
keys) or inspect containers.

Reads the hook payload from stdin. Exits with code 2 (block) and a message on
stderr when the call is blocked; exits with code 0 otherwise.
"""

import json
import re
import sys
from typing import Any, Dict

BLOCK_EXIT_CODE = 2
ALLOW_EXIT_CODE = 0

ALLOWED_TEMPLATE_PATTERN = re.compile(
    r"^\.env\.(example|sample|template|dist)$", re.IGNORECASE
)

SECRET_FILE_NAME_PATTERNS = [
    r"^\.env$",
    r"^\.env\..+$",
    r"^.+\.env$",
    r"^web(\..+)?\.config$",
    r"^app\.config$",
    r"^connectionstrings(\..+)?\.config$",
    r"^appsettings(\..+)?\.json$",
    r"^local\.settings\.json$",
    r"^secrets?(\..+)?\.(json|ya?ml|toml|xml|ini)$",
    r"^credentials(\..+)?$",
    r"^application(-.+)?\.(properties|ya?ml)$",
    r"^bootstrap(-.+)?\.(properties|ya?ml)$",
    r"^database\.ya?ml$",
    r"^wp-config\.php$",
    r"^\.npmrc$",
    r"^\.yarnrc(\.yml)?$",
    r"^\.pypirc$",
    r"^\.netrc$",
    r"^\.pgpass$",
    r"^\.my\.cnf$",
    r"^\.htpasswd$",
    r"^\.git-credentials$",
    r"^id_(rsa|dsa|ecdsa|ed25519)$",
    r"^kubeconfig$",
    r"^.*service[-_]?account.*\.json$",
    r"^.*firebase-adminsdk.*\.json$",
    r"^.+\.(pem|key|p12|pfx|jks|keystore|ppk|kdbx|asc|gpg)$",
    r"^.+\.tfvars(\.json)?$",
    r"^.+\.tfstate(\.backup)?$",
]

SECRET_PATH_PATTERNS = [
    r"(^|/)\.ssh/",
    r"(^|/)\.gnupg/",
    r"(^|/)\.aws/(credentials|config)$",
    r"(^|/)\.azure/",
    r"(^|/)\.config/gcloud/",
    r"(^|/)\.kube/config$",
    r"(^|/)\.docker/config\.json$",
    r"(^|/)secrets?/",
]

ENVIRONMENT_DUMP_PATTERNS = [
    r"(^|[\s;&|(])printenv\b",
    r"(^|[;&|(]\s*|^\s*)env\s*($|[;&|)>])",
    r"(^|[;&|(]\s*|^\s*)export\s+-p\b",
]

SENSITIVE_VARIABLE_NAMES = [
    "CLAUDE_CODE_OAUTH_TOKEN",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "ANTHROPIC_API_KEY",
    "FABRICA_CLAUDE_TOKEN",
    "FABRICA_GH_TOKEN",
]
SENSITIVE_NAMES_GROUP = "(?:" + "|".join(SENSITIVE_VARIABLE_NAMES) + ")"

SENSITIVE_VARIABLE_PATTERNS = [
    r"\$\{?[!#]?" + SENSITIVE_NAMES_GROUP + r"\b",
    r"(^|[\s;&|(])printenv\s+(\S+\s+)*" + SENSITIVE_NAMES_GROUP + r"\b",
    r"\b(environ|getenv|process\.env)\b.*\b" + SENSITIVE_NAMES_GROUP + r"\b",
    r"/proc/[^\s]*/environ\b",
    r"(^|[\s;&|(])docker\s+(container\s+)?inspect\b",
]

PATH_INPUT_KEYS = ["file_path", "notebook_path", "path", "pattern", "glob"]

TOKEN_SEPARATORS = re.compile(r"[\s'\"<>|;&()=`,]+")

GLOB_CHARACTERS = re.compile(r"[*?\[\]{}]")
GLOB_SAMPLE_CHARACTER = "x"

COMPILED_FILE_NAME_PATTERNS = [
    re.compile(pattern, re.IGNORECASE) for pattern in SECRET_FILE_NAME_PATTERNS
]
COMPILED_PATH_PATTERNS = [
    re.compile(pattern, re.IGNORECASE) for pattern in SECRET_PATH_PATTERNS
]
COMPILED_ENVIRONMENT_DUMP_PATTERNS = [
    re.compile(pattern) for pattern in ENVIRONMENT_DUMP_PATTERNS
]
COMPILED_SENSITIVE_VARIABLE_PATTERNS = [
    re.compile(pattern) for pattern in SENSITIVE_VARIABLE_PATTERNS
]

BLOCKED_FILE_MESSAGE = (
    "Bloqueado por el harness: '{target}' puede contener secretos "
    "(credenciales, claves o cadenas de conexión). Los agentes no pueden leer, "
    "buscar, modificar ni ejecutar comandos sobre estos archivos. Si necesitas "
    "conocer su estructura, pide al usuario una versión de ejemplo sin valores "
    "reales (por ejemplo .env.example)."
)
BLOCKED_ENVIRONMENT_MESSAGE = (
    "Bloqueado por el harness: volcar las variables de entorno puede exponer "
    "secretos. Si necesitas una variable concreta, pide al usuario que confirme "
    "su nombre (no su valor)."
)
BLOCKED_SENSITIVE_VARIABLE_MESSAGE = (
    "Bloqueado por el harness: el comando lee variables sensibles por nombre "
    "(tokens y claves de API), el entorno de un proceso o la configuración de un "
    "contenedor con docker inspect. Para pasar una variable a un contenedor use "
    "solo su nombre (docker run -e NOMBRE o docker exec -e NOMBRE), sin expandir "
    "su valor."
)
HOOK_ERROR_MESSAGE = (
    "Bloqueado por el harness: el hook de seguridad no pudo evaluar la llamada "
    "(entrada inválida o error interno), así que se bloquea por precaución. "
    "Reintente la acción; si el problema persiste, avise al usuario."
)
INVALID_PAYLOAD_MESSAGE = "Hook payload must be a JSON object"
INVALID_TOOL_INPUT_MESSAGE = "tool_input must be a JSON object"


def expand_glob_variants(path):
    """Return concrete path variants of a glob so wildcards cannot hide a secret.

    Wildcards are both removed (".env*" -> ".env") and replaced by a sample
    character ("*.pem" -> "x.pem") to cover patterns on either side of a name.
    """
    if not GLOB_CHARACTERS.search(path):
        return [path]
    stripped = GLOB_CHARACTERS.sub("", path)
    sampled = GLOB_CHARACTERS.sub(GLOB_SAMPLE_CHARACTER, path)
    return [stripped, sampled]


def is_concrete_secret_path(normalized):
    """Return True when a path without wildcards points to a protected file."""
    file_name = normalized.rstrip("/").split("/")[-1]
    if not file_name:
        return False
    if ALLOWED_TEMPLATE_PATTERN.match(file_name):
        return False
    if any(pattern.match(file_name) for pattern in COMPILED_FILE_NAME_PATTERNS):
        return True
    return any(pattern.search(normalized) for pattern in COMPILED_PATH_PATTERNS)


def is_secret_path(candidate):
    """Return True when the given path or glob points to a protected file."""
    normalized = candidate.strip().replace("\\", "/")
    if not normalized:
        return False
    return any(
        is_concrete_secret_path(variant)
        for variant in expand_glob_variants(normalized)
    )


def find_secret_in_command(command):
    """Return the first protected path referenced in a shell command, if any."""
    for token in TOKEN_SEPARATORS.split(command):
        if is_secret_path(token):
            return token
    return None


def dumps_environment(command):
    """Return True when the command prints the whole environment."""
    return any(
        pattern.search(command) for pattern in COMPILED_ENVIRONMENT_DUMP_PATTERNS
    )


def reads_sensitive_variable(command: str) -> bool:
    """Return True when the command reads a sensitive variable or container config.

    Covers shell expansions, ``printenv NAME``, ``os.environ``/``getenv`` lookups,
    ``/proc/<pid>/environ`` and ``docker inspect``. Passing a variable by name
    (``docker run -e NAME``) is not a read and stays allowed.

    Args:
        command: Shell command text received by the hook.

    Returns:
        True when any sensitive-variable pattern matches the command.
    """
    return any(
        pattern.search(command) for pattern in COMPILED_SENSITIVE_VARIABLE_PATTERNS
    )


def block(message):
    """Print the reason for Claude and stop the tool call."""
    print(message, file=sys.stderr)
    sys.exit(BLOCK_EXIT_CODE)


def read_tool_input() -> Dict[str, Any]:
    """Read the hook payload from stdin and return its ``tool_input`` object.

    Returns:
        The ``tool_input`` dictionary; an absent or null value counts as empty.

    Raises:
        ValueError: If the payload or ``tool_input`` is not a JSON object.
    """
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        raise ValueError(INVALID_PAYLOAD_MESSAGE)
    tool_input = payload.get("tool_input")
    if tool_input is None:
        return {}
    if not isinstance(tool_input, dict):
        raise ValueError(INVALID_TOOL_INPUT_MESSAGE)
    return tool_input


def evaluate_call() -> None:
    """Inspect the tool call and block it if it touches secrets."""
    tool_input = read_tool_input()

    for key in PATH_INPUT_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and is_secret_path(value):
            block(BLOCKED_FILE_MESSAGE.format(target=value))

    command = tool_input.get("command")
    if isinstance(command, str):
        secret_target = find_secret_in_command(command)
        if secret_target:
            block(BLOCKED_FILE_MESSAGE.format(target=secret_target))
        if dumps_environment(command):
            block(BLOCKED_ENVIRONMENT_MESSAGE)
        if reads_sensitive_variable(command):
            block(BLOCKED_SENSITIVE_VARIABLE_MESSAGE)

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
