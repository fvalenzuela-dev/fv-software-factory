"""Shared fakes and builders for the ``run_control`` and ``stop`` tests."""

import os
import signal

import run_control

JOB = "demo-job"
OTHER_JOB = "other-job"
OWN_PID = 5000
PARENT_PID = 5001
OWN_GROUP = 5002
COORDINATOR_PID = 4242
AGENT_PID = 7000
GRANDCHILD_PID = 7001
AGENT_START = "start-agent"
COORDINATOR_START = "start-coordinator"
TOKEN = "0123456789abcdef0123456789abcdef"
OTHER_TOKEN = "fedcba9876543210fedcba9876543210"
NOW = "2026-12-06T10:00:00Z"
GRACE_S = 5.0


class FakeOS:
    """In-memory processes: ``pid -> (pgid, sid, start)``; records every call and signal."""

    def __init__(self, procs):
        self.procs = dict(procs)
        self.calls = []
        self.signals = []
        self.on_term = None
        self.on_wait = None
        self.term_error = None
        self.next_error = None
        self.alive_error = None
        self.wait_results = []

    def probe(self):
        return run_control.ProcessProbe(
            getpgid=self.getpgid,
            getsid=self.getsid,
            killpg=self.killpg,
            start_token=self.start_token,
            getpid=lambda: OWN_PID,
            getppid=lambda: PARENT_PID,
            getpgrp=lambda: OWN_GROUP,
        )

    def _look(self, name, pid):
        self.calls.append((name, pid))
        if self.next_error is not None:
            error, self.next_error = self.next_error, None
            raise error
        if pid not in self.procs:
            raise ProcessLookupError(pid)
        return self.procs[pid]

    def getpgid(self, pid):
        return self._look("getpgid", pid)[0]

    def getsid(self, pid):
        return self._look("getsid", pid)[1]

    def start_token(self, pid):
        self.calls.append(("start_token", pid))
        entry = self.procs.get(pid)
        return None if entry is None else entry[2]

    def group_alive(self, pgid):
        return any(entry[0] == pgid for entry in self.procs.values())

    def drop_group(self, pgid):
        self.procs = {p: e for p, e in self.procs.items() if e[0] != pgid}

    def killpg(self, pgid, sig):
        self.calls.append(("killpg", pgid, sig))
        if sig == 0:
            if self.alive_error is not None:
                raise self.alive_error
            if not self.group_alive(pgid):
                raise ProcessLookupError(pgid)
            return
        self.signals.append((pgid, sig))
        if sig == signal.SIGTERM and self.term_error is not None:
            raise self.term_error
        if not self.group_alive(pgid):
            raise ProcessLookupError(pgid)
        if sig == signal.SIGKILL:
            self.drop_group(pgid)
        elif self.on_term is not None:
            self.on_term(self)

    def wait(self, condition, timeout_s):
        self.calls.append(("wait", timeout_s))
        if self.on_wait is not None:
            self.on_wait(self)
        result = condition()
        self.wait_results.append(result)
        return result


def agent_os():
    return FakeOS({AGENT_PID: (AGENT_PID, AGENT_PID, AGENT_START)})


def make_record(agent_pid=AGENT_PID, agent_start=AGENT_START, with_agent=True):
    agent = run_control.AgentId("implementer", agent_pid, agent_start, NOW) if with_agent else None
    return run_control.PidsRecord(
        JOB, TOKEN, run_control.ProcessId(COORDINATOR_PID, COORDINATOR_START), agent
    )


def valid_data():
    return {
        "schema_version": 1,
        "job_id": JOB,
        "run_token": TOKEN,
        "coordinator": {"pid": COORDINATOR_PID, "start": COORDINATOR_START},
        "agent": {"name": "implementer", "pid": AGENT_PID, "start": AGENT_START, "started_at": NOW},
    }


def job_folder(root):
    return os.path.join(str(root), ".harness", "trabajos", JOB)


def write_pids(root, text):
    os.makedirs(job_folder(root), exist_ok=True)
    path = os.path.join(job_folder(root), "pids.json")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def control_probe(**overrides):
    options = {"getpid": lambda: COORDINATOR_PID, "start_token": lambda pid: "tok-%d" % pid}
    options.update(overrides)
    return run_control.ProcessProbe(**options)


def make_control(root, **kwargs):
    kwargs.setdefault("probe", control_probe())
    kwargs.setdefault("clock", lambda: NOW)
    return run_control.RunControl(str(root), JOB, **kwargs)
