#!/usr/bin/env python3
"""A scripted ``claude -p``: what the end-to-end tests put first in ``PATH`` instead of the real one.

It reads the options and the brief the coordinator sends (the brief goes through stdin), acts as the agent
that ``--agent fabrica:<name>`` names and prints the JSON that ``claude -p --output-format json`` prints:

* ``explorer``: a valid report.
* ``planner``: a valid plan written in the ``Ruta del plan`` of the brief; it answers that path.
* ``implementer``: a red commit with a test and a green commit with a module, with the scope of the brief
  and the ``revisión <k>:`` mark of a correction round.
* ``reviewer`` and ``test-reviewer``: the verdict block the script gives them.
* any other agent: a JSON with ``is_error`` true, so the failure is visible and nothing hangs.

The script is a JSON file named by ``FAKE_CLAUDE_SCRIPT``: ``log`` (the file where every call is recorded)
and ``verdicts`` (the result each reviewer gives). Nothing here touches the network.
"""

import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
SCRIPT_ENV = "FAKE_CLAUDE_SCRIPT"
PLUGIN_PREFIX = "fabrica:"
EXPLORER_REPORT = HERE / "fixtures" / "explorer" / "full.md"
PLAN_TEMPLATE = HERE / "fixtures" / "plan_valid.json"
VALUE_OPTIONS = (
    "--agent", "--plugin-dir", "--permission-mode", "--output-format", "--max-budget-usd",
    "--json-schema", "--resume", "--session-id",
)
FACT_FORMAT = r"^- {key}: (.+)$"
FACT_PLAN_PATH = "Ruta del plan"
FACT_SCOPE = "Ámbito de commits"
FACT_ROUND = "Ronda de corrección"
RED_SCOPE_PATTERN = re.compile(r"test(\([^)]*\)): 🔴")
GREETING_MODULE = "greeting{suffix}.py"
GREETING_TEST = "tests/test_greeting{suffix}.py"
ROUND_SUFFIX = "_r{k}"
ROUND_MARK = "revisión {k}: "
TEST_CONTENT = (
    "import greeting{suffix}\n\n\ndef test_greet_says_hello():\n    assert greeting{suffix}.greet() == \"hello\"\n"
)
MODULE_CONTENT = "def greet():\n    return \"hello\"\n"
RED_MESSAGE = "test{scope}: 🔴 {mark}the greeting says hello"
GREEN_MESSAGE = "feat{scope}: 🟢 {mark}add the greeting"
APPROVED = "APROBADA"
VERDICT_FORMAT = "## Veredicto\n- Resultado: {result}\n- Confianza: 0.9\n- Revisor: {reviewer}\n"
BLOCKING_FORMAT = "\n## Observaciones\n- [bloqueante] The scripted reviewer rejects this work.\n"
REJECTED = "RECHAZADA"
UNKNOWN_AGENT_MESSAGE = "The scripted claude does not know the agent {agent}."
MODEL = "claude-opus-5-5"
COST_USD = 0.01
CONTEXT_WINDOW = 200_000
TOKENS = 100
PLAN_FILES = ("tests/test_greeting.py", "greeting.py")
PLAN_CHANGE = "Scripted change."


def parse_args(argv: List[str]) -> Dict[str, Optional[str]]:
    """Return the values of the options the coordinator passes (``None`` when an option is absent)."""
    values: Dict[str, Optional[str]] = {option: None for option in VALUE_OPTIONS}
    index = 0
    while index < len(argv):
        if argv[index] in VALUE_OPTIONS and index + 1 < len(argv):
            values[argv[index]] = argv[index + 1]
            index += 2
        else:
            index += 1
    return values


def fact(brief: str, key: str) -> Optional[str]:
    """Return the value of the ``- <key>: <value>`` line of a brief, or ``None``."""
    match = re.search(FACT_FORMAT.format(key=re.escape(key)), brief, re.MULTILINE)
    return match.group(1).strip() if match else None


def git(*args: str) -> None:
    """Run git in the current folder and fail loudly (the repository is the one the agent works on)."""
    subprocess.run(["git", *args], check=True, capture_output=True, text=True)


def implement(brief: str) -> str:
    """Make the red and the green commit of the round the brief asks for and return a short report."""
    round_text = fact(brief, FACT_ROUND)
    k = int(round_text) if round_text else 0
    scope = fact(brief, FACT_SCOPE)
    if scope is None:
        match = RED_SCOPE_PATTERN.search(brief)
        scope = match.group(1) if match else ""
    suffix = ROUND_SUFFIX.format(k=k) if k else ""
    mark = ROUND_MARK.format(k=k) if k else ""
    test_path = GREETING_TEST.format(suffix=suffix)
    module_path = GREETING_MODULE.format(suffix=suffix)
    Path(test_path).parent.mkdir(exist_ok=True)
    Path(test_path).write_text(TEST_CONTENT.format(suffix=suffix), encoding="utf-8")
    git("add", test_path)
    git("commit", "-q", "-m", RED_MESSAGE.format(scope=scope, mark=mark))
    Path(module_path).write_text(MODULE_CONTENT, encoding="utf-8")
    git("add", module_path)
    git("commit", "-q", "-m", GREEN_MESSAGE.format(scope=scope, mark=mark))
    return f"Implemented round {k} with {test_path} and {module_path}."


def plan_text(brief: str) -> str:
    """Write the plan in the path of the brief, valid for the branch of the run, and return that path."""
    plan_path = fact(brief, FACT_PLAN_PATH)
    branch = fact(brief, "Rama")
    if plan_path is None or branch is None:
        raise ValueError("The planner brief has no plan path or branch.")
    plan = json.loads(PLAN_TEMPLATE.read_text(encoding="utf-8"))
    plan["id"] = branch.split("/", 1)[1]
    plan["branch"] = branch
    plan["stage"]["files"] = [{"path": path, "change": PLAN_CHANGE} for path in PLAN_FILES]
    Path(plan_path).parent.mkdir(parents=True, exist_ok=True)
    Path(plan_path).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan_path


def verdict_text(agent: str, script: Dict[str, Any]) -> str:
    """Return the verdict block that the script gives to the reviewer ``agent``."""
    result = script.get("verdicts", {}).get(agent, APPROVED)
    text = VERDICT_FORMAT.format(result=result, reviewer=agent)
    return text + BLOCKING_FORMAT if result == REJECTED else text


def answer_of(agent: str, brief: str, script: Dict[str, Any]) -> Optional[str]:
    """Return the text of what ``agent`` does with ``brief``, or ``None`` for an agent it does not know."""
    if agent == "explorer":
        return EXPLORER_REPORT.read_text(encoding="utf-8")
    if agent == "planner":
        return plan_text(brief)
    if agent == "implementer":
        return implement(brief)
    if agent in ("reviewer", "test-reviewer"):
        return verdict_text(agent, script)
    return None


def record_call(script: Dict[str, Any], agent: str, resumed: bool) -> None:
    """Append one line to the log of the script: which agent was called and whether it was resumed."""
    with open(script["log"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"agent": agent, "resume": resumed}) + "\n")


def output_json(session_id: str, text: str, is_error: bool) -> str:
    """Return the JSON of ``claude -p --output-format json`` with a small cost of a known model."""
    usage = {
        "inputTokens": TOKENS, "outputTokens": TOKENS, "cacheReadInputTokens": 0,
        "cacheCreationInputTokens": 0, "costUSD": COST_USD, "contextWindow": CONTEXT_WINDOW,
    }
    return json.dumps({
        "type": "result",
        "subtype": "error_during_execution" if is_error else "success",
        "is_error": is_error,
        "result": text,
        "session_id": session_id,
        "total_cost_usd": COST_USD,
        "usage": {"input_tokens": TOKENS, "output_tokens": TOKENS},
        "modelUsage": {MODEL: usage},
    })


def main(argv: List[str], brief: str) -> int:
    """Act as the agent of ``--agent`` and print the JSON answer; return the exit code."""
    options = parse_args(argv)
    agent = (options["--agent"] or "").replace(PLUGIN_PREFIX, "", 1)
    session_id = options["--resume"] or options["--session-id"] or str(uuid.uuid4())
    script_path = os.environ.get(SCRIPT_ENV)
    script = json.loads(Path(script_path).read_text(encoding="utf-8")) if script_path else {"log": os.devnull}
    text = answer_of(agent, brief, script)
    if text is None:
        print(output_json(session_id, UNKNOWN_AGENT_MESSAGE.format(agent=options["--agent"]), True))
        return 1
    record_call(script, agent, options["--resume"] is not None)
    print(output_json(session_id, text, False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.read()))
