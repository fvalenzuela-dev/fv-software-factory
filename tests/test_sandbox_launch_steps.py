"""Tests of ``sandbox/launch_steps.py``: the preparation steps the launcher measures and ``run.py`` reads."""

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import launch_steps

START = datetime(2026, 12, 12, 10, 0, 0, tzinfo=timezone.utc)
STARTED_TEXT = "2026-12-12T10:00:00.000Z"
ENDED_TEXT = "2026-12-12T10:00:02.500Z"


class FakeClocks:
    """Wall and monotonic clocks that move only when the test says so."""

    def __init__(self):
        self.seconds = 0.0

    def wall(self):
        return datetime.fromtimestamp(START.timestamp() + self.seconds, tz=timezone.utc)

    def monotonic(self):
        return self.seconds


def valid_item(**changes):
    item = {
        "step": "clone",
        "started_at": STARTED_TEXT,
        "ended_at": ENDED_TEXT,
        "duration_s": 2.5,
        "result": "ok",
    }
    item.update(changes)
    return item


def document(*items):
    return json.dumps({"schema_version": 1, "steps": list(items)})


def test_format_time_gives_iso_utc_with_milliseconds():
    assert launch_steps.format_time(START) == STARTED_TEXT


def test_collector_records_name_times_duration_and_ok_result():
    clocks = FakeClocks()
    collector = launch_steps.StepCollector(clocks.wall, clocks.monotonic)

    mark = collector.begin()
    clocks.seconds += 2.5
    collector.end("clone", mark, True)

    assert collector.steps == [launch_steps.LaunchStep("clone", STARTED_TEXT, ENDED_TEXT, 2.5, "ok")]


def test_collector_records_a_failed_step():
    clocks = FakeClocks()
    collector = launch_steps.StepCollector(clocks.wall, clocks.monotonic)

    collector.end("firewall", collector.begin(), False)

    assert [step.result for step in collector.steps] == ["failed"]


def test_collector_ignores_a_broken_clock():
    def broken():
        raise RuntimeError("clock")

    collector = launch_steps.StepCollector(broken, broken)

    mark = collector.begin()
    collector.end("clone", mark, True)

    assert mark is None
    assert collector.steps == []


def test_collector_ignores_a_clock_that_breaks_at_the_end():
    clocks = FakeClocks()
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError("clock")
        return START

    collector = launch_steps.StepCollector(flaky, clocks.monotonic)

    collector.end("clone", collector.begin(), True)

    assert collector.steps == []


def test_dumps_and_parse_steps_round_trip():
    step = launch_steps.LaunchStep("viewer", STARTED_TEXT, ENDED_TEXT, 1.5, "failed")

    assert launch_steps.parse_steps(launch_steps.dumps([step])) == [step]


def test_dumps_carries_the_schema_version():
    assert json.loads(launch_steps.dumps([]))["schema_version"] == launch_steps.SCHEMA_VERSION


def test_parse_steps_keeps_only_the_valid_steps():
    text = document(
        valid_item(step="/home/user/secret"),
        valid_item(duration_s=-1),
        valid_item(step="mkdir"),
    )

    assert [step.step for step in launch_steps.parse_steps(text)] == ["mkdir"]


def test_parse_steps_rejects_each_invalid_field():
    invalid = [
        valid_item(step="unknown"),
        valid_item(step=3),
        valid_item(result="done"),
        valid_item(started_at="yesterday"),
        valid_item(ended_at=7),
        valid_item(duration_s=True),
        valid_item(duration_s="2"),
        valid_item(duration_s=-0.5),
        valid_item(duration_s=1e999),
        "not an object",
    ]

    assert launch_steps.parse_steps(document(*invalid)) == []


def test_parse_steps_accepts_an_integer_duration_and_zero():
    steps = launch_steps.parse_steps(document(valid_item(duration_s=0), valid_item(duration_s=3)))

    assert [step.duration_s for step in steps] == [0.0, 3.0]


def test_parse_steps_rejects_broken_json_nan_and_other_shapes():
    nan_text = '{"schema_version": 1, "steps": [{"duration_s": NaN}]}'
    texts = [
        "{",
        nan_text,
        "[]",
        json.dumps({"schema_version": 2, "steps": [valid_item()]}),
        json.dumps({"schema_version": 1, "steps": "x"}),
    ]

    assert [launch_steps.parse_steps(text) for text in texts] == [[]] * len(texts)


def test_parse_steps_caps_the_number_of_steps():
    items = [valid_item() for _ in range(launch_steps.MAX_STEPS + 5)]

    assert len(launch_steps.parse_steps(document(*items))) == launch_steps.MAX_STEPS


def test_parse_steps_never_returns_a_non_finite_duration():
    steps = launch_steps.parse_steps(document(valid_item()))

    assert all(math.isfinite(step.duration_s) for step in steps)


def test_read_steps_reads_a_regular_file(tmp_path: Path):
    path = tmp_path / "steps.json"
    path.write_text(document(valid_item()), encoding="utf-8")

    assert [step.step for step in launch_steps.read_steps(str(path))] == ["clone"]


def test_read_steps_ignores_a_missing_file(tmp_path: Path):
    assert launch_steps.read_steps(str(tmp_path / "missing.json")) == []


def test_read_steps_ignores_a_symbolic_link(tmp_path: Path):
    target = tmp_path / "target.json"
    target.write_text(document(valid_item()), encoding="utf-8")
    link = tmp_path / "link.json"
    os.symlink(target, link)

    assert launch_steps.read_steps(str(link)) == []


def test_read_steps_ignores_a_folder(tmp_path: Path):
    assert launch_steps.read_steps(str(tmp_path)) == []


def test_read_steps_ignores_a_file_over_the_limit(tmp_path: Path):
    path = tmp_path / "big.json"
    path.write_text(document(valid_item()) + " " * launch_steps.MAX_FILE_BYTES, encoding="utf-8")

    assert launch_steps.read_steps(str(path)) == []


def test_read_steps_ignores_a_file_that_is_not_utf8(tmp_path: Path):
    path = tmp_path / "binary.json"
    path.write_bytes(b"\xff\xfe\x00")

    assert launch_steps.read_steps(str(path)) == []
