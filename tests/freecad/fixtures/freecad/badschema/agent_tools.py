# SPDX-License-Identifier: LGPL-3.0-only
"""Broken adapter: a schema type outside the supported subset."""

AGENT_API = 1
TOOLS = [
    {
        "id": "thing",
        "doc": "Make a thing.",
        "input": {"type": "object", "properties": {"count": {"type": "integr"}}},
        "fn": "agent_tools:thing",
    }
]


def thing(count=1):
    return {}
