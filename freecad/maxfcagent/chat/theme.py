# SPDX-License-Identifier: LGPL-3.0-only
"""Chat panel colors derived from the active Qt palette, so FreeCAD theme switches repaint the panel.

`tokens(roles)` is Qt-free: it takes the palette roles as RGB tuples and returns hex color tokens.
`palette_roles(palette)` reads those roles from a QPalette. Widgets call
`tokens(palette_roles(self.palette()))` when they build their stylesheet, and again on
QEvent.PaletteChange / QEvent.StyleChange.
"""

ROLES = (
    "window", "base", "alternate_base", "text", "window_text", "button", "button_text",
    "highlight", "highlighted_text", "mid", "placeholder_text",
)

_QT_ROLES = {
    "window": "Window", "base": "Base", "alternate_base": "AlternateBase", "text": "Text",
    "window_text": "WindowText", "button": "Button", "button_text": "ButtonText",
    "highlight": "Highlight", "highlighted_text": "HighlightedText", "mid": "Mid",
    "placeholder_text": "PlaceholderText",
}

# Semantic tints picked by the palette's lightness, so they stay readable on both.
_TINTS = {
    True: {"error": (255, 138, 128), "warning": (255, 204, 102), "success": (125, 220, 138)},
    False: {"error": (179, 38, 30), "warning": (138, 90, 0), "success": (30, 122, 52)},
}


def blend(a, b, t):
    """The color t of the way from a to b (t=0 is a, t=1 is b)."""
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def lightness(rgb):
    r, g, b = rgb
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


def hex_color(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


def tokens(roles):
    """Color tokens for the chat widgets from palette roles {name: (r, g, b)}; KeyError on a missing role."""
    r = {name: tuple(roles[name]) for name in ROLES}
    dark = lightness(r["base"]) < 0.5
    out = {
        "window": r["window"],
        "base": r["base"],
        "text": r["text"],
        "window_text": r["window_text"],
        "button": r["button"],
        "button_text": r["button_text"],
        "accent": r["highlight"],
        "accent_text": r["highlighted_text"],
        "placeholder": r["placeholder_text"],
        "muted": blend(r["base"], r["text"], 0.65),
        "border": blend(r["base"], r["text"], 0.22),
        "user_bubble": blend(r["base"], r["highlight"], 0.22 if dark else 0.14),
        "agent_bubble": blend(r["base"], r["alternate_base"], 1.0) if r["alternate_base"] != r["base"]
        else blend(r["base"], r["text"], 0.06),
        "code_bg": blend(r["base"], r["text"], 0.12),
        **_TINTS[dark],
    }
    result = {key: hex_color(value) for key, value in out.items()}
    result["is_dark"] = dark
    return result


def palette_roles(palette):
    """Read ROLES from a QPalette as RGB tuples."""
    from PySide import QtGui

    roles = {}
    for name, qt_name in _QT_ROLES.items():
        color = palette.color(getattr(QtGui.QPalette, qt_name))
        roles[name] = (color.red(), color.green(), color.blue())
    return roles
