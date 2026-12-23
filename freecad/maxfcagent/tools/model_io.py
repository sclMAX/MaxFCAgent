# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 5 (odd/tasks/wave5-measure-material-io.md T4, S5): model.import and model.export of BREP, IGES, STEP and
STEPZ files, and the safe-write rules every file export shares (``check_target``, ``write_atomic``).

What 26.3 does headless (freecadcmd), probed for T4:
- Export: ``Import.export`` writes STEP and IGES with each object's label as its name; it writes nothing (and
  raises nothing) for BREP, which ``Shape.exportBrep`` writes. No colour is written: headless App objects have no
  appearance. Both exporters take the object's own ``Shape``, which is local to the Body or App::Part holding it,
  and ``Import.export`` drops the placement of a single exported shape unless asked to keep it, so the shapes are
  put in document coordinates first and exported from a hidden scratch document.
- Import: ``Import.insert`` reads a STEP file as one ``Part::Feature`` per root shape, named by its STEP label, under
  an ``App::Part`` when there are several; it raises ``OSError`` for an unreadable or empty file. It inserts nothing
  from an IGES file and refuses BREP, so those are read with ``Part.read`` into one ``Part::Feature`` named after the
  file (``Part.insert`` does the same, but creates an empty object for a BREP it cannot read). IGES gives faces, not
  solids. 26.3's own ``stepZ`` module imports FreeCADGui and ImportGui, so STEPZ (a gzipped STEP file, or a zip of
  them, as that module reads) is packed and unpacked here. Unpacking is capped (``STEPZ_MAX_BYTES``,
  ``STEPZ_MAX_ENTRIES``), so a small file cannot fill the disk.

T5 (S5, S8) adds the mesh formats, DXF, SVG import and glTF, probed headless in 26.3:
- Mesh (Mod/Mesh): ``Mesh.export`` writes STL (binary), AST (ASCII STL), BMS, OBJ, OFF, PLY, SMF, 3MF and AMF (a
  compressed AMF, export only: 26.3 reads no AMF) from Mesh::Feature objects, with each object's global placement.
  The objects are copied to a hidden scratch document first: Part and PartDesign shapes as meshes tessellated with
  ``MeshPart.meshFromShape`` (the settings of mesh.from_shape), meshes with their global placement. ASCII STL is
  written as AST and copied, as ``Mesh.export`` has no option for it. ``Mesh.insert`` reads every format as one
  Mesh::Feature named after the file (an OBJ file: one per group, which OBJ export writes per object). For a file
  it cannot read it creates nothing, an empty mesh (OBJ, SMF), or raises (3MF, BMS).
- DXF: Draft's ``importDXF`` reads and writes user preferences (it sets ``DxfImportMode``) and its importer runs a
  post-processing step in a transaction of its own, so the C++ functions it calls are used directly:
  ``Import.writeDXFObject`` (DXF R14, as ``importDXF.export``) writes every edge of the shapes as 3D LINE, CIRCLE,
  ARC or SPLINE entities, without projection: faces and solids go out as their edges (a box's shared edges twice,
  once per face). ``Import.readDXF`` creates one Part::Feature per entity plus Draft layer objects, with the
  user's DXF import preferences; for a file that is not DXF it creates nothing and returns no DXF version.
- SVG import: ``importSVG.insert`` creates one Part::Feature per element (faces for filled shapes, wires for
  unfilled paths) in the XY plane, Y mirrored (SVG's Y axis points down); it raises on a file that is not XML.
- glTF (.gltf, .glb): only ImportGui reads and writes it, and ImportGui cannot be imported headless, so without the
  GUI both tools refuse with gui_required before any change.
"""

import contextlib
import math

import gzip
import os
import shutil
import tempfile
import zipfile
import zlib

import FreeCAD as App
import Part

from .. import fmt, refs
from ..errors import BAD_REFERENCE, GUI_REQUIRED, INVALID_PARAMS, ToolError
from .cam_common import input_file
from .document import DOCUMENT_PARAM
from .mesh import _check_facets, _from_shape_settings
from .mesh import _info as _mesh_info
from .part_shape import _global, _shaped
from .safe_write import check_target, write_atomic
from .partdesign import _with_example

FORMATS = {"brep": (".brep", ".brp"), "iges": (".iges", ".igs"), "step": (".step", ".stp"), "stepz": (".stpz",),
           "stl": (".stl",), "ast": (".ast",), "bms": (".bms",), "obj": (".obj",), "off": (".off",),
           "ply": (".ply",), "smf": (".smf",), "3mf": (".3mf",), "amf": (".amf",), "dxf": (".dxf",),
           "svg": (".svg",), "gltf": (".gltf", ".glb")}  # fmt: skip
MESH_FORMATS = ("stl", "ast", "bms", "obj", "off", "ply", "smf", "3mf", "amf")
_BY_EXTENSION = {ext: name for name, exts in FORMATS.items() for ext in exts}
_EXPORTS = tuple(ext for name, exts in FORMATS.items() if name != "svg" for ext in exts)
_IMPORTS = tuple(ext for name, exts in FORMATS.items() if name != "amf" for ext in exts)
_TESSELLATION = ("linear_deflection", "angular_deflection", "relative")
STEPZ_MAX_BYTES = 1 << 30  # the most a STEPZ file may unpack to, all its STEP files together: 1 GiB
STEPZ_MAX_ENTRIES = 1000  # the most entries (files and folders) a zipped STEPZ file may hold
_CHUNK = 1 << 20


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


# Writers: ``(path, items, final)``: ``items`` ``[(label, shape in document coordinates)]`` to the temp file ``path``
# that becomes the user's ``final`` file.


def _write_brep(path, items, final):
    shapes = [shape for _, shape in items]
    (shapes[0] if len(shapes) == 1 else Part.makeCompound(shapes)).exportBrep(path)


@contextlib.contextmanager
def _scratch(items, type_id="Part::Feature", prop="Shape"):
    """Features of ``type_id`` in a hidden scratch document, one per ``(label, shape or mesh)`` item."""
    scratch = App.newDocument("Model", hidden=True, temp=True)  # its name labels the root of several shapes
    try:
        features = []
        for label, data in items:
            feature = scratch.addObject(type_id, "Shape")
            feature.Label = label
            setattr(feature, prop, data)
            features.append(feature)
        yield features
    finally:
        App.closeDocument(scratch.Name)


def _write_named(path, items, final=None):
    """STEP or IGES (by the extension) through ``Import.export``, each shape named by its label."""
    import Import

    with _scratch(items) as features:
        # 26.3: export(objects, path, exportHidden, legacy, keepPlacement). Without keepPlacement (the user's
        # ExportKeepPlacement preference, off by default) a single exported shape loses its placement.
        Import.export(features, path, True, False, True)


def _write_stepz(path, items, final):
    """A gzipped STEP file whose header names the STEP file inside after ``final``, not the temp file ``path``."""
    with tempfile.TemporaryDirectory(prefix="maxfcagent-stepz-") as scratch:
        step = os.path.join(scratch, os.path.splitext(os.path.basename(final))[0] + ".step")
        _write_named(step, items)
        with open(step, "rb") as source, open(path, "wb") as raw:
            with gzip.GzipFile(os.path.basename(step), "wb", fileobj=raw) as target:
                shutil.copyfileobj(source, target)


def _write_mesh(path, items, final=None):
    """Any mesh format (by the extension) through ``Mesh.export``; ``items`` hold meshes, not shapes."""
    import Mesh

    with _scratch(items, "Mesh::Feature", "Mesh") as features:
        Mesh.export(features, path)


def _write_ascii_stl(path, items, final):
    with tempfile.TemporaryDirectory(prefix="maxfcagent-stl-") as scratch:
        ascii = os.path.join(scratch, "mesh.ast")
        _write_mesh(ascii, items)
        shutil.copyfile(ascii, path)


def _write_dxf(path, items, final):
    import Import

    with _scratch(items) as features:
        Import.writeDXFObject(features, path, 14, False)  # DXF R14 without LWPOLYLINE, as importDXF.export does


def _write_gltf(path, items, final):
    import ImportGui

    with _scratch(items) as features:
        ImportGui.export(features, path)


WRITERS = {"brep": _write_brep, "iges": _write_named, "step": _write_named, "stepz": _write_stepz,
           "dxf": _write_dxf, "gltf": _write_gltf}  # fmt: skip
WRITERS.update((name, _write_mesh) for name in MESH_FORMATS)


def _gui_required(tool, outcome):
    return ToolError(GUI_REQUIRED, "%s: glTF (.gltf, .glb) needs the FreeCAD GUI (26.3 reads and writes it only "
                     "through ImportGui), which headless FreeCADCmd does not have; %s. Use STEP, or a mesh format "
                     "such as OBJ or 3MF, instead" % (tool, outcome))  # fmt: skip


def _export_settings(params, name):
    """The tessellation settings of a mesh format (those of mesh.from_shape's standard method), or None."""
    for field in _TESSELLATION:
        if field in params and name not in MESH_FORMATS:
            raise _invalid("params." + field, "applies to mesh formats only (%s), not %s"
                           % (", ".join(FORMATS[n][0] for n in MESH_FORMATS), name.upper()))  # fmt: skip
    if params.get("ascii") and name != "stl":
        raise _invalid("params.ascii", "applies to .stl files only (STL is binary by default; .ast is ASCII STL)")
    if name not in MESH_FORMATS:
        return None
    settings = _from_shape_settings({field: params[field] for field in _TESSELLATION if field in params})[1]
    del settings["segments"]
    return settings


def _mesh_source(doc, ref, field):
    """``(object, its shape in document coordinates)``, or None for the shape of a Mesh::Feature."""
    obj = refs.find_object(doc, ref, field)
    if obj.isDerivedFrom("Mesh::Feature"):
        return obj, None
    obj = _shaped(doc, ref, field)
    return obj, _global(obj)


def _mesh_item(obj, shape, field, settings):
    """The mesh in document coordinates of a ``_mesh_source``: a Mesh::Feature's as it is, a shape tessellated with
    ``settings``."""
    import MeshPart

    if shape is None:
        mesh = obj.Mesh.copy()
        mesh.Placement = obj.getGlobalPlacement()  # the Mesh::Feature's own placement and its containers'
        return mesh
    mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=settings["linear_deflection"],
                                  AngularDeflection=math.radians(settings["angular_deflection"]),
                                  Relative=settings["relative"])  # fmt: skip
    if not mesh.CountFacets:
        raise ToolError(BAD_REFERENCE, "%s: %r has no faces to mesh (only wires, edges or points)" % (field, obj.Name),
                        {"path": field})  # fmt: skip
    return mesh


def _mesh_bbox(meshes):
    box = App.BoundBox()
    for mesh in meshes:
        box.add(mesh.BoundBox)
    return {"min": [fmt.num(box.XMin), fmt.num(box.YMin), fmt.num(box.ZMin)],
            "max": [fmt.num(box.XMax), fmt.num(box.YMax), fmt.num(box.ZMax)]}  # fmt: skip


def export(params):
    path, overwrite = params["path"], params.get("overwrite", False)
    name = _BY_EXTENSION[check_target(path, _EXPORTS, overwrite)]
    settings = _export_settings(params, name)
    if name == "gltf" and not App.GuiUp:
        raise _gui_required("model.export", "nothing was written")
    if not params["objects"]:
        raise _invalid("params.objects", "name at least one object to export")
    doc = refs.find_document(params.get("document"))
    fields = ["params.objects[%d]" % i for i in range(len(params["objects"]))]
    if settings is None:
        objects = [_shaped(doc, ref, field) for ref, field in zip(params["objects"], fields)]
        items = [(obj.Label, _global(obj)) for obj in objects]
    else:
        objects, shapes = zip(*[_mesh_source(doc, ref, field) for ref, field in zip(params["objects"], fields)])
        _check_facets([shape for shape in shapes if shape is not None], "standard", settings)
        meshes = [_mesh_item(*item, settings) for item in zip(objects, shapes, fields)]
        items = [(obj.Label, mesh) for obj, mesh in zip(objects, meshes)]
    writer = _write_ascii_stl if params.get("ascii") else WRITERS[name]
    size = write_atomic(path, lambda temp: writer(temp, items, path), overwrite, "model.export")
    result = {"path": path, "format": name, "bytes": size, "objects": [o.Name for o in objects]}
    if settings is None:
        result["bbox"] = fmt.bbox(Part.makeCompound([shape for _, shape in items]))
    else:
        result.update(facets=sum(m.CountFacets for m in meshes), bbox=_mesh_bbox(meshes), tessellation=settings)
    return result


# Readers: add the file's shapes to ``doc``; an unreadable file raises ``ToolError`` before any change.


def _unreadable(path, name, detail=""):
    return _invalid("params.path", "%r is not a readable %s file%s" % (path, name.upper(), detail))


def _read_shape(doc, path, name):
    try:
        shape = Part.read(path)
    except Exception as exc:  # 26.3 raises Part.OCCError or a FreeCAD exception
        raise _unreadable(path, name, ": %s" % exc) from None
    if shape.isNull():
        raise _unreadable(path, name)
    feature = doc.addObject("Part::Feature", os.path.splitext(os.path.basename(path))[0])
    feature.Label = os.path.splitext(os.path.basename(path))[0]
    feature.Shape = shape


def _read_step(doc, path, name="step", source=None):
    """``source``: the user's file to name in errors, when ``path`` was unpacked from it."""
    import Import

    try:
        Import.insert(path, doc.Name)
    except OSError:  # 26.3: "Cannot read STEP file"
        raise _unreadable(source or path, name) from None


def _too_big(path):
    return _invalid("params.path", "%r unpacks to more than %d bytes, the STEPZ import limit" % (path, STEPZ_MAX_BYTES))


def _unpack(source, target, path, budget):
    """The bytes copied from ``source`` to ``target`` in chunks, refused once more than ``budget``."""
    copied = 0
    while True:
        chunk = source.read(min(_CHUNK, budget - copied + 1))
        if not chunk:
            return copied
        copied += len(chunk)
        if copied > budget:
            raise _too_big(path)
        target.write(chunk)


def _step_entries(archive, path):
    """The STEP files of a zipped STEPZ file, checked by their declared sizes before any is read."""
    entries = archive.infolist()
    if len(entries) > STEPZ_MAX_ENTRIES:
        raise _invalid("params.path", "%r holds %d entries; a STEPZ file may hold at most %d"
                       % (path, len(entries), STEPZ_MAX_ENTRIES))  # fmt: skip
    steps = [e for e in entries if not e.is_dir() and os.path.splitext(e.filename)[1].lower() in FORMATS["step"]]
    if not steps:
        raise _invalid("params.path", "%r holds no .step or .stp file" % path)
    if sum(e.file_size for e in steps) > STEPZ_MAX_BYTES:
        raise _too_big(path)
    return steps


def _read_stepz(doc, path, name):
    """A gzipped STEP file, or a zip whose .step and .stp files are read (folders and other files are skipped),
    unpacked to a scratch folder within ``STEPZ_MAX_BYTES`` and imported from there."""
    stem = os.path.splitext(os.path.basename(path))[0]
    with tempfile.TemporaryDirectory(prefix="maxfcagent-stepz-") as scratch:
        steps, budget = [], STEPZ_MAX_BYTES

        def unpack(source):
            step = os.path.join(scratch, "%s%s.step" % (stem, "-%d" % len(steps) if steps else ""))
            with open(step, "wb") as target:
                steps.append(step)
                return _unpack(source, target, path, budget)

        try:
            if zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as archive:
                    for entry in _step_entries(archive, path):
                        with archive.open(entry) as source:
                            budget -= unpack(source)
            else:
                with gzip.open(path, "rb") as source:
                    unpack(source)
        except (OSError, EOFError, zlib.error, zipfile.BadZipFile) as exc:
            detail = exc.strerror if isinstance(exc, OSError) and exc.filename else exc  # never the scratch path
            raise _unreadable(path, name, ": %s" % detail) from None
        for step in steps:
            _read_step(doc, step, name, path)


def _read_mesh(doc, path, name):
    import Mesh

    before = {o.Name for o in doc.Objects}
    try:
        Mesh.insert(path, doc.Name)
    except Exception as exc:  # 26.3 raises RuntimeError, Mesh's BadFormatError or zipfile.BadZipFile
        raise _unreadable(path, name, ": %s" % exc) from None
    if not any(o.isDerivedFrom("Mesh::Feature") and o.Mesh.CountFacets for o in doc.Objects if o.Name not in before):
        raise _unreadable(path, name)  # the failed objects go with the aborted transaction


def _read_dxf(doc, path, name):
    import Import

    try:
        stats = Import.readDXF(path, doc.Name)
    except Exception as exc:
        raise _unreadable(path, name, ": %s" % exc) from None
    if not stats.get("dxfVersion") and not stats.get("totalEntitiesCreated"):
        raise _unreadable(path, name)


def _read_svg(doc, path, name):
    import importSVG

    try:
        importSVG.insert(path, doc.Name)
    except Exception as exc:  # 26.3 raises xml.sax's SAXParseException for a file that is not XML
        raise _unreadable(path, name, ": %s" % exc) from None


def _read_gltf(doc, path, name):
    import ImportGui

    ImportGui.insert(path, doc.Name)


READERS = {"brep": _read_shape, "iges": _read_shape, "step": _read_step, "stepz": _read_stepz, "dxf": _read_dxf,
           "svg": _read_svg, "gltf": _read_gltf}  # fmt: skip
READERS.update((name, _read_mesh) for name in MESH_FORMATS if name != "amf")


def _summary(obj):
    info = {"name": obj.Name, "label": obj.Label, "type": obj.TypeId}
    if obj.isDerivedFrom("Mesh::Feature"):
        info["mesh"] = _mesh_info(obj.Mesh)
    shape = getattr(obj, "Shape", None)
    if isinstance(shape, Part.Shape) and not shape.isNull():
        info["shape"] = {"type": shape.ShapeType, "solids": len(shape.Solids), "faces": len(shape.Faces),
                         "volume": fmt.num(shape.Volume), "bbox": fmt.bbox(shape)}  # fmt: skip
    return info


def import_file(params):
    path = params["path"]
    input_file(path, "params.path", "a model", _IMPORTS)
    if not os.path.getsize(path):
        raise _invalid("params.path", "%r is empty" % path)
    name = _BY_EXTENSION[os.path.splitext(path)[1].lower()]
    if name == "gltf" and not App.GuiUp:
        raise _gui_required("model.import", "nothing was changed")
    doc = refs.find_document(params.get("document"))
    before = {o.Name for o in doc.Objects}
    active = App.ActiveDocument
    try:
        READERS[name](doc, path, name)
    finally:  # Import.insert, Mesh.insert and importSVG make the target document the active one
        if active is not None and active.Name in App.listDocuments() and App.ActiveDocument is not active:
            App.setActiveDocument(active.Name)
    created = [o for o in doc.Objects if o.Name not in before and not refs.is_origin_member(o)]
    if not any(isinstance(getattr(o, "Shape", None), Part.Shape) and o.Shape.Vertexes
               or o.isDerivedFrom("Mesh::Feature") and o.Mesh.CountFacets for o in created):  # fmt: skip
        raise _invalid("params.path", "%r holds no shape to import" % path)
    return {"path": path, "format": name, "objects": [_summary(o) for o in created]}


_SHAPE_EXTENSIONS = ".brep/.brp (BREP), .iges/.igs (IGES), .step/.stp (STEP), .stpz (gzipped STEP)"
_MESH_EXTENSIONS = ".stl, .ast (ASCII STL), .bms, .obj, .off, .ply, .smf, .3mf"
_EXPORT_EXTENSIONS = "%s; %s, .amf (meshes); .dxf; or .gltf/.glb (GUI only); any case" % (
    _SHAPE_EXTENSIONS, _MESH_EXTENSIONS)
_IMPORT_EXTENSIONS = "%s; %s (meshes); .dxf; .svg; or .gltf/.glb (GUI only); any case" % (
    _SHAPE_EXTENSIONS, _MESH_EXTENSIONS)

EXPORT_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["objects", "path"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "objects": {"type": "array", "items": {"type": "string"}, "description": "Objects to export "
                    "(names or labels): Part or PartDesign features, Bodies, App::Parts, sketches, anything with a "
                    "shape; for a mesh format also Mesh::Feature objects."},
        "path": {"type": "string", "description": "Absolute file path ending in %s; the format follows the "
                 "extension. Not a symbolic link; the directory must exist." % _EXPORT_EXTENSIONS},
        "overwrite": {"type": "boolean", "description": "Replace an existing file; default false."},
        "linear_deflection": {"type": "number", "description": "Mesh formats: the largest distance in mm between "
                              "a shape and its triangles (> 0, default 0.1); smaller is finer."},
        "angular_deflection": {"type": "number", "description": "Mesh formats: the largest angle in degrees "
                               "between neighbouring triangles on a curved face (> 0 and <= 180, default 28.65)."},
        "relative": {"type": "boolean", "description": "Mesh formats: linear_deflection is relative to each "
                     "edge's length instead of mm; default false."},
        "ascii": {"type": "boolean", "description": ".stl only: write ASCII STL instead of binary (default false)."},
    },
}  # fmt: skip

IMPORT_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["path"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "path": {"type": "string", "description": "Absolute path of an existing %s file." % _IMPORT_EXTENSIONS},
    },
}

EXPORT_DOC = (
    "Export objects to a model file (format from the extension; read-only on the document): BREP, IGES, STEP or "
    "STEPZ (exact shapes); STL (binary, or ascii true), AST, BMS, OBJ, OFF, PLY, SMF, 3MF or AMF mesh files (Part "
    "and PartDesign shapes are tessellated with linear_deflection, angular_deflection and relative, as "
    "mesh.from_shape; Mesh::Feature objects go as they are); DXF (every edge as a 3D line, circle, arc or spline, "
    "no projection: a solid goes as its edges); glTF (.gltf, .glb) only with the GUI, else gui_required. "
    "Everything is written in document coordinates, so an object inside a Body or App::Part keeps its place. STEP "
    "and IGES name each shape by the object's label; colours are not written. The file is written in full to a "
    "hidden temp file beside it, then moved into place: a failed export leaves no file and an existing file as it "
    "was. An existing file is replaced only with overwrite true (it keeps its permissions; a new file gets those "
    "the umask allows); a symbolic link is refused. Returns the format, the file size in bytes and the bounding "
    "box of what was written; for a mesh format also the facet count and the tessellation settings."
)

IMPORT_DOC = (
    "Import (insert) a model file into a document, one undo step (format from the extension). "
    "STEP: one Part::Feature per shape with its STEP name, under an App::Part when there are several. BREP and "
    "IGES: one Part::Feature named after the file (IGES gives faces, not solids). STEPZ: a gzipped STEP file, or "
    "a zip whose .step and .stp files are all read (at most 1000 entries and 1 GiB unpacked). STL, AST, BMS, OBJ, "
    "OFF, PLY, SMF, 3MF: one Mesh::Feature named after the file (OBJ: one per group). DXF: one Part::Feature per "
    "entity, plus layer objects. SVG: one Part::Feature per element, Y mirrored. glTF (.gltf, .glb) only with the "
    "GUI, else gui_required. The imported objects do not follow later changes to the file. A missing, empty or "
    "unreadable file, or one with no shape, changes nothing. Returns the created objects with their shape type, "
    "volume and bounding box, or their mesh facets, volume and bounding box."
)


def register(registry):
    registry.register("model.export", _with_example(EXPORT_DOC, {"objects": ["Body"], "path": "/home/me/part.step"}),
                      EXPORT_INPUT, export, mutating=False)  # fmt: skip
    registry.register("model.import", _with_example(IMPORT_DOC, {"path": "/home/me/part.step"}), IMPORT_INPUT,
                      import_file, mutating=True)  # fmt: skip
