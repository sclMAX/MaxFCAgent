# SPDX-License-Identifier: LGPL-3.0-only
"""Tool registry: register, find and call tools (S7).

The registry knows nothing about agents or transports. A bridge calls
``find(query, limit)`` and ``call(tool_id, params)``; ``call`` returns a
JSON-ready dict or raises ``ToolError`` with an S8 error code.
"""

import re

from . import context, schema
from .errors import EXECUTION_ERROR, INVALID_PARAMS, UNKNOWN_TOOL, ToolError, closest

__all__ = ["Registry", "Tool", "ToolError"]

# Weights of a query token matched in the tool id, a parameter name or the doc.
_ID_WEIGHT = 3
_PARAM_WEIGHT = 2
_DOC_WEIGHT = 1


class Tool:
    def __init__(self, tool_id, doc, input_schema, func, mutating):
        self.id = tool_id
        self.doc = doc
        self.input = input_schema
        self.func = func
        self.mutating = mutating
        self._tokens = (
            (_ID_WEIGHT, set(_tokens(tool_id))),
            (_PARAM_WEIGHT, set(_tokens(" ".join(_param_names(input_schema))))),
            (_DOC_WEIGHT, set(_tokens(doc))),
        )

    def describe(self):
        return {"id": self.id, "doc": self.doc, "input": self.input}

    def match(self, query_tokens):
        """(matched query tokens, weighted score)."""
        covered = 0
        score = 0
        for token in query_tokens:
            best = max((weight for weight, tokens in self._tokens if token in tokens), default=0)
            covered += best > 0
            score += best
        return covered, score


class Registry:
    def __init__(self):
        self._tools = {}

    def register(self, tool_id, doc, input_schema, func, mutating=False):
        """Add a tool. ``func(params) -> dict``.

        A mutating tool runs inside one document transaction followed by a
        recompute, and its result gets a ``verification`` entry (see executor).
        The document is ``params["document"]`` or the active one.
        """
        if tool_id in self._tools:
            raise ValueError("tool %r is already registered" % tool_id)
        self._tools[tool_id] = Tool(tool_id, doc, input_schema, func, mutating)

    def ids(self):
        return sorted(self._tools)

    def find(self, query, limit=10):
        """Tools ranked by query tokens matched in id, parameter names and doc.

        An empty query lists every tool, sorted by id.
        """
        tokens = _tokens(query)
        ranked = []
        for tool in self._tools.values():
            covered, score = tool.match(tokens)
            if covered or not tokens:
                ranked.append((-covered, -score, tool.id, tool))
        ranked.sort(key=lambda item: item[:3])
        return [item[3].describe() for item in ranked[: max(limit, 0)]]

    def call(self, tool_id, params=None):
        """Validate ``params`` against the tool schema, then run the tool.

        Document changes made during the call are the registry's, never user changes (S10).
        """
        tool, params = self.resolve(tool_id, params)
        with context.registry_call():
            try:
                if tool.mutating:
                    from . import executor

                    return executor.run_mutating(tool.id, tool.func, params)
                return tool.func(params)
            except ToolError:
                raise
            except Exception as exc:
                raise failure(tool.id, exc) from exc

    def resolve(self, tool_id, params=None):
        """``(tool, params)`` once ``tool_id`` exists and ``params`` match its schema; runs nothing."""
        tool = self._tools.get(tool_id)
        if tool is None:
            near = closest(tool_id, self._tools)
            hint = ("; closest: %s" % ", ".join(near)) if near else ""
            raise ToolError(
                UNKNOWN_TOOL,
                "unknown tool %r%s. Use find to search the tools." % (tool_id, hint),
                {"closest": near, "tools": self.ids()},
            )
        params = {} if params is None else params
        errors = schema.validate(tool.input, params)
        if errors:
            raise ToolError(INVALID_PARAMS, "; ".join(e["message"] for e in errors), {"errors": errors})
        return tool, params


def failure(tool_id, exc):
    """The ``execution_error`` for an unexpected exception raised by a tool."""
    return ToolError(EXECUTION_ERROR, "%s failed: %s: %s" % (tool_id, type(exc).__name__, exc))


def _stem(token):
    return token[:-1] if len(token) > 3 and token.endswith("s") else token


def _tokens(text):
    return [_stem(t) for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def _param_names(node):
    """Every property name in a schema, nested ones included."""
    names = []
    for name, sub in node.get("properties", {}).items():
        names.append(name)
        names.extend(_param_names(sub))
    if isinstance(node.get("items"), dict):
        names.extend(_param_names(node["items"]))
    return names
