# SPDX-License-Identifier: LGPL-3.0-only
"""AGENT_API v1 adapter of the fake workbench; it does not import MaxFCAgent."""

AGENT_API = 1
SKILL = "skill.md"

# Calls that reached make_widget, so tests can prove that invalid params never do.
CALLS = []

_WIDGET = {"type": "object", "additionalProperties": False, "required": ["widget"], "properties": {"widget": {"type": "string"}}}

TOOLS = [
    {
        "id": "widget.make",
        "doc": "Make a cube widget of the given size in mm, optionally checked against an object it goes near.",
        "input": {
            "type": "object",
            "additionalProperties": False,
            "required": ["size"],
            "properties": {"size": {"type": "number", "minimum": 0}, "near": {"type": "string"}},
        },
        "fn": "agent_tools:make_widget",
        "example": {"size": 10},
    },
    {
        "id": "widget.info",
        "doc": "Read a widget: the object, its side length and its placement.",
        "input": _WIDGET,
        "fn": "agent_tools:widget_info",
        "mutating": False,
    },
    {"id": "widget.explode", "doc": "Always fails with an unexpected error.", "input": {"type": "object"}, "fn": "agent_tools:explode"},
    {
        "id": "widget.leak",
        "doc": "Make a widget and return its raw shape, which is not JSON.",
        "input": {"type": "object"},
        "fn": "agent_tools:leak",
    },
]


def make_widget(size, near=None, doc=None, warnings=None):
    import FreeCAD as App

    from .feature import make_widget as make

    CALLS.append(size)
    obj = make(doc, size)
    if near is not None and doc.getObject(near) is None:
        raise ValueError("near: no object %r in %s" % (near, doc.Name))
    if size > 100:
        warnings.append("size %s mm is larger than 100 mm" % size)
    return {"widget": obj, "corner": App.Vector(size, size, size)}


def widget_info(widget):
    import FreeCAD as App

    obj = App.ActiveDocument.getObject(widget)
    if obj is None:
        raise ValueError("widget: no object %r" % widget)
    return (obj, obj.Size, obj.Placement)


def explode(doc=None):
    raise RuntimeError("boom")


def leak(doc=None):
    from .feature import make_widget as make

    return {"shape": make(doc, 5).Shape}


def describe(obj, sub=None, *, doc=None):
    return {"kind": "Widget", "size": obj.Size, "sub": sub, "document": doc.Name, "self": obj}
