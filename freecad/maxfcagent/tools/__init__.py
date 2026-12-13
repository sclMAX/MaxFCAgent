# SPDX-License-Identifier: LGPL-3.0-only
"""Core tools of the spike (S7)."""

from ..registry import Registry
from . import document, gui, objects, partdesign, sketch, topology


def build_registry():
    """A registry with every core tool registered."""
    registry = Registry()
    for module in (document, partdesign, sketch, topology, objects, gui):
        module.register(registry)
    return registry
