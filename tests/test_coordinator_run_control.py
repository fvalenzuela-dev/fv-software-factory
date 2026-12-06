"""Unit tests for ``coordinator/run_control.py``: a fake operating system, ``tmp_path`` files and
local ``python`` children; no signal is ever sent to a process this module did not launch."""

import dataclasses
import json
import os
import signal
import subprocess
import sys
import threading

import pytest

import process_runner
import run_control
from run_control_support import (
    JOB,
    OTHER_JOB,
    OWN_PID,
    PARENT_PID,
    OWN_GROUP,
    COORDINATOR_PID,
    AGENT_PID,
    GRANDCHILD_PID,
    AGENT_START,
    COORDINATOR_START,
    TOKEN,
    OTHER_TOKEN,
    NOW,
    GRACE_S,
    FakeOS,
    agent_os,
    make_record,
    valid_data,
    job_folder,
    write_pids,
    control_probe,
    make_control,
)

PYTHON = sys.executable
STATUS_FIELD_COUNT = 18
WAIT_LIMIT_S = 10
FIFO_DEADLINE_S = 3


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def git_init(root):
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)


# job_dir


def test_job_dir_returns_the_job_folder_inside_trabajos(tmp_path):
    path = run_control.job_dir(str(tmp_path), JOB)

    expected = os.path.join(os.path.realpath(str(tmp_path)), ".harness", "trabajos", JOB)
    assert os.path.realpath(path) == expected


@pytest.mark.parametrize("bad_id", ["", ".", "..", "../x", "a/b", "a\\b", "a b", "a\n", "a\0b"])
def test_job_dir_rejects_unsafe_ids_without_creating_anything(tmp_path, bad_id):
    with pytest.raises(run_control.RunControlError):
        run_control.job_dir(str(tmp_path), bad_id)

    assert os.listdir(str(tmp_path)) == []


def test_job_dir_rejects_a_symlinked_job_folder_that_leaves_trabajos(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    jobs = tmp_path / "repo" / ".harness" / "trabajos"
    jobs.mkdir(parents=True)
    os.symlink(str(outside), str(jobs / JOB))

    with pytest.raises(run_control.RunControlError):
        run_control.job_dir(str(tmp_path / "repo"), JOB)


# parse_pids / read_pids


def test_parse_pids_reads_a_record_with_an_agent():
    record = run_control.parse_pids(json.dumps(valid_data()), JOB)

    assert record.job_id == JOB
    assert record.run_token == TOKEN
    assert (record.coordinator.pid, record.coordinator.start) == (COORDINATOR_PID, COORDINATOR_START)
    assert record.agent == run_control.AgentId("implementer", AGENT_PID, AGENT_START, NOW)


def test_parse_pids_reads_a_record_without_agent():
    data = valid_data()
    data["agent"] = None

    assert run_control.parse_pids(json.dumps(data), JOB).agent is None


def test_parse_pids_accepts_a_null_start():
    data = valid_data()
    data["coordinator"]["start"] = None
    data["agent"]["start"] = None

    record = run_control.parse_pids(json.dumps(data), JOB)

    assert record.coordinator.start is None
    assert record.agent.start is None


@pytest.mark.parametrize("text", ["", "   ", "{", "NaN", '{"a": Infinity}', "[]", '"text"', "null", "7"])
def test_parse_pids_rejects_text_that_is_not_an_object(text):
    with pytest.raises(run_control.RunControlError):
        run_control.parse_pids(text, JOB)


def mutate(path_keys, value):
    data = valid_data()
    target = data
    for key in path_keys[:-1]:
        target = target[key]
    if value is KeyError:
        del target[path_keys[-1]]
    else:
        target[path_keys[-1]] = value
    return data


BAD_PIDS = [True, False, -1, 0, 1, 1.5, "123", None, run_control.MAX_PID + 1, 10**400]


@pytest.mark.parametrize(
    "data",
    [
        mutate(["schema_version"], 2),
        mutate(["schema_version"], True),
        mutate(["schema_version"], KeyError),
        mutate(["job_id"], OTHER_JOB),
        mutate(["run_token"], KeyError),
        mutate(["run_token"], "abc"),
        mutate(["run_token"], "g" * 32),
        mutate(["run_token"], "A" * 32),
        mutate(["run_token"], 12345678901234567890123456789012),
        mutate(["coordinator", "start"], 5),
        mutate(["coordinator", "start"], ["x"]),
        mutate(["agent", "start"], 5),
        mutate(["agent"], []),
        mutate(["agent"], "text"),
        mutate(["agent", "name"], KeyError),
        mutate(["agent", "name"], ""),
        mutate(["agent", "started_at"], 5),
        mutate(["coordinator"], KeyError),
    ],
)
def test_parse_pids_rejects_a_wrong_shape(data):
    with pytest.raises(run_control.RunControlError):
        run_control.parse_pids(json.dumps(data), JOB)


@pytest.mark.parametrize("bad_pid", BAD_PIDS)
@pytest.mark.parametrize("path_keys", [["coordinator", "pid"], ["agent", "pid"]])
def test_parse_pids_rejects_an_invalid_pid(path_keys, bad_pid):
    with pytest.raises(run_control.RunControlError):
        run_control.parse_pids(json.dumps(mutate(path_keys, bad_pid)), JOB)


@pytest.mark.parametrize("pid", [run_control.MIN_PID, run_control.MAX_PID])
def test_parse_pids_accepts_the_limit_pids(pid):
    record = run_control.parse_pids(json.dumps(mutate(["agent", "pid"], pid)), JOB)

    assert record.agent.pid == pid


def test_read_pids_returns_none_when_the_file_is_missing(tmp_path):
    assert run_control.read_pids(str(tmp_path), JOB) is None


def test_read_pids_reads_the_file_of_the_job(tmp_path):
    write_pids(tmp_path, json.dumps(valid_data()))

    assert run_control.read_pids(str(tmp_path), JOB).run_token == TOKEN


def test_read_pids_rejects_a_file_over_the_size_limit(tmp_path):
    write_pids(tmp_path, " " * (run_control.MAX_PIDS_BYTES + 1))

    with pytest.raises(run_control.RunControlError):
        run_control.read_pids(str(tmp_path), JOB)


def test_read_pids_accepts_a_file_at_the_size_limit(tmp_path):
    text = json.dumps(valid_data())
    write_pids(tmp_path, text + " " * (run_control.MAX_PIDS_BYTES - len(text)))

    assert run_control.read_pids(str(tmp_path), JOB).run_token == TOKEN


def test_read_pids_rejects_a_symlinked_file(tmp_path):
    real = tmp_path / "real.json"
    real.write_text(json.dumps(valid_data()), encoding="utf-8")
    os.makedirs(job_folder(tmp_path))
    os.symlink(str(real), os.path.join(job_folder(tmp_path), "pids.json"))

    with pytest.raises(run_control.RunControlError):
        run_control.read_pids(str(tmp_path), JOB)


def test_read_pids_rejects_a_file_that_is_not_utf8(tmp_path):
    os.makedirs(job_folder(tmp_path))
    with open(os.path.join(job_folder(tmp_path), "pids.json"), "wb") as handle:
        handle.write(b"\xff\xfe{}")

    with pytest.raises(run_control.RunControlError):
        run_control.read_pids(str(tmp_path), JOB)


def test_read_pids_rejects_an_invalid_id(tmp_path):
    with pytest.raises(run_control.RunControlError):
        run_control.read_pids(str(tmp_path), "../x")


# read_start_token


def make_stat(comm, start):
    fields = ["S"] + ["0"] * STATUS_FIELD_COUNT + [start] + ["0"] * 5
    return "123 (%s) %s\n" % (comm, " ".join(fields))


def write_stat(proc_dir, pid, text):
    folder = proc_dir / str(pid)
    folder.mkdir(parents=True)
    (folder / "stat").write_text(text, encoding="utf-8")


def test_read_start_token_of_the_current_process_is_stable_text():
    first = run_control.read_start_token(os.getpid())
    second = run_control.read_start_token(os.getpid())

    assert isinstance(first, str) and first != ""
    assert first == second


def test_read_start_token_of_a_reaped_child_is_none():
    child = subprocess.Popen([PYTHON, "-c", "pass"])
    child.wait()

    assert run_control.read_start_token(child.pid) is None


@pytest.mark.parametrize("comm", ["plain", "we ird", "a) b (c", "x)) y"])
def test_read_start_token_takes_the_field_after_the_last_parenthesis(tmp_path, comm):
    write_stat(tmp_path, 123, make_stat(comm, "98765"))

    assert run_control.read_start_token(123, proc_dir=str(tmp_path)) == "98765"


@pytest.mark.parametrize("text", ["", "123 (x) S 1 2", "no parenthesis here", "123 (x) \n"])
def test_read_start_token_of_truncated_content_is_none(tmp_path, text):
    write_stat(tmp_path, 123, text)

    assert run_control.read_start_token(123, proc_dir=str(tmp_path)) is None


def test_read_start_token_with_proc_but_without_that_pid_is_none_and_never_runs_ps(tmp_path):
    calls = []

    def runner(*args, **kwargs):
        calls.append(args)

    assert run_control.read_start_token(123, proc_dir=str(tmp_path), runner=runner) is None
    assert calls == []


class FakeRunner:
    def __init__(self, returncode=0, stdout="", raises=None):
        self.outcome = process_runner.ProcessOutcome(returncode, stdout, "", 1, False)
        self.raises = raises
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((list(args), kwargs))
        if self.raises is not None:
            raise self.raises
        return self.outcome


def test_read_start_token_without_proc_reads_the_ps_start_time(tmp_path):
    runner = FakeRunner(stdout="Sun Dec  6 10:00:00 2026\n")

    token = run_control.read_start_token(123, proc_dir=str(tmp_path / "missing"), runner=runner)

    assert token == "Sun Dec  6 10:00:00 2026"
    args, kwargs = runner.calls[0]
    assert args == ["ps", "-o", "lstart=", "-p", "123"]
    assert kwargs["timeout_s"] == run_control.PS_TIMEOUT_S


@pytest.mark.parametrize(
    "runner",
    [
        FakeRunner(returncode=1),
        FakeRunner(returncode=127),
        FakeRunner(stdout="   \n"),
        FakeRunner(raises=ValueError("bad")),
        FakeRunner(raises=OSError("bad")),
    ],
)
def test_read_start_token_without_proc_is_none_when_ps_fails(tmp_path, runner):
    assert run_control.read_start_token(123, proc_dir=str(tmp_path / "missing"), runner=runner) is None


# is_same_process / process_alive


def check_same(fake, pid=AGENT_PID, token=AGENT_START, require_leader=True, exclude=()):
    return run_control.is_same_process(
        fake.probe(), pid, token, require_leader=require_leader, exclude=exclude
    )


def test_is_same_process_is_true_when_everything_matches():
    assert check_same(agent_os()) is True


def test_is_same_process_is_false_when_the_start_differs():
    fake = FakeOS({AGENT_PID: (AGENT_PID, AGENT_PID, "reused")})

    assert check_same(fake) is False


@pytest.mark.parametrize("token", [None, ""])
def test_is_same_process_is_false_without_a_recorded_start(token):
    assert check_same(agent_os(), token=token) is False


def test_is_same_process_is_false_when_the_current_start_is_unknown():
    fake = FakeOS({AGENT_PID: (AGENT_PID, AGENT_PID, None)})

    assert check_same(fake, token="x") is False


@pytest.mark.parametrize("entry", [(1, AGENT_PID, AGENT_START), (AGENT_PID, 1, AGENT_START)])
def test_is_same_process_is_false_when_it_does_not_lead_its_group_and_session(entry):
    assert check_same(FakeOS({AGENT_PID: entry})) is False


def test_is_same_process_without_leader_requirement_accepts_a_non_leader():
    fake = FakeOS({AGENT_PID: (1, 1, AGENT_START)})

    assert check_same(fake, require_leader=False) is True


def test_is_same_process_is_false_when_the_process_is_gone():
    assert check_same(FakeOS({})) is False


@pytest.mark.parametrize("name", ["getpgid", "getsid"])
@pytest.mark.parametrize("error", [ProcessLookupError(), PermissionError()])
def test_is_same_process_never_raises_on_system_errors(name, error):
    fake = agent_os()

    def failing(pid):
        raise error

    setattr(fake, name, failing)

    assert check_same(fake) is False


@pytest.mark.parametrize("error", [ProcessLookupError(), PermissionError()])
def test_is_same_process_never_raises_when_the_start_lookup_fails(error):
    fake = agent_os()

    def failing(pid):
        raise error

    probe = fake.probe()
    probe = run_control.ProcessProbe(
        getpgid=probe.getpgid, getsid=probe.getsid, killpg=probe.killpg, start_token=failing,
        getpid=probe.getpid, getppid=probe.getppid, getpgrp=probe.getpgrp,
    )

    assert run_control.is_same_process(probe, AGENT_PID, AGENT_START, require_leader=True) is False


@pytest.mark.parametrize("own", [OWN_PID, PARENT_PID, OWN_GROUP, COORDINATOR_PID])
def test_is_same_process_refuses_own_parent_group_and_excluded_pids(own):
    fake = FakeOS({own: (own, own, AGENT_START)})

    assert check_same(fake, pid=own, exclude=(COORDINATOR_PID,)) is False


@pytest.mark.parametrize("pid", [0, 1, -5, True, run_control.MAX_PID + 1, "7", None, 1.5])
def test_is_same_process_refuses_invalid_pids_without_calling_the_system(pid):
    fake = agent_os()

    assert check_same(fake, pid=pid) is False
    assert fake.calls == []


def test_is_same_process_accepts_the_lowest_and_highest_valid_pids():
    for pid in (run_control.MIN_PID, run_control.MAX_PID):
        fake = FakeOS({pid: (pid, pid, AGENT_START)})
        assert check_same(fake, pid=pid) is True


def test_process_alive_ignores_the_own_pid_exclusions_and_the_session():
    fake = FakeOS({PARENT_PID: (1, 1, COORDINATOR_START)})

    assert run_control.process_alive(fake.probe(), PARENT_PID, COORDINATOR_START) is True


def test_process_alive_is_false_for_a_different_or_missing_start():
    fake = FakeOS({COORDINATOR_PID: (1, 1, "reused")})

    assert run_control.process_alive(fake.probe(), COORDINATOR_PID, COORDINATOR_START) is False
    assert run_control.process_alive(fake.probe(), COORDINATOR_PID, None) is False
    assert run_control.process_alive(fake.probe(), 9999, COORDINATOR_START) is False


def test_process_alive_refuses_invalid_pids_without_calling_the_system():
    fake = agent_os()

    assert run_control.process_alive(fake.probe(), 1, AGENT_START) is False
    assert run_control.process_alive(fake.probe(), True, AGENT_START) is False
    assert fake.calls == []


# RunControl


def test_begin_writes_the_registry_of_the_run(tmp_path):
    git_init(tmp_path)
    control = make_control(tmp_path)

    control.begin()

    data = read_json(os.path.join(job_folder(tmp_path), "pids.json"))
    assert data["schema_version"] == 1
    assert data["job_id"] == JOB
    assert len(data["run_token"]) == 32 and int(data["run_token"], 16) >= 0
    assert data["coordinator"] == {"pid": COORDINATOR_PID, "start": "tok-%d" % COORDINATOR_PID}
    assert data["agent"] is None
    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert ".harness/" in exclude.splitlines()


def test_two_begins_use_different_tokens(tmp_path):
    first, second = make_control(tmp_path), make_control(tmp_path)

    first.begin()
    token_one = read_json(os.path.join(job_folder(tmp_path), "pids.json"))["run_token"]
    second.begin()
    token_two = read_json(os.path.join(job_folder(tmp_path), "pids.json"))["run_token"]

    assert token_one != token_two


def test_begin_raises_when_the_registry_cannot_be_written(tmp_path):
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harness" / "trabajos").write_text("not a folder", encoding="utf-8")

    with pytest.raises(run_control.RunControlError):
        make_control(tmp_path).begin()


def test_begin_raises_for_an_invalid_id(tmp_path):
    with pytest.raises(run_control.RunControlError):
        run_control.RunControl(str(tmp_path), "../x", probe=control_probe()).begin()


def test_on_start_registers_the_agent_and_agent_finished_clears_it(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    path = os.path.join(job_folder(tmp_path), "pids.json")

    control.on_start("implementer")(AGENT_PID)

    agent = read_json(path)["agent"]
    assert agent == {
        "name": "implementer", "pid": AGENT_PID, "start": "tok-%d" % AGENT_PID, "started_at": NOW,
    }
    assert control.registration_failed is False
    control.agent_finished()
    assert read_json(path)["agent"] is None


def test_end_removes_the_registry_and_can_be_called_twice(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    path = os.path.join(job_folder(tmp_path), "pids.json")

    control.end()
    control.end()

    assert not os.path.exists(path)


def test_end_before_begin_does_not_raise(tmp_path):
    make_control(tmp_path).end()


def break_job_folder(root):
    import shutil

    shutil.rmtree(job_folder(root))
    with open(job_folder(root), "w", encoding="utf-8") as handle:
        handle.write("now a file")


def test_a_failing_registration_never_raises_and_sets_the_flag(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    break_job_folder(tmp_path)

    control.on_start("implementer")(AGENT_PID)
    control.agent_finished()
    control.end()

    assert control.registration_failed is True


def test_on_start_before_begin_sets_the_flag_without_raising(tmp_path):
    control = make_control(tmp_path)

    control.on_start("implementer")(AGENT_PID)

    assert control.registration_failed is True


def test_on_start_works_as_the_hook_of_a_real_run_process(tmp_path):
    control = make_control(tmp_path, probe=run_control.ProcessProbe())
    control.begin()
    path = os.path.join(job_folder(tmp_path), "pids.json")
    code = "import sys; sys.stdin.read(); print(open(sys.argv[1]).read())"

    outcome = process_runner.run_process(
        [PYTHON, "-c", code, path], cwd=str(tmp_path), stdin="go", timeout_s=30,
        on_start=control.on_start("implementer"),
    )

    seen = json.loads(outcome.stdout)
    assert seen["agent"]["pid"] == outcome.pid
    assert isinstance(seen["agent"]["start"], str) and seen["agent"]["start"] != ""


def test_concurrent_registrations_always_leave_a_valid_file_and_no_temporaries(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    path = os.path.join(job_folder(tmp_path), "pids.json")
    done = threading.Event()
    bad = []

    def writer():
        hook = control.on_start("implementer")
        for _ in range(100):
            hook(AGENT_PID)
            control.agent_finished()

    def reader():
        while not done.is_set():
            try:
                read_json(path)
            except (ValueError, OSError) as error:
                bad.append(error)

    threads = [threading.Thread(target=writer), threading.Thread(target=writer)]
    watcher = threading.Thread(target=reader)
    watcher.start()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    done.set()
    watcher.join()

    assert bad == []
    assert [name for name in os.listdir(job_folder(tmp_path)) if name.startswith("pids-")] == []


# stop_requested / request_stop


def stop_path(root):
    return os.path.join(job_folder(root), "stop.json")


def test_stop_requested_is_false_without_a_mark(tmp_path):
    control = make_control(tmp_path)
    control.begin()

    assert control.stop_requested() is False


def test_stop_requested_is_false_before_begin(tmp_path):
    assert make_control(tmp_path).stop_requested() is False


def read_own_token(root):
    return read_json(os.path.join(job_folder(root), "pids.json"))["run_token"]


def test_stop_requested_is_true_with_the_mark_of_this_run(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    record = run_control.read_pids(str(tmp_path), JOB)

    run_control.request_stop(str(tmp_path), JOB, record, NOW)

    assert control.stop_requested() is True


def test_stop_requested_is_false_with_the_mark_of_another_run(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    stale = run_control.PidsRecord(JOB, OTHER_TOKEN, make_record().coordinator, None)

    run_control.request_stop(str(tmp_path), JOB, stale, NOW)

    assert control.stop_requested() is False


@pytest.mark.parametrize("text", ["", "   ", "{", "NaN", "[]", '{"run_token": 5}', "{}"])
def test_stop_requested_is_false_with_an_unreadable_mark(tmp_path, text):
    control = make_control(tmp_path)
    control.begin()
    with open(stop_path(tmp_path), "w", encoding="utf-8") as handle:
        handle.write(text)

    assert control.stop_requested() is False


def test_stop_requested_is_false_with_a_symlinked_mark(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    real = tmp_path / "real.json"
    real.write_text(json.dumps({"run_token": read_own_token(tmp_path)}), encoding="utf-8")
    os.symlink(str(real), stop_path(tmp_path))

    assert control.stop_requested() is False


def test_stop_requested_is_false_with_an_oversized_mark(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    padding = " " * run_control.MAX_PIDS_BYTES
    with open(stop_path(tmp_path), "w", encoding="utf-8") as handle:
        handle.write('{"run_token": "%s"}%s' % (read_own_token(tmp_path), padding))

    assert control.stop_requested() is False


def test_request_stop_writes_the_mark_and_can_repeat(tmp_path):
    record = make_record()

    run_control.request_stop(str(tmp_path), JOB, record, NOW)
    run_control.request_stop(str(tmp_path), JOB, record, NOW)

    assert read_json(stop_path(tmp_path)) == {
        "schema_version": 1,
        "job_id": JOB,
        "run_token": TOKEN,
        "requested_at": NOW,
        "reason": "cortada desde fuera",
    }
    assert run_control.STOP_EXTERNAL == "cortada desde fuera"


def test_request_stop_raises_when_the_mark_cannot_be_written(tmp_path):
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harness" / "trabajos").write_text("not a folder", encoding="utf-8")

    with pytest.raises(run_control.RunControlError):
        run_control.request_stop(str(tmp_path), JOB, make_record(), NOW)


# stop_agent_group


def stop(fake, record=None):
    return run_control.stop_agent_group(
        fake.probe(), record or make_record(), GRACE_S, fake.wait
    )


def test_stop_agent_group_stops_with_one_sigterm_when_the_agent_dies():
    fake = agent_os()
    fake.on_term = lambda system: system.drop_group(AGENT_PID)

    assert stop(fake) is True

    assert fake.signals == [(AGENT_PID, signal.SIGTERM)]
    assert ("wait", GRACE_S) in fake.calls


def test_stop_agent_group_kills_an_agent_that_ignores_sigterm():
    fake = agent_os()

    assert stop(fake) is True

    assert fake.signals == [(AGENT_PID, signal.SIGTERM), (AGENT_PID, signal.SIGKILL)]
    assert not fake.group_alive(AGENT_PID)


def test_stop_agent_group_does_not_kill_when_the_pid_was_reused_during_the_grace():
    fake = agent_os()
    fake.on_wait = lambda system: system.procs.update({AGENT_PID: (AGENT_PID, AGENT_PID, "reused")})

    assert stop(fake) is True

    assert fake.signals == [(AGENT_PID, signal.SIGTERM)]


def test_stop_agent_group_kills_the_group_when_only_the_leader_is_gone():
    fake = FakeOS(
        {AGENT_PID: (AGENT_PID, AGENT_PID, AGENT_START), GRANDCHILD_PID: (AGENT_PID, AGENT_PID, "g")}
    )
    fake.on_term = lambda system: system.procs.pop(AGENT_PID)

    assert stop(fake) is True

    assert fake.signals == [(AGENT_PID, signal.SIGTERM), (AGENT_PID, signal.SIGKILL)]
    assert not fake.group_alive(AGENT_PID)


def test_stop_agent_group_does_not_raise_when_the_group_vanished_before_the_signal():
    fake = agent_os()
    fake.term_error = ProcessLookupError()

    assert stop(fake) is True

    assert fake.signals[0] == (AGENT_PID, signal.SIGTERM)


def test_stop_agent_group_does_not_raise_when_the_system_denies_the_signal():
    fake = agent_os()
    fake.term_error = PermissionError()

    assert stop(fake) is True


def test_stop_agent_group_sends_nothing_when_the_identity_is_not_verified():
    fake = FakeOS({AGENT_PID: (AGENT_PID, AGENT_PID, "reused")})

    assert stop(fake) is False

    assert [call for call in fake.calls if call[0] == "killpg"] == []


def test_stop_agent_group_without_agent_sends_nothing():
    fake = agent_os()

    assert stop(fake, make_record(with_agent=False)) is False
    assert fake.calls == []


def test_stop_agent_group_never_signals_the_coordinator_group():
    fake = FakeOS({COORDINATOR_PID: (COORDINATOR_PID, COORDINATOR_PID, AGENT_START)})
    record = make_record(agent_pid=COORDINATOR_PID)

    assert stop(fake, record) is False
    assert fake.signals == []


@pytest.mark.parametrize("pid", [OWN_PID, PARENT_PID, OWN_GROUP])
def test_stop_agent_group_never_signals_the_own_parent_or_group(pid):
    fake = FakeOS({pid: (pid, pid, AGENT_START)})

    assert stop(fake, make_record(agent_pid=pid)) is False
    assert fake.signals == []


def test_the_default_wait_returns_true_as_soon_as_the_condition_holds():
    calls = []

    def condition():
        calls.append(1)
        return len(calls) >= 3

    assert run_control.wait_until(condition, 5.0) is True
    assert len(calls) == 3


def test_the_default_wait_gives_up_after_the_timeout():
    assert run_control.wait_until(lambda: False, 0.1) is False


def test_stop_agent_group_stops_a_real_child_and_its_grandchild(tmp_path):
    grandchild_file = tmp_path / "grandchild.pid"
    code = (
        "import subprocess, sys, time;"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
        "open(sys.argv[1], 'w').write(str(child.pid));"
        "time.sleep(60)"
    )
    child = subprocess.Popen([PYTHON, "-c", code, str(grandchild_file)], start_new_session=True)
    grandchild = None
    try:
        assert run_control.wait_until(
            lambda: grandchild_file.exists() and grandchild_file.read_text() != "", WAIT_LIMIT_S
        )
        grandchild = int(grandchild_file.read_text())
        record = run_control.PidsRecord(
            JOB, TOKEN, make_record().coordinator,
            run_control.AgentId("implementer", child.pid, run_control.read_start_token(child.pid), NOW),
        )
        reaper = threading.Thread(target=child.wait)
        reaper.start()

        assert run_control.stop_agent_group(run_control.ProcessProbe(), record, 2.0) is True
        reaper.join(timeout=10)
        assert child.returncode is not None and child.returncode < 0
        assert run_control.wait_until(lambda: process_is_gone(grandchild), WAIT_LIMIT_S)
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
        if grandchild is not None and not process_is_gone(grandchild):
            os.kill(grandchild, signal.SIGKILL)


def process_is_gone(pid):
    """Return whether ``pid`` no longer runs (a zombie counts as gone)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return state.stdout.strip() == "" or state.stdout.strip().startswith("Z")


# Characterization tests added after the mutation run: they pin behavior the green code already has.


def test_stop_agent_group_waits_for_the_group_to_be_gone_and_keeps_waiting_while_it_lives():
    dying = agent_os()
    dying.on_term = lambda system: system.drop_group(AGENT_PID)
    stubborn = agent_os()

    stop(dying)
    stop(stubborn)

    assert dying.wait_results == [True]
    assert stubborn.wait_results == [False]


def test_stop_agent_group_refuses_an_agent_that_does_not_lead_its_group():
    fake = FakeOS({AGENT_PID: (1, 1, AGENT_START)})

    assert stop(fake) is False
    assert fake.signals == []


def test_stop_agent_group_treats_a_group_it_cannot_probe_as_alive_and_kills_it():
    fake = agent_os()
    fake.alive_error = PermissionError()

    assert stop(fake) is True

    assert fake.signals == [(AGENT_PID, signal.SIGTERM), (AGENT_PID, signal.SIGKILL)]


def test_parse_pids_accepts_pid_2_and_rejects_pid_1_as_literal_boundaries():
    assert run_control.parse_pids(json.dumps(mutate(["agent", "pid"], 2)), JOB).agent.pid == 2
    with pytest.raises(run_control.RunControlError):
        run_control.parse_pids(json.dumps(mutate(["agent", "pid"], 1)), JOB)


@pytest.mark.parametrize(
    "data, where",
    [
        (mutate(["coordinator", "pid"], 1), "coordinator.pid"),
        (mutate(["agent", "pid"], 1), "agent.pid"),
        (mutate(["agent", "start"], 5), "agent.start"),
        (mutate(["agent", "name"], ""), "agent.name"),
        (mutate(["agent", "started_at"], 5), "agent.started_at"),
        (mutate(["run_token"], "abc"), "32"),
    ],
)
def test_parse_pids_errors_name_the_field_that_is_wrong(data, where):
    with pytest.raises(run_control.RunControlError, match=where):
        run_control.parse_pids(json.dumps(data), JOB)


def test_read_start_token_needs_more_fields_than_the_start_index(tmp_path):
    fields = ["S"] + ["0"] * (run_control.STAT_START_FIELD_INDEX - 1)
    write_stat(tmp_path, 123, "123 (x) %s\n" % " ".join(fields))

    assert run_control.read_start_token(123, proc_dir=str(tmp_path)) is None


def test_the_default_probe_uses_the_real_system_primitives():
    probe = run_control.ProcessProbe()

    assert probe.getpid() == os.getpid()
    assert probe.getppid() == os.getppid()
    assert probe.getpgrp() == os.getpgrp()
    assert probe.getpgid(os.getpid()) == os.getpgid(os.getpid())
    assert probe.getsid(os.getpid()) == os.getsid(os.getpid())
    assert probe.killpg is os.killpg
    assert probe.start_token is run_control.read_start_token


def test_the_run_control_state_starts_empty_so_a_mark_before_begin_never_counts(tmp_path):
    control = make_control(tmp_path)
    os.makedirs(job_folder(tmp_path))
    with open(os.path.join(job_folder(tmp_path), "stop.json"), "w", encoding="utf-8") as handle:
        handle.write("{}")

    assert control.stop_requested() is False
    with pytest.raises(run_control.RunControlError):
        control._flush()


# Revision 1


def test_stop_agent_group_does_not_kill_when_the_leader_exists_but_its_start_cannot_be_read():
    fake = agent_os()
    fake.on_term = lambda system: system.procs.update({AGENT_PID: (AGENT_PID, AGENT_PID, None)})

    assert stop(fake) is True

    assert fake.signals == [(AGENT_PID, signal.SIGTERM)]


def test_process_alive_treats_an_existing_process_with_an_unreadable_start_as_alive():
    fake = FakeOS({COORDINATOR_PID: (1, 1, None)})

    assert run_control.process_alive(fake.probe(), COORDINATOR_PID, COORDINATOR_START) is True


def test_process_alive_is_false_when_the_process_is_gone_even_if_a_start_would_match():
    assert run_control.process_alive(FakeOS({}).probe(), COORDINATOR_PID, COORDINATOR_START) is False


def call_with_deadline(function, fifo_path):
    """Run ``function`` in a daemon thread; return ``(finished, result)`` within the deadline."""
    box = []

    def target():
        try:
            box.append(function())
        except run_control.RunControlError as error:
            box.append(error)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout=FIFO_DEADLINE_S)
    finished = not thread.is_alive()
    if not finished:
        release = os.open(fifo_path, os.O_WRONLY | os.O_NONBLOCK)
        os.close(release)
        thread.join(timeout=FIFO_DEADLINE_S)
    return finished, box[0] if box else None


def test_read_pids_does_not_hang_on_a_fifo(tmp_path):
    os.makedirs(job_folder(tmp_path))
    fifo = os.path.join(job_folder(tmp_path), "pids.json")
    os.mkfifo(fifo)

    finished, result = call_with_deadline(lambda: run_control.read_pids(str(tmp_path), JOB), fifo)

    assert finished is True
    assert isinstance(result, run_control.RunControlError)


def test_stop_requested_does_not_hang_on_a_fifo(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    fifo = os.path.join(job_folder(tmp_path), "stop.json")
    os.mkfifo(fifo)

    finished, result = call_with_deadline(control.stop_requested, fifo)

    assert finished is True
    assert result is False


def test_the_documented_limits_have_their_exact_values():
    assert run_control.PROC_DIR == "/proc"
    assert run_control.MAX_PID == 4194304
    assert run_control.MAX_PIDS_BYTES == 65536
    assert run_control.STAT_START_FIELD_INDEX == 19


# Revision 2: characterization of behavior the code already has (no red phase possible).


def _deny(pid):
    raise PermissionError(pid)


def test_process_alive_treats_a_leader_it_may_not_inspect_as_existing():
    fake = FakeOS({COORDINATOR_PID: (1, 1, COORDINATOR_START)})
    probe = dataclasses.replace(fake.probe(), getpgid=_deny)

    assert run_control.process_alive(probe, COORDINATOR_PID, COORDINATOR_START) is True


def test_stop_agent_group_does_not_kill_a_leader_it_may_not_inspect_after_sigterm():
    fake = agent_os()
    state = {"denied": False}

    def getpgid(pid):
        if state["denied"]:
            raise PermissionError(pid)
        return fake.getpgid(pid)

    fake.on_term = lambda system: state.update(denied=True)
    probe = dataclasses.replace(fake.probe(), getpgid=getpgid)

    assert run_control.stop_agent_group(probe, make_record(), GRACE_S, fake.wait) is True

    assert fake.signals == [(AGENT_PID, signal.SIGTERM)]


def test_run_control_guards_each_state_field_on_its_own(tmp_path):
    control = make_control(tmp_path)
    control.begin()
    with open(os.path.join(job_folder(tmp_path), "stop.json"), "w", encoding="utf-8") as handle:
        handle.write("{}")
    control._token = None

    assert control.stop_requested() is False

    control = make_control(tmp_path)
    control.begin()
    control._dir = None

    assert control.stop_requested() is False
    control.on_start("implementer")(AGENT_PID)
    assert control.registration_failed is True
