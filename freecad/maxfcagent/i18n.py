# SPDX-License-Identifier: LGPL-3.0-only
"""UI text translation (S1): FreeCAD's Qt translator, loaded from ``translations/`` by init_gui.

``translate(context, text)`` and ``QT_TRANSLATE_NOOP(context, text)`` are the names ``lupdate`` extracts, so
their arguments must be string literals; the one exception is a value of a table marked with QT_TRANSLATE_NOOP,
translated where it is used, and that call's line says so in a comment naming QT_TRANSLATE_NOOP. Chat text uses the context "MaxFCAgent"; a command's MenuText and ToolTip
use its command id, which FreeCAD translates them with. Without FreeCAD's ``Qt`` module (host tests) the English
text stays. Chat modules translate their constants at import, which happens when the chat opens: a language
changed afterwards shows after FreeCAD restarts.
"""

import sys


def translate(context, text):
    qt = getattr(sys.modules.get("FreeCAD"), "Qt", None)
    return text if qt is None else qt.translate(context, text)


def QT_TRANSLATE_NOOP(context, text):  # noqa: N802 - the name lupdate looks for
    """Marks ``text`` for the catalog; FreeCAD translates it later (command MenuText and ToolTip)."""
    return text
