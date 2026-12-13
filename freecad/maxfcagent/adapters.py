# SPDX-License-Identifier: LGPL-3.0-only
"""AGENT_API v1 workbench adapters (S11, docs/adr/0001-agent-api-v1.md).

A workbench opts in with ``freecad/<wb>/agent_tools.py``. ``register(registry)`` finds those modules on
``freecad.__path__``, validates each one completely, and registers its tools as ``<wb>.<id>``. They run through the
same executor as the core tools. A broken adapter is skipped with its reason and never breaks the registry.
"""

import importlib
import inspect
import json
import os
import re

import FreeCAD as App

from . import fmt, refs, schema
from .errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .tools.document import DOCUMENT_PARAM

AGENT_API = 1

_ID_RE = re.compile(r"^[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)*$")
_REQUIRED_KEYS = ("id", "doc", "input", "fn")
_ENTRY_KEYS = _REQUIRED_KEYS + ("mutating", "example")
# Params the core passes itself: the document selector and the doc/warnings keyword arguments.
_RESERVED_PARAMS = ("document", "doc", "warnings")


class AdapterError(Exception):
    """Why an adapter module is invalid."""


class Adapter:
    """A validated adapter: its tools as ``Registry.register`` arguments, optional describe and skill path."""

    def __init__(self, name, module, tools, describe, skill):
        self.name = name
        self.module = module
        self.package = "freecad." + name
        self.tools = tools
        self.describe = describe
        self.skill = skill

    def owns(self, obj):
        """Whether the module of ``obj``'s Proxy (instance or class) is in this adapter's package."""
        proxy = getattr(obj, "Proxy", None)
        if proxy is None:
            return False
        modules = (getattr(proxy, "__module__", None), type(proxy).__module__)
        return any(isinstance(m, str) and (m == self.package or m.startswith(self.package + ".")) for m in modules)

    def describe_object(self, obj, sub, doc):
        args = (obj,) if sub is None else (obj, sub)
        kwargs = {"doc": doc} if _accepts(self.describe, "doc") else {}
        label = "%s.describe" % self.name
        result = _convert(label, _invoke(label, self.describe, *args, **kwargs))
        if not isinstance(result, dict):
            raise ToolError(EXECUTION_ERROR, "%s returned %s, not a dict" % (label, type(result).__name__))
        return result


def register(registry):
    """Register every valid adapter's tools and the ``adapters.list`` tool; returns the loaded adapters."""
    found, skipped = discover()
    loaded = []
    for adapter in found:
        taken = sorted(set(t[0] for t in adapter.tools) & set(registry.ids()))
        if taken:
            reason = "tool ids already registered: %s" % ", ".join(taken)
            skipped.append({"name": adapter.name, "module": adapter.module, "reason": reason})
            continue
        for tool in adapter.tools:
            registry.register(*tool)
        loaded.append(adapter)

    def list_adapters(params):
        return {
            "loaded": [
                {
                    "name": a.name,
                    "module": a.module,
                    "tools": sorted(t[0] for t in a.tools),
                    "describe": a.describe is not None,
                    "skill": a.name if a.skill else None,
                }
                for a in loaded
            ],
            "skipped": skipped,
        }

    registry.register(
        "adapters.list",
        "List the workbench adapters (AGENT_API v1): the loaded ones with their tool ids, and the skipped ones "
        "with the reason (import error, unsupported AGENT_API version, invalid tool entry).",
        {"type": "object", "additionalProperties": False, "properties": {}},
        list_adapters,
    )
    return loaded


def discover():
    """``(adapters, skipped)`` from ``freecad.<wb>.agent_tools`` modules, in ``freecad.__path__`` order."""
    import freecad

    adapters, skipped = [], []
    seen = {"maxfcagent"}
    for entry in list(freecad.__path__):
        try:
            names = sorted(os.listdir(entry))
        except OSError:
            continue
        for name in names:
            if name in seen or not name.isidentifier() or not os.path.isdir(os.path.join(entry, name)):
                continue
            seen.add(name)  # like the import system, the first directory with this name wins
            if not os.path.isfile(os.path.join(entry, name, "agent_tools.py")):
                continue
            module = "freecad.%s.agent_tools" % name
            try:
                adapters.append(_load(name, module))
            except AdapterError as exc:
                skipped.append({"name": name, "module": module, "reason": str(exc)})
            except Exception as exc:  # noqa: BLE001 - a broken adapter never breaks the registry
                skipped.append({"name": name, "module": module, "reason": "%s: %s" % (type(exc).__name__, exc)})
    return adapters, skipped


def _load(name, module_name):
    module = importlib.import_module(module_name)
    if not hasattr(module, "AGENT_API"):
        raise AdapterError("AGENT_API is missing")
    api = module.AGENT_API
    if type(api) is not int or api != AGENT_API:
        raise AdapterError("AGENT_API %r is not supported (supported: %d)" % (api, AGENT_API))
    entries = getattr(module, "TOOLS", None)
    if not isinstance(entries, list):
        raise AdapterError("TOOLS must be a list, got %s" % type(entries).__name__)
    package = "freecad." + name
    tools, ids = [], set()
    for index, entry in enumerate(entries):
        tool = _tool(name, package, entry, "TOOLS[%d]" % index)
        if tool[0] in ids:
            raise AdapterError("TOOLS[%d].id: %r is used twice" % (index, entry["id"]))
        ids.add(tool[0])
        tools.append(tool)
    describe = getattr(module, "describe", None)
    if describe is not None and not callable(describe):
        raise AdapterError("describe must be a function")
    skill = getattr(module, "SKILL", None)
    if skill is not None:
        path = os.path.join(os.path.dirname(os.path.abspath(module.__file__)), skill) if isinstance(skill, str) else None
        if path is None or not os.path.isfile(path):
            raise AdapterError("SKILL: %r is not a file in the package" % (skill,))
        skill = path
    return Adapter(name, module_name, tools, describe, skill)


def _tool(name, package, entry, path):
    """``(id, doc, input, func, mutating)`` for ``Registry.register``, from one valid TOOLS entry."""
    if not isinstance(entry, dict):
        raise AdapterError("%s: must be a dict, got %s" % (path, type(entry).__name__))
    unknown = sorted(set(entry) - set(_ENTRY_KEYS), key=str)
    if unknown:
        raise AdapterError("%s: unknown keys %s (allowed: %s)" % (path, unknown, ", ".join(_ENTRY_KEYS)))
    for key in _REQUIRED_KEYS:
        if key not in entry:
            raise AdapterError("%s.%s is required" % (path, key))
    if not isinstance(entry["id"], str) or not _ID_RE.match(entry["id"]):
        raise AdapterError("%s.id: %r is not a dotted lowercase name such as 'profile.create'" % (path, entry["id"]))
    if not isinstance(entry["doc"], str) or not entry["doc"].strip():
        raise AdapterError("%s.doc: must be a non-empty string" % path)
    input_schema = entry["input"]
    _check_schema(input_schema, path + ".input")
    if input_schema.get("type") != "object":
        raise AdapterError('%s.input.type: must be "object"' % path)
    for reserved in _RESERVED_PARAMS:
        if reserved in input_schema.get("properties", {}):
            raise AdapterError("%s.input.properties.%s: the name is reserved for the core" % (path, reserved))
    mutating = entry.get("mutating", True)
    if not isinstance(mutating, bool):
        raise AdapterError("%s.mutating: must be true or false" % path)
    doc = entry["doc"]
    if "example" in entry:
        example = entry["example"]
        errors = schema.validate(input_schema, example) if isinstance(example, dict) else [{"message": "not a dict"}]
        if errors:
            raise AdapterError("%s.example: does not match input (%s)" % (path, errors[0]["message"]))
        doc = "%s Example: %s" % (doc, json.dumps(entry["example"]))
    func = _resolve(package, entry["fn"], path + ".fn")
    takes_doc = _accepts(func, "doc")
    if takes_doc:
        input_schema = dict(input_schema, properties=dict(input_schema.get("properties", {}), document=DOCUMENT_PARAM))
    tool_id = "%s.%s" % (name, entry["id"])
    return tool_id, doc, input_schema, _tool_function(tool_id, func, takes_doc), mutating


def _resolve(package, fn, path):
    if not isinstance(fn, str) or fn.count(":") != 1:
        raise AdapterError("%s: %r is not 'module:function'" % (path, fn))
    module_name, func_name = fn.split(":")
    try:
        module = importlib.import_module("." + module_name, package)
    except Exception as exc:  # noqa: BLE001 - reported as the adapter's reason
        raise AdapterError("%s: cannot import %s.%s: %s: %s" % (path, package, module_name, type(exc).__name__, exc)) from exc
    func = getattr(module, func_name, None)
    if not callable(func):
        raise AdapterError("%s: %s has no function %r" % (path, module.__name__, func_name))
    return func


def _check_schema(node, path):
    """Raise ``AdapterError`` unless ``node`` is in the schema subset that ``schema.validate`` supports."""
    if not isinstance(node, dict):
        raise AdapterError("%s: a schema must be a dict" % path)
    if "type" in node:
        names = node["type"] if isinstance(node["type"], list) else [node["type"]]
        for type_name in names:
            if type_name not in schema._TYPES:
                raise AdapterError("%s.type: unknown type %r (supported: %s)" % (path, type_name, ", ".join(schema._TYPES)))
    properties = node.get("properties", {})
    if not isinstance(properties, dict):
        raise AdapterError("%s.properties: must be a dict" % path)
    for prop, sub in properties.items():
        _check_schema(sub, "%s.properties.%s" % (path, prop))
    required = node.get("required", [])
    if not isinstance(required, list) or not all(isinstance(r, str) for r in required):
        raise AdapterError("%s.required: must be a list of names" % path)
    if "items" in node:
        _check_schema(node["items"], path + ".items")
    if "enum" in node and not isinstance(node["enum"], list):
        raise AdapterError("%s.enum: must be a list" % path)
    for bound in ("minimum", "maximum"):
        if bound in node and (isinstance(node[bound], bool) or not isinstance(node[bound], (int, float))):
            raise AdapterError("%s.%s: must be a number" % (path, bound))
    extra = node.get("additionalProperties", True)
    if isinstance(extra, dict):
        _check_schema(extra, path + ".additionalProperties")
    elif not isinstance(extra, bool):
        raise AdapterError("%s.additionalProperties: must be a bool or a schema" % path)


def _tool_function(tool_id, func, takes_doc):
    """``run(params)`` for the registry: keyword arguments in, converted dict out (see the ADR)."""
    takes_warnings = _accepts(func, "warnings")

    def run(params):
        kwargs = dict(params)
        if takes_doc:
            kwargs["doc"] = refs.find_document(kwargs.pop("document", None))
        warnings = []
        if takes_warnings:
            kwargs["warnings"] = warnings
        result = _convert(tool_id, _invoke(tool_id, func, **kwargs))
        if not isinstance(result, dict):
            result = {"result": result}
        if warnings:
            result["warnings"] = list(result.get("warnings", [])) + [str(w) for w in warnings]
        return result

    return run


def _invoke(label, func, *args, **kwargs):
    """Call adapter code; ``ValueError`` is the agent's ``invalid_params``, anything else propagates."""
    try:
        return func(*args, **kwargs)
    except ValueError as exc:
        raise ToolError(INVALID_PARAMS, "%s: %s" % (label, exc)) from exc


def _convert(label, value):
    try:
        return to_json(value)
    except TypeError as exc:
        raise ToolError(EXECUTION_ERROR, "%s: %s" % (label, exc)) from exc


def to_json(value, path="result"):
    """``value`` with FreeCAD objects, vectors, placements and quantities converted; ``TypeError`` otherwise."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        converted = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("%s: key %r is not a string, so the result is not JSON" % (path, key))
            converted[key] = to_json(item, "%s.%s" % (path, key))
        return converted
    if isinstance(value, (list, tuple)):
        return [to_json(item, "%s[%d]" % (path, index)) for index, item in enumerate(value)]
    if isinstance(value, App.DocumentObject):
        return {"name": value.Name, "label": value.Label}
    if isinstance(value, App.Vector):
        return fmt.vec(value)
    if isinstance(value, App.Placement):
        return fmt.placement(value)
    if isinstance(value, App.Units.Quantity):
        return fmt.num(value.Value)
    raise TypeError("%s: %s is not JSON and has no conversion" % (path, type(value).__name__))


def _accepts(func, name):
    """Whether ``func`` takes the keyword argument ``name`` (by name or through ``**kwargs``)."""
    try:
        parameters = inspect.signature(func).parameters.values()
    except (TypeError, ValueError):
        return False
    for param in parameters:
        if param.kind == param.VAR_KEYWORD:
            return True
        if param.name == name and param.kind in (param.POSITIONAL_OR_KEYWORD, param.KEYWORD_ONLY):
            return True
    return False
