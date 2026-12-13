# SPDX-License-Identifier: LGPL-3.0-only
"""Core tools of the spike (S7)."""

from .. import context
from ..registry import Registry
from . import batch, document, gui, objects, partdesign, sketch, topology


def build_registry():
    """A registry with every core tool registered; installs the S10 document observer once."""
    context.install()
    registry = Registry()
    for module in (document, partdesign, sketch, topology, objects, gui, batch):
        module.register(registry)
    return registry
