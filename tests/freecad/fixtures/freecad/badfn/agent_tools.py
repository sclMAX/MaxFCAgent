# SPDX-License-Identifier: LGPL-3.0-only
"""Broken adapter: fn names a function that does not exist."""

AGENT_API = 1
TOOLS = [{"id": "thing", "doc": "Make a thing.", "input": {"type": "object"}, "fn": "agent_tools:missing"}]
