"""Unit tests for ``coordinator/request.py``: no git, no processes, no network."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import board
import request
import schema_check

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schemas" / "request.schema.json"
SCHEMA_CHECK_SCRIPT = ROOT / "board" / "schema_check.py"
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "request_valid.json"

SLUG = "campo-telefono"
TICKET = "LLT-101"
EXIT_OK = 0
MAX_SLUG_LENGTH = 60


@pytest.fixture()
def data():
    """Return a fresh valid request that each test may break."""
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def errors_of(data):
    """Return the rejection reasons of ``data``, failing if it is accepted."""
    with pytest.raises(request.RequestError) as caught:
        request.parse_request(data)
    return caught.value.errors


def joined(errors):
    """Return all reasons as one text, to look for field names."""
    return "\n".join(errors)


# check_json against the real schema

def test_real_schema_uses_only_supported_keywords():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    assert schema_check.check_schema(schema) == []


def test_fixture_is_valid_with_the_cli():
    result = subprocess.run(
        [sys.executable, str(SCHEMA_CHECK_SCRIPT), "--schema", str(SCHEMA_PATH), "--file", str(FIXTURE_PATH)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == EXIT_OK, result.stderr


# happy path

def test_minimal_request_gets_derived_values_and_default_limits(data):
    result = request.parse_request(data)

    assert result.id == SLUG
    assert result.branch == f"feature/{SLUG}"
    assert result.kind == "feature"
    assert result.path == "completo"
    assert result.path_declared is False
    assert result.diff_mode == "stage"
    assert result.limits == request.Limits(
        budget_usd=request.DEFAULT_BUDGET_USD,
        agent_timeout_s=request.DEFAULT_AGENT_TIMEOUT_S,
        total_timeout_s=request.DEFAULT_TOTAL_TIMEOUT_S,
    )


def test_default_limits_match_the_approved_values():
    assert request.DEFAULT_BUDGET_USD == 20
    assert request.DEFAULT_AGENT_TIMEOUT_S == 900
    assert request.DEFAULT_TOTAL_TIMEOUT_S == 3600


def test_ticket_and_fix_kind_shape_id_and_branch(data):
    data["ticket"] = TICKET
    data["kind"] = "fix"

    result = request.parse_request(data)

    assert result.id == f"{TICKET}-{SLUG}"
    assert result.branch == f"fix/{TICKET}-{SLUG}"
    assert result.ticket == TICKET


def test_null_ticket_is_like_no_ticket(data):
    data["ticket"] = None

    result = request.parse_request(data)

    assert result.id == SLUG
    assert result.ticket is None


def test_direct_path_is_declared_and_uses_direct_diff_mode(data):
    data["path"] = "directo"

    result = request.parse_request(data)

    assert result.path == "directo"
    assert result.path_declared is True
    assert result.diff_mode == "direct"


def test_complete_path_declared(data):
    data["path"] = "completo"

    result = request.parse_request(data)

    assert result.path == "completo"
    assert result.path_declared is True
    assert result.diff_mode == "stage"


def test_null_path_resolves_to_complete(data):
    data["path"] = None

    result = request.parse_request(data)

    assert result.path == "completo"
    assert result.path_declared is False


def test_limits_are_used_as_given(data):
    data["limits"] = {"budget_usd": 2.5, "agent_timeout_s": 100, "total_timeout_s": 200}

    result = request.parse_request(data)

    assert result.limits == request.Limits(budget_usd=2.5, agent_timeout_s=100, total_timeout_s=200)


def test_partial_limits_keep_the_other_defaults(data):
    data["limits"] = {"budget_usd": 1}

    result = request.parse_request(data)

    assert result.limits.budget_usd == 1
    assert result.limits.agent_timeout_s == request.DEFAULT_AGENT_TIMEOUT_S
    assert result.limits.total_timeout_s == request.DEFAULT_TOTAL_TIMEOUT_S


def test_acceptance_is_a_tuple_in_the_same_order(data):
    result = request.parse_request(data)

    assert result.acceptance == tuple(data["acceptance"])
    assert result.title == data["title"]
    assert result.description == data["description"]


def test_agent_timeout_equal_to_total_is_accepted(data):
    data["limits"] = {"agent_timeout_s": 500, "total_timeout_s": 500}

    assert request.parse_request(data).limits.agent_timeout_s == 500


def test_integer_limits_are_numbers(data):
    data["limits"] = {"budget_usd": 2}

    assert request.parse_request(data).limits.budget_usd == 2


def test_agent_timeout_below_the_default_total_is_accepted(data):
    data["limits"] = {"agent_timeout_s": 1000}

    assert request.parse_request(data).limits.agent_timeout_s == 1000


# schema rejections

@pytest.mark.parametrize("field", ["slug", "kind", "title", "description", "acceptance"])
def test_missing_required_field_names_it(data, field):
    del data[field]

    assert field in joined(errors_of(data))


def test_empty_acceptance_is_rejected(data):
    data["acceptance"] = []

    assert any("acceptance" in error and "al menos 1" in error for error in errors_of(data))


@pytest.mark.parametrize(("field", "value"), [("kind", "chore"), ("path", "rapido")])
def test_enum_violation_names_the_field(data, field, value):
    data[field] = value

    assert any(error.startswith(f"{field}:") and "debe ser uno de" in error for error in errors_of(data))


def test_unknown_key_in_the_root_is_rejected(data):
    data["prioridad"] = "alta"

    assert "prioridad: propiedad no permitida" in errors_of(data)


def test_unknown_key_in_limits_is_rejected(data):
    data["limits"] = {"max_turns": 3}

    assert "limits.max_turns: propiedad no permitida" in errors_of(data)


def test_wrong_schema_version_is_rejected(data):
    data["schema_version"] = 2

    assert any(error.startswith("schema_version:") and "debe valer" in error for error in errors_of(data))


def test_boolean_limit_is_not_a_number(data):
    data["limits"] = {"budget_usd": True}

    assert any(error.startswith("limits.budget_usd:") and "tipo" in error for error in errors_of(data))


@pytest.mark.parametrize("document", [[], "texto", None, 5])
def test_non_object_document_is_rejected_without_crashing(document):
    errors = errors_of(document)

    assert errors and "object" in joined(errors)


def test_several_schema_problems_are_all_reported(data):
    del data["title"]
    data["kind"] = "chore"
    data["acceptance"] = []

    text = joined(errors_of(data))

    assert "title" in text
    assert "kind" in text
    assert "acceptance" in text


# code rules

@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("title", "   ", "title"),
        ("description", "\n", "description"),
        ("acceptance", ["bien", " "], "acceptance[1]"),
    ],
)
def test_blank_text_is_rejected_naming_the_field(data, field, value, expected):
    data[field] = value

    assert any(expected in error and "en blanco" in error for error in errors_of(data))


@pytest.mark.parametrize(
    "slug",
    [
        "Campo",
        "teléfono",
        "ñandu",
        "con espacio",
        "con_guion_bajo",
        "con/barra",
        "-inicio",
        "final-",
        "doble--guion",
        "a" * (MAX_SLUG_LENGTH + 1),
    ],
)
def test_invalid_slug_is_rejected(data, slug):
    data["slug"] = slug

    assert any(error.startswith("slug") for error in errors_of(data))


def test_slug_of_maximum_length_is_accepted(data):
    data["slug"] = "a" * MAX_SLUG_LENGTH

    assert request.parse_request(data).id == "a" * MAX_SLUG_LENGTH


@pytest.mark.parametrize("ticket", ["llt-101", "LLT", "LLT101", ""])
def test_invalid_ticket_is_rejected(data, ticket):
    data["ticket"] = ticket

    assert any(error.startswith("ticket") for error in errors_of(data))


@pytest.mark.parametrize("value", [0, -1])
@pytest.mark.parametrize("field", ["budget_usd", "agent_timeout_s", "total_timeout_s"])
def test_non_positive_limit_is_rejected(data, field, value):
    data["limits"] = {field: value}

    assert any(error.startswith(f"limits.{field}") and "mayor que 0" in error for error in errors_of(data))


def test_infinite_limit_is_rejected(data):
    data["limits"] = json.loads('{"budget_usd": 1e999}')

    assert any(error.startswith("limits.budget_usd") and "finito" in error for error in errors_of(data))


@pytest.mark.parametrize("field", ["budget_usd", "agent_timeout_s", "total_timeout_s"])
def test_huge_integer_limit_is_rejected_instead_of_crashing(data, field):
    data["limits"] = {field: 10**400}

    assert any(error.startswith(f"limits.{field}") for error in errors_of(data))


def test_non_numeric_limit_is_reported_once_by_the_schema(data):
    data["limits"] = {"budget_usd": "mucho"}

    errors = errors_of(data)

    assert len(errors) == 1
    assert errors[0].startswith("limits.budget_usd:")


@pytest.mark.parametrize(("field", "value"), [("slug", "abc\n"), ("ticket", "LLT-101\n")])
def test_trailing_newline_is_rejected_by_the_name_rule(data, field, value):
    data[field] = value

    errors = errors_of(data)

    assert any(error.startswith(field) for error in errors)
    assert not any("no es válida para un plan" in error for error in errors)


def test_agent_timeout_above_the_derived_total_is_rejected(data):
    data["limits"] = {"agent_timeout_s": 4000}

    assert any("agent_timeout_s" in error and "total_timeout_s" in error for error in errors_of(data))


def test_protected_branch_uses_the_board_rule(data):
    data["slug"] = "main"

    message = board.INVALID_BRANCH_MESSAGE.format(
        value="feature/main", protected=", ".join(board.PROTECTED_BRANCHES)
    )
    assert message in errors_of(data)


def test_schema_and_code_rules_are_reported_together(data):
    data["kind"] = "chore"
    data["slug"] = "Mayuscula"

    errors = errors_of(data)

    assert any(error.startswith("kind") for error in errors)
    assert any(error.startswith("slug") for error in errors)


# load_request

def write(path, data):
    """Write ``data`` as JSON and return the path as text."""
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_load_request_matches_parse_request(tmp_path, data):
    file = write(tmp_path / "pedido.json", data)

    assert request.load_request(file) == request.parse_request(data)


def test_missing_file_names_the_path(tmp_path):
    missing = str(tmp_path / "no-existe.json")

    with pytest.raises(request.RequestError) as caught:
        request.load_request(missing)

    assert missing in joined(caught.value.errors)


@pytest.mark.parametrize("content", ["{roto", '{"schema_version": NaN}', ""])
def test_unreadable_json_is_a_request_error(tmp_path, content):
    file = tmp_path / "pedido.json"
    file.write_text(content, encoding="utf-8")

    with pytest.raises(request.RequestError) as caught:
        request.load_request(str(file))

    assert str(file) in joined(caught.value.errors)


def test_loading_has_no_side_effects(tmp_path, data, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("no process may start")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    valid = write(tmp_path / "valido.json", data)
    invalid = write(tmp_path / "invalido.json", {})
    before = sorted(path.name for path in tmp_path.iterdir())
    monkeypatch.chdir(tmp_path)

    request.load_request(valid)
    with pytest.raises(request.RequestError):
        request.load_request(invalid)

    assert sorted(path.name for path in tmp_path.iterdir()) == before


def test_missing_schema_is_an_installation_error(tmp_path, data, monkeypatch):
    monkeypatch.setattr(request, "SCHEMA_PATH", str(tmp_path / "ausente.json"))
    file = write(tmp_path / "pedido.json", data)

    with pytest.raises(request.RequestError) as caught:
        request.load_request(file)

    assert "ausente.json" in joined(caught.value.errors)


# load_request with limits_override (CLI caps, D126)


def test_limits_override_replaces_the_given_limit_and_keeps_the_rest(tmp_path, data):
    file = write(tmp_path / "pedido.json", data)

    loaded = request.load_request(file, limits_override={"budget_usd": 2})

    assert loaded.limits.budget_usd == 2
    assert loaded.limits.agent_timeout_s == request.DEFAULT_AGENT_TIMEOUT_S
    assert loaded.limits.total_timeout_s == request.DEFAULT_TOTAL_TIMEOUT_S
    assert loaded.id == request.parse_request(data).id
    assert loaded.title == data["title"]


def test_limits_override_wins_over_the_limits_of_the_file(tmp_path, data):
    data["limits"] = {"budget_usd": 9, "agent_timeout_s": 100}
    file = write(tmp_path / "pedido.json", data)

    loaded = request.load_request(file, limits_override={"budget_usd": 1.5, "total_timeout_s": 500})

    assert (loaded.limits.budget_usd, loaded.limits.agent_timeout_s, loaded.limits.total_timeout_s) == (1.5, 100, 500)


def test_limits_override_that_makes_the_agent_timeout_longer_than_the_total_is_rejected(tmp_path, data):
    file = write(tmp_path / "pedido.json", data)

    with pytest.raises(request.RequestError) as caught:
        request.load_request(file, limits_override={"agent_timeout_s": 5000, "total_timeout_s": 100})

    assert "agent_timeout_s" in joined(caught.value.errors)


@pytest.mark.parametrize("value", [0, float("nan"), -1, float("inf")])
def test_limits_override_with_an_invalid_number_is_rejected(tmp_path, data, value):
    file = write(tmp_path / "pedido.json", data)

    with pytest.raises(request.RequestError) as caught:
        request.load_request(file, limits_override={"budget_usd": value})

    assert "budget_usd" in joined(caught.value.errors)


@pytest.mark.parametrize("override", [None, {}])
def test_no_limits_override_loads_the_request_as_before(tmp_path, data, override):
    file = write(tmp_path / "pedido.json", data)

    assert request.load_request(file, limits_override=override) == request.parse_request(data)


def test_limits_override_does_not_hide_the_errors_of_the_file(tmp_path, data):
    del data["title"]
    file = write(tmp_path / "pedido.json", data)

    with pytest.raises(request.RequestError) as caught:
        request.load_request(file, limits_override={"budget_usd": 2})

    assert "title" in joined(caught.value.errors)


# issue

ISSUE_NUMBER = 123
ISSUE_FIELD = "issue"


def test_issue_is_kept_and_does_not_change_id_or_branch(data):
    without = request.parse_request(dict(data))
    data[ISSUE_FIELD] = ISSUE_NUMBER

    parsed = request.parse_request(data)

    assert parsed.issue == ISSUE_NUMBER
    assert (parsed.id, parsed.branch) == (without.id, without.branch)


def test_missing_issue_is_none(data):
    assert request.parse_request(data).issue is None


def test_null_issue_is_none(data):
    data[ISSUE_FIELD] = None

    assert request.parse_request(data).issue is None


@pytest.mark.parametrize("value", [0, -5, "123", True, 1.5])
def test_invalid_issue_is_rejected_naming_the_field(data, value):
    data[ISSUE_FIELD] = value

    assert ISSUE_FIELD in joined(errors_of(data))


def test_invalid_issue_does_not_create_the_harness_folder(tmp_path, data):
    data[ISSUE_FIELD] = 0
    file = write(tmp_path / "pedido.json", data)

    with pytest.raises(request.RequestError):
        request.load_request(file)

    assert not (tmp_path / ".harness").exists()


def test_schema_declares_issue_as_optional_integer_or_null():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    assert ISSUE_FIELD not in schema["required"]
    assert schema["properties"][ISSUE_FIELD]["type"] == ["integer", "null"]
    assert schema["properties"][ISSUE_FIELD]["minimum"] == 1


# ---------------------------------------------------------------- allow_protected_paths


def test_a_request_without_allow_protected_paths_has_an_empty_tuple(data):
    assert request.parse_request(data).allow_protected_paths == ()


def test_null_allow_protected_paths_is_an_empty_tuple(data):
    data[request.FIELD_ALLOW_PROTECTED_PATHS] = None

    assert request.parse_request(data).allow_protected_paths == ()


def test_allow_protected_paths_is_kept_as_a_tuple_in_order(data):
    data[request.FIELD_ALLOW_PROTECTED_PATHS] = [".github/workflows/", "tox.ini"]

    assert request.parse_request(data).allow_protected_paths == (".github/workflows/", "tox.ini")


@pytest.mark.parametrize("value", ["/etc/tox.ini", "a/../tox.ini", "..", "  ", 7])
def test_an_invalid_allowed_protected_path_is_rejected_with_a_message(data, value):
    data[request.FIELD_ALLOW_PROTECTED_PATHS] = [value]

    errors = errors_of(data)

    assert request.FIELD_ALLOW_PROTECTED_PATHS in joined(errors)


@pytest.mark.parametrize("value", ["/etc/tox.ini", "a/../tox.ini", "  "])
def test_the_message_of_an_invalid_allowed_path_is_in_spanish_and_names_the_value(data, value):
    data[request.FIELD_ALLOW_PROTECTED_PATHS] = [value]

    errors = errors_of(data)

    assert list(errors) == [request.INVALID_ALLOWED_PATH_MESSAGE.format(value=value)]
    assert "no puede" in errors[0]


def test_allow_protected_paths_that_is_not_a_list_is_rejected(data):
    data[request.FIELD_ALLOW_PROTECTED_PATHS] = "tox.ini"

    errors = errors_of(data)

    assert request.FIELD_ALLOW_PROTECTED_PATHS in joined(errors)


def test_the_schema_declares_allow_protected_paths_as_optional_array_of_texts():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    declared = schema["properties"]["allow_protected_paths"]

    assert declared["type"] == ["array", "null"]
    assert declared["items"]["minLength"] == 1
    assert "allow_protected_paths" not in schema["required"]


# continue_branch (correction run on an existing branch)

CONTINUE_BRANCH = "feature/campo-telefono"
CORRECTION_SLUG = "campo-telefono-c1"


def correction(data, branch=CONTINUE_BRANCH, **overrides):
    data.update(slug=CORRECTION_SLUG, ticket=None, continue_branch=branch)
    data.update(overrides)
    return data


def test_request_without_continue_branch_keeps_the_derived_branch(data):
    parsed = request.parse_request(data)

    assert parsed.branch == f"{data['kind']}/{parsed.id}"
    assert parsed.continue_branch is None
    assert parsed.is_correction is False


def test_continue_branch_becomes_the_branch_and_the_id_comes_from_the_slug(data):
    parsed = request.parse_request(correction(data))

    assert parsed.branch == CONTINUE_BRANCH
    assert parsed.id == CORRECTION_SLUG
    assert parsed.continue_branch == CONTINUE_BRANCH
    assert parsed.is_correction is True


def test_continue_branch_null_is_the_same_as_absent(data):
    data["continue_branch"] = None

    parsed = request.parse_request(data)

    assert parsed.is_correction is False
    assert parsed.branch == f"{data['kind']}/{parsed.id}"


def test_continue_branch_with_a_ticket_derives_the_id_from_ticket_and_slug(data):
    parsed = request.parse_request(correction(data, ticket=TICKET, slug="x-c1"))

    assert parsed.id == f"{TICKET}-x-c1"
    assert parsed.branch == CONTINUE_BRANCH


@pytest.mark.parametrize("branch", ["main", "develop", "qa", "master"])
def test_continue_branch_rejects_a_protected_branch(data, branch):
    errors = errors_of(correction(data, branch=branch))

    assert any("continue_branch" in error and "protegida" in error for error in errors)


@pytest.mark.parametrize("branch", ["feature/a..b", "-x", "feature/a b"])
def test_continue_branch_rejects_a_bad_shape(data, branch):
    errors = errors_of(correction(data, branch=branch))

    assert any("continue_branch" in error and "forma" in error for error in errors)


@pytest.mark.parametrize("branch", ["otra/x", "sin-prefijo"])
def test_continue_branch_rejects_a_branch_without_the_work_prefix(data, branch):
    errors = errors_of(correction(data, branch=branch))

    assert any("continue_branch" in error and "feature/ o fix/" in error for error in errors)


def test_continue_branch_rejects_a_prefix_that_differs_from_kind(data):
    errors = errors_of(correction(data, branch="fix/campo-telefono", kind="feature"))

    assert any("continue_branch" in error and "kind" in error for error in errors)


def test_continue_branch_rejects_an_id_equal_to_the_one_of_the_branch(data):
    errors = errors_of(correction(data, slug="campo-telefono"))

    assert any("continue_branch" in error and "distinto" in error for error in errors)
