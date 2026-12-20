# SPDX-License-Identifier: LGPL-3.0-only
"""techdraw.export: write a TechDraw page to a DXF file (headless) or a PDF file (GUI only). TechDrawGui is
imported only when the GUI is up."""

import FreeCAD as App

from .. import refs
from ..errors import GUI_REQUIRED, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .safe_write import check_target, write_atomic
from .techdraw import find_page

FORMATS = ("pdf", "dxf")


def _invalid_path(message):
    return ToolError(INVALID_PARAMS, "params.path: " + message, {"path": "params.path"})


def export(params):
    doc = refs.find_document(params.get("document"))
    page = find_page(doc, params["page"])
    fmt, path = params["format"], params["path"]
    overwrite = params.get("overwrite", False)
    check_target(path, ("." + fmt,), overwrite)
    if fmt == "pdf":
        if not App.GuiUp:
            raise ToolError(
                GUI_REQUIRED,
                "techdraw.export: PDF export needs the FreeCAD GUI; headless FreeCADCmd can export dxf",
            )
        # GUI only: not reachable from the headless tests.
        import TechDrawGui

        size = write_atomic(path, lambda temp: TechDrawGui.exportPageAsPdf(page, temp), overwrite, "techdraw.export")
    else:
        import TechDraw

        if "Touched" in page.State or any("Touched" in view.State for view in page.Views):
            doc.recompute()
        size = write_atomic(path, lambda temp: TechDraw.writeDXFPage(page, temp), overwrite, "techdraw.export")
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
