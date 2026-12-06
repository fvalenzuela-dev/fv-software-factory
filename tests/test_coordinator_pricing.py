"""Unit tests for ``coordinator/pricing.py``: no processes, no network, no real prices."""

import copy
import dataclasses
import datetime
import json
from pathlib import Path

import pytest

import pricing

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "prices_valid.json"
REAL_PRICES_PATH = ROOT / "coordinator" / "prices.json"

SMALL = "test-small"
LARGE = "test-large"
PRICE_FIELDS = ("input", "output", "cache_read", "cache_write")
MILLION = 1_000_000


@pytest.fixture()
def data():
    """Return a fresh valid price document that each test may break."""
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.fixture()
def table():
    """Return the table parsed from the valid fixture."""
    return pricing.load_price_table(str(FIXTURE_PATH))


def errors_of(data):
    """Return the rejection reasons of ``data``, failing if it is accepted."""
    with pytest.raises(pricing.PriceTableError) as caught:
        pricing.parse_price_table(data)
    return caught.value.errors


def test_real_price_file_loads_with_positive_prices():
    real = pricing.load_price_table(str(REAL_PRICES_PATH))

    assert len(real.models) >= 1
    for price in real.models.values():
        assert price.input > 0 and price.output > 0
        assert price.cache_read > 0 and price.cache_write > 0


def test_default_path_is_the_real_price_file():
    assert Path(pricing.DEFAULT_PRICES_PATH) == REAL_PRICES_PATH


def test_valid_fixture_is_read_as_written(table):
    assert table.as_of == datetime.date(2026, 1, 15)
    assert table.source == "test fixture with invented round values"
    assert set(table.models) == {SMALL, LARGE}
    assert table.models[SMALL] == pricing.ModelPrice(input=1, output=10, cache_read=0.1, cache_write=2)


def test_load_uses_the_default_path_when_none_is_given():
    assert pricing.load_price_table().models


def break_as_of(value):
    def apply(doc):
        doc["as_of"] = value
    return apply


def remove(key):
    def apply(doc):
        del doc[key]
    return apply


def set_model_price(field, value):
    def apply(doc):
        doc["models"][SMALL][field] = value
    return apply


REJECTIONS = [
    ("as_of", remove("as_of")),
    ("as_of", break_as_of("2026-13-01")),
    ("as_of", break_as_of("06-12-2026")),
    ("as_of", break_as_of("")),
    ("as_of", break_as_of(20260115)),
    ("source", remove("source")),
    ("source", lambda doc: doc.update(source="   ")),
    ("source", lambda doc: doc.update(source=5)),
    ("unit", remove("unit")),
    ("unit", lambda doc: doc.update(unit="usd_per_token")),
    ("models", remove("models")),
    ("models", lambda doc: doc.update(models={})),
    ("models", lambda doc: doc.update(models=[])),
    ("models", lambda doc: doc["models"].update({"": {"input": 1, "output": 1, "cache_read": 1, "cache_write": 1}})),
    ("models", lambda doc: doc["models"].update({SMALL: 5})),
    (f"models.{SMALL}.cache_write", lambda doc: doc["models"][SMALL].pop("cache_write")),
    (f"models.{SMALL}.input", set_model_price("input", 0)),
    (f"models.{SMALL}.input", set_model_price("input", -1)),
    (f"models.{SMALL}.output", set_model_price("output", True)),
    (f"models.{SMALL}.output", set_model_price("output", "10")),
    (f"models.{SMALL}.cache_read", set_model_price("cache_read", None)),
    (f"models.{SMALL}.cache_write", set_model_price("cache_write", 10**400)),
    ("extra", lambda doc: doc.update(extra=1)),
    (f"models.{SMALL}.extra", set_model_price("extra", 1)),
]


@pytest.mark.parametrize("field,break_it", REJECTIONS)
def test_broken_table_is_rejected_naming_the_field(data, field, break_it):
    break_it(data)

    errors = errors_of(data)

    assert any(error.startswith(field) for error in errors), errors


@pytest.mark.parametrize("document", [[], "text", 5, None])
def test_document_that_is_not_an_object_is_rejected(document):
    assert len(errors_of(document)) == 1


def test_table_with_three_problems_reports_all_three(data):
    data["as_of"] = "nope"
    data["source"] = ""
    data["models"][SMALL]["input"] = -1

    errors = errors_of(data)

    assert len(errors) == 3
    assert [error.split(":")[0] for error in errors] == ["as_of", "source", f"models.{SMALL}.input"]


def test_error_text_is_the_joined_reasons(data):
    data["as_of"] = "nope"
    data["source"] = ""

    with pytest.raises(pricing.PriceTableError) as caught:
        pricing.parse_price_table(data)

    assert str(caught.value) == "\n".join(caught.value.errors)


def test_missing_file_is_a_price_table_error_without_traceback(tmp_path):
    with pytest.raises(pricing.PriceTableError) as caught:
        pricing.load_price_table(str(tmp_path / "missing.json"))

    assert len(caught.value.errors) == 1


@pytest.mark.parametrize("text", ["{not json", '{"as_of": NaN}'])
def test_broken_json_is_a_price_table_error(tmp_path, text):
    path = tmp_path / "prices.json"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(pricing.PriceTableError) as caught:
        pricing.load_price_table(str(path))

    assert len(caught.value.errors) == 1


def test_invalid_content_in_a_file_lists_the_reasons(tmp_path, data):
    data["source"] = ""
    path = tmp_path / "prices.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(pricing.PriceTableError) as caught:
        pricing.load_price_table(str(path))

    assert caught.value.errors[0].startswith("source")


def test_parse_does_not_modify_its_input(data):
    before = copy.deepcopy(data)

    pricing.parse_price_table(data)

    assert data == before


@pytest.mark.parametrize("model", [SMALL, f"{SMALL}-20251101", f"{SMALL}-00000000"])
def test_exact_name_or_name_with_date_gets_its_own_price(table, model):
    assert pricing.price_for(table, model) == table.models[SMALL]


@pytest.mark.parametrize(
    "model",
    [
        f"{SMALL}-2025110",
        f"{SMALL}-202511011",
        f"{SMALL}-abcdefgh",
        f"{SMALL}-2025110a",
        f"{SMALL}[1m]",
        f"{SMALL}-20251101[1m]",
        "test",
        SMALL.upper(),
        f"{SMALL}-20251101-20251101",
        "",
        "unknown-model",
    ],
)
def test_any_other_name_pays_the_maximum_price(table, model):
    assert pricing.price_for(table, model) == table.models[LARGE]


def test_date_suffix_matches_the_longest_applicable_key():
    table = pricing.parse_price_table(
        {
            "as_of": "2026-01-15",
            "source": "x",
            "unit": "usd_per_million_tokens",
            "models": {
                "m": {"input": 1, "output": 1, "cache_read": 1, "cache_write": 1},
                "m-1": {"input": 2, "output": 2, "cache_read": 2, "cache_write": 2},
            },
        }
    )

    assert pricing.price_for(table, "m-1-20251101").input == 2
    assert pricing.price_for(table, "m-20251101").input == 1


def test_max_price_combines_the_maximum_of_each_column():
    table = pricing.parse_price_table(
        {
            "as_of": "2026-01-15",
            "source": "x",
            "unit": "usd_per_million_tokens",
            "models": {
                "a": {"input": 9, "output": 2, "cache_read": 0.5, "cache_write": 3},
                "b": {"input": 1, "output": 8, "cache_read": 0.2, "cache_write": 7},
            },
        }
    )

    assert pricing.max_price(table) == pricing.ModelPrice(input=9, output=8, cache_read=0.5, cache_write=7)


@pytest.fixture()
def unit_price():
    """Return a price whose four components differ, to catch swapped columns."""
    return pricing.ModelPrice(input=1, output=10, cache_read=0.1, cache_write=2)


def test_one_million_input_tokens_at_one_usd_cost_one_usd(unit_price):
    assert pricing.estimate_cost_usd(unit_price, MILLION, 0, 0, 0) == 1.0


def test_output_tokens_use_the_output_price(unit_price):
    assert pricing.estimate_cost_usd(unit_price, 0, MILLION, 0, 0) == 10.0


def test_cache_read_tokens_use_the_cache_read_price(unit_price):
    assert pricing.estimate_cost_usd(unit_price, 0, 0, MILLION, 0) == pytest.approx(0.1)


def test_cache_write_tokens_use_the_cache_write_price(unit_price):
    assert pricing.estimate_cost_usd(unit_price, 0, 0, 0, MILLION) == 2.0


def test_components_are_added(unit_price):
    assert pricing.estimate_cost_usd(unit_price, MILLION, MILLION, MILLION, MILLION) == pytest.approx(13.1)


def test_zero_tokens_cost_zero(unit_price):
    assert pricing.estimate_cost_usd(unit_price, 0, 0, 0, 0) == 0.0


def test_overflowing_estimate_is_none(unit_price):
    assert pricing.estimate_cost_usd(unit_price, 0, 0, 0, 1e308) is None


def test_blank_model_name_does_not_hide_the_problems_of_later_models(data):
    data["models"] = {"": data["models"][SMALL], "later": {"input": 0, "output": 1, "cache_read": 1, "cache_write": 1}}

    errors = errors_of(data)

    assert len(errors) == 2
    assert errors[1].startswith("models.later.input")


def test_model_that_is_not_an_object_lists_the_expected_prices(data):
    data["models"][SMALL] = 5

    assert "input, output, cache_read, cache_write" in errors_of(data)[0]


def test_document_that_is_not_an_object_has_its_own_message():
    assert errors_of([]) == ["la tabla de precios debe ser un objeto JSON"]


def test_parsed_prices_cannot_be_modified(table):
    with pytest.raises(dataclasses.FrozenInstanceError):
        table.models[SMALL].input = 99
    with pytest.raises(dataclasses.FrozenInstanceError):
        table.source = "other"


def test_estimate_divides_by_exactly_one_million(unit_price):
    assert pricing.estimate_cost_usd(unit_price, 500_000, 0, 0, 0) == 0.5
