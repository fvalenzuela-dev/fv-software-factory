"""Unit tests for ``coordinator/board_client.py`` with a fake process runner (no ``board.py`` runs)."""

import json
import os
import sys
from typing import Any, Dict, List

import pytest

import board
import board_client
import process_runner
from process_runner import ProcessOutcome

REPOSITORY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOARD_SCRIPT = os.path.join(REPOSITORY_ROOT, "board", "board.py")
ROOT = "/work/repo"
JOB = "demo"
USAGE_ERROR_CODE = 2
UNEXPECTED_ERROR_CODE = 1
SIGNAL_CODE = -9
BOARD_TIMEOUT_S = 120
REDACTED = "[REDACTADO]"
UNKNOWN_JOB_STDERR = "No existe el trabajo 'x' en /work/repo/.harness/board.json\n"
UNREADABLE = "salida ilegible"


def outcome(stdout="", stderr="", returncode=0, timed_out=False):
    return ProcessOutcome(
        returncode=returncode, stdout=stdout, stderr=stderr, pid=1, timed_out=timed_out
    )


class FakeRunner:
    """Runner double: records every call and returns the queued outcome."""

    def __init__(self, result=None, error=None):
        self.result = outcome() if result is None else result
        self.error = error
        self.calls: List[Dict[str, Any]] = []

    def __call__(self, args, **kwargs):
        self.calls.append({"args": list(args), **kwargs})
        if self.error is not None:
            raise self.error
        return self.result


def client_with(result=None, error=None, **kwargs):
    runner = FakeRunner(result, error)
    return board_client.BoardClient(ROOT, runner=runner, **kwargs), runner


def json_out(payload):
    return json.dumps(payload) + "\n"


def test_job_start_builds_the_command_with_isolated_python_and_equals_options():
    client, runner = client_with(python="/usr/bin/py")

    client.job_start(JOB, "Demo", "completo", "feature/demo", plan="plan.json", stages=["1|First", "2|Second"])

    call = runner.calls[0]
    assert call["args"] == [
        "/usr/bin/py", "-I", BOARD_SCRIPT, "--root=" + ROOT, "job-start", "--id=demo",
        "--title=Demo", "--path=completo", "--branch=feature/demo", "--plan=plan.json",
        "--stage=1|First", "--stage=2|Second",
    ]
    assert call["cwd"] == ROOT
    assert call["stdin"] is None
    assert call["timeout_s"] == BOARD_TIMEOUT_S


def test_job_start_without_plan_or_stages_adds_neither_option():
    client, runner = client_with()

    client.job_start(JOB, "Demo", "directo", "feature/demo")

    args = runner.calls[0]["args"]
    assert not any(arg.startswith(("--plan", "--stage")) for arg in args)


def test_default_python_is_the_running_interpreter():
    client, runner = client_with()

    client.close(JOB, "approved")

    assert runner.calls[0]["args"][0] == sys.executable


def test_empty_interpreter_falls_back_to_python3(monkeypatch):
    monkeypatch.setattr(sys, "executable", "")
    client, runner = client_with()

    client.close(JOB, "approved")

    assert runner.calls[0]["args"][0] == "python3"


def test_timeout_is_configurable():
    client, runner = client_with(timeout_s=5)

    client.close(JOB, "approved")

    assert runner.calls[0]["timeout_s"] == 5


def test_values_that_look_like_options_travel_glued_to_their_option():
    client, runner = client_with()

    client.job_start("-x", "--root /etc", "directo", "feature/x")

    args = runner.calls[0]["args"]
    assert "--id=-x" in args
    assert "--title=--root /etc" in args
    assert args.count("--root=" + ROOT) == 1


def test_stage_set_close_and_review_start_options():
    client, runner = client_with()

    client.stage_set(JOB, 2, "reviewing")
    client.close(JOB, "stopped")
    client.review_start(JOB, 3, "abc123", ["reviewer", "test-reviewer"], stage=1)
    client.review_start(JOB, 1, "abc123", ["reviewer"])

    tails = [call["args"][4:] for call in runner.calls]
    assert tails[0] == ["stage-set", "--id=demo", "--stage=2", "--status=reviewing"]
    assert tails[1] == ["close", "--id=demo", "--result=stopped"]
    assert tails[2] == [
        "review-start", "--id=demo", "--iteration=3", "--base-sha=abc123",
        "--reviewer=reviewer", "--reviewer=test-reviewer", "--stage=1",
    ]
    assert tails[3] == ["review-start", "--id=demo", "--iteration=1", "--base-sha=abc123", "--reviewer=reviewer"]


def test_verdict_passes_the_confidence_text_as_python_prints_it():
    client, runner = client_with()

    client.verdict(JOB, "reviewer", "APROBADA", 0.7, "/tmp/v.md", "abc", stage=1)
    client.verdict(JOB, "reviewer", "APROBADA", 1e-07, "/tmp/v.md", "abc")

    first, second = (call["args"][4:] for call in runner.calls)
    assert first == [
        "verdict", "--id=demo", "--reviewer=reviewer", "--result=APROBADA", "--confidence=0.7",
        "--file=/tmp/v.md", "--reviewed-sha=abc", "--stage=1",
    ]
    assert "--confidence=1e-07" in second
    assert not any(arg.startswith("--stage") for arg in second)


def test_other_subcommand_options():
    client, runner = client_with(result=outcome(json_out({"k": 1, "id": JOB})))

    client.next_k(JOB, stage=2)
    client.next_k(JOB)
    runner.result = outcome("/abs/path\n")
    client.plan_path("feature/x", "20261206")
    client.verdict_path(JOB, 2, "reviewer", stage=1)
    client.verdict_path(JOB, 2, "reviewer")

    tails = [call["args"][4:] for call in runner.calls]
    assert tails == [
        ["next-k", "--id=demo", "--stage=2"],
        ["next-k", "--id=demo"],
        ["plan-path", "--branch=feature/x", "--date=20261206"],
        ["verdict-path", "--id=demo", "--iteration=2", "--reviewer=reviewer", "--stage=1"],
        ["verdict-path", "--id=demo", "--iteration=2", "--reviewer=reviewer"],
    ]


def test_usage_error_carries_the_board_message_and_exit_code():
    client, _ = client_with(outcome(stderr=UNKNOWN_JOB_STDERR, returncode=USAGE_ERROR_CODE))

    with pytest.raises(board_client.BoardCallError) as caught:
        client.close("x", "approved")

    error = caught.value
    assert error.returncode == USAGE_ERROR_CODE
    assert error.subcommand == "close"
    assert error.timed_out is False
    assert "No existe el trabajo 'x'" in error.detail
    assert str(error) == "board.py close falló: " + error.detail


@pytest.mark.parametrize("code", [UNEXPECTED_ERROR_CODE, SIGNAL_CODE, process_runner.COMMAND_NOT_FOUND_CODE, 3])
def test_any_non_zero_exit_code_is_an_error(code):
    client, _ = client_with(outcome(stdout="{}", stderr="Traceback ...", returncode=code))

    with pytest.raises(board_client.BoardCallError) as caught:
        client.close(JOB, "approved")

    assert caught.value.returncode == code


def test_timeout_is_an_error_even_with_exit_code_zero():
    client, _ = client_with(outcome(timed_out=True))

    with pytest.raises(board_client.BoardCallError) as caught:
        client.close(JOB, "approved")

    assert caught.value.timed_out is True
    assert caught.value.detail != ""


def test_exit_zero_with_stderr_is_success_for_commands_without_output():
    client, _ = client_with(outcome(stderr="a warning"))

    assert client.job_start(JOB, "Demo", "directo", "feature/demo") is None


def test_error_detail_is_masked_and_trimmed():
    secret = "ghp_" + "a" * 36
    client, _ = client_with(outcome(stderr="password=hunter2 " + secret + "x" * 10_000, returncode=2))

    with pytest.raises(board_client.BoardCallError) as caught:
        client.close(JOB, "approved")

    detail = caught.value.detail
    assert "hunter2" not in detail and secret not in detail
    assert REDACTED in detail
    assert len(detail) <= 2000 + 40


def test_argument_with_nul_is_rejected_before_launching():
    client, runner = client_with()

    with pytest.raises(board_client.BoardCallError) as caught:
        client.job_start(JOB, "bad\0title", "directo", "feature/demo")

    assert runner.calls == []
    assert caught.value.returncode is None


def test_value_error_of_the_runner_becomes_a_board_error():
    client, _ = client_with(error=ValueError("cwd is not a directory"))

    with pytest.raises(board_client.BoardCallError) as caught:
        client.close(JOB, "approved")

    assert caught.value.returncode is None
    assert "cwd is not a directory" in caught.value.detail


def test_missing_root_is_a_board_error_with_the_real_runner(tmp_path):
    client = board_client.BoardClient(str(tmp_path / "missing"))

    with pytest.raises(board_client.BoardCallError):
        client.close(JOB, "approved")


@pytest.mark.parametrize("action", [board.ACTION_APPROVE, board.ACTION_RETURN, board.ACTION_REJECT])
def test_combine_returns_the_dictionary_for_each_known_action(action):
    payload = {"id": JOB, "action": action, "reasons": []}
    client, runner = client_with(outcome(json_out(payload)))

    assert client.combine(JOB) == payload
    assert runner.calls[0]["args"][4:] == ["combine", "--id=demo"]


@pytest.mark.parametrize("payload", [{"action": "approved"}, {}, {"action": None}, {"action": ["approve"]}])
def test_combine_rejects_an_unknown_missing_or_null_action(payload):
    client, _ = client_with(outcome(json_out(payload)))

    with pytest.raises(board_client.BoardCallError):
        client.combine(JOB)


def test_next_k_returns_the_dictionary_for_a_positive_integer():
    payload = {"id": JOB, "stage": None, "k": 2, "previous": 1}
    client, _ = client_with(outcome(json_out(payload)))

    assert client.next_k(JOB) == payload


@pytest.mark.parametrize("k", [0, -1, True, "2", 1.5, None])
def test_next_k_rejects_anything_but_an_integer_of_at_least_one(k):
    client, _ = client_with(outcome(json_out({"k": k})))

    with pytest.raises(board_client.BoardCallError):
        client.next_k(JOB)


def test_next_k_rejects_a_missing_k():
    client, _ = client_with(outcome(json_out({"id": JOB})))

    with pytest.raises(board_client.BoardCallError):
        client.next_k(JOB)


def test_diff_check_accepts_a_matching_mode_and_a_list_of_texts():
    payload = {"mode": "stage", "files": 1, "lines": 5, "exceeded": ["files"]}
    client, runner = client_with(outcome(json_out(payload)))

    assert client.diff_check("abc", "stage") == payload
    assert runner.calls[0]["args"][4:] == ["diff-check", "--base=abc", "--mode=stage"]


def test_diff_check_accepts_an_empty_exceeded_list():
    client, _ = client_with(outcome(json_out({"mode": "direct", "exceeded": []})))

    assert client.diff_check("abc", "direct")["exceeded"] == []


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "direct", "exceeded": []},
        {"mode": "stage"},
        {"mode": "stage", "exceeded": "files"},
        {"mode": "stage", "exceeded": ["files", 3]},
        {"mode": "stage", "exceeded": None},
    ],
)
def test_diff_check_rejects_a_mismatched_mode_or_a_bad_exceeded(payload):
    client, _ = client_with(outcome(json_out(payload)))

    with pytest.raises(board_client.BoardCallError):
        client.diff_check("abc", "stage")


@pytest.mark.parametrize(
    "stdout",
    ["", "   \n", "{broken", '{"k": NaN}', "[]\n", '{"k": 1}\n{"k": 2}\n', '"text"\n', "null\n"],
)
def test_unreadable_json_output_is_an_error(stdout):
    client, _ = client_with(outcome(stdout))

    with pytest.raises(board_client.BoardCallError) as caught:
        client.combine(JOB)

    assert UNREADABLE in caught.value.detail


def test_json_output_with_infinity_is_unreadable():
    client, _ = client_with(outcome('{"action": "approve", "x": Infinity}\n'))

    with pytest.raises(board_client.BoardCallError):
        client.combine(JOB)


def test_path_output_loses_only_the_trailing_newline():
    client, _ = client_with(outcome("/abs/plan.json\n"))

    assert client.plan_path("feature/x", "20261206") == "/abs/plan.json"
    assert client.verdict_path(JOB, 1, "reviewer") == "/abs/plan.json"


@pytest.mark.parametrize("stdout", ["relative/path\n", "", "\n", "/a\n/b\n", "/a\0b\n", "  \n"])
def test_a_path_output_must_be_one_absolute_line(stdout):
    client, _ = client_with(outcome(stdout))

    with pytest.raises(board_client.BoardCallError) as caught:
        client.plan_path("feature/x", "20261206")

    assert UNREADABLE in caught.value.detail


def test_commands_without_output_return_none_on_success():
    client, _ = client_with()

    assert client.stage_set(JOB, 1, "approved") is None
    assert client.close(JOB, "approved") is None
    assert client.review_start(JOB, 1, "abc", ["reviewer"]) is None
    assert client.verdict(JOB, "reviewer", "APROBADA", 0.9, "/f", "abc") is None


def detail_of(call):
    with pytest.raises(board_client.BoardCallError) as caught:
        call()
    return caught.value.detail


def test_the_spanish_reasons_a_person_reads_are_stable():
    timeout, _ = client_with(outcome(timed_out=True))
    silent, _ = client_with(outcome(returncode=UNEXPECTED_ERROR_CODE))
    nul, _ = client_with()
    not_started, _ = client_with(error=ValueError("boom"))
    lines, _ = client_with(outcome("a\nb\n"))
    broken, _ = client_with(outcome("{x"))
    not_object, _ = client_with(outcome("[1]\n"))
    not_path, _ = client_with(outcome("rel\n"))
    action, _ = client_with(outcome(json_out({"action": "x"})))
    k, _ = client_with(outcome(json_out({"k": 0})))
    mode, _ = client_with(outcome(json_out({"mode": "direct", "exceeded": []})))
    exceeded, _ = client_with(outcome(json_out({"mode": "stage", "exceeded": 1})))

    assert detail_of(lambda: timeout.close(JOB, "approved")) == "tiempo agotado tras 120 s"
    assert detail_of(lambda: silent.close(JOB, "approved")) == "código de salida 1"
    assert detail_of(lambda: nul.close("a\0b", "approved")) == "un argumento contiene un carácter nulo"
    assert detail_of(lambda: not_started.close(JOB, "approved")) == "no se pudo lanzar: boom"
    assert detail_of(lambda: lines.combine(JOB)) == "salida ilegible: se esperaba una sola línea"
    assert detail_of(lambda: broken.combine(JOB)) == "salida ilegible: JSON inválido"
    assert detail_of(lambda: not_object.combine(JOB)) == "salida ilegible: se esperaba un objeto JSON"
    assert detail_of(lambda: not_path.plan_path("b", "d")) == "salida ilegible: se esperaba una ruta absoluta"
    assert detail_of(lambda: action.combine(JOB)) == "salida ilegible: acción desconocida 'x'"
    assert detail_of(lambda: k.next_k(JOB)) == "salida ilegible: k inválido 0"
    assert detail_of(lambda: mode.diff_check("abc", "stage")) == "salida ilegible: modo inesperado 'direct'"
    assert detail_of(lambda: exceeded.diff_check("abc", "stage")) == (
        "salida ilegible: exceeded debe ser una lista de textos"
    )


def test_plan_path_passes_the_id_only_when_given():
    client, runner = client_with(outcome("/abs/plan.json\n"))

    client.plan_path("feature/x", "20261206", job_id="x-c1")
    client.plan_path("feature/x", "20261206")

    tails = [call["args"][4:] for call in runner.calls]
    assert tails == [
        ["plan-path", "--branch=feature/x", "--date=20261206", "--id=x-c1"],
        ["plan-path", "--branch=feature/x", "--date=20261206"],
    ]
