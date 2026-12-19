# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 6 (odd/tasks/wave6-assembly.md): BOM, snapshot and ASMT export (T3, S6).

The BOM is the bundled C++ ``Assembly::BomObject`` (a spreadsheet filled on recompute), so its CSV export is
spreadsheet.export. Snapshots use the bundled ``CommandCreateSnapshot.Snapshot`` proxy, which imports headless.
The ASMT export follows the shared safe-write rules (``safe_write``)."""

import CommandCreateSnapshot
import UtilsAssembly

from .. import refs
from .assembly import _schema, find_assembly, solve_report
from .part_create import _invalid
from .partdesign import _with_example
from .safe_write import check_target, write_atomic
from .spreadsheet import column_letters, parse_cell

BOM = "Assembly::BomObject"
# The columns of 26.3's BOM (CommandCreateBom.ColumnNames); Index, Name, File Name and Quantity are filled on
# recompute, Description is kept as written.
BOM_COLUMNS = ["Index", "Name", "Description", "File Name", "Quantity"]
_BOM_OPTIONS = (("detail_parts", "detailParts"), ("detail_sub_assemblies", "detailSubAssemblies"),
                ("only_parts", "onlyParts"))  # fmt: skip


def _columns(params):
    columns = params.get("columns", BOM_COLUMNS)
    if not columns:
        raise _invalid("params.columns", "give at least one column of %s" % ", ".join(BOM_COLUMNS))
    for i, name in enumerate(columns):
        if name not in BOM_COLUMNS:
            raise _invalid("params.columns[%d]" % i, "unknown column %r; columns: %s" % (name, ", ".join(BOM_COLUMNS)))
    if len(set(columns)) != len(columns):
        raise _invalid("params.columns", "each column may appear once, got %s" % ", ".join(columns))
    return list(columns)


def _bom_table(bom):
    """The BOM's header (row 1) and rows, each cell as its value ("" when empty)."""
    header = list(bom.columnsNames)
    last = bom.getNonEmptyRange()[1] if bom.getNonEmptyCells() else "A1"
    rows = []
    for row in range(2, parse_cell(last)[1] + 1):
        cells = ["%s%d" % (column_letters(c), row) for c in range(1, len(header) + 1)]
        rows.append([bom.get(cell) if bom.getContents(cell) else "" for cell in cells])
    return {"name": bom.Name, "label": bom.Label, "header": header, "rows": rows}


def bom_create(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    columns = _columns(params)
    bom = UtilsAssembly.getBomGroup(asm).newObject(BOM, "Bill of Materials")
    bom.columnsNames = columns
    for key, prop in _BOM_OPTIONS:
        if key in params:
            setattr(bom, prop, params[key])
    if params.get("label"):
        bom.Label = params["label"]
    doc.recompute()  # fills the rows; the transaction recomputes again after the call
    return _bom_table(bom)


def bom_read(params):
    doc = refs.find_document(params.get("document"))
    return _bom_table(refs.find_object(doc, params["bom"], "params.bom", BOM, "BOM"))


def snapshot_create(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    snap = UtilsAssembly.getSnapshotGroup(asm).newObject("App::FeaturePython", "Snapshot")
    CommandCreateSnapshot.Snapshot(snap)  # captures the placements and visibilities of the movable parts
    if params.get("label"):
        snap.Label = params["label"]
    return {"name": snap.Name, "label": snap.Label, "components": [o.Name for o in snap.Components]}


def _find_snapshot(asm, ref):
    """The snapshot ``ref`` (name or label) of ``asm``; read-only, unlike UtilsAssembly.getSnapshotGroup."""
    group = next((o for o in asm.OutList if o.TypeId == "Assembly::SnapshotGroup"), None)
    found = list(group.Group) if group is not None else []
    for key in ("Name", "Label"):
        for obj in found:
            if getattr(obj, key) == ref:
                return obj
    names = [o.Name for o in found]
    raise refs._not_found("snapshot %r not found in assembly %r" % (ref, asm.Name), ref,
                          names + [o.Label for o in found], names, "params.snapshot")  # fmt: skip


def snapshot_restore(params):
    doc = refs.find_document(params.get("document"))
    asm = find_assembly(doc, params)
    snap = _find_snapshot(asm, params["snapshot"])
    snap.Proxy.restoreState(snap)  # skips parts removed since the capture
    restored = [o.Name for o in snap.Components if o is not None]
    return {"name": snap.Name, "restored": restored, "solve": solve_report(asm)}


def export_asmt(params):
    path, overwrite = params["path"], params.get("overwrite", False)
    check_target(path, (".asmt",), overwrite)
    asm = find_assembly(refs.find_document(params.get("document")), params)
    size = write_atomic(path, asm.exportAsASMT, overwrite, "assembly.export_asmt")
    return {"path": path, "bytes": size, "assembly": asm.Name}


_ASM = {"type": "string", "description": "Name or label of the assembly (assembly.create)."}
_LABEL = {"type": "string", "description": "Optional label."}
_FLAG = "Optional; default %s."

_TOOLS = (
    ("assembly.bom_create", bom_create, True, (
        "Create a bill of materials (Assembly::BomObject, a spreadsheet in the assembly's Bills of Materials group) "
        "and return its header and rows. Columns: Index, Name, File Name and Quantity are filled from the "
        "components (two links to one part are one row of quantity 2); Description is kept as written. Export it "
        "as CSV with spreadsheet.export (sheet = the returned name).",
        {"assembly": "Assembly", "columns": ["Index", "Name", "Quantity"], "detail_parts": False},
    ), _schema(["assembly"], {
        "assembly": _ASM, "label": _LABEL,
        "columns": {"type": "array", "items": {"type": "string"}, "description": "Columns in "
                    "order, each once; default all: %s." % ", ".join(BOM_COLUMNS)},
        "detail_parts": {"type": "boolean", "description": "List the parts inside App::Parts. " + _FLAG % "true"},
        "detail_sub_assemblies": {"type": "boolean", "description": "List the parts of sub-assemblies. "
                                  + _FLAG % "true"},
        "only_parts": {"type": "boolean", "description": "Only list App::Part containers; solids such as "
                       "Bodies and Part features are left out. " + _FLAG % "false"},
    })),
    ("assembly.bom_read", bom_read, False, (
        "Read a bill of materials (assembly.bom_create): its header and rows, as values.",
        {"bom": "Bill_of_Materials"},
    ), _schema(["bom"], {"bom": {"type": "string", "description": "Name or label of the BOM."}})),
    ("assembly.snapshot_create", snapshot_create, True, (
        "Capture the current placements (and visibility) of the assembly's parts into a new snapshot, in its "
        "Snapshots group; assembly.snapshot_restore puts them back.",
        {"assembly": "Assembly", "label": "Home"},
    ), _schema(["assembly"], {"assembly": _ASM, "label": _LABEL})),
    ("assembly.snapshot_restore", snapshot_restore, True, (
        "Move the parts back to the placements of a snapshot, then solve; parts removed since the capture are "
        "skipped. One undo step. The result's solve reports the solver code and meaning.",
        {"assembly": "Assembly", "snapshot": "Home"},
    ), _schema(["assembly", "snapshot"], {"assembly": _ASM, "snapshot": {"type": "string", "description":
               "Name or label of a snapshot of the assembly."}})),  # fmt: skip
    ("assembly.export_asmt", export_asmt, False, (
        "Export the assembly to an ASMT file (the Ondsel solver format; read-only on the document). The file is "
        "written in full to a hidden temp file beside it, then moved into place: a failed export leaves no file "
        "and an existing file as it was. An existing file is replaced only with overwrite true; a symbolic link "
        "is refused. Returns the file size in bytes.",
        {"assembly": "Assembly", "path": "/home/me/robot.asmt"},
    ), _schema(["assembly", "path"], {
        "assembly": _ASM,
        "path": {"type": "string", "description": "Absolute file path ending in .asmt. Not a symbolic link; the "
                 "directory must exist."},
        "overwrite": {"type": "boolean", "description": "Replace an existing file; default false."},
    })),
)  # fmt: skip


def register(registry):
    for tool_id, func, mutating, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
