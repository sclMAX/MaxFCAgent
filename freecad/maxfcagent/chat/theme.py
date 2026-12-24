# SPDX-License-Identifier: LGPL-3.0-only
"""Chat panel colors derived from the active Qt palette, so FreeCAD theme switches repaint the panel.

`tokens(roles)` is Qt-free: it takes the palette roles as RGB tuples and returns hex color tokens.
`palette_roles(palette)` reads those roles from a QPalette. Widgets call
`tokens(palette_roles(self.palette()))` when they build their stylesheet, and again on
QEvent.PaletteChange / QEvent.StyleChange.

FreeCAD themes (FreeCAD Light, FreeCAD Dark...) are an application stylesheet and leave the QPalette
as the desktop set it, so a light theme can sit on a dark palette. When the application has a
stylesheet, `palette_roles` reads the colors that stylesheet gives to probe widgets instead
(`overlay_roles`).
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


_PROVIDER_COLORS = {"claude": (217, 119, 87), "codex": (16, 163, 127), "gemini": (76, 141, 246),
                    "antigravity": (139, 92, 246)}


def provider_color(provider_id):
    """The RGB color of a provider's avatar: one for each curated agent, one for the APIs, one for the custom ones."""
    return _PROVIDER_COLORS.get(provider_id, (14, 165, 190) if provider_id.startswith("api:") else (217, 160, 40))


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


# Which probe widget's stylesheet colors replace which palette roles.
_PROBE_ROLES = {
    "dock": ("window",),  # FreeCAD.qss paints the main background on QMainWindow and QDockWidget only
    "widget": ("window_text",),
    "text_edit": ("base", "text", "highlight", "highlighted_text"),
    "button": ("button", "button_text"),
}


def overlay_roles(roles, probes):
    """`roles` with the stylesheet colors read from probe widgets {"dock"|"widget"|"text_edit"|"button": roles}.

    When the stylesheet changes the base color, the palette's alternate base, mid and placeholder
    belong to another theme, so they are derived from the new base and text instead.
    """
    out = dict(roles)
    for probe, names in _PROBE_ROLES.items():
        if probes and probe in probes:
            for name in names:
                out[name] = tuple(probes[probe][name])
    if out["base"] != tuple(roles["base"]):
        out["alternate_base"] = out["base"]
        out["mid"] = blend(out["base"], out["text"], 0.35)
        out["placeholder_text"] = blend(out["base"], out["text"], 0.5)
    return out


def _rgb(brush):
    """A brush's color; for a gradient (FreeCAD buttons use them), its middle stop."""
    gradient = brush.gradient()
    stops = gradient.stops() if gradient is not None else []
    color = stops[len(stops) // 2][1] if stops else brush.color()
    return (color.red(), color.green(), color.blue())


def _read(palette):
    from PySide import QtGui

    return {name: _rgb(palette.brush(getattr(QtGui.QPalette, qt_name))) for name, qt_name in _QT_ROLES.items()}


def palette_roles(palette):
    """ROLES as RGB tuples: from `palette`, overlaid with the application stylesheet's colors if it has one."""
    from PySide import QtWidgets

    roles = _read(palette)
    app = QtWidgets.QApplication.instance()
    if app is None or not app.styleSheet():
        return roles
    probes = {}
    for name, cls in (("dock", QtWidgets.QDockWidget), ("widget", QtWidgets.QWidget), ("text_edit", QtWidgets.QTextEdit),
                      ("button", QtWidgets.QPushButton)):
        widget = cls()
        widget.ensurePolished()
        probes[name] = _read(widget.palette())
        widget.deleteLater()
    return overlay_roles(roles, probes)
