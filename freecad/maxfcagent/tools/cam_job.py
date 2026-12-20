# SPDX-License-Identifier: LGPL-3.0-only
"""CAM Job tools: cam.job_create, cam.stock, cam.setup_sheet, cam.job_info and cam.workplane (wave 4, T2,
odd/tasks/wave4-cam.md). Speeds are mm/min, lengths mm."""

import json
import os

import FreeCAD as App

from .. import fmt, path_policy, refs
from ..errors import EXECUTION_ERROR, ToolError
from . import cam_common as cam
from .cam_common import invalid
from .document import DOCUMENT_PARAM
from .partdesign import _with_example

_STOCK_FIELDS = {"from_base": ("extent_neg", "extent_pos"), "box": ("size", "position"),
                 "cylinder": ("radius", "height", "axis", "position")}  # fmt: skip
_STOCK_TYPES = {"FromBase": "from_base", "CreateBox": "box", "CreateCylinder": "cylinder"}
_TOL = 1e-6


def _vector(value, path, minimum=None, strict=False):
    if len(value) != 3:
        raise invalid(path, "give [x, y, z], got %r" % (value,))
    for number in value:
        if minimum is not None and (number <= minimum if strict else number < minimum):
            raise invalid(path, "each value must be %s %s, got %r" % (">" if strict else ">=", minimum, value))
    return App.Vector(*value)


def _check_stock(spec, path="params.stock"):
    """Validated stock fields: {field: value} with vectors made."""
    kind = spec["type"]
    allowed = _STOCK_FIELDS[kind]
    for field in sorted(set(f for fields in _STOCK_FIELDS.values() for f in fields)):
        if field in spec and field not in allowed:
            raise invalid("%s.%s" % (path, field), "is not a field of %s stock (its fields: %s)" % (kind, ", ".join(allowed)))
    values = {}
    for field in ("extent_neg", "extent_pos"):
        if field in spec:
            values[field] = _vector(spec[field], "%s.%s" % (path, field), 0)
    if "size" in spec:
        values["size"] = _vector(spec["size"], path + ".size", 0, strict=True)
    if "position" in spec:
        values["position"] = _vector(spec["position"], path + ".position")
    for field in ("radius", "height"):
        if field in spec:
            if spec[field] <= 0:
                raise invalid("%s.%s" % (path, field), "must be > 0, got %s" % spec[field])
            values[field] = spec[field]
    if "axis" in spec:
        values["axis"] = spec["axis"]
    return values


def _make_stock(job, kind, values):
    """A new stock object for ``job`` (not yet linked); unset fields take FreeCAD's defaults from the model."""
    Stock = cam.cam_module("Path.Main.Stock")
    with cam.active(job.Document):
        if kind == "from_base":
            stock = Stock.CreateFromBase(job)
            for field, sign in (("extent_neg", "neg"), ("extent_pos", "pos")):
                if field in values:
                    for axis, value in zip("XYZ", values[field]):
                        setattr(stock, "Ext%s%s" % (axis, sign), value)
        elif kind == "box":
            stock = Stock.CreateBox(job)
            if "size" in values:
                stock.Length, stock.Width, stock.Height = values["size"]
        else:
            # CreateCylinder resets a given radius to the model's when no height is given: set them afterwards.
            stock = Stock.CreateCylinder(job, axis=values.get("axis", "Z"))
            for field in ("radius", "height"):
                if field in values:
                    setattr(stock, field.capitalize(), values[field])
        if "position" in values:
            stock.Placement = App.Placement(values["position"], App.Rotation())
    return stock


def _replace_stock(job, stock):
    old = job.Stock
    job.Stock = stock
    if old is not None:
        cam.cam_module("Path.Base.Util").clearExpressionEngine(old)
        job.Document.removeObject(old.Name)


def _model_box(job):
    return cam.cam_module("Path.Main.Stock").shapeBoundBox(job.Model.Group)


def stock_info(job):
    stock = job.Stock
    # StockType is a property only when the GUI is up (26.3); FromStock falls back on the stock's fields.
    kind = _STOCK_TYPES.get(cam.cam_module("Path.Main.Stock").StockType.FromStock(stock), "unknown")
    box, model = stock.Shape.BoundBox, _model_box(job)
    encloses = (box.XMin <= model.XMin + _TOL and box.YMin <= model.YMin + _TOL and box.ZMin <= model.ZMin + _TOL
                and box.XMax >= model.XMax - _TOL and box.YMax >= model.YMax - _TOL and box.ZMax >= model.ZMax - _TOL)  # fmt: skip
    info = {"name": stock.Name, "label": stock.Label, "type": kind, "bbox": fmt.bbox(stock.Shape),
            "encloses_model": encloses}  # fmt: skip
    if kind == "from_base":
        info["extent_neg"] = [fmt.num(getattr(stock, "Ext%sneg" % a).Value) for a in "XYZ"]
        info["extent_pos"] = [fmt.num(getattr(stock, "Ext%spos" % a).Value) for a in "XYZ"]
    elif kind == "box":
        info["size"] = [fmt.num(stock.Length.Value), fmt.num(stock.Width.Value), fmt.num(stock.Height.Value)]
        info["position"] = fmt.vec(stock.Placement.Base)
    elif kind == "cylinder":
        info.update(radius=fmt.num(stock.Radius.Value), height=fmt.num(stock.Height.Value), axis=stock.Axis,
                    position=fmt.vec(stock.Placement.Base))  # fmt: skip
    return info


def _checked_stock(tool, job):
    job.Document.recompute()
    shape = job.Stock.Shape
    if "Invalid" in job.Stock.State or shape.isNull() or not shape.isValid() or shape.Volume <= _TOL:
        raise ToolError(EXECUTION_ERROR, "%s: stock %s has no valid solid (%s); give positive sizes" % (tool,
                        job.Stock.Name, job.Stock.getStatusString()))  # fmt: skip


def _per_minute(quantity):
    return fmt.num(quantity.getValueAs("mm/min").Value)


# (param, SetupSheet property, kind)
_SHEET = (
    ("vert_rapid", "VertRapid", "speed"),
    ("horiz_rapid", "HorizRapid", "speed"),
    ("safe_height_offset", "SafeHeightOffset", "length"),
    ("safe_height_expression", "SafeHeightExpression", "expression"),
    ("clearance_height_offset", "ClearanceHeightOffset", "length"),
    ("clearance_height_expression", "ClearanceHeightExpression", "expression"),
    ("start_depth_expression", "StartDepthExpression", "expression"),
    ("final_depth_expression", "FinalDepthExpression", "expression"),
    ("step_down_expression", "StepDownExpression", "expression"),
    ("coolant_mode", "CoolantMode", "choice"),
    ("collision_avoidance", "CollisionAvoidanceStrategy", "choice"),
)


def _choices(sheet, prop):
    return list(sheet.CoolantModes) if prop == "CoolantMode" else sheet.getEnumerationsOfProperty(prop)


def sheet_info(job):
    sheet = job.SetupSheet
    info = {"name": sheet.Name}
    for param, prop, kind in _SHEET:
        value = getattr(sheet, prop)
        info[param] = _per_minute(value) if kind == "speed" else fmt.num(value.Value) if kind == "length" else value
    info["coolant_modes"] = _choices(sheet, "CoolantMode")
    info["collision_avoidance_options"] = _choices(sheet, "CollisionAvoidanceStrategy")
    return info


def _tc_info(tc):
    tool = tc.Tool
    bit = {"name": tool.Name, "label": tool.Label, "shape": getattr(tool, "ShapeID", None)} if tool else None
    if tool is not None and hasattr(tool, "Diameter"):
        bit["diameter"] = fmt.num(tool.Diameter.Value)
    return {"name": tc.Name, "label": tc.Label, "tool_number": tc.ToolNumber, "tool": bit,
            "horiz_feed": _per_minute(tc.HorizFeed), "vert_feed": _per_minute(tc.VertFeed),
            "spindle_speed": fmt.num(tc.SpindleSpeed), "spindle_dir": tc.SpindleDir}  # fmt: skip


def _op_info(op):
    info = {"name": op.Name, "label": op.Label, "type": type(op.Proxy).__module__.rsplit(".", 1)[-1],
            "active": getattr(op, "Active", True)}  # fmt: skip
    if getattr(op, "ToolController", None) is not None:
        info["tool_controller"] = op.ToolController.Name
    info.update(cam.path_info(op))
    if "Invalid" in op.State or "Error" in op.State:
        info["status"] = op.getStatusString()
    return info


def _attached(obj):
    support = getattr(obj, "AttachmentSupport", None)
    if not support or getattr(obj, "MapMode", "Deactivated") == "Deactivated":
        return None
    linked, subs = support[0]
    return {"object": linked.Name, "sub": subs[0] if subs and subs[0] else None}


def _workplane_info(plane):
    return {"name": plane.Name, "label": plane.Label, "placement": fmt.placement(plane.Placement),
            "tool_axis": fmt.vec(plane.Placement.Rotation.multVec(App.Vector(0, 0, 1))),
            "attached_to": _attached(plane), "fixture": getattr(plane, "Fixture", "") or None}  # fmt: skip


def job_info_of(job):
    return {
        "name": job.Name,
        "label": job.Label,
        "models": [{"name": c.Name, "label": c.Label, "original": cam.original(job, c).Name} for c in job.Model.Group],
        "stock": stock_info(job),
        "setup_sheet": sheet_info(job),
        "tool_controllers": [_tc_info(tc) for tc in job.Tools.Group],
        "operations": [_op_info(op) for op in job.Operations.Group],
        "workplanes": [_workplane_info(w) for w in cam.cam_module("Path.Main.Workplane").workplanesOf(job)],
        "fixtures": list(job.Fixtures),
        "post_processor": job.PostProcessor,
        "description": job.Description,
        "geometry_tolerance": fmt.num(job.GeometryTolerance.Value),
    }


def _template(path):
    """The parsed job template at ``path``: an absolute .json file that CAM_ExportTemplate could have written,
    whose tool controllers use bundled tool shapes only (26.3 would read a user shape, which is never loaded)."""
    field = "params.template"
    if not os.path.isabs(path):
        raise invalid(field, "give an absolute file path, got %r" % path)
    if os.path.splitext(path)[1].lower() != ".json":
        raise invalid(field, "a job template is a .json file, got %r" % path)
    path_policy.check(path, write=False, field=field)
    if not os.path.isfile(path):
        raise invalid(field, "%r does not exist or is not a file" % path)
    try:
        with open(path, encoding="utf-8") as handle:
            attrs = json.load(handle)
    except (OSError, ValueError) as exc:
        raise invalid(field, "%r is not valid JSON: %s" % (path, exc)) from exc
    try:
        version = int(attrs.get("Version")) if isinstance(attrs, dict) else None
    except (TypeError, ValueError):
        version = None
    if version != 1:
        raise invalid(field, '%r is not a CAM job template (it needs "Version": 1, as CAM_ExportTemplate writes)' % path)
    if attrs.get("Machine"):
        raise invalid(field, "%r sets Machine %r; machine configurations are not supported (they are read from and "
                      "created in the FreeCAD profile): remove the Machine key" % (path, attrs["Machine"]))  # fmt: skip
    shapes = sorted(p.stem for p in (cam.bundled_assets_dir() / "Shape").glob("*.fcstd"))
    for index, tc in enumerate(attrs.get("ToolController") or []):
        shape = (tc.get("tool") or {}).get("shape") if isinstance(tc, dict) else None
        if isinstance(shape, str) and (shape[:-6] if shape.lower().endswith(".fcstd") else shape) not in shapes:
            raise invalid(field, "%r: ToolController[%d] uses tool shape %r, which is not a bundled shape (only "
                          "bundled shapes are loaded, never the user's CamAssets); use one of %s in the template, "
                          "or remove that tool controller and add it with cam.tool_controller"
                          % (path, index, shape, ", ".join(shapes)))  # fmt: skip
    return attrs


def _models(doc, refs_list):
    if not refs_list:
        raise invalid("params.models", "give at least one object to machine")
    is_candidate = cam.cam_module("Path.Main.Job").ObjectJob.isBaseCandidate
    models = []
    for index, ref in enumerate(refs_list):
        path = "params.models[%d]" % index
        obj = refs.find_object(doc, ref, path)
        if obj in models:
            raise invalid(path, "%s is given twice" % obj.Name)
        if not is_candidate(obj):
            raise invalid(path, "%s can not be a Job model: it has no shape, is inside a Body or Part container (give "
                          "the container) or is a tool bit" % obj.Name)  # fmt: skip
        models.append(obj)
    return models


def job_create(params):
    doc = refs.find_document(params.get("document"))
    models = _models(doc, params["models"])
    template = params.get("template")
    attrs = _template(template) if template else {}
    stock = params.get("stock")
    values = _check_stock(stock) if stock else None
    Job = cam.cam_module("Path.Main.Job")
    # Create and its template set the Job's PostProcessor and load the tool controllers' bit shapes.
    with cam.active(doc), cam.bundled_posts_only(), cam.bundled_shapes_only():
        job = Job.Create("Job", models, template)
    # 26.3 keeps the default post when the template's is not found, and leaves PostProcessor empty when the
    # defaultPostProcessor preference names a post outside the bundled scripts: refuse the one, report the other.
    if attrs.get("Post") and job.PostProcessor != attrs["Post"]:
        raise invalid("params.template", "%r: Post %r is not a bundled post processor (cam.post_list lists them); "
                      "remove the Post key or name a bundled post" % (template, attrs["Post"]))  # fmt: skip
    preferred = cam.cam_module("Path.Preferences").defaultPostProcessor()
    warnings = []
    if not attrs.get("Post") and preferred and job.PostProcessor != preferred:
        warnings.append("post_processor: the defaultPostProcessor preference names %r, which is not a bundled post "
                        "processor; the Job's PostProcessor is left empty. cam.post takes the post by name "
                        "(cam.post_list)" % preferred)  # fmt: skip
    if "label" in params:
        job.Label = params["label"]
    if stock:
        _replace_stock(job, _make_stock(job, stock["type"], values))
    _checked_stock("cam.job_create", job)
    if len(job.Model.Group) != len(models) or not job.Tools.Group:
        raise ToolError(EXECUTION_ERROR, "cam.job_create: the Job got %d of %d models and %d tool controllers"
                        % (len(job.Model.Group), len(models), len(job.Tools.Group)))  # fmt: skip
    return dict(job_info_of(job), **({"warnings": warnings} if warnings else {}))


def stock(params):
    doc = refs.find_document(params.get("document"))
    job = cam.find_job(doc, params.get("job"))
    spec = params["stock"]
    new = _make_stock(job, spec["type"], _check_stock(spec))
    _replace_stock(job, new)
    _checked_stock("cam.stock", job)
    return {"job": job.Name, "stock": stock_info(job)}


def setup_sheet(params):
    changes = [entry for entry in _SHEET if entry[0] in params]
    if not changes:
        raise invalid("params", "give at least one setting to change; cam.job_info shows the current values")
    doc = refs.find_document(params.get("document"))
    job = cam.find_job(doc, params.get("job"))
    sheet = job.SetupSheet
    for param, prop, kind in changes:
        value, path = params[param], "params." + param
        if kind == "speed" and value <= 0:
            raise invalid(path, "must be > 0 mm/min, got %s" % value)
        if kind == "length" and value < 0:
            raise invalid(path, "must be >= 0 mm, got %s" % value)
        if kind == "expression" and not value.strip():
            raise invalid(path, "must not be empty (the default of a new op's start depth is OpStartDepth)"
                          if param == "start_depth_expression" else "must not be empty")  # fmt: skip
        if kind == "choice" and value not in _choices(sheet, prop):
            raise invalid(path, "must be one of %s, got %r" % (", ".join(_choices(sheet, prop)), value))
    for param, prop, kind in changes:
        value = params[param]
        setattr(sheet, prop, "%r mm/min" % value if kind == "speed" else value)
    info = sheet_info(job)
    for param, _, kind in changes:
        expected = fmt.num(params[param]) if kind in ("speed", "length") else params[param]
        if info[param] != expected:
            raise ToolError(EXECUTION_ERROR, "cam.setup_sheet: %s reads back as %r" % (param, info[param]))
    return {"job": job.Name, "setup_sheet": info}


def job_info(params):
    doc = refs.find_document(params.get("document"))
    return job_info_of(cam.find_job(doc, params.get("job")))


def workplane(params):
    doc = refs.find_document(params.get("document"))
    job = cam.find_job(doc, params.get("job"))
    face = params.get("face")
    if face is not None:
        for field in ("origin", "tool_axis"):
            if field in params:
                raise invalid("params." + field, "has no effect with a face (the face sets the plane); leave it out")
        clone, sub = cam.clone_element(job, face, "params.face", ("Face",))
        if clone.Shape.getElement(sub).findPlane() is None:
            raise invalid("params.face.sub", "%s of %s is not planar; give a planar face" % (sub, face["object"]))
    origin = _vector(params["origin"], "params.origin") if "origin" in params else None
    axis = _vector(params["tool_axis"], "params.tool_axis") if "tool_axis" in params else None
    if axis is not None and axis.Length < _TOL:
        raise invalid("params.tool_axis", "must not be [0, 0, 0]")
    fixture = cam.check_fixture(params["fixture"], "params.fixture") if "fixture" in params else None
    Workplane = cam.cam_module("Path.Main.Workplane")
    label = params.get("label")
    with cam.active(doc):
        if face is not None:
            label = label or Workplane.suggestLabel(job, cam.original(job, clone), sub)
            plane = Workplane.createWorkplane(job, base=clone, sub=sub, label=label)
        elif axis is not None:
            plane = Workplane.createWorkplaneFromToolAxis(job, axis, origin, label)
        else:
            placement = App.Placement(origin, App.Rotation()) if origin is not None else None
            plane = Workplane.createWorkplane(job, label=label, placement=placement)
    if fixture:
        plane.Fixture = fixture
    doc.recompute()
    if "Invalid" in plane.State or "Error" in plane.State or plane not in job.Workplanes.Group:
        raise ToolError(EXECUTION_ERROR, "cam.workplane: %s did not attach: %s" % (plane.Name, plane.getStatusString()))
    return dict(_workplane_info(plane), job=job.Name)


_VECTOR = {"type": "array", "items": {"type": "number"}}
_STOCK = {
    "type": "object",
    "additionalProperties": False,
    "required": ["type"],
    "description": "from_base (model bounding box grown by extent_neg / extent_pos, default 1 mm each way), box "
    "(size, position of its min corner; default the model box) or cylinder (radius, height, axis X/Y/Z, position of "
    "its base centre; default around the model).",
    "properties": {
        "type": {"type": "string", "enum": list(_STOCK_FIELDS)},
        "extent_neg": dict(_VECTOR, description="from_base: [x, y, z] mm added below the model box, each >= 0."),
        "extent_pos": dict(_VECTOR, description="from_base: [x, y, z] mm added above the model box, each >= 0."),
        "size": dict(_VECTOR, description="box: [length, width, height] mm, each > 0."),
        "position": dict(_VECTOR, description="box or cylinder: [x, y, z] of the stock origin."),
        "radius": {"type": "number", "description": "cylinder: mm, > 0."},
        "height": {"type": "number", "description": "cylinder: mm, > 0."},
        "axis": {"type": "string", "enum": ["X", "Y", "Z"], "description": "cylinder axis; default Z."},
    },
}


def _schema(required, properties):
    base = {"document": DOCUMENT_PARAM}
    if "models" not in properties:
        base["job"] = cam.JOB_PARAM
    return {"type": "object", "additionalProperties": False, "required": required, "properties": dict(base, **properties)}


def _sheet_props():
    props = {}
    for param, prop, kind in _SHEET:
        if kind == "speed":
            props[param] = {"type": "number", "description": "Default %s rapid, mm/min, > 0." % param.split("_")[0]}
        elif kind == "length":
            props[param] = {"type": "number", "description": "mm, >= 0."}
        else:
            props[param] = {"type": "string", "description": "SetupSheet %s." % prop}
    props["coolant_mode"]["description"] = "Default coolant of new operations: None, Flood or Mist."
    props["collision_avoidance"]["description"] = ("Default collision avoidance of new operations: Clearance "
                                                   "Height, Retract Height, Line of Sight, Tool Diameter or Tool Shape.")  # fmt: skip
    return props


_TOOLS = (
    ("cam.job_create", job_create, True, (
        "CAM Job (Path::FeaturePython, CAM_Job): machine one or more models. The Job keeps its own clones of "
        "the models (operations use them; refs to the original model still work), a stock, a SetupSheet of "
        "defaults and the default tool controller TC: 5mm Endmill. stock picks from_base, box or cylinder; "
        "template is an absolute .json Job template (CAM_ExportTemplate) whose Post and tool shapes must be "
        "bundled. Nothing is sent to a machine. The result is the cam.job_info of the new Job, plus warnings "
        "when the defaultPostProcessor preference names a post that is not bundled (PostProcessor left empty).",
        {"models": ["Part"], "stock": {"type": "from_base", "extent_neg": [2, 2, 0], "extent_pos": [2, 2, 1]}},
    ), _schema(["models"], {
        "models": {"type": "array", "items": {"type": "string"}, "description": "Objects to machine (name or "
                   "label): solids or containers at the document root, not features inside a Body."},
        "label": {"type": "string", "description": "Job label; default Job."},
        "stock": _STOCK,
        "template": {"type": "string", "description": "Absolute path of a .json Job template (Version 1, no "
                     "Machine); its stock is replaced by stock when both are given."},
    })),
    ("cam.stock", stock, True, (
        "Replace the stock of a CAM Job with a new from_base, box or cylinder stock (the old one is removed). "
        "The result gives its size, bounding box and whether it encloses the model.",
        {"job": "Job", "stock": {"type": "box", "size": [60, 60, 12], "position": [-5, -5, -2]}},
    ), _schema(["stock"], {"stock": _STOCK})),
    ("cam.setup_sheet", setup_sheet, True, (
        "Set the CAM Job SetupSheet: defaults new operations take (rapid speeds in mm/min, safe and clearance "
        "height offsets in mm, the expressions for heights, start and final depth and step down, coolant mode, "
        "collision avoidance). Returns every SetupSheet value.",
        {"job": "Job", "horiz_rapid": 3000, "vert_rapid": 600, "safe_height_offset": 3, "coolant_mode": "Flood"},
    ), _schema([], _sheet_props())),
    ("cam.job_info", job_info, False, (
        "Read a CAM Job without changing it: models (clone and original), stock, SetupSheet, tool controllers "
        "(tool number, bit, feeds mm/min, spindle), operations (type, active, command and move counts), "
        "workplanes, fixtures and post processor.",
        {"job": "Job"},
    ), _schema([], {})),
    ("cam.workplane", workplane, True, (
        "Named CAM workplane (Part::LocalCoordinateSystem in the Job's Workplanes group) that operations can "
        "share: on a planar face of a model (attached to the Job's clone, origin at the face centre, +Z the "
        "face normal), or at origin with tool_axis as +Z, else at the Job origin. fixture names the work "
        "coordinate system (G54..G59.9, G54.1 P<n>) selected while its operations run.",
        {"job": "Job", "face": {"object": "Part", "sub": "Face6"}, "label": "Top", "fixture": "G55"},
    ), _schema([], {
        "face": {"type": "object", "additionalProperties": False, "required": ["object", "sub"],
                 "description": "{object, sub}: a planar face of a Job model; not with origin or tool_axis.",
                 "properties": {"object": {"type": "string", "description": "The model (original or clone)."},
                                "sub": {"type": "string", "description": 'Face name such as "Face6".'}}},
        "origin": dict(_VECTOR, description="[x, y, z] of the workplane origin; default [0, 0, 0]."),
        "tool_axis": dict(_VECTOR, description="[x, y, z] tool direction, the workplane +Z; default [0, 0, 1]."),
        "label": {"type": "string", "description": "Workplane label."},
        "fixture": {"type": "string", "description": "G54..G59, G59.1..G59.9 or G54.1 P<n>; default the Job's."},
    })),
)  # fmt: skip


def register(registry):
    for tool_id, func, mutating, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
