"""Fallback price table used to estimate what an agent cost.

The table (``prices.json``) is only a fallback: when Claude Code reports
``total_cost_usd`` that value wins. Nothing here launches processes or touches git,
``board.json`` or ``traces.db``. A broken table is an installation error that a person
reads, so ``PriceTableError`` carries every reason in Spanish.
"""

import datetime
import math
import os
import re
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional

import schema_check
from sandbox_config import check_positive_number

DEFAULT_PRICES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prices.json")

TOKENS_PER_MILLION = 1_000_000
DATE_SUFFIX_PATTERN = re.compile(r"[0-9]{8}")
DATE_SEPARATOR = "-"
AS_OF_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
EXPECTED_UNIT = "usd_per_million_tokens"

FIELD_AS_OF = "as_of"
FIELD_SOURCE = "source"
FIELD_UNIT = "unit"
FIELD_MODELS = "models"
FIELD_INPUT = "input"
FIELD_OUTPUT = "output"
FIELD_CACHE_READ = "cache_read"
FIELD_CACHE_WRITE = "cache_write"
ROOT_FIELDS = (FIELD_AS_OF, FIELD_SOURCE, FIELD_UNIT, FIELD_MODELS)
PRICE_FIELDS = (FIELD_INPUT, FIELD_OUTPUT, FIELD_CACHE_READ, FIELD_CACHE_WRITE)

NOT_AN_OBJECT_MESSAGE = "la tabla de precios debe ser un objeto JSON"
INVALID_AS_OF_MESSAGE = "as_of: debe ser una fecha real con la forma AAAA-MM-DD"
BLANK_SOURCE_MESSAGE = "source: debe ser un texto que diga de dónde salen los precios"
INVALID_UNIT_MESSAGE = "unit: debe ser '{expected}'"
INVALID_MODELS_MESSAGE = "models: debe ser un objeto con al menos un modelo"
INVALID_MODEL_ENTRY_MESSAGE = "models.{model}: debe ser un objeto con los precios {fields}"
BLANK_MODEL_NAME_MESSAGE = "models: el nombre de un modelo no puede estar vacío"
INVALID_PRICE_MESSAGE = "models.{model}.{field}: debe ser un número finito mayor que 0"
MISSING_PRICE_MESSAGE = "models.{model}.{field}: falta el precio"
UNKNOWN_FIELD_MESSAGE = "{path}: clave desconocida"
INVALID_PRICE_INTERNAL_MESSAGE = "price must be a finite number greater than 0"


class PriceTableError(ValueError):
    """A price table that cannot be used.

    Attributes:
        errors: Every reason, in Spanish, one per problem found.
    """

    def __init__(self, errors: List[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = list(errors)


@dataclass(frozen=True)
class ModelPrice:
    """Price of one model in USD per million tokens.

    Attributes:
        input: Price of input tokens.
        output: Price of output tokens.
        cache_read: Price of cache read tokens.
        cache_write: Price of cache creation tokens (the highest, 1-hour tariff).
    """

    input: float
    output: float
    cache_read: float
    cache_write: float


@dataclass(frozen=True)
class PriceTable:
    """Prices of the known models, with their date and source.

    Attributes:
        as_of: Date of the source the prices were copied from.
        source: Where the prices come from.
        models: Price per model name, written without a date suffix.
    """

    as_of: datetime.date
    source: str
    models: Mapping[str, ModelPrice]


def _read_price(model: str, field: str, value: Any, errors: List[str]) -> Optional[float]:
    """Return the price if valid, else append the reason to ``errors`` and return ``None``."""
    try:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(INVALID_PRICE_INTERNAL_MESSAGE)
        check_positive_number(value, INVALID_PRICE_INTERNAL_MESSAGE)
    except ValueError:
        errors.append(INVALID_PRICE_MESSAGE.format(model=model, field=field))
        return None
    return value


def _read_model(model: str, entry: Any, errors: List[str]) -> Optional[ModelPrice]:
    """Return the price of one model, appending every problem to ``errors``."""
    if not isinstance(entry, dict):
        errors.append(INVALID_MODEL_ENTRY_MESSAGE.format(model=model, fields=", ".join(PRICE_FIELDS)))
        return None
    errors.extend(
        UNKNOWN_FIELD_MESSAGE.format(path=f"{FIELD_MODELS}.{model}.{name}")
        for name in entry
        if name not in PRICE_FIELDS
    )
    prices = {}
    for field in PRICE_FIELDS:
        if field not in entry:
            errors.append(MISSING_PRICE_MESSAGE.format(model=model, field=field))
        else:
            prices[field] = _read_price(model, field, entry[field], errors)
    if len(prices) < len(PRICE_FIELDS) or None in prices.values():
        return None
    return ModelPrice(**prices)


def _read_as_of(value: Any) -> Optional[datetime.date]:
    """Return the date of ``value`` (``AAAA-MM-DD``), or ``None`` if it is not a real date."""
    if not isinstance(value, str) or not AS_OF_PATTERN.fullmatch(value):
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return None


def parse_price_table(data: Any) -> PriceTable:
    """Validate a decoded price document and return the table.

    Args:
        data: Decoded JSON document.

    Returns:
        The price table.

    Raises:
        PriceTableError: With every problem found, in Spanish.
    """
    if not isinstance(data, dict):
        raise PriceTableError([NOT_AN_OBJECT_MESSAGE])
    errors: List[str] = []
    as_of = _read_as_of(data.get(FIELD_AS_OF))
    if as_of is None:
        errors.append(INVALID_AS_OF_MESSAGE)
    source = data.get(FIELD_SOURCE)
    if not isinstance(source, str) or not source.strip():
        errors.append(BLANK_SOURCE_MESSAGE)
    if data.get(FIELD_UNIT) != EXPECTED_UNIT:
        errors.append(INVALID_UNIT_MESSAGE.format(expected=EXPECTED_UNIT))
    errors.extend(UNKNOWN_FIELD_MESSAGE.format(path=name) for name in data if name not in ROOT_FIELDS)
    models = {}
    given = data.get(FIELD_MODELS)
    if not isinstance(given, dict) or not given:
        errors.append(INVALID_MODELS_MESSAGE)
    else:
        for model, entry in given.items():
            if not model.strip():
                errors.append(BLANK_MODEL_NAME_MESSAGE)
                continue
            price = _read_model(model, entry, errors)
            if price is not None:
                models[model] = price
    if errors:
        raise PriceTableError(errors)
    return PriceTable(as_of=as_of, source=source, models=models)


def load_price_table(path: str = DEFAULT_PRICES_PATH) -> PriceTable:
    """Read and validate a price file.

    Args:
        path: Path of the JSON file; ``coordinator/prices.json`` by default.

    Returns:
        The price table.

    Raises:
        PriceTableError: If the file cannot be read or decoded, or its content is invalid.
    """
    try:
        data = schema_check.read_json(path)
    except ValueError as error:
        raise PriceTableError([str(error)]) from error
    return parse_price_table(data)


def max_price(table: PriceTable) -> ModelPrice:
    """Return the most expensive price of each column across all models.

    Args:
        table: Price table with at least one model.

    Returns:
        A price that never underestimates any model of the table.
    """
    prices = table.models.values()
    return ModelPrice(
        input=max(price.input for price in prices),
        output=max(price.output for price in prices),
        cache_read=max(price.cache_read for price in prices),
        cache_write=max(price.cache_write for price in prices),
    )


def price_for(table: PriceTable, model: str) -> ModelPrice:
    """Return the price of ``model``, or the maximum price if it is not in the table.

    A name matches a key if it is equal to it or is the key followed by ``-`` and
    8 digits (a date). Any other form, such as a ``[1m]`` suffix, is unknown.

    Args:
        table: Price table.
        model: Model name as Claude Code reports it.

    Returns:
        The model price, or ``max_price(table)``.
    """
    if model in table.models:
        return table.models[model]
    base, separator, suffix = model.rpartition(DATE_SEPARATOR)
    if separator and base in table.models and DATE_SUFFIX_PATTERN.fullmatch(suffix):
        return table.models[base]
    return max_price(table)


def estimate_cost_usd(
    price: ModelPrice,
    input_tokens: float,
    output_tokens: float,
    cache_read_tokens: float,
    cache_write_tokens: float,
) -> Optional[float]:
    """Return the cost in USD of the given tokens, or ``None`` if it is not finite.

    Args:
        price: Price per million tokens.
        input_tokens: Input tokens.
        output_tokens: Output tokens.
        cache_read_tokens: Cache read tokens.
        cache_write_tokens: Cache creation tokens.

    Returns:
        The cost, or ``None`` if the result overflows.
    """
    total = (
        input_tokens * price.input
        + output_tokens * price.output
        + cache_read_tokens * price.cache_read
        + cache_write_tokens * price.cache_write
    ) / TOKENS_PER_MILLION
    return total if math.isfinite(total) else None
