"""Unit tests for ``coordinator/planning.py``: reading the plan, its digest and the planning phase."""

import hashlib
import json
import os
from pathlib import Path

import pytest

import planning
import request
import schema_check

ROOT = Path(__file__).resolve().parent.parent
PLAN_FIXTURE = ROOT / "tests" / "fixtures" / "plan_valid.json"
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
JOB_ID = "campo-telefono"
BRANCH = "feature/campo-telefono"
OLD_DIGEST = "0" * 64


def make_request():
    return request.parse_request(json.loads(REQUEST_FIXTURE.read_text(encoding="utf-8")))


def plan_data(**changes):
    data = json.loads(PLAN_FIXTURE.read_text(encoding="utf-8"))
    data["id"] = JOB_ID
    data["branch"] = BRANCH
    data.update(changes)
    return data


def write_plan(tmp_path, data=None, name="plan.json"):
    path = tmp_path / name
    path.write_text(json.dumps(plan_data() if data is None else data), encoding="utf-8")
    return str(path)


def read(path, before=OLD_DIGEST, schema=None):
    return planning.read_plan(path, make_request(), before, schema)


# ---------------------------------------------------------------- constants and imports


def test_plan_schema_path_points_to_the_plan_schema():
    assert planning.PLAN_SCHEMA_PATH == str(ROOT / "schemas" / "plan.schema.json")
    assert os.path.isfile(planning.PLAN_SCHEMA_PATH)


def test_schema_check_path_points_to_the_validator():
    assert planning.SCHEMA_CHECK_PATH == str(ROOT / "board" / "schema_check.py")
    assert os.path.isfile(planning.SCHEMA_CHECK_PATH)


def test_max_plan_bytes_is_two_hundred_thousand():
    assert planning.MAX_PLAN_BYTES == 200_000


def test_gates_does_not_import_planning():
    source = (ROOT / "coordinator" / "gates.py").read_text(encoding="utf-8")

    assert "import planning" not in source


# ---------------------------------------------------------------- file_digest


def test_file_digest_is_the_sha256_of_the_bytes(tmp_path):
    path = tmp_path / "plan.json"
    path.write_bytes(b"contenido")

    assert planning.file_digest(str(path)) == hashlib.sha256(b"contenido").hexdigest()


def test_file_digest_differs_for_different_contents(tmp_path):
    first = tmp_path / "a.json"
    second = tmp_path / "b.json"
    first.write_bytes(b"uno")
    second.write_bytes(b"dos")

    assert planning.file_digest(str(first)) != planning.file_digest(str(second))


def test_file_digest_of_a_missing_file_is_none(tmp_path):
    assert planning.file_digest(str(tmp_path / "no-existe.json")) is None


def test_file_digest_of_a_link_is_none(tmp_path):
    target = tmp_path / "real.json"
    target.write_bytes(b"x")
    link = tmp_path / "link.json"
    link.symlink_to(target)

    assert planning.file_digest(str(link)) is None


def test_file_digest_of_a_folder_is_none(tmp_path):
    assert planning.file_digest(str(tmp_path)) is None


def test_file_digest_of_a_file_over_the_limit_is_none(tmp_path):
    path = tmp_path / "big.json"
    path.write_bytes(b"a" * (planning.MAX_PLAN_BYTES + 1))

    assert planning.file_digest(str(path)) is None


def test_file_digest_of_a_file_at_the_limit_is_its_hash(tmp_path):
    path = tmp_path / "limit.json"
    path.write_bytes(b"a" * planning.MAX_PLAN_BYTES)

    assert planning.file_digest(str(path)) == hashlib.sha256(b"a" * planning.MAX_PLAN_BYTES).hexdigest()


def test_file_digest_with_an_os_error_on_open_is_none(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    path.write_bytes(b"x")

    def fail(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr("builtins.open", fail)

    assert planning.file_digest(str(path)) is None


# ---------------------------------------------------------------- read_plan: happy path


def test_read_plan_returns_the_plan_of_the_stage(tmp_path):
    reading = read(write_plan(tmp_path))

    assert reading.errors == ()
    plan = reading.plan
    assert plan.path.endswith("plan.json")
    assert plan.stage_name == "Validar el correo"
    assert plan.files == ("app/validators.py", "app/forms.py")
    assert plan.tdd is True
    assert plan.critical is False
    assert plan.verification == ("python -m pytest",)
    assert plan.blockers == ()


def test_read_plan_with_a_different_previous_digest_is_valid(tmp_path):
    path = write_plan(tmp_path)

    reading = read(path, before=hashlib.sha256(b"otro").hexdigest())

    assert reading.errors == ()
    assert reading.plan is not None


def test_read_plan_without_a_previous_digest_is_valid(tmp_path):
    assert read(write_plan(tmp_path), before=None).errors == ()


def test_read_plan_with_blockers_returns_them_without_errors(tmp_path):
    reading = read(write_plan(tmp_path, plan_data(blockers=["falta X"])))

    assert reading.errors == ()
    assert reading.plan.blockers == ("falta X",)


def test_read_plan_uses_the_schema_it_is_given(tmp_path):
    schema = schema_check.read_json(planning.PLAN_SCHEMA_PATH)

    assert read(write_plan(tmp_path), schema=schema).errors == ()


# ---------------------------------------------------------------- read_plan: errors


def assert_invalid(reading, *fragments):
    assert reading.plan is None
    assert reading.errors
    joined = " | ".join(reading.errors)
    for fragment in fragments:
        assert fragment in joined


def test_read_plan_of_a_missing_file_says_so(tmp_path):
    reading = read(str(tmp_path / "no-existe.json"))

    assert_invalid(reading, planning.MISSING_PLAN_MESSAGE.format(path=str(tmp_path / "no-existe.json")))
    assert len(reading.errors) == 1


def test_read_plan_of_a_link_does_not_read_the_target(tmp_path):
    target = write_plan(tmp_path, name="real.json")
    link = tmp_path / "link.json"
    link.symlink_to(target)

    reading = read(str(link))

    assert_invalid(reading, planning.NOT_REGULAR_PLAN_MESSAGE.format(path=str(link)))
    assert len(reading.errors) == 1


def test_read_plan_of_a_folder_is_not_regular(tmp_path):
    assert_invalid(read(str(tmp_path)), planning.NOT_REGULAR_PLAN_MESSAGE.format(path=str(tmp_path)))


def test_read_plan_over_the_limit_is_too_big_and_is_not_parsed(tmp_path):
    path = tmp_path / "plan.json"
    path.write_bytes(b"a" * (planning.MAX_PLAN_BYTES + 1))

    reading = read(str(path))

    assert_invalid(reading, planning.PLAN_TOO_BIG_MESSAGE.format(path=str(path), limit=planning.MAX_PLAN_BYTES))
    assert len(reading.errors) == 1


def test_read_plan_at_the_limit_with_broken_json_only_reports_the_json(tmp_path):
    path = tmp_path / "plan.json"
    path.write_bytes(b"{" + b" " * (planning.MAX_PLAN_BYTES - 1))

    reading = read(str(path))

    assert reading.plan is None
    assert len(reading.errors) == 1
    assert "no es JSON válido" in reading.errors[0]


def test_read_plan_with_the_same_digest_says_the_planner_did_not_write_it(tmp_path):
    path = write_plan(tmp_path)

    reading = read(path, before=planning.file_digest(path))

    assert_invalid(reading, planning.NOT_REWRITTEN_MESSAGE.format(path=path))
    assert len(reading.errors) == 1


def test_read_plan_with_broken_json_is_invalid(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text("{no es json", encoding="utf-8")

    assert_invalid(read(str(path)), "no es JSON válido")


def test_read_plan_with_nan_is_invalid(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text('{"schema_version": NaN}', encoding="utf-8")

    assert_invalid(read(str(path)), "NaN no es un valor JSON válido")


def test_read_plan_without_a_stage_reports_the_field(tmp_path):
    data = plan_data()
    del data["stage"]

    assert_invalid(read(write_plan(tmp_path, data)), "stage")


def test_read_plan_critical_without_mutation_is_invalid(tmp_path):
    data = plan_data()
    data["stage"]["tests"]["critical"] = True

    assert_invalid(read(write_plan(tmp_path, data)), "mutation")


def test_read_plan_with_another_id_names_both(tmp_path):
    reading = read(write_plan(tmp_path, plan_data(id="otro-id")))

    assert_invalid(
        reading, planning.ID_MISMATCH_MESSAGE.format(found="otro-id", expected=JOB_ID),
    )
    assert len(reading.errors) == 1


def test_read_plan_with_another_branch_names_both(tmp_path):
    reading = read(write_plan(tmp_path, plan_data(branch="feature/otra")))

    assert_invalid(
        reading, planning.BRANCH_MISMATCH_MESSAGE.format(found="feature/otra", expected=BRANCH),
    )
    assert len(reading.errors) == 1


def test_read_plan_reports_every_problem_at_once(tmp_path):
    data = plan_data(id="otro-id", branch="feature/otra")
    del data["stage"]

    reading = read(write_plan(tmp_path, data))

    assert reading.plan is None
    joined = " | ".join(reading.errors)
    assert "stage" in joined
    assert "otro-id" in joined
    assert "feature/otra" in joined


def test_read_plan_with_an_id_that_is_not_text_does_not_raise(tmp_path):
    reading = read(write_plan(tmp_path, plan_data(id=7)))

    assert reading.plan is None
    assert "7" in " | ".join(reading.errors)


def test_read_plan_that_is_not_an_object_is_invalid(tmp_path):
    assert_invalid(read(write_plan(tmp_path, [1, 2])))


def test_read_plan_with_an_unreadable_schema_says_it_is_not_available(tmp_path, monkeypatch):
    path = write_plan(tmp_path)
    monkeypatch.setattr(planning, "PLAN_SCHEMA_PATH", str(tmp_path / "no-esquema.json"))

    reading = read(path)

    assert_invalid(reading, "esquema no disponible")
    assert len(reading.errors) == 1
