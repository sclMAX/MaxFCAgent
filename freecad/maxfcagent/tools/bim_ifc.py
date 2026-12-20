# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 9 (odd/tasks/wave9-bim.md): classic IFC import and export (T7, S12) and section plane 2D views (S13).

IFC goes through the classic ``importers`` only, never NativeIFC. Both tools build their preferences from
``getPreferences()`` (read only) plus their own values and never write user preferences (N2). The export writes
through the safe-write rules; the import runs sequentially inside ``_legacy_settings`` (N1), because the classic
importer was written for ifcopenshell 0.7 settings that 0.9 no longer has."""

import collections
import contextlib
import os

import FreeCAD as App

from .. import fmt, refs
from ..errors import EXECUTION_ERROR, ToolError
from . import bim_common as bc
from . import cam_common, draft_convert, techdraw
from .partdesign import _with_example
from .safe_write import check_target, write_atomic

_HINT = "Check the parameters in the tool doc."
_RENDERS = ("Wireframe", "Solid")


class _Transparency(float):
    """An IFC colour's 4th value, a transparency percentage (``getColorFromStyledItem``). ``importIFC`` sets
    ``ViewObject.Transparency = 1.0 - colour[3]`` as if it were an alpha, which the integer property refuses in the
    GUI; Python tries this subclass's ``__rsub__`` first, so that formula gives back the percentage as an int."""

    def __new__(cls, value):
        self = super().__new__(cls, value)
        self.value = value
        return self

    def __rsub__(self, other):
        return int(round(float(self)))

    def __repr__(self):  # str(colour) becomes an imported material's DiffuseColor: keep the original text
        return repr(self.value)


class _ListTypes:
    """An ifcopenshell file whose ``by_type`` returns a list, as 0.7 did; 0.9 returns a tuple, which
    ``buildRelProductsAnnotations`` appends each IfcGrid to."""

    def __init__(self, ifcfile):
        self._file = ifcfile

    def by_type(self, *args, **kwargs):
        return list(self._file.by_type(*args, **kwargs))

    def __getattr__(self, name):
        return getattr(self._file, name)


@contextlib.contextmanager
def _legacy_settings():
    """The 0.7 names ``importIFC.insert`` sets on ``ifcopenshell.geom.settings``, on 0.9, for this block only:
    ``USE_BREP_DATA`` becomes ``ITERATOR_OUTPUT = SERIALIZED`` (the BRep string it reads) and ``SEW_SHELLS``, which
    0.8 dropped, is ignored. Two ``importIFCHelper`` tables are wrapped too: products and annotations get a file
    whose ``by_type`` gives lists (``_ListTypes``), and in the GUI the colours' transparency becomes a
    ``_Transparency``. The class and the module get back exactly their own attributes afterwards, also on an error."""
    import ifcopenshell.geom
    from ifcopenshell import ifcopenshell_wrapper
    from importers import importIFCHelper

    annotations, colors = importIFCHelper.buildRelProductsAnnotations, importIFCHelper.buildRelProductColors

    def list_annotations(ifcfile, *args, **kwargs):
        return annotations(_ListTypes(ifcfile), *args, **kwargs)

    def percent_colors(ifcfile, prodrepr):
        table = colors(ifcfile, prodrepr)
        if not App.GuiUp:  # headless the importer only stores them, in doc.Meta's JSON colordict: leave them as is
            return table
        return {pid: c if not c or len(c) < 4 else tuple(c[:3]) + (_Transparency(c[3]),) + tuple(c[4:])
                for pid, c in table.items()}  # fmt: skip

    cls = ifcopenshell.geom.settings
    names = ("set", "USE_BREP_DATA", "SEW_SHELLS")
    saved = {name: vars(cls)[name] for name in names if name in vars(cls)}
    base = cls.set

    def legacy_set(self, key, value):
        if key == "USE_BREP_DATA":
            return base(self, "ITERATOR_OUTPUT", ifcopenshell_wrapper.SERIALIZED)
        if key != "SEW_SHELLS":
            return base(self, key, value)

    cls.set, cls.USE_BREP_DATA, cls.SEW_SHELLS = legacy_set, "USE_BREP_DATA", "SEW_SHELLS"
    helper = importIFCHelper
    helper.buildRelProductsAnnotations, helper.buildRelProductColors = list_annotations, percent_colors
    try:
        yield
    finally:
        helper.buildRelProductsAnnotations, helper.buildRelProductColors = annotations, colors
        for name in names:
            if name in saved:
                setattr(cls, name, saved[name])
            else:
                delattr(cls, name)


def _entities(path):
    """IfcProduct entities in the file by class, read back with ifcopenshell."""
    import ifcopenshell

    return dict(collections.Counter(p.is_a() for p in ifcopenshell.open(path).by_type("IfcProduct")))


def _ifc_export(params):
    from importers import exportIFC

    path, overwrite = params["path"], params.get("overwrite", False)
    check_target(path, (".ifc",), overwrite)
    doc = refs.find_document(params.get("document"))
    if "objects" in params:
        if not params["objects"]:
            raise bc.invalid("params.objects", "give at least one object, or leave objects out for the whole model")
        objects = [bc.source(doc, ref, "params.objects[%d]" % i) for i, ref in enumerate(params["objects"])]
    else:
        doc.recompute()
        objects = [o for o in doc.Objects if not o.InList]  # the roots: the exporter takes their contents
    preferences = exportIFC.getPreferences()
    # STORE_UID would write an IfcUID into each object, changing the document outside any transaction.
    preferences.update(SCHEMA=params.get("schema", "IFC4"), STORE_UID=False)
    entities = {}

    def write(temp):
        with bc.active(doc):
            exportIFC.export(objects, temp, preferences=preferences)
        if os.path.getsize(temp):
            entities.update(_entities(temp))

    size = write_atomic(path, write, overwrite, "bim.ifc_export")
    return {"path": path, "bytes": size, "schema": preferences["SCHEMA"], "objects": [o.Name for o in objects],
            "entities": entities}  # fmt: skip


def _ifc_import(params):
    from importers import importIFC, importIFCHelper

    path = cam_common.input_file(params["path"], "params.path", "an IFC file", (".ifc",))
    doc = refs.find_document(params.get("document"))
    before = {o.Name for o in doc.Objects}
    preferences = importIFCHelper.getPreferences()
    preferences["MULTICORE"] = 0  # the multicore path fails on ifcopenshell 0.9 even with the shim (L2)
    with bc.active(doc), _legacy_settings():
        try:
            importIFC.insert(path, doc.Name, preferences=preferences)
        except Exception as exc:
            raise ToolError(EXECUTION_ERROR, "bim.ifc_import: the classic IFC importer failed on %r: %s; nothing was "
                            "imported" % (path, exc), {}) from exc  # fmt: skip
    doc.recompute()
    created = [o for o in doc.Objects if o.Name not in before]
    if not created:
        raise ToolError(EXECUTION_ERROR, "bim.ifc_import: %r gave no objects (an IFC file needs an IfcProject)" % path,
                        {})  # fmt: skip
    objects = collections.defaultdict(list)
    for obj in created:
        objects[getattr(obj, "IfcType", None) or bc.bim_type(obj)].append(obj.Name)
    return {"path": path, "count": len(created), "objects": dict(objects)}


def _section_plane(doc, params):
    import Arch

    if not params["objects"]:
        raise bc.invalid("params.objects", "give at least one object to cut")
    objects = [bc.source(doc, ref, "params.objects[%d]" % i) for i, ref in enumerate(params["objects"])]
    section = Arch.makeSectionPlane(objects, name=params.get("name"))
    if "placement" in params:  # else Arch's: the working plane at the objects' centre
        section.Placement = bc.placement(doc, params)
    return section


def _section(doc, params):
    section = bc.source(doc, params["section"], "params.section")
    if bc.bim_type(section) != "SectionPlane":
        raise bc.invalid("params.section", "%r is a %s, not a section plane (bim.section_plane)"
                         % (section.Name, bc.bim_type(section)))  # fmt: skip
    return section


def _section_svg(params):
    import ArchSectionPlane
    import Part
    import TechDraw

    path, overwrite = params["path"], params.get("overwrite", False)
    check_target(path, (".svg",), overwrite)
    render = params.get("render", "Wireframe")
    doc = refs.find_document(params.get("document"))
    section = _section(doc, params)
    if render == "Solid":
        bc.require_gui("bim.section_svg", "the Solid render draws through Coin")
    fragment = ArchSectionPlane.getSVG(section, render)
    if "<path" not in fragment:
        raise bc.invalid("params.section", "%r cuts nothing: give it objects it crosses" % section.Name)
    objs, _, _, _, direction = ArchSectionPlane.getSectionData(section)
    box = App.BoundBox()  # the drawing's extent, from the projection getSVG itself uses
    for shape in TechDraw.project(Part.makeCompound([o.Shape for o in objs if not o.Shape.isNull()]), direction):
        if not shape.isNull():
            box.add(shape.BoundBox)
    pad = max(box.XLength, box.YLength) * 0.05 + 1
    x, y, w, h = box.XMin - pad, -box.YMax - pad, box.XLength + 2 * pad, box.YLength + 2 * pad  # y down in SVG
    text = ('<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
            'width="%smm" height="%smm" viewBox="%s %s %s %s">\n%s\n</svg>\n'
            % (fmt.num(w), fmt.num(h), fmt.num(x), fmt.num(y), fmt.num(w), fmt.num(h), fragment))  # fmt: skip

    def write(temp):
        with open(temp, "w", encoding="utf-8") as handle:
            handle.write(text)

    size = write_atomic(path, write, overwrite, "bim.section_svg")
    return {"path": path, "bytes": size, "section": section.Name, "render": render, "paths": text.count("<path"),
            "size_mm": [fmt.num(w), fmt.num(h)]}  # fmt: skip


def _techdraw_view(params):
    doc = refs.find_document(params.get("document"))
    page = techdraw.find_page(doc, params["page"])
    section = _section(doc, params)
    view = doc.addObject("TechDraw::DrawViewArch", "ArchView")
    page.addView(view)
    view.Source = section
    techdraw._place(view, page, params)
    doc.recompute()
    if "<path" not in view.Symbol:
        raise ToolError(EXECUTION_ERROR, "bim.techdraw_view: the view of %r draws nothing: give the section plane "
                        "objects it crosses" % section.Name, {})  # fmt: skip
    return dict(techdraw._placed(view, page), section=section.Name, symbol_chars=len(view.Symbol))


def _drawing_view(params):
    """BIM_DrawingView without the GUI: a 2D drawing container with the section's viewed lines and cut faces,
    each a Draft Shape2DView made by draft.shape2dview's code (N9), flat on XY (InPlace off) as BIM sets them."""
    import Arch

    doc = refs.find_document(params.get("document"))
    with bc.active(doc):
        section = _section(doc, params)
        drawing = Arch.make2DDrawing(baseobj=section, name=params.get("name"))
        views = []
        for label, mode in (("Viewed lines", None), ("Cut lines", "Cutfaces")):
            view = draft_convert._shape2dview(doc, {"object": section.Name})
            view.Label, view.InPlace = label, False
            if mode:
                view.ProjectionMode = mode
            drawing.addObject(view)
            views.append(view)
        result = bc.created(drawing, "bim.drawing_view", _HINT, shape=False)
        result["views"] = [bc.created(view, "bim.drawing_view", "The section plane must cross solid objects.")
                           for view in views]  # fmt: skip
    return result


def _string(description):
    return {"type": "string", "description": description}


_PATH = {"path": _string("Absolute file path."), "overwrite": {"type": "boolean", "description": "Replace an "
                                                                "existing file; default false."}}  # fmt: skip
_SECTION = _string("Name or label of a section plane (bim.section_plane).")

_TOOLS = (
    ("bim.ifc_export", _ifc_export, False,
     ("Write the BIM model, or chosen objects and their contents, to an .ifc file with the classic IFC exporter, "
      "safely (an existing file is replaced only with overwrite). Reports the IfcProduct entities written.",
      {"path": "/home/me/house.ifc", "schema": "IFC4"}),
     bc.schema(["path"], dict(_PATH, objects={"type": "array", "items": {"type": "string"}, "description": "Names "
               "or labels, >= 1; default: the whole document."}, schema={"enum": ["IFC4", "IFC2X3"],
               "description": "IFC schema; default IFC4."}))),  # fmt: skip
    ("bim.ifc_import", _ifc_import, True,
     ("Read an .ifc file into the document as BIM objects (site, building, storeys, walls, windows...) with the "
      "classic IFC importer, as one undo step. Reports the new objects by IfcType.", {"path": "/home/me/house.ifc"}),
     bc.schema(["path"], {"path": _string("Absolute path of an existing .ifc file.")})),
    ("bim.section_plane", bc.run("bim.section_plane", _section_plane, _HINT), True,
     ("BIM section plane (Arch) cutting the given objects; it cuts along its placement's z. Default placement: "
      "horizontal through the objects' centre.", {"objects": ["Wall"], "placement": {"position": [0, 0, 1500]}}),
     bc.schema(["objects"], {"name": bc.NAME_PARAM, "placement": bc.PLACEMENT_PARAM, "objects": {
               "type": "array", "items": {"type": "string"}, "description": "Names or labels to cut, >= 1."}})),
    ("bim.section_svg", _section_svg, False,
     ("Write the 2D cut of a BIM section plane (ArchSectionPlane.getSVG) to an .svg file, safely (an existing file "
      "is replaced only with overwrite). Solid render needs the GUI.", {"section": "Section", "path": "/home/me/plan.svg"}),
     bc.schema(["section", "path"], dict(_PATH, section=_SECTION, render={"enum": list(_RENDERS), "description":
               "Wireframe (default) or Solid (GUI only)."}))),  # fmt: skip
    ("bim.techdraw_view", _techdraw_view, True,
     ("TechDraw Arch view (DrawViewArch) of a BIM section plane on a techdraw.page page, with a scale and a position.",
      {"page": "Page", "section": "Section", "scale": 0.02}),
     bc.schema(["page", "section"], dict(techdraw._placement_schema(), page=_string("Page name or label "
               "(techdraw.page)."), section=_SECTION))),  # fmt: skip
    ("bim.drawing_view", _drawing_view, True,
     ("BIM drawing view (BIM_DrawingView): a 2D drawing of a section plane holding two Draft Shape2DViews flat on "
      "XY, its viewed lines and its cut faces.", {"section": "Section"}),
     bc.schema(["section"], {"name": bc.NAME_PARAM, "section": _SECTION})),
)  # fmt: skip


def register(registry):
    for tool_id, func, mutating, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
