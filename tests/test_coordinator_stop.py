"""Unit tests for ``main`` of ``coordinator/stop.py`` with a fake operating system, board client
and trace; nothing here sends a signal to a real process."""

import json
import os
import signal

import pytest

import board_client
import run_control
import stop
import traces_query
import traces_store
from run_control_support import (
    AGENT_PID,
    AGENT_START,
    COORDINATOR_PID,
    COORDINATOR_START,
    JOB,
    NOW,
    OWN_GROUP,
    OWN_PID,
    PARENT_PID,
    TOKEN,
    FakeOS,
    job_folder,
    valid_data,
    write_pids,
)

OK_CODE = 0
USAGE_CODE = 2
NO_RUN_CODE = 3
COORDINATOR_ENTRY = (COORDINATOR_PID, COORDINATOR_PID, COORDINATOR_START)
AGENT_ENTRY = (AGENT_PID, AGENT_PID, AGENT_START)


class FakeClient:
    def __init__(self, error=None):
        self.error = error
        self.closed = []

    def close(self, job_id, result):
        if self.error is not None:
            raise self.error
        self.closed.append((job_id, result))


class FakeTrace:
    def __init__(self, error=None):
        self.error = error
        self.gates = []

    def gate(self, name, passed, checked, reason=None, data=None, **kwargs):
        if self.error is not None:
            raise self.error
        self.gates.append(
            {"name": name, "passed": passed, "checked": checked, "reason": reason, "data": data}
        )


class Harness:
    """Everything ``main`` receives, plus the doubles it talks to."""

    def __init__(self, root, procs=None, client_error=None, trace_error=None):
        self.root = root
        self.fake = FakeOS(procs if procs is not None else {
            COORDINATOR_PID: COORDINATOR_ENTRY, AGENT_PID: AGENT_ENTRY,
        })
        self.fake.on_term = lambda system: system.drop_group(AGENT_PID)
        self.client = FakeClient(client_error)
        self.trace = FakeTrace(trace_error)

    def run(self, *argv):
        args = list(argv) or ["--repo", str(self.root), "--id", JOB]
        return stop.main(
            args,
            probe=self.fake.probe(),
            client_factory=lambda root: self.client,
            trace_factory=lambda root, job_id: self.trace,
            wait=self.fake.wait,
            clock=lambda: NOW,
        )


def write_board(root, result):
    path = root / ".harness" / "board.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    jobs = [] if result is False else [{"id": JOB, "stages": [], "result": result}]
    path.write_text(json.dumps({"schema_version": 3, "updated_at": NOW, "jobs": jobs}), encoding="utf-8")


def mark_path(root):
    return os.path.join(job_folder(root), "stop.json")


def read_mark(root):
    with open(mark_path(root), "r", encoding="utf-8") as handle:
        return json.load(handle)


def test_without_pids_it_exits_with_3_and_writes_nothing(tmp_path, capsys):
    harness = Harness(tmp_path)

    assert harness.run() == NO_RUN_CODE

    assert stop.NO_RUN_MESSAGE in capsys.readouterr().err
    assert os.listdir(str(tmp_path)) == []
    assert harness.fake.calls == []


def test_a_missing_repo_or_a_file_as_repo_exits_with_2(tmp_path, capsys):
    a_file = tmp_path / "file.txt"
    a_file.write_text("x", encoding="utf-8")

    assert Harness(tmp_path).run("--repo", str(tmp_path / "nope"), "--id", JOB) == USAGE_CODE
    assert Harness(tmp_path).run("--repo", str(a_file), "--id", JOB) == USAGE_CODE
    assert capsys.readouterr().err != ""


@pytest.mark.parametrize("bad_id", ["", ".", "..", "../x", "a/b", "a b", "a\n"])
def test_an_invalid_id_exits_with_2_without_signals(tmp_path, bad_id):
    harness = Harness(tmp_path)

    assert harness.run("--repo", str(tmp_path), "--id", bad_id) == USAGE_CODE
    assert harness.fake.signals == []
    assert os.listdir(str(tmp_path)) == []


def test_a_missing_id_exits_with_2_with_the_usage_message(tmp_path, capsys):
    assert Harness(tmp_path).run("--repo", str(tmp_path)) == USAGE_CODE
    assert "--id" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["", "{", "NaN", "[]", "null", '{"schema_version": 1}'])
def test_unreadable_pids_exits_with_2_without_mark_or_signal(tmp_path, capsys, text):
    write_pids(tmp_path, text)
    harness = Harness(tmp_path)

    assert harness.run() == USAGE_CODE

    assert not os.path.exists(mark_path(tmp_path))
    assert harness.fake.calls == []
    assert stop.MANUAL_STOP_HINT in capsys.readouterr().err
    assert "docker stop" in stop.MANUAL_STOP_HINT


def test_an_invalid_agent_with_a_valid_coordinator_is_unreadable(tmp_path):
    data = valid_data()
    data["agent"] = {"name": "x"}
    write_pids(tmp_path, json.dumps(data))
    harness = Harness(tmp_path)

    assert harness.run() == USAGE_CODE
    assert harness.fake.signals == []


def test_a_symlinked_job_folder_that_leaves_trabajos_exits_with_2(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    jobs = tmp_path / ".harness" / "trabajos"
    jobs.mkdir(parents=True)
    os.symlink(str(outside), str(jobs / JOB))
    harness = Harness(tmp_path)

    assert harness.run() == USAGE_CODE
    assert os.listdir(str(outside)) == []


def test_with_the_coordinator_and_the_agent_alive_it_writes_the_mark_and_stops_the_agent(tmp_path, capsys):
    write_pids(tmp_path, json.dumps(valid_data()))
    harness = Harness(tmp_path)

    assert harness.run() == OK_CODE

    mark = read_mark(tmp_path)
    assert mark["run_token"] == TOKEN
    assert harness.fake.signals == [(AGENT_PID, signal.SIGTERM)]
    assert all(pid != COORDINATOR_PID for pid, _ in harness.fake.signals)
    assert harness.client.closed == []
    assert harness.trace.gates == [{
        "name": run_control.GATE_EXTERNAL_STOP,
        "passed": False,
        "checked": stop.CHECKED,
        "reason": "cortada desde fuera",
        "data": {"agent_signaled": True, "coordinator_alive": True, "closed": False},
    }]
    assert stop.SIGNALED_MESSAGE in capsys.readouterr().out


def test_the_mark_is_written_before_any_signal(tmp_path):
    write_pids(tmp_path, json.dumps(valid_data()))
    harness = Harness(tmp_path)
    seen = []
    original = harness.fake.killpg

    def spying(pgid, sig):
        seen.append(os.path.exists(mark_path(tmp_path)))
        return original(pgid, sig)

    harness.fake.killpg = spying

    assert harness.run() == OK_CODE
    assert seen and all(seen)


def test_with_the_coordinator_alive_and_no_agent_it_only_writes_the_mark(tmp_path):
    data = valid_data()
    data["agent"] = None
    write_pids(tmp_path, json.dumps(data))
    harness = Harness(tmp_path)

    assert harness.run() == OK_CODE

    assert os.path.exists(mark_path(tmp_path))
    assert harness.fake.signals == []
    assert harness.trace.gates[0]["data"]["agent_signaled"] is False


def test_an_agent_with_another_start_gets_no_signal_and_the_message_says_so(tmp_path, capsys):
    write_pids(tmp_path, json.dumps(valid_data()))
    harness = Harness(tmp_path, procs={
        COORDINATOR_PID: COORDINATOR_ENTRY, AGENT_PID: (AGENT_PID, AGENT_PID, "reused"),
    })

    assert harness.run() == OK_CODE

    assert os.path.exists(mark_path(tmp_path))
    assert harness.fake.signals == []
    assert stop.NO_SIGNAL_MESSAGE in capsys.readouterr().out


@pytest.mark.parametrize("pid", [OWN_PID, PARENT_PID, OWN_GROUP, COORDINATOR_PID])
def test_it_never_signals_its_own_parent_group_or_the_coordinator_pid(tmp_path, pid):
    data = valid_data()
    data["agent"]["pid"] = pid
    write_pids(tmp_path, json.dumps(data))
    harness = Harness(tmp_path, procs={
        COORDINATOR_PID: COORDINATOR_ENTRY, pid: (pid, pid, AGENT_START),
    })

    assert harness.run() == OK_CODE
    assert harness.fake.signals == []


def dead_coordinator_harness(root, result):
    write_pids(root, json.dumps(valid_data()))
    write_board(root, result)
    return Harness(root, procs={AGENT_PID: AGENT_ENTRY})


def test_with_the_coordinator_dead_and_the_job_open_it_closes_the_job_as_stopped(tmp_path):
    harness = dead_coordinator_harness(tmp_path, None)

    assert harness.run() == OK_CODE

    assert harness.client.closed == [(JOB, "stopped")]
    assert harness.fake.signals == [(AGENT_PID, signal.SIGTERM)]
    assert harness.trace.gates[0]["data"] == {
        "agent_signaled": True, "coordinator_alive": False, "closed": True,
    }


def test_with_the_coordinator_dead_and_the_job_approved_it_does_not_close(tmp_path):
    harness = dead_coordinator_harness(tmp_path, "approved")

    assert harness.run() == OK_CODE
    assert harness.client.closed == []
    assert harness.trace.gates[0]["data"]["closed"] is False


def test_with_the_coordinator_dead_and_the_job_missing_it_warns_and_does_not_close(tmp_path, capsys):
    harness = dead_coordinator_harness(tmp_path, False)

    assert harness.run() == OK_CODE

    assert harness.client.closed == []
    assert stop.NOT_CLOSED_MESSAGE in capsys.readouterr().out


def test_with_the_coordinator_dead_and_an_unreadable_board_it_does_not_close(tmp_path):
    write_pids(tmp_path, json.dumps(valid_data()))
    (tmp_path / ".harness" / "board.json").write_text("{", encoding="utf-8")
    harness = Harness(tmp_path, procs={AGENT_PID: AGENT_ENTRY})

    assert harness.run() == OK_CODE
    assert harness.client.closed == []


def test_with_the_coordinator_dead_and_no_board_it_does_not_close_and_creates_no_board(tmp_path):
    write_pids(tmp_path, json.dumps(valid_data()))
    harness = Harness(tmp_path, procs={AGENT_PID: AGENT_ENTRY})

    assert harness.run() == OK_CODE
    assert harness.client.closed == []
    assert not (tmp_path / ".harness" / "board.json").exists()


def test_a_failing_close_exits_with_2_keeps_the_mark_and_shows_the_error(tmp_path, capsys):
    error = board_client.BoardCallError("close", 2, False, "board exploded")
    write_pids(tmp_path, json.dumps(valid_data()))
    write_board(tmp_path, None)
    harness = Harness(tmp_path, procs={AGENT_PID: AGENT_ENTRY}, client_error=error)

    assert harness.run() == USAGE_CODE

    assert os.path.exists(mark_path(tmp_path))
    assert "board exploded" in capsys.readouterr().err


def test_a_second_stop_keeps_the_mark_valid_and_sends_no_signal_to_a_gone_agent(tmp_path):
    write_pids(tmp_path, json.dumps(valid_data()))
    harness = Harness(tmp_path)

    assert harness.run() == OK_CODE
    first_signals = list(harness.fake.signals)
    assert harness.run() == OK_CODE

    assert harness.fake.signals == first_signals
    assert read_mark(tmp_path)["run_token"] == TOKEN


def test_a_failing_trace_does_not_change_the_exit_code(tmp_path):
    write_pids(tmp_path, json.dumps(valid_data()))
    harness = Harness(tmp_path, trace_error=RuntimeError("db is gone"))

    assert harness.run() == OK_CODE


def test_a_failing_mark_write_exits_with_2_without_signals(tmp_path):
    write_pids(tmp_path, json.dumps(valid_data()))
    stop_dir = mark_path(tmp_path)
    os.makedirs(stop_dir)
    harness = Harness(tmp_path)

    assert harness.run() == USAGE_CODE
    assert harness.fake.signals == []


def test_the_default_trace_leaves_a_gate_event_in_traces_db(tmp_path):
    write_pids(tmp_path, json.dumps(valid_data()))
    harness = Harness(tmp_path)

    code = stop.main(
        ["--repo", str(tmp_path), "--id", JOB],
        probe=harness.fake.probe(), client_factory=lambda root: harness.client,
        wait=harness.fake.wait, clock=lambda: NOW,
    )

    assert code == OK_CODE
    connection = traces_store.open_store(str(tmp_path))
    try:
        gates = [e for e in traces_query.fetch_job_events(connection, JOB) if e["kind"] == "gate"]
    finally:
        connection.close()
    assert len(gates) == 1
    assert gates[0]["detail"]["gate"] == "external_stop"
    assert gates[0]["detail"]["reason"] == "cortada desde fuera"
    assert gates[0]["detail"]["data"]["agent_signaled"] is True


# Characterization tests added after the mutation run: the exact Spanish texts and the grace period.

HINT = "No se cortó nada. Corte la corrida a mano deteniendo el contenedor (docker stop)."


def test_the_messages_of_a_cut_with_a_live_coordinator_are_exact(tmp_path, capsys):
    write_pids(tmp_path, json.dumps(valid_data()))

    assert Harness(tmp_path).run() == OK_CODE

    out, err = capsys.readouterr()
    assert out == (
        "Marca de parada escrita.\n"
        "Se envió la señal de corte al grupo del agente.\n"
        "El coordinador sigue vivo y cerrará la corrida al ver la marca.\n"
    )
    assert err == ""


def test_the_messages_of_a_cut_with_a_dead_coordinator_and_an_open_job_are_exact(tmp_path, capsys):
    harness = dead_coordinator_harness(tmp_path, None)

    assert harness.run() == OK_CODE

    assert capsys.readouterr().out == (
        "Marca de parada escrita.\n"
        "Se envió la señal de corte al grupo del agente.\n"
        "El coordinador ya no está vivo.\n"
        "El trabajo se cerró como 'stopped'.\n"
    )


def test_the_messages_without_agent_and_with_a_closed_job_are_exact(tmp_path, capsys):
    data = valid_data()
    data["agent"] = None
    write_pids(tmp_path, json.dumps(data))
    write_board(tmp_path, "approved")

    assert Harness(tmp_path, procs={}).run() == OK_CODE

    assert capsys.readouterr().out == (
        "Marca de parada escrita.\n"
        "No se envió ninguna señal: no hay un agente verificado en curso.\n"
        "El coordinador ya no está vivo.\n"
        "El trabajo no se cerró: no está abierto o no se pudo leer el tablero.\n"
    )


def test_the_no_run_message_is_exact(tmp_path, capsys):
    assert Harness(tmp_path).run() == NO_RUN_CODE

    assert capsys.readouterr().err == "No hay una corrida en curso para este trabajo.\n"


def test_the_unreadable_pids_message_names_the_file_and_the_manual_cut(tmp_path, capsys):
    write_pids(tmp_path, "{")

    assert Harness(tmp_path).run() == USAGE_CODE

    err = capsys.readouterr().err
    assert err.startswith("No se pudo leer pids.json: ")
    assert err.endswith(". " + HINT + "\n")


def test_the_usage_messages_are_in_spanish(tmp_path, capsys):
    missing = str(tmp_path / "nope")
    Harness(tmp_path).run("--repo", missing, "--id", JOB)
    Harness(tmp_path).run("--repo", str(tmp_path), "--id", "a b")

    err = capsys.readouterr().err.splitlines()
    assert err[0] == "La carpeta del repositorio no existe: " + missing
    assert err[1].startswith("Identificador de trabajo inválido: ")


def test_a_missing_repo_option_exits_with_2(tmp_path, capsys):
    assert Harness(tmp_path).run("--id", JOB) == USAGE_CODE
    assert "--repo" in capsys.readouterr().err


def test_the_help_describes_the_command_and_its_options(capsys):
    with pytest.raises(SystemExit) as caught:
        stop.main(["--help"])

    out = capsys.readouterr().out
    assert caught.value.code == OK_CODE
    assert "usage: stop.py" in out
    lines = [line.strip() for line in out.splitlines()]
    assert "Corta una corrida de la fábrica desde fuera." in lines
    assert any(line.endswith(" Carpeta del repositorio de la corrida.") for line in lines)
    assert any(line.endswith(" Identificador del trabajo.") for line in lines)


def test_the_write_and_close_error_messages_are_prefixed(tmp_path, capsys):
    write_pids(tmp_path, json.dumps(valid_data()))
    os.makedirs(mark_path(tmp_path))
    Harness(tmp_path).run()
    first = capsys.readouterr().err
    os.rmdir(mark_path(tmp_path))
    write_board(tmp_path, None)
    error = board_client.BoardCallError("close", 2, False, "board exploded")
    Harness(tmp_path, procs={AGENT_PID: AGENT_ENTRY}, client_error=error).run()
    second = capsys.readouterr().err

    assert first.startswith("No se pudo escribir la marca de parada: ")
    assert second.startswith("No se pudo cerrar el trabajo: ")


def test_the_gate_checks_the_registry_and_the_mark_and_the_grace_is_five_seconds(tmp_path):
    write_pids(tmp_path, json.dumps(valid_data()))
    harness = Harness(tmp_path)

    harness.run()

    assert harness.trace.gates[0]["checked"] == "pids.json y stop.json de la corrida"
    assert ("wait", 5.0) in harness.fake.calls


def test_the_exit_codes_and_the_script_bootstrap_are_the_documented_ones():
    assert (stop.EXIT_OK, stop.EXIT_ERROR, stop.EXIT_NO_RUN) == (0, 2, 3)
    assert stop.COORDINATOR_DIR == os.path.dirname(os.path.abspath(stop.__file__))
    assert stop.ROOT_DIR == os.path.dirname(stop.COORDINATOR_DIR)


def test_a_coordinator_that_exists_with_an_unreadable_start_counts_as_alive_and_the_job_stays_open(tmp_path):
    data = valid_data()
    data["agent"] = None
    write_pids(tmp_path, json.dumps(data))
    write_board(tmp_path, None)
    harness = Harness(tmp_path, procs={COORDINATOR_PID: (COORDINATOR_PID, COORDINATOR_PID, None)})

    assert harness.run() == OK_CODE

    assert harness.client.closed == []
    assert harness.trace.gates[0]["data"]["coordinator_alive"] is True
