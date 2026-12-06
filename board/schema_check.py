#!/usr/bin/env python3
"""Validate a JSON document against the JSON Schema subset the plan schema uses.

Standard library only. The validator supports ``type`` (a name or a list), ``required``,
``properties``, ``additionalProperties`` (boolean), ``items``, ``enum``, ``const``,
``minItems``, ``maxItems``, ``minLength``, ``minimum`` and ``maximum``, plus the annotation
keywords ``$schema``, ``$id``, ``title`` and ``description``. Any other keyword is reported
as an error instead of being silently ignored. There are two public entries: ``check_json``
validates any document against any supported schema, and ``check_plan`` adds on top the cross
rules a schema cannot express well (TDD needs cases, docs carry changes or a reason, load
settings are required for a ``load`` test type).

Plan files are text written by a model: nothing here executes or evaluates their content;
values are only compared and measured. The CLI exits with ``0`` for a valid file and with
``2`` for any error, printing one ``<file>: <message>`` line per error on ``stderr``.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Optional, Sequence

EXIT_OK = 0
EXIT_INVALID = 2

KEYWORD_TYPE = "type"
KEYWORD_REQUIRED = "required"
KEYWORD_PROPERTIES = "properties"
KEYWORD_ADDITIONAL = "additionalProperties"
KEYWORD_ITEMS = "items"
KEYWORD_ENUM = "enum"
KEYWORD_CONST = "const"
KEYWORD_MIN_ITEMS = "minItems"
KEYWORD_MAX_ITEMS = "maxItems"
KEYWORD_MIN_LENGTH = "minLength"
KEYWORD_MINIMUM = "minimum"
KEYWORD_MAXIMUM = "maximum"
SUPPORTED_KEYWORDS = frozenset(
    {
        KEYWORD_TYPE,
        KEYWORD_REQUIRED,
        KEYWORD_PROPERTIES,
        KEYWORD_ADDITIONAL,
        KEYWORD_ITEMS,
        KEYWORD_ENUM,
        KEYWORD_CONST,
        KEYWORD_MIN_ITEMS,
        KEYWORD_MAX_ITEMS,
        KEYWORD_MIN_LENGTH,
        KEYWORD_MINIMUM,
        KEYWORD_MAXIMUM,
    }
)
ANNOTATION_KEYWORDS = frozenset({"$schema", "$id", "title", "description"})

TYPE_OBJECT = "object"
TYPE_ARRAY = "array"
TYPE_STRING = "string"
TYPE_INTEGER = "integer"
TYPE_NUMBER = "number"
TYPE_BOOLEAN = "boolean"
TYPE_NULL = "null"
JSON_TYPES = frozenset(
    {TYPE_OBJECT, TYPE_ARRAY, TYPE_STRING, TYPE_INTEGER, TYPE_NUMBER, TYPE_BOOLEAN, TYPE_NULL}
)

ROOT_LABEL = "(raíz)"
SCHEMA_ROOT_LABEL = "esquema"
TYPE_SEPARATOR = " o "
VALUE_SEPARATOR = ", "

MISSING_REQUIRED_MESSAGE = "{path}: propiedad obligatoria ausente"
ADDITIONAL_MESSAGE = "{path}: propiedad no permitida"
WRONG_TYPE_MESSAGE = "{path}: debe ser de tipo {expected}, no {actual}"
ENUM_MESSAGE = "{path}: debe ser uno de {values}"
CONST_MESSAGE = "{path}: debe valer {value}"
MIN_ITEMS_MESSAGE = "{path}: debe tener al menos {limit} elementos"
MAX_ITEMS_MESSAGE = "{path}: debe tener como máximo {limit} elementos"
MIN_LENGTH_MESSAGE = "{path}: debe tener al menos {limit} caracteres"
MINIMUM_MESSAGE = "{path}: debe ser mayor o igual que {limit}"
MAXIMUM_MESSAGE = "{path}: debe ser menor o igual que {limit}"
UNSUPPORTED_KEYWORD_MESSAGE = "{path}: palabra clave no soportada: {keyword}"
UNSUPPORTED_TYPE_MESSAGE = "{path}: tipo no soportado: {name}"
NOT_AN_OBJECT_MESSAGE = "{path}: forma no soportada: el esquema debe ser un objeto"
UNSUPPORTED_SHAPE_MESSAGE = "{path}: forma no soportada: {keyword} debe ser {expected}"
EXPECTED_TYPE_DECLARATION = "un nombre o una lista no vacía de nombres"
EXPECTED_TEXT_LIST = "una lista de textos"
EXPECTED_OBJECT = "un objeto"
EXPECTED_BOOLEAN = "verdadero o falso"
EXPECTED_LIST = "una lista"
EXPECTED_COUNT = "un entero no negativo"
EXPECTED_NUMBER = "un número"

PLAN_STAGE = "stage"
PLAN_DOCS = "docs"
PLAN_DOCS_CHANGES = "changes"
PLAN_DOCS_REASON = "no_change_reason"
PLAN_TESTS = "tests"
PLAN_TDD = "tdd"
PLAN_CASES = "cases"
PLAN_TYPES = "types"
PLAN_LOAD = "load"
PLAN_CRITICAL = "critical"
PLAN_MUTATION = "mutation"
TDD_NEEDS_CASES_MESSAGE = "{path}: con tdd verdadero hace falta al menos un caso"
DOCS_BOTH_MESSAGE = "{path}: debe traer cambios o un motivo (no_change_reason), no los dos"
DOCS_NONE_MESSAGE = "{path}: debe traer cambios o un motivo (no_change_reason), no ninguno"
LOAD_REQUIRED_MESSAGE = "{path}: es obligatorio si types incluye load"
CRITICAL_NEEDS_MUTATION_MESSAGE = "{path}: debe incluir mutation si critical es verdadero"
LOAD_NEEDS_TYPE_MESSAGE = "{path}: debe incluir load si load trae umbrales"

READ_ERROR_MESSAGE = "{file}: no se pudo leer el archivo ({detail})"
INVALID_JSON_MESSAGE = "{file}: no es JSON válido ({detail})"
NON_JSON_CONSTANT_MESSAGE = "{name} no es un valor JSON válido"
FILE_ERROR_LINE = "{file}: {message}"
FILE_ENCODING = "utf-8"
DESCRIPTION = (
    "Valida un JSON contra un esquema (subconjunto de JSON Schema) y las reglas cruzadas del plan."
)
SCHEMA_HELP = "Ruta del esquema JSON"
FILE_HELP = "Ruta del JSON que se valida"


def type_name(value: Any) -> str:
    """Return the JSON Schema type name of a decoded JSON value.

    Args:
        value: Any value produced by ``json.load``.

    Returns:
        One of the names in ``JSON_TYPES`` (a ``bool`` is ``boolean``, never a number).
    """
    if value is None:
        return TYPE_NULL
    if isinstance(value, bool):
        return TYPE_BOOLEAN
    if isinstance(value, int):
        return TYPE_INTEGER
    if isinstance(value, float):
        return TYPE_NUMBER
    if isinstance(value, str):
        return TYPE_STRING
    if isinstance(value, list):
        return TYPE_ARRAY
    return TYPE_OBJECT


def matches_type(value: Any, expected: str) -> bool:
    """Tell whether ``value`` has the JSON Schema type ``expected``.

    Args:
        value: Decoded JSON value.
        expected: A name from ``JSON_TYPES``; ``number`` also accepts integers.

    Returns:
        True when the value has that type.
    """
    actual = type_name(value)
    return actual == expected or (expected == TYPE_NUMBER and actual == TYPE_INTEGER)


def same_value(left: Any, right: Any) -> bool:
    """Compare two JSON values without letting ``True`` equal ``1``.

    Unlike JSON Schema 2020-12, ``1.0`` is not equal to ``1`` here: an integer and a
    float are different types, so ``enum`` and ``const`` stay strict.

    Args:
        left: First value.
        right: Second value.

    Returns:
        True when both have the same JSON type and are equal.
    """
    return type_name(left) == type_name(right) and left == right


def child_path(path: str, name: str) -> str:
    """Return the path of property ``name`` under ``path``."""
    return f"{path}.{name}" if path else name


def index_path(path: str, index: int) -> str:
    """Return the path of the ``index``-th array element under ``path``."""
    return f"{path}[{index}]"


def label(path: str) -> str:
    """Return ``path`` or the root label when the path is empty."""
    return path or ROOT_LABEL


def as_type_list(declared: Any) -> List[Any]:
    """Return the ``type`` keyword as a list, whether it is a name or a list."""
    return list(declared) if isinstance(declared, list) else [declared]


def is_type_declaration(value: Any) -> bool:
    """Tell whether ``value`` is a type name or a non-empty list of type names."""
    names = as_type_list(value)
    return bool(names) and all(isinstance(name, str) for name in names)


def is_text_list(value: Any) -> bool:
    """Tell whether ``value`` is a list of strings."""
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def is_count(value: Any) -> bool:
    """Tell whether ``value`` is a non-negative integer (a boolean is not)."""
    return type_name(value) == TYPE_INTEGER and value >= 0


def is_number(value: Any) -> bool:
    """Tell whether ``value`` is an integer or a float (a boolean is not)."""
    return matches_type(value, TYPE_NUMBER)


SHAPE_RULES = {
    KEYWORD_TYPE: (is_type_declaration, EXPECTED_TYPE_DECLARATION),
    KEYWORD_REQUIRED: (is_text_list, EXPECTED_TEXT_LIST),
    KEYWORD_PROPERTIES: (lambda value: isinstance(value, dict), EXPECTED_OBJECT),
    KEYWORD_ADDITIONAL: (lambda value: isinstance(value, bool), EXPECTED_BOOLEAN),
    KEYWORD_ENUM: (lambda value: isinstance(value, list), EXPECTED_LIST),
    KEYWORD_MIN_ITEMS: (is_count, EXPECTED_COUNT),
    KEYWORD_MAX_ITEMS: (is_count, EXPECTED_COUNT),
    KEYWORD_MIN_LENGTH: (is_count, EXPECTED_COUNT),
    KEYWORD_MINIMUM: (is_number, EXPECTED_NUMBER),
    KEYWORD_MAXIMUM: (is_number, EXPECTED_NUMBER),
}


def check_schema(schema: Any, path: str = SCHEMA_ROOT_LABEL) -> List[str]:
    """List what the validator cannot handle in a schema.

    Reports unsupported keywords and type names, sub-schemas that are not objects (such
    as ``true`` or an ``items`` list) and keyword values of the wrong shape, so that
    validating never crashes and never ignores a keyword silently.

    Args:
        schema: Decoded schema (or sub-schema).
        path: Location of ``schema``, used in the messages.

    Returns:
        One message per problem; empty when the schema only uses what the validator
        understands.
    """
    if not isinstance(schema, dict):
        return [NOT_AN_OBJECT_MESSAGE.format(path=path)]
    errors = [
        UNSUPPORTED_KEYWORD_MESSAGE.format(path=path, keyword=keyword)
        for keyword in schema
        if keyword not in SUPPORTED_KEYWORDS and keyword not in ANNOTATION_KEYWORDS
    ]
    bad_shapes = [
        keyword
        for keyword, (is_valid, _) in SHAPE_RULES.items()
        if keyword in schema and not is_valid(schema[keyword])
    ]
    errors.extend(
        UNSUPPORTED_SHAPE_MESSAGE.format(
            path=path, keyword=keyword, expected=SHAPE_RULES[keyword][1]
        )
        for keyword in bad_shapes
    )
    if KEYWORD_TYPE in schema and KEYWORD_TYPE not in bad_shapes:
        errors.extend(
            UNSUPPORTED_TYPE_MESSAGE.format(path=path, name=name)
            for name in as_type_list(schema[KEYWORD_TYPE])
            if name not in JSON_TYPES
        )
    if KEYWORD_PROPERTIES not in bad_shapes:
        for name, sub_schema in schema.get(KEYWORD_PROPERTIES, {}).items():
            errors.extend(check_schema(sub_schema, child_path(path, name)))
    if KEYWORD_ITEMS in schema:
        errors.extend(check_schema(schema[KEYWORD_ITEMS], child_path(path, KEYWORD_ITEMS)))
    return errors


def check_type(schema: Dict[str, Any], value: Any, path: str) -> List[str]:
    """Check the ``type`` keyword; empty when the schema does not declare one."""
    if KEYWORD_TYPE not in schema:
        return []
    names = as_type_list(schema[KEYWORD_TYPE])
    if any(matches_type(value, name) for name in names):
        return []
    return [
        WRONG_TYPE_MESSAGE.format(
            path=label(path), expected=TYPE_SEPARATOR.join(names), actual=type_name(value)
        )
    ]


def check_value_keywords(schema: Dict[str, Any], value: Any, path: str) -> List[str]:
    """Check ``enum`` and ``const``, which apply to a value of any type."""
    errors = []
    options = schema.get(KEYWORD_ENUM)
    if options is not None and not any(same_value(value, option) for option in options):
        values = VALUE_SEPARATOR.join(repr(option) for option in options)
        errors.append(ENUM_MESSAGE.format(path=label(path), values=values))
    if KEYWORD_CONST in schema and not same_value(value, schema[KEYWORD_CONST]):
        errors.append(CONST_MESSAGE.format(path=label(path), value=schema[KEYWORD_CONST]))
    return errors


def check_number(schema: Dict[str, Any], value: Any, path: str) -> List[str]:
    """Check ``minimum`` and ``maximum`` (inclusive) on an integer or a number."""
    errors = []
    if KEYWORD_MINIMUM in schema and value < schema[KEYWORD_MINIMUM]:
        errors.append(MINIMUM_MESSAGE.format(path=label(path), limit=schema[KEYWORD_MINIMUM]))
    if KEYWORD_MAXIMUM in schema and value > schema[KEYWORD_MAXIMUM]:
        errors.append(MAXIMUM_MESSAGE.format(path=label(path), limit=schema[KEYWORD_MAXIMUM]))
    return errors


def check_string(schema: Dict[str, Any], value: str, path: str) -> List[str]:
    """Check ``minLength`` on a string."""
    if KEYWORD_MIN_LENGTH in schema and len(value) < schema[KEYWORD_MIN_LENGTH]:
        return [MIN_LENGTH_MESSAGE.format(path=label(path), limit=schema[KEYWORD_MIN_LENGTH])]
    return []


def check_array(schema: Dict[str, Any], value: List[Any], path: str) -> List[str]:
    """Check ``minItems``, ``maxItems`` and ``items`` on an array."""
    errors = []
    if KEYWORD_MIN_ITEMS in schema and len(value) < schema[KEYWORD_MIN_ITEMS]:
        errors.append(MIN_ITEMS_MESSAGE.format(path=label(path), limit=schema[KEYWORD_MIN_ITEMS]))
    if KEYWORD_MAX_ITEMS in schema and len(value) > schema[KEYWORD_MAX_ITEMS]:
        errors.append(MAX_ITEMS_MESSAGE.format(path=label(path), limit=schema[KEYWORD_MAX_ITEMS]))
    if KEYWORD_ITEMS in schema:
        for index, item in enumerate(value):
            errors.extend(check_node(schema[KEYWORD_ITEMS], item, index_path(path, index)))
    return errors


def check_object(schema: Dict[str, Any], value: Dict[str, Any], path: str) -> List[str]:
    """Check ``properties``, ``required`` and ``additionalProperties`` on an object."""
    errors = []
    properties = schema.get(KEYWORD_PROPERTIES, {})
    for name, sub_schema in properties.items():
        if name in value:
            errors.extend(check_node(sub_schema, value[name], child_path(path, name)))
    for name in schema.get(KEYWORD_REQUIRED, []):
        if name not in value:
            errors.append(MISSING_REQUIRED_MESSAGE.format(path=child_path(path, name)))
    if schema.get(KEYWORD_ADDITIONAL) is False:
        errors.extend(
            ADDITIONAL_MESSAGE.format(path=child_path(path, name))
            for name in value
            if name not in properties
        )
    return errors


def check_node(schema: Dict[str, Any], value: Any, path: str) -> List[str]:
    """Validate ``value`` against one (sub-)schema and return every error found."""
    errors = check_type(schema, value, path)
    errors.extend(check_value_keywords(schema, value, path))
    if matches_type(value, TYPE_NUMBER):
        errors.extend(check_number(schema, value, path))
    if isinstance(value, str):
        errors.extend(check_string(schema, value, path))
    if isinstance(value, list):
        errors.extend(check_array(schema, value, path))
    if isinstance(value, dict):
        errors.extend(check_object(schema, value, path))
    return errors


def get_path(data: Any, *names: str) -> Any:
    """Return ``data[n1][n2]...`` or ``None`` when any step is missing or not an object."""
    for name in names:
        if not isinstance(data, dict):
            return None
        data = data.get(name)
    return data


def check_plan_rules(plan: Any) -> List[str]:
    """Apply the plan rules that the schema cannot express.

    Args:
        plan: Decoded plan; any malformed part is skipped (the schema reports it).

    Returns:
        One message per broken rule: TDD without cases, docs with both or neither of
        changes and reason, a ``load`` test type without load settings, a critical plan
        without the ``mutation`` test type, and load settings without the ``load`` type.
    """
    errors = []
    tests_path = child_path(PLAN_STAGE, PLAN_TESTS)
    tests = get_path(plan, PLAN_STAGE, PLAN_TESTS)
    cases = get_path(tests, PLAN_CASES)
    if get_path(tests, PLAN_TDD) is True and isinstance(cases, list) and not cases:
        errors.append(TDD_NEEDS_CASES_MESSAGE.format(path=child_path(tests_path, PLAN_CASES)))
    docs_path = child_path(PLAN_STAGE, PLAN_DOCS)
    docs = get_path(plan, PLAN_STAGE, PLAN_DOCS)
    if isinstance(docs, dict) and PLAN_DOCS_CHANGES in docs:
        has_changes = bool(docs[PLAN_DOCS_CHANGES])
        has_reason = bool(docs.get(PLAN_DOCS_REASON))
        if has_changes and has_reason:
            errors.append(DOCS_BOTH_MESSAGE.format(path=docs_path))
        if not has_changes and not has_reason:
            errors.append(DOCS_NONE_MESSAGE.format(path=docs_path))
    types = get_path(tests, PLAN_TYPES)
    if isinstance(types, list) and PLAN_LOAD in types and get_path(tests, PLAN_LOAD) is None:
        errors.append(LOAD_REQUIRED_MESSAGE.format(path=child_path(tests_path, PLAN_LOAD)))
    types_path = child_path(tests_path, PLAN_TYPES)
    if isinstance(types, list):
        if get_path(tests, PLAN_CRITICAL) is True and PLAN_MUTATION not in types:
            errors.append(CRITICAL_NEEDS_MUTATION_MESSAGE.format(path=types_path))
        if get_path(tests, PLAN_LOAD) is not None and PLAN_LOAD not in types:
            errors.append(LOAD_NEEDS_TYPE_MESSAGE.format(path=types_path))
    return errors


def check_document(schema: Any, plan: Any) -> List[str]:
    """Validate a plan against a schema already known to be supported, then apply the rules.

    Args:
        schema: Decoded plan schema, already accepted by ``check_schema``.
        plan: Decoded plan.

    Returns:
        Schema errors followed by rule errors; empty when the plan is valid.
    """
    return check_node(schema, plan, "") + check_plan_rules(plan)


def check_plan(schema: Any, plan: Any) -> List[str]:
    """Validate a plan against its schema and then apply the plan rules.

    Args:
        schema: Decoded plan schema.
        plan: Decoded plan.

    Returns:
        Schema errors followed by rule errors; empty when the plan is valid. When the
        schema itself uses an unsupported keyword, only the schema errors.
    """
    return check_schema(schema) or check_document(schema, plan)


def check_json(schema: Any, document: Any) -> List[str]:
    """Validate a document against a schema without applying any plan rule.

    Args:
        schema: Decoded schema.
        document: Decoded document.

    Returns:
        The schema errors when the schema uses an unsupported keyword; otherwise the
        document errors. Empty when the document is valid.
    """
    return check_schema(schema) or check_node(schema, document, "")


def reject_constant(name: str) -> Any:
    """Refuse ``NaN``, ``Infinity`` and ``-Infinity``, which are not valid JSON.

    Args:
        name: The constant that ``json`` found.

    Raises:
        ValueError: Always, so the file is reported as invalid JSON.
    """
    raise ValueError(NON_JSON_CONSTANT_MESSAGE.format(name=name))


def read_json(file: str) -> Any:
    """Read and decode a JSON file.

    Args:
        file: Path of the file.

    Returns:
        The decoded document.

    Raises:
        ValueError: With a Spanish message when the file cannot be read or decoded.
    """
    try:
        with open(file, encoding=FILE_ENCODING) as handle:
            return json.load(handle, parse_constant=reject_constant)
    except OSError as error:
        raise ValueError(READ_ERROR_MESSAGE.format(file=file, detail=error.strerror)) from error
    except (ValueError, RecursionError) as error:
        raise ValueError(INVALID_JSON_MESSAGE.format(file=file, detail=error)) from error


def build_parser() -> argparse.ArgumentParser:
    """Return the command line parser (``--schema`` and ``--file``, both required)."""
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("--schema", required=True, help=SCHEMA_HELP)
    parser.add_argument("--file", required=True, help=FILE_HELP)
    return parser


def report(file: str, errors: List[str]) -> int:
    """Print one ``<file>: <message>`` line per error and return the exit code."""
    for message in errors:
        print(FILE_ERROR_LINE.format(file=file, message=message), file=sys.stderr)
    return EXIT_INVALID if errors else EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the CLI.

    Args:
        argv: Arguments without the program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` when the file is valid and ``2`` otherwise (messages go to ``stderr``).
    """
    args = build_parser().parse_args(argv)
    try:
        schema = read_json(args.schema)
        plan = read_json(args.file)
    except ValueError as error:
        print(error, file=sys.stderr)
        return EXIT_INVALID
    schema_errors = check_schema(schema)
    if schema_errors:
        return report(args.schema, schema_errors)
    return report(args.file, check_document(schema, plan))


if __name__ == "__main__":
    sys.exit(main())
