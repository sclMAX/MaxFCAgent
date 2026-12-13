# SPDX-License-Identifier: LGPL-3.0-only
"""Stdlib validator for the JSON-schema subset used by tool inputs (S7).

Supported keywords: type (a name or a list of names), properties, required,
items, enum, minimum, maximum, additionalProperties (bool or schema).
Other keywords such as ``description`` are documentation only.
"""

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "null": lambda v: v is None,
}

_JSON_NAMES = {dict: "object", list: "array", str: "string", bool: "boolean", int: "integer", float: "number"}


def _json_type(value):
    return "null" if value is None else _JSON_NAMES.get(type(value), type(value).__name__)


def validate(schema, value, path="params"):
    """Return a list of ``{"path", "message"}`` errors; empty when ``value`` is valid."""
    errors = []
    _check(schema, value, path, errors)
    return errors


def _error(errors, path, message):
    errors.append({"path": path, "message": "%s: %s" % (path, message)})


def _check(schema, value, path, errors):
    expected = schema.get("type")
    if expected is not None:
        names = expected if isinstance(expected, list) else [expected]
        if not any(_TYPES[name](value) for name in names):
            _error(errors, path, "expected %s, got %s" % (" or ".join(names), _json_type(value)))
            return
    if "enum" in schema and value not in schema["enum"]:
        _error(errors, path, "must be one of %s, got %r" % (", ".join(map(repr, schema["enum"])), value))
        return
    if _TYPES["number"](value):
        if "minimum" in schema and value < schema["minimum"]:
            _error(errors, path, "must be >= %s, got %s" % (schema["minimum"], value))
        if "maximum" in schema and value > schema["maximum"]:
            _error(errors, path, "must be <= %s, got %s" % (schema["maximum"], value))
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                _error(errors, "%s.%s" % (path, name), "is required")
        extra = schema.get("additionalProperties", True)
        for name, item in value.items():
            item_path = "%s.%s" % (path, name)
            if name in properties:
                _check(properties[name], item, item_path, errors)
            elif extra is False:
                allowed = ", ".join(sorted(properties)) or "none"
                _error(errors, item_path, "unknown field (allowed: %s)" % allowed)
            elif isinstance(extra, dict):
                _check(extra, item, item_path, errors)
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            _check(schema["items"], item, "%s[%d]" % (path, index), errors)
