# SPDX-License-Identifier: LGPL-3.0-only
"""selection.get, view.screenshot and the chat's current-view capture. FreeCADGui is imported only when the GUI
is up."""

import base64
import os
import tempfile

import FreeCAD as App

from .. import fmt, refs
from ..errors import GUI_REQUIRED, ToolError
from .document import DOCUMENT_PARAM

VIEWS = {
    "iso": "viewIsometric",
    "front": "viewFront",
    "rear": "viewRear",
    "top": "viewTop",
    "bottom": "viewBottom",
    "right": "viewRight",
    "left": "viewLeft",
    "dimetric": "viewDimetric",
    "trimetric": "viewTrimetric",
}


def selection(params):
    if not App.GuiUp:
        return {"gui": False, "selection": []}
    import FreeCADGui as Gui

    picked = []
    for item in Gui.Selection.getSelectionEx():
        picked.append(
            {
                "document": item.DocumentName,
                "object": item.ObjectName,
                "label": item.Object.Label,
                "subs": list(item.SubElementNames),
                "points": [fmt.vec(p) for p in item.PickedPoints],
            }
        )
    return {"gui": True, "selection": picked}


def screenshot(params):
    if not App.GuiUp:
        raise ToolError(GUI_REQUIRED, "view.screenshot needs the FreeCAD GUI; headless FreeCADCmd has no 3D view")
    import FreeCADGui as Gui

    doc = refs.find_document(params.get("document"))
    view = Gui.getDocument(doc.Name).ActiveView
    if not hasattr(view, "saveImage"):
        raise ToolError(GUI_REQUIRED, "the active view of %r is not a 3D view" % doc.Name)
    if "view" in params:
        getattr(view, VIEWS[params["view"]])()
    view.fitAll()
    width, height = params.get("width", 800), params.get("height", 600)
    data = base64.b64encode(_save_png(view, width, height)).decode("ascii")
    return {"mime": "image/png", "data": data, "width": width, "height": height}


def capture_current_view():
    """PNG bytes of the active document's 3D view as the user sees it: no refit, no camera change, the view's
    own size (saveImage's -1 width and height)."""
    if not App.GuiUp:
        raise ToolError(GUI_REQUIRED, "capturing the 3D view needs the FreeCAD GUI")
    import FreeCADGui as Gui

    gui_doc = Gui.ActiveDocument
    view = gui_doc.ActiveView if gui_doc is not None else None
    if not hasattr(view, "saveImage"):
        raise ToolError(GUI_REQUIRED, "there is no active 3D view to capture; open a document and show its 3D view")
    return _save_png(view, -1, -1)


def _save_png(view, width, height):
    handle, path = tempfile.mkstemp(prefix="maxfcagent-", suffix=".png")
    os.close(handle)
    try:
        view.saveImage(path, width, height, "Current")
        with open(path, "rb") as image:
            return image.read()
    finally:
        os.remove(path)


def register(registry):
    registry.register(
        "selection.get",
        "Return what the user selected in the GUI: objects, sub-elements (faces, edges, vertices) and picked "
        "points. Headless it is empty with gui false.",
        {"type": "object", "additionalProperties": False, "properties": {}},
        selection,
    )
    registry.register(
        "view.screenshot",
        "Capture the 3D view as a PNG (base64) from a standard view (iso, front, top, right, ...), fitted to "
        "the model. Needs the GUI.",
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "document": DOCUMENT_PARAM,
                "view": {"type": "string", "enum": list(VIEWS)},
                "width": {"type": "integer", "minimum": 16, "maximum": 4096},
                "height": {"type": "integer", "minimum": 16, "maximum": 4096},
            },
        },
        screenshot,
    )
