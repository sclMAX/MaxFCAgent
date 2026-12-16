# SPDX-License-Identifier: LGPL-3.0-only
"""selection.get, view.screenshot and the chat's current-view capture. FreeCADGui, TechDrawGui and Qt are imported
only when the GUI is up."""

import base64
import math
import os
import tempfile
import time

import FreeCAD as App

from .. import fmt, refs
from ..errors import EXECUTION_ERROR, GUI_REQUIRED, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .techdraw import _HLR_TIMEOUT_MS, _wait_for_hlr, find_page

DEFAULT_WIDTH = 800
MAX_SIZE = 4096
_SUPERSAMPLE_WIDTH = 1600  # page renders are drawn at least this wide, then scaled down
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
    if "page" in params and "view" in params:
        raise ToolError(
            INVALID_PARAMS,
            "params.view: a page has no camera; give view for the 3D view or page for a TechDraw page, not both",
            {"path": "params.view"},
        )
    if not App.GuiUp:
        raise ToolError(GUI_REQUIRED, "view.screenshot needs the FreeCAD GUI; headless FreeCADCmd has no 3D view")
    import FreeCADGui as Gui

    doc = refs.find_document(params.get("document"))
    if "page" in params:
        page = find_page(doc, params["page"])
        if page.Template is None:
            raise ToolError(
                INVALID_PARAMS,
                "params.page: %s has no template, so it has no sheet to draw; give it one (techdraw.page makes pages "
                "with a template)" % page.Name,
                {"path": "params.page"},
            )
        return _page_screenshot(page, params.get("width"), params.get("height"))
    view = Gui.getDocument(doc.Name).ActiveView
    if not hasattr(view, "saveImage"):
        raise ToolError(GUI_REQUIRED, "the active view of %r is not a 3D view" % doc.Name)
    if "view" in params:
        getattr(view, VIEWS[params["view"]])()
    view.fitAll()
    width, height = params.get("width", DEFAULT_WIDTH), params.get("height", 600)
    data = base64.b64encode(_save_png(view, width, height)).decode("ascii")
    return {"mime": "image/png", "data": data, "width": width, "height": height}


def capture_current_view():
    """PNG bytes of the active tab as the user sees it. A 3D view: no refit, no camera change, the view's own size
    (saveImage's -1 width and height). A TechDraw page: its view's visible area, zoom and selection included."""
    if not App.GuiUp:
        raise ToolError(GUI_REQUIRED, "capturing a view needs the FreeCAD GUI")
    import FreeCADGui as Gui

    gui_doc = Gui.ActiveDocument
    view = gui_doc.ActiveView if gui_doc is not None else None
    if hasattr(view, "saveImage"):
        return _save_png(view, -1, -1)
    page_view = _active_page_widget() if hasattr(view, "getPage") else None
    if page_view is None:
        raise ToolError(
            GUI_REQUIRED,
            "there is no active 3D view or TechDraw page to capture; open a document and show its 3D view or a page",
        )
    return _png_bytes(page_view.viewport().grab().toImage())


def _mdi_area():
    import FreeCADGui as Gui
    from PySide import QtWidgets

    return Gui.getMainWindow().findChild(QtWidgets.QMdiArea)


def _active_page_widget():
    """The QGraphicsView of the TechDraw page in the current MDI tab, or None. currentSubWindow, unlike
    activeSubWindow, still answers while the chat dock or another application has the focus."""
    from PySide import QtWidgets

    tab = _mdi_area().currentSubWindow()
    return tab.widget().findChild(QtWidgets.QGraphicsView) if tab is not None else None


def _page_screenshot(page, width, height):
    """The whole sheet as printed (template included; no selection, no template field markers), drawn from
    TechDraw's own SVG export into a white image of the requested size, the sheet fitted and centred in it.

    The page's drawing (its scene) is built only when its tab opens, so the page is shown first; if that makes it
    the active tab, the tab the user had is made active again."""
    import FreeCADGui as Gui
    import TechDrawGui
    from PySide import QtCore, QtGui, QtSvg

    sheet_w, sheet_h = page.PageWidth, page.PageHeight
    if width is None and height is None:
        width = DEFAULT_WIDTH
    if height is None:
        height = _clamp(width * sheet_h / sheet_w)
    elif width is None:
        width = _clamp(height * sheet_w / sheet_h)
    selected = [(s.DocumentName, s.ObjectName, list(s.SubElementNames)) for s in Gui.Selection.getSelectionEx("", 0)]
    mdi = _mdi_area()
    previous = mdi.currentSubWindow()
    page.ViewObject.show()
    if previous is not None:
        mdi.setActiveSubWindow(previous)
    deadline = time.monotonic() + _HLR_TIMEOUT_MS / 1000
    _wait_for_hlr(deadline)  # hidden lines, then the faces that each finished view starts
    _wait_for_hlr(deadline)
    handle, path = tempfile.mkstemp(prefix="maxfcagent-", suffix=".svg")
    os.close(handle)
    try:
        TechDrawGui.exportPageAsSvg(page, path)  # clears the selection, restored below
        renderer = QtSvg.QSvgRenderer(path)
        if not renderer.isValid():
            raise ToolError(EXECUTION_ERROR, "TechDraw's SVG export of %s could not be read" % page.Name)
    finally:
        os.remove(path)
        for doc_name, obj_name, subs in selected:
            for sub in subs or [""]:
                Gui.Selection.addSelection(doc_name, obj_name, sub)
    # Thin lines such as section hatching drop out when the SVG is drawn small, so draw it at least 1600 px wide
    # and scale down smoothly.
    factor = _supersample(width, height)
    big_w, big_h = width * factor, height * factor
    image = QtGui.QImage(big_w, big_h, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("white"))
    scale = min(big_w / sheet_w, big_h / sheet_h)
    target = QtCore.QRectF((big_w - sheet_w * scale) / 2, (big_h - sheet_h * scale) / 2, sheet_w * scale, sheet_h * scale)
    painter = QtGui.QPainter(image)
    try:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        renderer.render(painter, target)
    finally:
        painter.end()
    if factor > 1:
        image = image.scaled(width, height, QtCore.Qt.AspectRatioMode.IgnoreAspectRatio,
                             QtCore.Qt.TransformationMode.SmoothTransformation)
    data = base64.b64encode(_png_bytes(image)).decode("ascii")
    return {"mime": "image/png", "data": data, "width": width, "height": height}


def _supersample(width, height):
    """How many times larger to draw a page before scaling it down: enough to reach _SUPERSAMPLE_WIDTH, but the
    drawn image never exceeds MAX_SIZE x MAX_SIZE pixels in all (a tall, narrow request would otherwise need
    gigabytes)."""
    wanted = math.ceil(_SUPERSAMPLE_WIDTH / width)
    allowed = math.isqrt(MAX_SIZE * MAX_SIZE // (width * height))
    return max(1, min(wanted, allowed))


def _clamp(size):
    return min(MAX_SIZE, max(16, int(round(size))))


def _png_bytes(image):
    from PySide import QtCore

    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ToolError(EXECUTION_ERROR, "the capture could not be encoded as PNG")
    return bytes(buffer.data())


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
        "the model; default 800x600. With page, capture that TechDraw page instead: the whole sheet as printed "
        "(template and title block included) on white, to check a drawing without exporting it. A page keeps its "
        "aspect: give width or height and the other follows the sheet (default width 800); give both and the "
        "sheet is fitted and centred. view does not apply to a page. Needs the GUI.",
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "document": DOCUMENT_PARAM,
                "page": {"type": "string", "description": "TechDraw page name or label (techdraw.page)."},
                "view": {"type": "string", "enum": list(VIEWS)},
                "width": {"type": "integer", "minimum": 16, "maximum": MAX_SIZE},
                "height": {"type": "integer", "minimum": 16, "maximum": MAX_SIZE},
            },
        },
        screenshot,
    )
