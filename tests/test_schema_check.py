"""Tests for ``board/schema_check.py``: JSON Schema subset validator and plan rules."""

import copy
import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

import schema_check

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schemas" / "plan.schema.json"
SCRIPT_PATH = ROOT / "board" / "schema_check.py"
VALID_PLAN_PATH = ROOT / "tests" / "fixtures" / "plan_valid.json"

EXIT_OK = 0
EXIT_INVALID = 2


@pytest.fixture(scope="module")
def schema():
    """Return the real plan schema."""
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@pytest.fixture()
def plan():
    """Return a fresh, valid plan that each test may break."""
    return json.loads(VALID_PLAN_PATH.read_text(encoding="utf-8"))


def errors_for(schema, plan):
    """Return the errors of the full check (schema plus cross rules) for ``plan``."""
    return schema_check.check_plan(schema, plan)


def write_json(path, data):
    """Write ``data`` as JSON to ``path`` and return the path as text."""
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def guarded(func, *args):
    """Return ``func(*args)``, or a marker naming the exception it raised.

    A crash on malformed input is a wrong result, not an environment error, so the tests
    compare this marker instead of letting the exception escape.
    """
    try:
        return func(*args)
    except Exception as error:  # noqa: BLE001 - any crash is the wrong behavior under test
        return f"crash: {type(error).__name__}"


def test_valid_plan_has_no_errors(schema, plan):
    assert errors_for(schema, plan) == []


def test_real_schema_uses_only_supported_keywords(schema):
    assert schema_check.check_schema(schema) == []


def test_missing_required_property_names_its_path(schema, plan):
    del plan["stage"]["acceptance"]

    assert errors_for(schema, plan) == ["stage.acceptance: propiedad obligatoria ausente"]


def test_missing_required_root_property_names_the_key(schema, plan):
    del plan["goal"]

    assert errors_for(schema, plan) == ["goal: propiedad obligatoria ausente"]


def test_extra_property_is_rejected(schema, plan):
    plan["stage"]["extra"] = 1

    assert errors_for(schema, plan) == ["stage.extra: propiedad no permitida"]


def test_too_many_files_is_rejected(schema, plan):
    plan["stage"]["files"] = [{"path": f"f{n}.py", "change": "c"} for n in range(9)]

    assert errors_for(schema, plan) == ["stage.files: debe tener como máximo 8 elementos"]


def test_eight_files_is_accepted(schema, plan):
    plan["stage"]["files"] = [{"path": f"f{n}.py", "change": "c"} for n in range(8)]

    assert errors_for(schema, plan) == []


def test_no_files_is_rejected(schema, plan):
    plan["stage"]["files"] = []

    assert errors_for(schema, plan) == ["stage.files: debe tener al menos 1 elementos"]


def test_a_plan_with_many_files_and_many_estimated_lines_is_accepted(schema, plan):
    plan["stage"]["files"] = [
        {"path": "src/f%d.py" % index, "change": "Cambio %d." % index} for index in range(12)
    ]
    plan["stage"]["estimated_lines"] = 900

    assert errors_for(schema, plan) == []


def test_estimated_lines_at_limits_is_accepted(schema, plan):
    results = []
    for lines in (1, 400, 5000):
        plan["stage"]["estimated_lines"] = lines
        results.append(errors_for(schema, plan))

    assert results == [[], [], []]


def test_estimated_lines_below_minimum_is_rejected(schema, plan):
    plan["stage"]["estimated_lines"] = 0

    assert errors_for(schema, plan) == ["stage.estimated_lines: debe ser mayor o igual que 1"]


def test_estimated_lines_as_text_is_rejected(schema, plan):
    plan["stage"]["estimated_lines"] = "10"

    assert errors_for(schema, plan) == [
        "stage.estimated_lines: debe ser de tipo integer, no string"
    ]


def test_boolean_is_not_an_integer(schema, plan):
    plan["stage"]["estimated_lines"] = True

    assert errors_for(schema, plan) == [
        "stage.estimated_lines: debe ser de tipo integer, no boolean"
    ]


def test_unknown_test_type_is_rejected_by_enum(schema, plan):
    plan["stage"]["tests"]["types"] = ["humo"]

    [error] = errors_for(schema, plan)
    assert error.startswith("stage.tests.types[0]: debe ser uno de ")
    assert "'unit'" in error


def test_schema_version_other_than_one_is_rejected(schema, plan):
    plan["schema_version"] = 2

    assert errors_for(schema, plan) == ["schema_version: debe valer 1"]


def test_schema_version_true_is_not_the_constant_one(schema, plan):
    plan["schema_version"] = True

    errors = errors_for(schema, plan)
    assert "schema_version: debe valer 1" in errors


def test_tdd_without_cases_breaks_the_cross_rule(schema, plan):
    plan["stage"]["tests"]["cases"] = []

    assert errors_for(schema, plan) == [
        "stage.tests.cases: con tdd verdadero hace falta al menos un caso"
    ]


def test_no_tdd_without_cases_is_valid(schema, plan):
    plan["stage"]["tests"]["tdd"] = False
    plan["stage"]["tests"]["cases"] = []

    assert errors_for(schema, plan) == []


def test_docs_with_changes_and_reason_breaks_the_cross_rule(schema, plan):
    plan["stage"]["docs"]["no_change_reason"] = "no cambia nada"

    assert errors_for(schema, plan) == [
        "stage.docs: debe traer cambios o un motivo (no_change_reason), no los dos"
    ]


def test_docs_without_changes_nor_reason_breaks_the_cross_rule(schema, plan):
    plan["stage"]["docs"] = {"changes": [], "no_change_reason": None}

    assert errors_for(schema, plan) == [
        "stage.docs: debe traer cambios o un motivo (no_change_reason), no ninguno"
    ]


def test_docs_with_only_a_reason_is_valid(schema, plan):
    plan["stage"]["docs"] = {"changes": [], "no_change_reason": "solo cambia pruebas"}

    assert errors_for(schema, plan) == []


def test_load_type_with_null_load_breaks_the_cross_rule(schema, plan):
    plan["stage"]["tests"]["types"] = ["unit", "load"]

    assert errors_for(schema, plan) == [
        "stage.tests.load: es obligatorio si types incluye load"
    ]


def test_load_type_with_load_settings_is_valid(schema, plan):
    plan["stage"]["tests"]["types"] = ["load"]
    plan["stage"]["tests"]["load"] = {
        "users": 50,
        "duration_seconds": 60,
        "p95_ms": 300,
        "max_error_rate": 0.01,
    }

    assert errors_for(schema, plan) == []


def test_load_settings_are_validated_field_by_field(schema, plan):
    plan["stage"]["tests"]["types"] = ["load"]
    plan["stage"]["tests"]["load"] = {"users": 50, "duration_seconds": 60, "p95_ms": 300}

    assert errors_for(schema, plan) == [
        "stage.tests.load.max_error_rate: propiedad obligatoria ausente"
    ]


def test_null_load_without_load_type_is_valid(schema, plan):
    plan["stage"]["tests"]["load"] = None

    assert errors_for(schema, plan) == []


def test_critical_without_mutation_type_breaks_the_cross_rule(schema, plan):
    plan["stage"]["tests"]["critical"] = True
    plan["stage"]["tests"]["types"] = ["unit"]

    assert errors_for(schema, plan) == [
        "stage.tests.types: debe incluir mutation si critical es verdadero"
    ]


def test_critical_with_mutation_type_is_valid(schema, plan):
    plan["stage"]["tests"]["critical"] = True
    plan["stage"]["tests"]["types"] = ["unit", "mutation"]

    assert errors_for(schema, plan) == []


def test_not_critical_with_empty_types_is_valid(schema, plan):
    plan["stage"]["tests"]["critical"] = False
    plan["stage"]["tests"]["types"] = []

    assert errors_for(schema, plan) == []


def test_load_settings_without_load_type_break_the_cross_rule(schema, plan):
    plan["stage"]["tests"]["types"] = ["unit"]
    plan["stage"]["tests"]["load"] = {
        "users": 50,
        "duration_seconds": 60,
        "p95_ms": 300,
        "max_error_rate": 0.01,
    }

    assert errors_for(schema, plan) == [
        "stage.tests.types: debe incluir load si load trae umbrales"
    ]


def test_null_load_with_unit_type_is_valid(schema, plan):
    plan["stage"]["tests"]["types"] = ["unit"]
    plan["stage"]["tests"]["load"] = None

    assert errors_for(schema, plan) == []


def test_new_type_rules_do_not_fail_on_broken_shapes(schema, plan):
    plan["stage"]["tests"]["critical"] = "yes"
    plan["stage"]["tests"]["types"] = "unit"
    plan["stage"]["tests"]["load"] = {"users": 1}

    errors = guarded(errors_for, schema, plan)

    assert isinstance(errors, list)
    assert "stage.tests.critical: debe ser de tipo boolean, no string" in errors
    assert "stage.tests.types: debe ser de tipo array, no string" in errors


def test_cli_process_rejects_critical_plan_without_mutation(tmp_path, plan):
    plan["stage"]["tests"]["critical"] = True
    plan_file = write_json(tmp_path / "critico.json", plan)

    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT_PATH), "--schema", str(SCHEMA_PATH), "--file", plan_file],
        capture_output=True, text=True, check=False,
    )

    assert result.returncode == EXIT_INVALID
    assert result.stderr == (
        f"{plan_file}: stage.tests.types: debe incluir mutation si critical es verdadero\n"
    )


def test_all_errors_are_reported_not_only_the_first(schema, plan):
    plan["schema_version"] = 2
    del plan["stage"]["acceptance"]
    plan["stage"]["estimated_lines"] = 0

    assert errors_for(schema, plan) == [
        "schema_version: debe valer 1",
        "stage.estimated_lines: debe ser mayor o igual que 1",
        "stage.acceptance: propiedad obligatoria ausente",
    ]


def test_empty_text_and_empty_list_items_are_rejected(schema, plan):
    plan["title"] = ""
    plan["stage"]["acceptance"] = [""]

    assert errors_for(schema, plan) == [
        "title: debe tener al menos 1 caracteres",
        "stage.acceptance[0]: debe tener al menos 1 caracteres",
    ]


def test_context_requires_at_least_one_entry(schema, plan):
    plan["context"] = []

    assert errors_for(schema, plan) == ["context: debe tener al menos 1 elementos"]


def test_array_item_errors_name_their_index(schema, plan):
    plan["stage"]["files"][1] = {"path": "app/forms.py"}

    assert errors_for(schema, plan) == ["stage.files[1].change: propiedad obligatoria ausente"]


def test_root_that_is_not_an_object_names_the_root(schema):
    assert errors_for(schema, []) == ["(raíz): debe ser de tipo object, no array"]


def test_cross_rules_do_not_fail_on_broken_shapes(schema):
    broken = {"stage": {"tests": "no es un objeto", "docs": 5}}

    errors = errors_for(schema, broken)

    assert "stage.tests: debe ser de tipo object, no string" in errors
    assert "stage.docs: debe ser de tipo object, no integer" in errors


def test_cross_rules_survive_missing_stage(schema):
    errors = errors_for(schema, {"schema_version": 1})

    assert "stage: propiedad obligatoria ausente" in errors


def test_unsupported_keyword_is_reported_not_ignored():
    toy_schema = {"type": "string", "pattern": "^a"}

    assert schema_check.check_schema(toy_schema) == [
        "esquema: palabra clave no soportada: pattern"
    ]


def test_unsupported_keyword_in_nested_schema_names_its_path():
    toy_schema = {"type": "object", "properties": {"a": {"items": {"oneOf": []}}}}

    assert schema_check.check_schema(toy_schema) == [
        "esquema.a.items: palabra clave no soportada: oneOf"
    ]


def test_check_plan_returns_schema_errors_without_checking_the_data():
    toy_schema = {"$ref": "#/x"}

    assert schema_check.check_plan(toy_schema, 5) == ["esquema: palabra clave no soportada: $ref"]


def test_annotation_keywords_are_accepted():
    toy_schema = {"$schema": "x", "$id": "y", "title": "t", "description": "d", "type": "string"}

    assert schema_check.check_plan(toy_schema, "a") == []


def test_unknown_type_name_in_schema_is_reported():
    assert schema_check.check_schema({"type": "uuid"}) == ["esquema: tipo no soportado: uuid"]


def test_type_list_accepts_any_listed_type():
    toy_schema = {"type": ["string", "null"]}

    assert [schema_check.check_plan(toy_schema, value) for value in ("a", None)] == [[], []]
    assert schema_check.check_plan(toy_schema, 3) == [
        "(raíz): debe ser de tipo string o null, no integer"
    ]


@pytest.mark.parametrize(
    ("type_name", "good", "bad", "bad_name"),
    [
        ("object", {}, [], "array"),
        ("array", [], {}, "object"),
        ("string", "a", 1, "integer"),
        ("integer", 1, 1.5, "number"),
        ("number", 1.5, "1", "string"),
        ("number", 2, None, "null"),
        ("boolean", False, 0, "integer"),
        ("null", None, False, "boolean"),
    ],
)
def test_each_json_type_is_checked(type_name, good, bad, bad_name):
    toy_schema = {"type": type_name}

    assert schema_check.check_plan(toy_schema, good) == []
    assert schema_check.check_plan(toy_schema, bad) == [
        f"(raíz): debe ser de tipo {type_name}, no {bad_name}"
    ]


def test_boolean_is_not_a_number():
    assert schema_check.check_plan({"type": "number"}, True) == [
        "(raíz): debe ser de tipo number, no boolean"
    ]


def test_enum_is_type_aware():
    toy_schema = {"enum": [1, "a"]}

    assert schema_check.check_plan(toy_schema, 1) == []
    assert schema_check.check_plan(toy_schema, True) == ["(raíz): debe ser uno de 1, 'a'"]


def test_number_limits_are_inclusive_and_apply_to_numbers_only():
    toy_schema = {"minimum": 1, "maximum": 3}

    assert [schema_check.check_plan(toy_schema, value) for value in (1, 3, "x")] == [[], [], []]
    assert schema_check.check_plan(toy_schema, 0) == ["(raíz): debe ser mayor o igual que 1"]
    assert schema_check.check_plan(toy_schema, 4) == ["(raíz): debe ser menor o igual que 3"]


def test_array_and_string_limits_are_inclusive():
    array_schema = {"minItems": 1, "maxItems": 2}
    string_schema = {"minLength": 2}

    assert schema_check.check_plan(array_schema, [1]) == []
    assert schema_check.check_plan(array_schema, [1, 2]) == []
    assert schema_check.check_plan(string_schema, "ab") == []
    assert schema_check.check_plan(string_schema, "a") == ["(raíz): debe tener al menos 2 caracteres"]


def test_additional_properties_true_allows_unknown_keys():
    toy_schema = {"properties": {"a": {"type": "integer"}}, "additionalProperties": True}

    assert schema_check.check_plan(toy_schema, {"a": 1, "b": 2}) == []


def test_data_is_never_evaluated_or_executed():
    marker = "__import__('os').system('echo pwned')"
    toy_schema = {"type": "object", "properties": {"a": {"const": 1}}}

    errors = schema_check.check_plan(toy_schema, {"a": marker})

    assert errors == ["a: debe valer 1"]


def test_main_returns_zero_for_valid_plan(capsys):
    code = schema_check.main(["--schema", str(SCHEMA_PATH), "--file", str(VALID_PLAN_PATH)])

    captured = capsys.readouterr()
    assert (code, captured.err, captured.out) == (EXIT_OK, "", "")


def test_main_prints_one_error_per_line_prefixed_with_the_file(tmp_path, plan, capsys):
    del plan["stage"]["acceptance"]
    plan["stage"]["estimated_lines"] = 0
    plan_file = write_json(tmp_path / "plan.json", plan)

    code = schema_check.main(["--schema", str(SCHEMA_PATH), "--file", plan_file])

    assert code == EXIT_INVALID
    assert capsys.readouterr().err.splitlines() == [
        f"{plan_file}: stage.estimated_lines: debe ser mayor o igual que 1",
        f"{plan_file}: stage.acceptance: propiedad obligatoria ausente",
    ]


def test_main_reports_missing_file(tmp_path, capsys):
    missing = str(tmp_path / "no-existe.json")

    code = schema_check.main(["--schema", str(SCHEMA_PATH), "--file", missing])

    err = capsys.readouterr().err
    assert code == EXIT_INVALID
    assert err.startswith(f"{missing}: no se pudo leer el archivo")
    assert "Traceback" not in err


def test_main_reports_broken_json(tmp_path, capsys):
    broken = tmp_path / "roto.json"
    broken.write_text("{no es json", encoding="utf-8")

    code = schema_check.main(["--schema", str(SCHEMA_PATH), "--file", str(broken)])

    err = capsys.readouterr().err
    assert code == EXIT_INVALID
    assert err.startswith(f"{broken}: no es JSON válido")
    assert "Traceback" not in err


def test_main_reports_invalid_utf8(tmp_path, capsys):
    broken = tmp_path / "bytes.json"
    broken.write_bytes(b"\xff\xfe\x00")

    code = schema_check.main(["--schema", str(SCHEMA_PATH), "--file", str(broken)])

    assert code == EXIT_INVALID
    assert f"{broken}: no es JSON válido" in capsys.readouterr().err


def test_main_reports_too_deeply_nested_json(tmp_path, capsys):
    deep = tmp_path / "profundo.json"
    deep.write_text("[" * 100000, encoding="utf-8")

    code = schema_check.main(["--schema", str(SCHEMA_PATH), "--file", str(deep)])

    assert code == EXIT_INVALID
    assert f"{deep}: no es JSON válido" in capsys.readouterr().err


def test_main_reports_broken_schema_file(tmp_path, capsys):
    bad_schema = tmp_path / "schema.json"
    bad_schema.write_text("[", encoding="utf-8")

    code = schema_check.main(["--schema", str(bad_schema), "--file", str(VALID_PLAN_PATH)])

    assert code == EXIT_INVALID
    assert f"{bad_schema}: no es JSON válido" in capsys.readouterr().err


def test_main_reports_unsupported_keyword_of_the_schema_file(tmp_path, capsys):
    toy_schema = write_json(tmp_path / "toy.schema.json", {"type": "object", "pattern": "x"})

    code = schema_check.main(["--schema", toy_schema, "--file", str(VALID_PLAN_PATH)])

    assert code == EXIT_INVALID
    assert capsys.readouterr().err.splitlines() == [
        f"{toy_schema}: esquema: palabra clave no soportada: pattern"
    ]


def test_main_usage_error_exits_with_two(capsys):
    with pytest.raises(SystemExit) as raised:
        schema_check.main(["--schema", str(SCHEMA_PATH)])

    assert raised.value.code == EXIT_INVALID


def test_cli_process_accepts_valid_plan():
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT_PATH), "--schema", str(SCHEMA_PATH),
         "--file", str(VALID_PLAN_PATH)],
        capture_output=True, text=True, check=False,
    )

    assert (result.returncode, result.stdout, result.stderr) == (EXIT_OK, "", "")


def test_cli_process_rejects_broken_file_without_traceback(tmp_path):
    broken = tmp_path / "roto.json"
    broken.write_text("{", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT_PATH), "--schema", str(SCHEMA_PATH),
         "--file", str(broken)],
        capture_output=True, text=True, check=False,
    )

    assert result.returncode == EXIT_INVALID
    assert "Traceback" not in result.stderr
    assert result.stderr.startswith(f"{broken}: no es JSON válido")


def test_check_plan_does_not_mutate_its_inputs(schema, plan):
    schema_before = copy.deepcopy(schema)
    plan_before = copy.deepcopy(plan)

    schema_check.check_plan(schema, plan)

    assert (schema, plan) == (schema_before, plan_before)


def test_check_plan_reports_only_schema_errors_when_the_schema_is_unsupported(plan):
    plan["stage"]["tests"]["cases"] = []
    toy_schema = {"type": "object", "oneOf": []}

    assert schema_check.check_plan(toy_schema, plan) == [
        "esquema: palabra clave no soportada: oneOf"
    ]


def test_main_requires_the_schema_option(capsys):
    with pytest.raises(SystemExit) as raised:
        schema_check.main(["--file", str(VALID_PLAN_PATH)])

    assert raised.value.code == EXIT_INVALID
    assert "--schema" in capsys.readouterr().err


def test_main_help_describes_the_command_and_its_options(capsys):
    with pytest.raises(SystemExit) as raised:
        schema_check.main(["--help"])

    out = " ".join(capsys.readouterr().out.split())
    assert raised.value.code == EXIT_OK
    assert "FILE Valida un JSON contra un esquema (subconjunto de JSON Schema) y las reglas cruzadas del plan. " in out
    assert "--schema SCHEMA Ruta del esquema JSON --file FILE Ruta del JSON que se valida" in out


SHAPE_PREFIX = "esquema: forma no soportada: "
NOT_AN_OBJECT = "el esquema debe ser un objeto"
BAD_SHAPES = [
    pytest.param(True, SHAPE_PREFIX + NOT_AN_OBJECT, id="root-is-a-boolean"),
    pytest.param([], SHAPE_PREFIX + NOT_AN_OBJECT, id="root-is-a-list"),
    pytest.param(
        {"properties": {"a": True}},
        "esquema.a: forma no soportada: " + NOT_AN_OBJECT,
        id="property-schema-is-a-boolean",
    ),
    pytest.param(
        {"items": [{"type": "string"}]},
        "esquema.items: forma no soportada: " + NOT_AN_OBJECT,
        id="items-is-a-list",
    ),
    pytest.param(
        {"type": {"x": 1}},
        SHAPE_PREFIX + "type debe ser un nombre o una lista no vacía de nombres",
        id="type-is-a-dict",
    ),
    pytest.param(
        {"type": ["string", {}]},
        SHAPE_PREFIX + "type debe ser un nombre o una lista no vacía de nombres",
        id="type-list-has-a-dict",
    ),
    pytest.param(
        {"type": []},
        SHAPE_PREFIX + "type debe ser un nombre o una lista no vacía de nombres",
        id="type-is-an-empty-list",
    ),
    pytest.param(
        {"minItems": -1},
        SHAPE_PREFIX + "minItems debe ser un entero no negativo",
        id="min-items-is-negative",
    ),
    pytest.param(
        {"maxItems": -2},
        SHAPE_PREFIX + "maxItems debe ser un entero no negativo",
        id="max-items-is-negative",
    ),
    pytest.param(
        {"minLength": -3},
        SHAPE_PREFIX + "minLength debe ser un entero no negativo",
        id="min-length-is-negative",
    ),
    pytest.param(
        {"additionalProperties": {"type": "string"}},
        SHAPE_PREFIX + "additionalProperties debe ser verdadero o falso",
        id="additional-properties-is-a-schema",
    ),
    pytest.param(
        {"properties": [1]},
        SHAPE_PREFIX + "properties debe ser un objeto",
        id="properties-is-a-list",
    ),
    pytest.param(
        {"required": "a"},
        SHAPE_PREFIX + "required debe ser una lista de textos",
        id="required-is-a-string",
    ),
    pytest.param(
        {"required": [1]},
        SHAPE_PREFIX + "required debe ser una lista de textos",
        id="required-has-a-number",
    ),
    pytest.param(
        {"enum": "abc"}, SHAPE_PREFIX + "enum debe ser una lista", id="enum-is-a-string"
    ),
    pytest.param(
        {"minItems": "1"}, SHAPE_PREFIX + "minItems debe ser un entero no negativo", id="min-items-is-text"
    ),
    pytest.param(
        {"maxItems": True}, SHAPE_PREFIX + "maxItems debe ser un entero no negativo", id="max-items-is-boolean"
    ),
    pytest.param(
        {"minLength": 1.5}, SHAPE_PREFIX + "minLength debe ser un entero no negativo", id="min-length-is-float"
    ),
    pytest.param(
        {"minimum": "0"}, SHAPE_PREFIX + "minimum debe ser un número", id="minimum-is-text"
    ),
    pytest.param(
        {"maximum": None}, SHAPE_PREFIX + "maximum debe ser un número", id="maximum-is-null"
    ),
]


@pytest.mark.parametrize(("bad_schema", "message"), BAD_SHAPES)
def test_check_schema_reports_unsupported_shapes(bad_schema, message):
    assert guarded(schema_check.check_schema, bad_schema) == [message]


@pytest.mark.parametrize(("bad_schema", "message"), BAD_SHAPES)
def test_check_plan_stops_on_unsupported_shapes(bad_schema, message, plan):
    assert guarded(schema_check.check_plan, bad_schema, plan) == [message]


@pytest.mark.parametrize(("bad_schema", "message"), BAD_SHAPES)
def test_main_exits_with_two_and_no_traceback_on_unsupported_shapes(
    tmp_path, bad_schema, message, capsys
):
    schema_file = write_json(tmp_path / "schema.json", bad_schema)

    code = guarded(schema_check.main, ["--schema", schema_file, "--file", str(VALID_PLAN_PATH)])

    assert code == EXIT_INVALID
    assert capsys.readouterr().err.splitlines() == [f"{schema_file}: {message}"]


def test_zero_counts_are_supported():
    assert schema_check.check_schema({"minItems": 0, "maxItems": 0, "minLength": 0}) == []


def test_numeric_limits_accept_floats_and_integers():
    assert schema_check.check_schema({"minimum": 0, "maximum": 1.5}) == []


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_main_rejects_non_json_constants_in_the_plan(tmp_path, plan, constant, capsys):
    plan["stage"]["tests"]["types"] = ["load"]
    plan["stage"]["tests"]["load"] = {
        "users": 50,
        "duration_seconds": 60,
        "p95_ms": 300,
        "max_error_rate": 0.5,
    }
    text = json.dumps(plan).replace("0.5", constant)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(text, encoding="utf-8")

    code = schema_check.main(["--schema", str(SCHEMA_PATH), "--file", str(plan_file)])

    assert code == EXIT_INVALID
    assert capsys.readouterr().err.splitlines() == [
        f"{plan_file}: no es JSON válido ({constant} no es un valor JSON válido)"
    ]


def top_level_calls(calls):
    """Count the ``check_schema`` calls made with only the schema (recursion passes a path)."""
    return calls.count(1)


def test_main_checks_the_schema_only_once(monkeypatch):
    calls = []
    real_check_schema = schema_check.check_schema
    monkeypatch.setattr(
        schema_check,
        "check_schema",
        lambda *args, **kwargs: calls.append(len(args)) or real_check_schema(*args, **kwargs),
    )

    code = schema_check.main(["--schema", str(SCHEMA_PATH), "--file", str(VALID_PLAN_PATH)])

    assert (code, top_level_calls(calls)) == (EXIT_OK, 1)


def test_check_plan_checks_the_schema_only_once(monkeypatch, schema, plan):
    calls = []
    real_check_schema = schema_check.check_schema
    monkeypatch.setattr(
        schema_check,
        "check_schema",
        lambda *args, **kwargs: calls.append(len(args)) or real_check_schema(*args, **kwargs),
    )

    schema_check.check_plan(schema, plan)

    assert top_level_calls(calls) == 1


def test_the_schema_sets_no_upper_bound_on_the_stage_size(schema):
    stage_properties = schema["properties"]["stage"]["properties"]

    assert "maxItems" not in stage_properties["files"]
    assert "maximum" not in stage_properties["estimated_lines"]


def test_script_guard_runs_main_and_exits_with_its_code(monkeypatch):
    monkeypatch.setattr(
        sys, "argv", [str(SCRIPT_PATH), "--schema", str(SCHEMA_PATH), "--file", str(VALID_PLAN_PATH)]
    )

    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT_PATH), run_name="__main__")

    assert raised.value.code == EXIT_OK


def test_check_json_accepts_a_valid_document():
    toy_schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}}}

    assert schema_check.check_json(toy_schema, {"a": "x"}) == []


def test_check_json_reports_the_same_errors_as_check_plan_with_the_field_path():
    toy_schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}}}
    document = {"a": 5}

    errors = schema_check.check_json(toy_schema, document)

    assert errors == ["a: debe ser de tipo string, no integer"]
    assert errors == schema_check.check_plan(toy_schema, document)


def test_check_json_returns_only_the_schema_error_for_an_unsupported_keyword():
    assert schema_check.check_json({"$ref": "#/x"}, 5) == [
        "esquema: palabra clave no soportada: $ref"
    ]


def test_check_json_does_not_apply_plan_rules_but_check_plan_does(schema, plan):
    plan["stage"]["tests"]["critical"] = True
    plan["stage"]["tests"]["types"] = ["unit"]

    assert schema_check.check_json(schema, plan) == []
    assert schema_check.check_plan(schema, plan) != []
