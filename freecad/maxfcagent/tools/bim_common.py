# SPDX-License-Identifier: LGPL-3.0-only
"""Shared helpers of the bim.* tools (wave 9 T1, odd/tasks/wave9-bim.md).

References, points and placements reuse the draft.* and surface.* helpers (re-exported here). BIM tools take global
coordinates; an optional level or host only parents the new object (N5). ``Arch.make*`` add objects to
``App.ActiveDocument``: run them inside ``active(doc)`` (``run`` does)."""

import FreeCAD as App

from .. import refs
from ..errors import EXECUTION_ERROR, GUI_REQUIRED, ToolError
from . import draft_common as dc
from . import surface_common as sc
from .document import DOCUMENT_PARAM

invalid, vector, positive, element, shaped = dc.invalid, dc.vector, dc.positive, dc.element, dc.shaped
active = dc.active  # with active(doc): Arch.make* add to App.ActiveDocument
placement = dc.placement  # placement(doc, params) -> App.Placement of params["placement"]; global XY without it
link, links, ref_schema, SUB_REF = sc.link, sc.links, sc.ref_schema, dc.SUB_REF

# Draft types Arch.addComponents puts in a Group (plus any App::DocumentObjectGroup).
CONTAINERS = ("Floor", "Building", "Site", "Project", "BuildingPart")
# Draft types whose Additions and Subtractions Arch.addComponents and removeComponents change.
COMPONENTS = ("Wall", "CurtainWall", "Structure", "Precast", "Window", "Roof", "Stairs", "StructuralSystem", "Panel",
              "Component", "Pipe")  # fmt: skip

PLACEMENT_PARAM = dict(dc.PLACEMENT_PARAM, description="The object's Placement in global coordinates, as describe "
                       "reports placements.")  # fmt: skip
NAME_PARAM = {"type": "string", "description": "Label of the new object; default: Arch's."}
LEVEL_PARAM = {"type": "string", "description": "Name or label of a level, building part, building, site, project "
               "or group to put the new object in. It only parents it: coordinates stay global, so give the "
               "level's elevation in z."}  # fmt: skip


def schema(required, properties):
    """Input schema of a bim.* tool: ``properties`` plus ``document``."""
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": dict({"document": DOCUMENT_PARAM}, **properties)}  # fmt: skip


def bim_type(obj):
    from draftutils import utils

    return utils.get_type(obj)


def source(doc, ref, path):
    """The object named or labelled ``ref``, after a recompute so chained sources made earlier in the same
    transaction are current (wave 7 lesson). Unlike ``shaped`` it may have no shape (a level, an axis system)."""
    obj = refs.find_object(doc, ref, path)
    doc.recompute()
    return obj


def is_container(obj):
    return bim_type(obj) in CONTAINERS or obj.isDerivedFrom("App::DocumentObjectGroup")


def parent(doc, obj, ref, path="params.level"):
    """Put ``obj`` in the container ``ref`` (Arch.addComponents); its placement is not changed (N5)."""
    import Arch

    host = source(doc, ref, path)
    if not is_container(host):
        raise invalid(path, "%r is a %s, not a level, building part, building, site, project or group"
                      % (host.Name, bim_type(host)))  # fmt: skip
    if host == obj or host in obj.OutListRecursive:
        raise invalid(path, "%r is inside %r: it cannot also contain it" % (host.Name, obj.Name))
    Arch.addComponents([obj], host)
    return host


def report(obj):
    """The real type, BIM type, IfcType and placement of ``obj`` and the state of its shape, if it has one.
    Call after a recompute."""
    if hasattr(obj, "Shape"):
        result = dc.report(obj)
        del result["draft_type"]
    else:  # an axis system is an App::FeaturePython
        result = {"name": obj.Name, "label": obj.Label, "type": obj.TypeId}
    result["bim_type"] = bim_type(obj)
    if hasattr(obj, "IfcType"):
        result["ifc_type"] = obj.IfcType
    return result


def created(obj, tool, hint, shape=True):
    """Recompute and report a new object. ``obj`` None (an ``Arch.make*`` failure), an object in error, or a null
    or invalid shape when ``shape`` is required raises, so the call rolls back. With ``shape`` False (spatial
    objects) an empty shape is reported, not refused; a non-empty invalid one still is."""
    if obj is None:
        raise ToolError(EXECUTION_ERROR, "%s: Arch made no object. %s" % (tool, hint), {})
    obj.Document.recompute()
    result = report(obj)
    found = result.get("shape")
    broken = found is not None and not found["valid"] and (shape or not found["null"])
    if broken or "Invalid" in obj.State or "Error" in obj.State:
        raise ToolError(EXECUTION_ERROR, "%s: the %s has an error or a null or invalid shape. %s"
                        % (tool, result["bim_type"], hint), {"status": obj.getStatusString()})  # fmt: skip
    return result


def run(tool, make, hint, shape=True):
    """The tool function: ``make(doc, params)`` in the call's document (made active, as Arch needs), put in
    ``params["level"]`` when given, and reported by ``created``."""

    def call(params):
        doc = refs.find_document(params.get("document"))
        with active(doc):
            obj = make(doc, params)
            if obj is not None and "level" in params:
                parent(doc, obj, params["level"])
            return created(obj, tool, hint, shape)

    return call


def require_gui(tool, why):
    """Refuse a GUI-only part headless (S2), before any change."""
    if not App.GuiUp:
        raise ToolError(GUI_REQUIRED, "%s needs the FreeCAD GUI: %s, which headless FreeCADCmd does not have, so "
                        "nothing was changed. Run it in FreeCAD with the GUI" % (tool, why))  # fmt: skip
