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
"""

import gzip
import os
import shutil
import tempfile
import zipfile
import zlib

import FreeCAD as App
import Part

from .. import fmt, refs
from ..errors import INVALID_PARAMS, ToolError
from .cam_common import input_file
from .document import DOCUMENT_PARAM
from .part_shape import _global, _shaped
from .safe_write import check_target, write_atomic
from .partdesign import _with_example

FORMATS = {"brep": (".brep", ".brp"), "iges": (".iges", ".igs"), "step": (".step", ".stp"), "stepz": (".stpz",)}
_BY_EXTENSION = {ext: name for name, exts in FORMATS.items() for ext in exts}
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


def _write_named(path, items, final=None):
    """STEP or IGES (by the extension) through ``Import.export``, each shape named by its label."""
    import Import

    scratch = App.newDocument("Model", hidden=True, temp=True)  # its name labels the root of several shapes
    try:
        features = []
        for label, shape in items:
            feature = scratch.addObject("Part::Feature", "Shape")
            feature.Label, feature.Shape = label, shape
            features.append(feature)
        # 26.3: export(objects, path, exportHidden, legacy, keepPlacement). Without keepPlacement (the user's
        # ExportKeepPlacement preference, off by default) a single exported shape loses its placement.
        Import.export(features, path, True, False, True)
    finally:
        App.closeDocument(scratch.Name)


def _write_stepz(path, items, final):
    """A gzipped STEP file whose header names the STEP file inside after ``final``, not the temp file ``path``."""
    with tempfile.TemporaryDirectory(prefix="maxfcagent-stepz-") as scratch:
        step = os.path.join(scratch, os.path.splitext(os.path.basename(final))[0] + ".step")
        _write_named(step, items)
        with open(step, "rb") as source, open(path, "wb") as raw:
            with gzip.GzipFile(os.path.basename(step), "wb", fileobj=raw) as target:
                shutil.copyfileobj(source, target)


WRITERS = {"brep": _write_brep, "iges": _write_named, "step": _write_named, "stepz": _write_stepz}


def export(params):
    path, overwrite = params["path"], params.get("overwrite", False)
    ext = check_target(path, tuple(_BY_EXTENSION), overwrite)
    if not params["objects"]:
        raise _invalid("params.objects", "name at least one object to export")
    doc = refs.find_document(params.get("document"))
    objects = [_shaped(doc, ref, "params.objects[%d]" % i) for i, ref in enumerate(params["objects"])]
    items = [(obj.Label, _global(obj)) for obj in objects]
    name = _BY_EXTENSION[ext]
    size = write_atomic(path, lambda temp: WRITERS[name](temp, items, path), overwrite, "model.export")
    return {"path": path, "format": name, "bytes": size, "objects": [o.Name for o in objects],
            "bbox": fmt.bbox(Part.makeCompound([shape for _, shape in items]))}  # fmt: skip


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

    active = App.ActiveDocument
    try:
        Import.insert(path, doc.Name)
    except OSError:  # 26.3: "Cannot read STEP file"
        raise _unreadable(source or path, name) from None
    finally:
        if active is not None and active.Name in App.listDocuments() and App.ActiveDocument is not active:
            App.setActiveDocument(active.Name)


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


READERS = {"brep": _read_shape, "iges": _read_shape, "step": _read_step, "stepz": _read_stepz}


def _summary(obj):
    info = {"name": obj.Name, "label": obj.Label, "type": obj.TypeId}
    shape = getattr(obj, "Shape", None)
    if isinstance(shape, Part.Shape) and not shape.isNull():
        info["shape"] = {"type": shape.ShapeType, "solids": len(shape.Solids), "faces": len(shape.Faces),
                         "volume": fmt.num(shape.Volume), "bbox": fmt.bbox(shape)}  # fmt: skip
    return info


def import_file(params):
    path = params["path"]
    input_file(path, "params.path", "a model", tuple(_BY_EXTENSION))
    if not os.path.getsize(path):
        raise _invalid("params.path", "%r is empty" % path)
    doc = refs.find_document(params.get("document"))
    name = _BY_EXTENSION[os.path.splitext(path)[1].lower()]
    before = {o.Name for o in doc.Objects}
    READERS[name](doc, path, name)
    created = [o for o in doc.Objects if o.Name not in before and not refs.is_origin_member(o)]
    if not any(isinstance(getattr(o, "Shape", None), Part.Shape) and o.Shape.Vertexes for o in created):
        raise _invalid("params.path", "%r holds no shape to import" % path)
    return {"path": path, "format": name, "objects": [_summary(o) for o in created]}


_EXTENSIONS = ".brep/.brp (BREP), .iges/.igs (IGES), .step/.stp (STEP) or .stpz (gzipped STEP; any case)"

EXPORT_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["objects", "path"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "objects": {"type": "array", "items": {"type": "string"}, "description": "Objects to export "
                    "(names or labels): Part or PartDesign features, Bodies, App::Parts, anything with a shape."},
        "path": {"type": "string", "description": "Absolute file path ending in %s; the format follows the "
                 "extension. Not a symbolic link; the directory must exist." % _EXTENSIONS},
        "overwrite": {"type": "boolean", "description": "Replace an existing file; default false."},
    },
}  # fmt: skip

IMPORT_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["path"],
    "properties": {
        "document": DOCUMENT_PARAM,
        "path": {"type": "string", "description": "Absolute path of an existing %s file." % _EXTENSIONS},
    },
}

EXPORT_DOC = (
    "Export objects to a BREP, IGES, STEP or STEPZ file (format from the extension; read-only on the document). "
    "Shapes are written in document coordinates, so an object inside a Body or App::Part keeps its place. STEP "
    "and IGES name each shape by the object's label; colours are not written. The file is written in full to a "
    "hidden temp file beside it, then moved into place: a failed export leaves no file and an existing file as it "
    "was. An existing file is replaced only with overwrite true (it keeps its permissions; a new file gets those "
    "the umask allows); a symbolic link is refused. Returns the format, the file size in bytes and the bounding "
    "box of what was written."
)

IMPORT_DOC = (
    "Import (insert) a BREP, IGES, STEP or STEPZ file into a document, one undo step (format from the extension). "
    "STEP: one Part::Feature per shape with its STEP name, under an App::Part when there are several. BREP and "
    "IGES: one Part::Feature named after the file (IGES gives faces, not solids). STEPZ: a gzipped STEP file, or "
    "a zip whose .step and .stp files are all read (at most 1000 entries and 1 GiB unpacked). The imported shapes "
    "do not "
    "follow later changes to the file. A missing, empty or unreadable file, or one with no shape, changes "
    "nothing. Returns the created objects with their shape type, volume and bounding box."
)


def register(registry):
    registry.register("model.export", _with_example(EXPORT_DOC, {"objects": ["Body"], "path": "/home/me/part.step"}),
                      EXPORT_INPUT, export, mutating=False)  # fmt: skip
    registry.register("model.import", _with_example(IMPORT_DOC, {"path": "/home/me/part.step"}), IMPORT_INPUT,
                      import_file, mutating=True)  # fmt: skip
