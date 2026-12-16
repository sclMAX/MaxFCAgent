# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.export: write a TechDraw page to a DXF file (headless) or a PDF file (GUI only). TechDrawGui is
imported only when the GUI is up."""

import os

import FreeCAD as App

from .. import refs
from ..errors import EXECUTION_ERROR, GUI_REQUIRED, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .techdraw import find_page

FORMATS = ("pdf", "dxf")


def _invalid_path(message):
    return ToolError(INVALID_PARAMS, "params.path: " + message, {"path": "params.path"})


def _check_path(path, fmt, overwrite):
    if not os.path.isabs(path):
        raise _invalid_path("give an absolute file path, got %r" % path)
    if os.path.splitext(path)[1].lower() != "." + fmt:
        raise _invalid_path("a %s export needs a .%s file, got %r" % (fmt, fmt, path))
    if not os.path.isdir(os.path.dirname(path)):
        raise _invalid_path("the directory %r does not exist" % os.path.dirname(path))
    if os.path.exists(path) and not overwrite:
        raise _invalid_path("%r already exists; pass overwrite true to replace it" % path)


def export(params):
    doc = refs.find_document(params.get("document"))
    page = find_page(doc, params["page"])
    fmt, path = params["format"], params["path"]
    _check_path(path, fmt, params.get("overwrite", False))
    before = os.stat(path).st_mtime_ns if os.path.exists(path) else None
    if fmt == "pdf":
        if not App.GuiUp:
            raise ToolError(
                GUI_REQUIRED,
                "techdraw.export: PDF export needs the FreeCAD GUI; headless FreeCADCmd can export dxf",
            )
        # GUI only: not reachable from the headless tests.
        import TechDrawGui

        TechDrawGui.exportPageAsPdf(page, path)
    else:
        import TechDraw

        if "Touched" in page.State or any("Touched" in view.State for view in page.Views):
            doc.recompute()
        TechDraw.writeDXFPage(page, path)
    size = os.path.getsize(path) if os.path.isfile(path) else 0
    if not size or os.stat(path).st_mtime_ns == before:  # nothing written, or an overwritten file left as it was
        raise ToolError(EXECUTION_ERROR, "techdraw.export: %s export of %s wrote no data to %r" % (fmt, page.Name, path))
    return {"page": page.Name, "format": fmt, "path": path, "bytes": size}


def register(registry):
    registry.register(
        "techdraw.export",
        "Export a TechDraw page to a file: dxf (works headless) or pdf (needs the FreeCAD GUI). An existing file "
        "is replaced only with overwrite true. The result gives the file size in bytes.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["page", "format", "path"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "page": {"type": "string", "description": "Page name or label (techdraw.page)."},
                "format": {"type": "string", "enum": list(FORMATS)},
                "path": {"type": "string", "description": "Absolute file path ending in .pdf or .dxf, matching format."},
                "overwrite": {"type": "boolean", "description": "Replace an existing file; default false."},
            },
        },
        export,
        mutating=False,
    )
