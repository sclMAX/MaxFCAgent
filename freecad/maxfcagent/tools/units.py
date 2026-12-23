# SPDX-License-Identifier: LGPL-3.0-only
"""Quantities read from text."""

import FreeCAD as App


def quantity(text):
    """``App.Units.Quantity(text)``; ValueError when ``text`` is none.

    For a text that parses but adds other units ("1 kg + 1 mm", "1 m 2 kg") or takes a unit to a power out of range
    ("1 mm^100"), 26.3's constructor, like ``parseQuantity`` and ``Unit``, lets a C++ exception out: it skips every
    ``except`` and ``finally`` of Python, so the tool call never ends. ``getValueAs`` reads its text with the same
    parser and turns that exception into an ArithmeticError, so it reads the text first."""
    problem = None
    try:
        App.Units.Quantity(1).getValueAs(text)
    except ArithmeticError as exc:
        problem = str(exc)
    except Exception:
        pass  # another unit than none, or a text the constructor refuses by itself
    if problem is None:
        try:
            return App.Units.Quantity(text)
        except (TypeError, ValueError) as exc:  # TypeError: a NUL or a lone surrogate
            problem = str(exc)
    raise ValueError("%r is not a quantity: %s" % (text, problem))
