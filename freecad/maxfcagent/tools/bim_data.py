# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 9 (odd/tasks/wave9-bim.md): materials, IFC data, checks and schedules (T6, S10, S11).

BIM materials are Arch material objects in the MaterialContainer, which walls layer by and the IFC export reads;
wave 5's material.* stays for Part objects (N8). IFC type, properties, quantities and classification are stored as
Arch and the classic exporter keep them (N7: the dialogs' non-interactive equivalents). Schedules and reports always
write to a Spreadsheet, which the wave 2 spreadsheet.* tools then read, format and export (N6, S11)."""

import re

import FreeCAD as App

from .. import executor, refs
from ..errors import closest
from . import bim_common as bc
from . import material as wave5
from . import spreadsheet as ss
from .partdesign import _with_example
from .units import quantity

_HINT = "Check the parameters in the tool doc."
_QUANTITIES = ("Length", "Width", "Height", "Area", "HorizontalArea", "VerticalArea", "Volume")  # BIM_IfcQuantities
_TEXT = ("IfcLabel", "IfcText", "IfcIdentifier", "IfcDescriptiveMeasure")  # exportIFC passes these as text
_CHECKS = ("arch", "hierarchy", "sites", "buildings", "storeys", "undefined", "materials", "standards")
_NOT_RUN = dict.fromkeys(("quantities", "common_psets", "psets", "extrusions", "standard_cases"),
                         "BIM_Preflight imports FreeCADGui, so none of its tests runs headless; this IFC export "
                         "advice is not reimplemented: run BIM_Preflight in the GUI")  # fmt: skip
_NOT_RUN.update(ifc4="checks the ifcopenshell install, not the model", custom="user tests of the GUI dialog",
                tiny_lines="adds a TinyLinesResult object to the document",
                rectangle_profile="reads a user preference, not the model")  # fmt: skip
_FILTER = re.compile(r"^!?[A-Za-z_][\w.]*:.*$")  # ArchSchedule filter: [!]Property:text


def _doc(params):
    return refs.find_document(params.get("document"))


def _typed(doc, ref, path, types, what):
    obj = refs.find_object(doc, ref, path)
    if bc.bim_type(obj) not in types:
        raise bc.invalid(path, "%r is a %s, not %s" % (obj.Name, bc.bim_type(obj), what))
    return obj


def _targets(doc, items, path):
    """BIM objects that take an Arch material (a Material link). Part objects take wave 5's material.assign."""
    found = []
    for i, ref in enumerate(items):
        obj = refs.find_object(doc, ref, "%s[%d]" % (path, i))
        link = obj.getTypeIdOfProperty("Material") if "Material" in obj.PropertiesList else ""
        if not link.startswith("App::PropertyLink"):  # Arch components: PropertyLinkGlobal
            raise bc.invalid("%s[%d]" % (path, i), "%r is not a BIM object with a Material: for Part objects use "
                             "material.assign (wave 5 cards)" % obj.Name)  # fmt: skip
        found.append(obj)
    return found


def _assign(doc, material, objects):
    for obj in objects:
        obj.Material = material
    doc.recompute()
    return [obj.Name for obj in objects]


def _density(mat):
    text = mat.Material.get("Density")
    return float(quantity(text).getValueAs("kg/m^3")) if text else None


def _card(params):
    """An Arch material's Material map from a wave 5 card: its name, density, colour and description."""
    card = wave5.find_card(params["card"])
    data = {"Name": card.Name, "Description": card.Description}
    density = wave5._density(card)
    if density:
        data["Density"] = "%s %s" % (density["value"], density["unit"])
    if "DiffuseColor" in card.AppearanceProperties:
        data["DiffuseColor"] = str(tuple(wave5._color(card.AppearanceProperties["DiffuseColor"])))
    return data


def _material(doc, params):
    import Arch

    objects = _targets(doc, params.get("objects", []), "params.objects")
    new = [k for k in ("name", "card", "color", "description", "density") if k in params]
    if "material" in params:
        if new:
            raise bc.invalid("params.material", "give an existing material to assign, or %s for a new one, not both"
                             % ", ".join(new))  # fmt: skip
        mat = _typed(doc, params["material"], "params.material", ("Material", "MultiMaterial"),
                     "an Arch material or multimaterial")  # fmt: skip
        if not objects:
            raise bc.invalid("params.objects", "give the BIM objects to assign %r to" % mat.Name)
        return dict(_material_report(mat), assigned=_assign(doc, mat, objects))
    color = params.get("color")
    if color is not None and (len(color) != 3 or not all(0 <= c <= 1 for c in color)):
        raise bc.invalid("params.color", "give [r, g, b], each 0..1, got %s" % color)
    data = _card(params) if "card" in params else {}
    if "density" in params:
        data["Density"] = "%s kg/m^3" % bc.positive(params, "density")
    with bc.active(doc):
        mat = Arch.makeMaterial(params.get("name"))
    if data:
        mat.Material = dict(mat.Material, **data)  # Arch sets Label, Color and Description from it
    for key, prop in (("color", "Color"), ("description", "Description"), ("name", "Label")):
        if key in params:
            setattr(mat, prop, tuple(params[key]) if key == "color" else params[key])
    return dict(_material_report(mat), assigned=_assign(doc, mat, objects))


def _material_report(mat):
    if bc.bim_type(mat) == "MultiMaterial":
        return {"name": mat.Name, "label": mat.Label, "type": "MultiMaterial"}
    return {"name": mat.Name, "label": mat.Label, "type": "Material", "color": [round(c, 6) for c in mat.Color[:3]],
            "description": mat.Description, "density": _density(mat)}


def _multi_material(doc, params):
    import Arch

    if not params["layers"]:
        raise bc.invalid("params.layers", "give at least one layer")
    names, materials, thicknesses = [], [], []
    for i, layer in enumerate(params["layers"]):
        path = "params.layers[%d]" % i
        mat = _typed(doc, layer["material"], path + ".material", ("Material",), "an Arch material (bim.material)")
        if layer["thickness"] < 0:
            raise bc.invalid(path + ".thickness", "must be >= 0 (0: fills the rest of the wall), got %s"
                             % layer["thickness"])  # fmt: skip
        names.append(layer.get("name", mat.Label))
        materials.append(mat)
        thicknesses.append(float(layer["thickness"]))
    if sum(thicknesses) <= 0:
        raise bc.invalid("params.layers", "the layers need a total thickness > 0")
    objects = _targets(doc, params.get("objects", []), "params.objects")
    with bc.active(doc):
        multi = Arch.makeMultiMaterial(params.get("name"))
    multi.Names, multi.Materials, multi.Thicknesses = names, materials, thicknesses
    _assign(doc, multi, objects)
    return {"name": multi.Name, "label": multi.Label, "thickness": sum(thicknesses),
            "layers": [{"name": n, "material": m.Name, "thickness": t} for n, m, t in zip(names, materials,
                                                                                           thicknesses)],
            "assigned": [{"name": o.Name, "width": o.Width.Value if hasattr(o, "Width") else None,
                          "solids": len(o.Shape.Solids)} for o in objects]}  # fmt: skip


def _ifc_object(doc, params):
    obj = refs.find_object(doc, params["object"], "params.object")
    if "IfcType" not in obj.PropertiesList or "IfcData" not in obj.PropertiesList:
        raise bc.invalid("params.object", "%r is not a BIM object with IFC data: make it one with bim.component"
                         % obj.Name)  # fmt: skip
    return obj


def _choice(value, options, path, what):
    if value not in options:
        raise bc.invalid(path, "%r is not %s; closest: %s" % (value, what, ", ".join(closest(value, options))
                                                              or "none"))  # fmt: skip
    return value


def _predefined(obj):
    return obj.getEnumerationsOfProperty("PredefinedType") if "PredefinedType" in obj.PropertiesList else []


def _ifc_type(doc, params):
    obj = _ifc_object(doc, params)
    if not any(k in params for k in ("ifc_type", "predefined_type", "force_brep")):
        raise bc.invalid("params.ifc_type", "give ifc_type, predefined_type or force_brep")
    if params.get("ifc_type", obj.IfcType) != obj.IfcType:  # a change rebuilds the IFC attribute properties
        obj.IfcType = _choice(params["ifc_type"], obj.getEnumerationsOfProperty("IfcType"), "params.ifc_type",
                              "an IfcType of %s" % obj.Name)  # fmt: skip
    if "predefined_type" in params:
        obj.PredefinedType = _choice(params["predefined_type"], _predefined(obj), "params.predefined_type",
                                     "a PredefinedType of a %s" % obj.IfcType)  # fmt: skip
    if "force_brep" in params:
        obj.IfcData = dict(obj.IfcData, FlagForceBrep=str(bool(params["force_brep"])))  # toggleIfcBrepFlag's key
    return {"name": obj.Name, "ifc_type": obj.IfcType, "predefined_type": getattr(obj, "PredefinedType", None),
            "predefined_types": _predefined(obj), "force_brep": obj.IfcData.get("FlagForceBrep") == "True"}


def _properties_report(obj):
    """IfcProperties as BIM_IfcProperties stores them: "name;;pset" -> "type;;value"."""
    props = []
    for key, value in sorted(obj.IfcProperties.items()):
        name, _, pset = key.partition(";;")
        parts = value.split(";;")
        if len(parts) == 3:  # 0.18 format: pset;;type;;value
            pset, parts = parts[0], parts[1:]
        props.append({"name": name, "pset": pset or "Default property set", "type": parts[0],
                      "value": parts[-1]})  # fmt: skip
    data = obj.IfcData
    return {"name": obj.Name, "properties": props, "quantities": {q: data.get("Export" + q) == "True"
                                                                  for q in _QUANTITIES if hasattr(obj, q)}}


def _value_text(item, path):
    value, kind = item["value"], item["type"]
    if kind in ("IfcBoolean", "IfcLogical"):
        ok = isinstance(value, bool)
    elif kind == "IfcInteger":
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif kind in _TEXT:
        ok = isinstance(value, str)
    else:  # measures: a number, as the exporter reads them
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not ok:
        raise bc.invalid(path + ".value", "%r does not fit %s (text for %s, true/false for IfcBoolean, an integer "
                         "for IfcInteger, a number for measures)" % (value, kind, "/".join(_TEXT)))  # fmt: skip
    return str(value)


def _edit_properties(params):
    obj = _ifc_object(_doc(params), params)
    props = dict(obj.IfcProperties)
    for i, item in enumerate(params.get("set", [])):
        path = "params.set[%d]" % i
        for key in ("name", "pset"):
            if not item[key] or ";;" in item[key]:
                raise bc.invalid("%s.%s" % (path, key), "must be non-empty, without ';;'")
        if not re.match(r"^Ifc[A-Za-z]+$", item["type"]):
            raise bc.invalid(path + ".type", "give an IFC value type such as IfcLabel, got %r" % item["type"])
        props["%s;;%s" % (item["name"], item["pset"])] = "%s;;%s" % (item["type"], _value_text(item, path))
    for i, item in enumerate(params.get("remove", [])):
        if props.pop("%s;;%s" % (item["name"], item["pset"]), None) is None:
            raise bc.invalid("params.remove[%d]" % i, "%s has no property %s in %s" % (obj.Name, item["name"],
                             item["pset"]))  # fmt: skip
    data = dict(obj.IfcData)
    for name, export in sorted(params.get("quantities", {}).items()):
        if name not in _QUANTITIES or not hasattr(obj, name):
            raise bc.invalid("params.quantities." + name, "%s has no %s; it has %s" % (obj.Name, name, ", ".join(
                q for q in _QUANTITIES if hasattr(obj, q)) or "none"))  # fmt: skip
        data["Export" + name] = str(bool(export))
    obj.IfcProperties, obj.IfcData = props, data
    return _properties_report(obj)


def _ifc_properties(params):
    if any(k in params for k in ("set", "remove", "quantities")):
        return executor.run_mutating("bim.ifc_properties", _edit_properties, params)
    return _properties_report(_ifc_object(_doc(params), params))


def _classification(doc, params):
    if not re.match(r"^\S+$", params["system"]):
        raise bc.invalid("params.system", "one word without spaces (the IFC export splits the code at its first "
                         "space), e.g. Uniformat, got %r" % params["system"])  # fmt: skip
    if not params["code"].strip():
        raise bc.invalid("params.code", "must not be empty")
    objects = [refs.find_object(doc, ref, "params.objects[%d]" % i) for i, ref in enumerate(params["objects"])]
    for i, obj in enumerate(objects):
        if "StandardCode" not in obj.PropertiesList:
            raise bc.invalid("params.objects[%d]" % i, "%r has no StandardCode: give BIM objects or Arch materials"
                             % obj.Name)  # fmt: skip
    for obj in objects:
        obj.StandardCode = "%s %s" % (params["system"], params["code"].strip())
    return {"objects": [{"name": o.Name, "standard_code": o.StandardCode} for o in objects]}


def _role(obj):
    return getattr(obj, "IfcType", None) or getattr(obj, "IfcRole", None)


def _is(obj, role):
    return bc.bim_type(obj) == role or _role(obj) == role


def _parents(obj):
    found = list(obj.InListRecursive)
    found += [h for h in [getattr(obj, "Host", None)] + list(getattr(obj, "Hosts", [])) if h is not None]
    return found


def _check(params):
    """Arch.check, plus BIM_Preflight's model tests rewritten without its dialog (N7)."""
    import Arch
    import Draft

    doc = _doc(params)
    checks = params.get("checks", list(_CHECKS))
    for i, name in enumerate(checks):
        if name not in _CHECKS:
            raise bc.invalid("params.checks[%d]" % i, "%r is not a headless check (%s)%s" % (name, ", ".join(
                _CHECKS), "; " + _NOT_RUN[name] if name in _NOT_RUN else ""))  # fmt: skip
    chosen = ([refs.find_object(doc, r, "params.objects[%d]" % i) for i, r in enumerate(params["objects"])]
              if "objects" in params else doc.Objects)  # fmt: skip
    everything = Draft.get_group_contents(chosen, walls=True, addgroups=True)
    with bc.active(doc):  # BIM_Preflight's object list: shaped elements, no 2D, groups or included bases
        elements = Arch.pruneIncluded([o for o in everything if hasattr(o, "Shape") and not o.Shape.isNull() and
                                       not o.isDerivedFrom("App::DocumentObjectGroup") and not
                                       o.isDerivedFrom("Part::Part2DObject") and bc.bim_type(o) not in
                                       ("BezCurve", "BSpline", "Wire", "WorkingPlaneProxy") and not
                                       (o.Shape.Edges and not o.Shape.Faces)])  # fmt: skip
    spatial = ("Site", "Building", "Building Storey")
    roles = {r for o in doc.Objects for r in spatial if _is(o, r)}
    tests = {
        "arch": lambda: [(o, msg) for o, msg in Arch.check(elements, includehidden=True)],
        "hierarchy": lambda: [(None, "the model has no %s" % r) for r in spatial if r not in roles],
        "sites": lambda: [(o, "building in no site") for o in everything if _is(o, "Building") and not any(
            _is(p, "Site") and o in getattr(p, "Group", []) for p in o.InList)],
        "buildings": lambda: [(o, "storey in no building") for o in everything if _is(o, "Building Storey") and
                              not any(_is(p, "Building") and o in getattr(p, "Group", []) for p in o.InList)],
        "storeys": lambda: [(o, "in no building storey") for o in elements if _role(o) and _role(o) not in spatial
                            and not any(_role(p) in ("Building Storey", "Building") for p in _parents(o))],
        "undefined": lambda: [(o, "IfcType is Undefined" if _role(o) else "not a BIM object (bim.component makes "
                               "one)") for o in elements if _role(o) in (None, "Undefined")],
        "materials": lambda: [(o, "no material") for o in elements if "Material" in o.PropertiesList and
                              not o.Material],
        "standards": lambda: [(m, "no classification (StandardCode)") for o in elements for m in
                              (o, getattr(o, "Material", None)) if m is not None and "StandardCode" in
                              m.PropertiesList and not m.StandardCode],
    }  # fmt: skip
    problems, passed = [], []
    for name in checks:
        found = tests[name]()
        problems += [{"check": name, "object": o.Name if o else None, "message": msg} for o, msg in found]
        if not found:
            passed.append(name)
    return {"checked": len(elements), "problems": problems, "passed": passed, "not_run": _NOT_RUN}


def _sheet_rows(sheet, first):
    used = sheet.getUsedRange()
    last = ss.parse_cell(used[1]) if used else None
    if last is None:
        return []
    return [[ss.read_cell(sheet, ss.cell_name(c, r))["value"] for c in range(1, last[0] + 1)]
            for r in range(first, last[1] + 1)]  # fmt: skip


def _schedule(params):
    import Arch

    doc = _doc(params)
    rows = params["rows"]
    if not rows:
        raise bc.invalid("params.rows", "give at least one row")
    columns = {"Operation": [], "Value": [], "Unit": [], "Objects": [], "Filter": []}
    for i, row in enumerate(rows):
        path = "params.rows[%d]" % i
        for key in ("operation", "value"):
            if not row[key].strip():
                raise bc.invalid("%s.%s" % (path, key), "must not be empty")
        unit = row.get("unit", "")
        try:
            unit and quantity("1 " + unit)
        except ValueError:
            raise bc.invalid(path + ".unit", "%r is not a unit, e.g. m, m^2, m^3, deg" % unit) from None
        bad = [f for f in row.get("filter", "").split(";") if f.strip() and not _FILTER.match(f.strip())]
        if bad:
            raise bc.invalid(path + ".filter", "%r is not Property:text or !Property:text, joined by ';'" % bad[0])
        objects = [refs.find_object(doc, r, "%s.objects[%d]" % (path, j)) for j, r in enumerate(row.get(
            "objects", []))]  # fmt: skip
        for key, value in (("Operation", row["operation"]), ("Value", row["value"]), ("Unit", unit),
                           ("Objects", ";".join(o.Name for o in objects)), ("Filter", row.get("filter", ""))):
            columns[key].append(value)
    with bc.active(doc):  # ArchSchedule finds its objects and sheet in the active document
        schedule = Arch.makeSchedule()
        schedule.Label = params.get("name", schedule.Label)
        for key, value in columns.items():
            setattr(schedule, key, value)
        schedule.CreateSpreadsheet = True  # N6: always a Spreadsheet
        result = bc.created(schedule, "bim.schedule", _HINT, shape=False)
        sheet = schedule.Proxy.getSpreadSheet(schedule)
    values = _sheet_rows(sheet, 2)
    return dict(result, sheet=sheet.Name, rows=[{"operation": r[0], "value": r[1], "unit": r[2] if len(r) > 2
                                                 else None} for r in values if r[0] is not None])  # fmt: skip


def _select(doc, query, path):
    import ArchSql

    with bc.active(doc):
        try:
            return ArchSql.select(query)
        except ArchSql.SqlEngineError as err:
            # Audited: an error message, not a query; Arch SQL only reads the open document, there is no database
            # (added nosec B608)
            raise bc.invalid(
                path, "%s (Arch SQL: SELECT columns FROM document WHERE ...)" % err) from None  # nosec B608


def _report(params):
    import Arch
    import ArchSql

    doc = _doc(params)
    if not params["statements"]:
        raise bc.invalid("params.statements", "give at least one statement")
    for i, statement in enumerate(params["statements"]):
        _select(doc, statement["query"], "params.statements[%d].query" % i)
    with bc.active(doc):
        report = Arch.makeReport(params.get("name"))
        if App.GuiUp:  # makeReport opens its task panel: this is its non-interactive equivalent (N7)
            import FreeCADGui

            FreeCADGui.ActiveDocument.resetEdit()
        report.Statements = [ArchSql.ReportStatement(query_string=s["query"]).dumps() for s in params["statements"]]
        report.Proxy.hydrate_live_statements(report)
        doc.recompute()
        result = bc.created(report, "bim.report", _HINT, shape=False)
    return dict(result, sheet=report.Target.Name, rows=_sheet_rows(report.Target, 1))


def _equal(value, text):
    """A property value against its text: quantities by value and unit ("100 mm" == 100.0 mm), others as text."""
    if isinstance(value, App.Units.Quantity):
        try:
            other = quantity(text)
        except ValueError:
            return False
        return other.Unit == value.Unit and abs(other.Value - value.Value) <= 1e-9 * max(1, abs(value.Value))
    return str(value) == text


def _query(params):
    doc = _doc(params)
    filters = [k for k in ("bim_type", "ifc_type", "property") if k in params]
    if "sql" in params:
        if filters:
            raise bc.invalid("params.sql", "give sql or filters (%s), not both" % ", ".join(filters))
        headers, rows = _select(doc, params["sql"], "params.sql")
        return {"headers": headers, "rows": [[ss._json_value(v) for v in row] for row in rows], "count": len(rows)}
    if not filters:
        raise bc.invalid("params.sql", "give sql, or bim_type, ifc_type or property to filter by")
    prop = params.get("property", {})
    found = [o for o in doc.Objects if bc.bim_type(o) == params.get("bim_type", bc.bim_type(o)) and
             getattr(o, "IfcType", None) == params.get("ifc_type", getattr(o, "IfcType", None)) and
             (not prop or (prop["name"] in o.PropertiesList and ("value" not in prop or
                                                                 _equal(getattr(o, prop["name"]), prop["value"]))))]
    return {"objects": [dict({"name": o.Name, "label": o.Label, "bim_type": bc.bim_type(o)}, **(
        {"ifc_type": o.IfcType} if hasattr(o, "IfcType") else {})) for o in found], "count": len(found)}


def _plain(make):
    """A mutating tool body: ``make(doc, params)`` in the call's document."""
    return lambda params: make(_doc(params), params)


def _string(description):
    return {"type": "string", "description": description}


_NAMES = {"type": "array", "items": {"type": "string"}, "description": "Names or labels."}
_CARD = {"type": "object", "additionalProperties": False, "description": "A wave 5 material card (material.list): "
         "uuid, or library and path. Gives name, density, colour and description.",
         "properties": {"uuid": _string("Card UUID."), "library": _string("Library."), "path": _string("Path.")}}
_PROPERTY = {"type": "object", "additionalProperties": False, "required": ["name", "pset"],
             "properties": {"name": _string("Property name."), "pset": _string("Property set, e.g. Pset_WallCommon."),
                            "type": _string("IfcLabel, IfcText, IfcBoolean, IfcInteger, IfcReal, IfcLengthMeasure..."),
                            "value": {"type": ["string", "number", "boolean"]}}}  # fmt: skip
_ROW = {"type": "object", "additionalProperties": False, "required": ["operation", "value"], "properties": {
    "operation": _string("Row title (Arch's Operation column)."),
    "value": _string("count, or a property path summed over the objects, e.g. Shape.Volume, Length, Area."),
    "unit": _string("Unit of a summed value, e.g. m, m^2, m^3."),
    "objects": dict(_NAMES, description="Objects or groups to count; default: the whole document."),
    "filter": _string("Arch filter: Property:text (contains), !Property:text excludes, joined by ';', e.g. "
                      "IfcType:Wall;!Label:temp.")}}  # fmt: skip

_TOOLS = (
    ("bim.material", _plain(_material),
     ("BIM (Arch) material object for walls, slabs and other BIM objects and their IFC export: name, colour, "
      "density, description, or from a wave 5 card; assigned to objects. With material, assigns an existing one.",
      {"name": "Concrete", "color": [0.7, 0.7, 0.7], "density": 2400, "objects": ["Wall"]}),
     bc.schema([], {"name": bc.NAME_PARAM, "material": _string("Existing Arch material or multimaterial to "
               "assign."), "card": _CARD, "color": {"type": "array", "items": {"type": "number"}, "description":
               "[r, g, b] 0..1."}, "description":
               _string("Description."), "density": {"type": "number", "description": "kg/m^3 > 0."},
               "objects": dict(_NAMES, description="BIM objects to assign it to.")}), True),  # fmt: skip
    ("bim.multi_material", _plain(_multi_material),
     ("BIM multimaterial: layers of Arch materials with thickness, assigned to walls (the wall width becomes "
      "their sum, one solid per layer) or slabs.", {"name": "Exterior wall", "layers": [{"material": "Plaster",
      "thickness": 20}, {"material": "Brick", "thickness": 250}], "objects": ["Wall"]}),
     bc.schema(["layers"], {"name": bc.NAME_PARAM, "layers": {"type":
               "array", "description": ">= 1 layer, outside first.", "items": {"type": "object",
               "additionalProperties": False, "required": ["material", "thickness"], "properties": {"name":
               _string("Layer name; default the material's."), "material": _string("Arch material (bim.material)."),
               "thickness": {"type": "number", "description": "mm >= 0; 0 fills the rest of the wall."}}}},
               "objects": dict(_NAMES, description="Walls or slabs to assign it to.")}), True),  # fmt: skip
    ("bim.ifc_type", _plain(_ifc_type),
     ("Set a BIM object's IfcType (checked against Arch's list), its IFC PredefinedType, and the force-brep "
      "export flag (BIM_IfcElements without its dialog). A type change rebuilds the IFC attributes: undo restores the "
      "type, not their values.", {"object": "Wall", "ifc_type": "Wall",
                                                             "predefined_type": "PARTITIONING"}),
     bc.schema(["object"], {"object": _string("Name or label."), "ifc_type": _string("e.g. Wall, Slab, Column."),
               "predefined_type": _string("e.g. SHEAR."), "force_brep": {"type": "boolean", "description":
               "Export as brep, not extrusion."}}), True),  # fmt: skip
    ("bim.ifc_properties", _ifc_properties,
     ("Read, set or remove a BIM object's IFC property-set values and its exported quantities (BIM_IfcProperties "
      "and BIM_IfcQuantities without their dialogs). With no change it only reads.",
      {"object": "Wall", "set": [{"name": "IsExternal", "pset": "Pset_WallCommon", "type": "IfcBoolean",
                                  "value": True}], "quantities": {"Height": True}}),
     bc.schema(["object"], {"object": _string("Name or label."), "set": {"type": "array", "items": dict(
               _PROPERTY, required=["name", "pset", "type", "value"])}, "remove": {"type": "array", "items":
               _PROPERTY}, "quantities": {"type": "object", "additionalProperties": {"type": "boolean"},
               "description": "Export flags: %s." % ", ".join(_QUANTITIES)}}), False),  # fmt: skip
    ("bim.classification", _plain(_classification),
     ("Set the classification code of BIM objects or Arch materials as Arch stores it (StandardCode 'system "
      "code', exported as IfcClassificationReference); BIM_Classification without its dialog.",
      {"objects": ["Wall"], "system": "Uniformat", "code": "B2010"}),
     bc.schema(["objects", "system", "code"], {"objects": _NAMES, "system": _string("One word, e.g. Uniformat."),
               "code": _string("e.g. B2010 Exterior Walls.")}), True),  # fmt: skip
    ("bim.check", _check,
     ("Model check, read-only: Arch.check (non-closed, invalid or non-solid shapes) plus BIM_Preflight's model "
      "tests that run headless (hierarchy, sites, buildings, storeys, undefined types, materials, classification); "
      "lists those not run.", {"checks": ["arch", "storeys"]}),
     bc.schema([], {"objects": dict(_NAMES, description="Objects or groups; default the whole document."),
                    "checks": {"type": "array", "items": {"type": "string", "enum": list(_CHECKS)},
                               "description": "Default all."}}), False),  # fmt: skip
    ("bim.schedule", _schedule,
     ("BIM schedule (Arch schedule) of rows counting objects or summing a property, computed into a Spreadsheet "
      "Result sheet that spreadsheet.* tools read, format and export.", {"name": "Walls", "rows": [
          {"operation": "Walls", "value": "count", "filter": "IfcType:Wall"}, {"operation": "Wall volume",
          "value": "Shape.Volume", "unit": "m^3", "filter": "IfcType:Wall"}]}),
     bc.schema(["rows"], {"name": bc.NAME_PARAM, "rows": {"type": "array", "items": _ROW}}), True),
    ("bim.report", _report,
     ("BIM report (Arch SQL report): SELECT statements written in order into a Spreadsheet ReportResult sheet.",
      {"name": "Walls", "statements": [{"query": "SELECT Label, Width FROM document WHERE IfcType = 'Wall'"}]}),
     bc.schema(["statements"], {"name": bc.NAME_PARAM, "statements": {"type": "array", "items": {"type": "object",
               "additionalProperties": False, "required": ["query"], "properties": {"query": _string("Arch SQL "
               "SELECT.")}}}}), True),  # fmt: skip
    ("bim.query", _query,
     ("Find BIM objects, read-only: an Arch SQL SELECT (Arch.select), or filter by bim_type, IfcType or a "
      "property value.", {"sql": "SELECT Label, IfcType FROM document WHERE IfcType = 'Wall'"}),
     bc.schema([], {"sql": _string("Arch SQL SELECT ... FROM document [WHERE ...]."), "bim_type": _string(
               "e.g. Wall, Structure, Window."), "ifc_type": _string("e.g. Wall."), "property": {"type": "object",
               "additionalProperties": False, "required": ["name"], "properties": {"name": _string("Property."),
               "value": _string("Its text, e.g. 200 mm; default any.")}}}), False),  # fmt: skip
)


def register(registry):
    for tool_id, func, (doc, example), schema, mutating in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
