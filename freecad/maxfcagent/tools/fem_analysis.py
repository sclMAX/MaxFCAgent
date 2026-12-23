# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 10 (odd/tasks/wave10-fem.md): analysis, materials and element geometry (T1, S3).

FEM objects are made with ``ObjectsFem`` (headless, L2) and go into the analysis as FEM_* commands put them in the
active one. A FEM material keeps its values as a map of strings (``Material``), which the solver writers read: from a
card (wave 5's ``material.find_card``) and/or explicit values, checked against the material models' property types
(the map takes any text). A nonlinear material belongs to a solid material (its ``Nonlinear``), not to the analysis,
as FEM_MaterialMechanicalNonlinear makes it. Lengths and areas that FreeCAD clamps to 0 when negative are checked
here."""

import FreeCAD as App
import Materials

from .. import refs
from ..errors import INVALID_PARAMS, ToolError, closest
from . import fem_common as fc
from .material import find_card
from .partdesign import _with_example
from .units import quantity as read_quantity

invalid = fc.invalid
_MATERIAL_KINDS = ("solid", "fluid", "reinforced", "nonlinear")
_CARD_KEYS = ("uuid", "library", "path")
_HARDENING = ("isotropic hardening", "kinematic hardening")
_VALUE_TYPES = ("Quantity", "Float", "Integer", "String")
_SECTIONS = {"rectangle": ("Rectangular", ("width", "height")), "circle": ("Circular", ("diameter",)),
             "pipe": ("Pipe", ("diameter", "thickness"))}  # fmt: skip
_SECTION_PROPS = {"width": "RectWidth", "height": "RectHeight", "circle.diameter": "CircDiameter",
                  "pipe.diameter": "PipeDiameter", "thickness": "PipeThickness"}  # fmt: skip
# Each liquid section type of ElementFluid1D and the property group of its settings.
_LIQUID = {"PIPE MANNING": "LiquidManning", "PIPE ENLARGEMENT": "LiquidEnlargement",
           "PIPE CONTRACTION": "LiquidContraction", "PIPE INLET": "LiquidInlet", "PIPE OUTLET": "LiquidOutlet",
           "PIPE ENTRANCE": "LiquidEntrance", "PIPE DIAPHRAGM": "LiquidDiaphragm", "PIPE BEND": "LiquidBend",
           "PIPE GATE VALVE": "LiquidGateValve", "LIQUID PUMP": "LiquidPump",
           "PIPE WHITE-COLEBROOK": "LiquidColebrooke"}  # fmt: skip
_ELEMENT_KEYS = {"beam": ("section", "width", "height", "diameter", "thickness"), "rotation": ("angle",),
                 "shell": ("thickness",), "fluid": ("liquid_type", "settings")}  # fmt: skip
_ELEMENT_REFS = {"beam": ("Edge",), "rotation": ("Edge",), "shell": ("Face",), "fluid": ("Edge",)}


def _only(params, allowed, kind):
    """Refuse a parameter that ``kind`` does not take (its value would be silently ignored)."""
    for key in sorted(params):
        if key not in allowed:
            raise invalid("params." + key, "is not a parameter of %s; it takes %s" % (kind, ", ".join(allowed)))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# --- fem.analysis --------------------------------------------------------------------------------------------------


def _member(doc, analysis, ref, path):
    obj = refs.find_object(doc, ref, path)
    if obj == analysis:
        raise invalid(path, "an analysis cannot contain itself")
    if obj in analysis.Group:
        raise invalid(path, "%r is already a member of %r" % (obj.Name, analysis.Name))
    parent = obj.getParentGroup()
    if parent is not None:  # addObject would move it out silently: an object is in one group only
        raise invalid(path, "%r is in %r (%s); take it out there first (an object is in one group only)"
                      % (obj.Name, parent.Name, parent.TypeId))  # fmt: skip
    return obj


def analysis(params):
    import ObjectsFem

    doc = refs.find_document(params.get("document"))
    if "analysis" in params:
        found = fc.find_analysis(doc, params["analysis"])
        if "name" in params:
            raise invalid("params.name", "names a new analysis; it is not given with analysis")
        if not params.get("add") and not params.get("remove"):
            raise invalid("params.add", "give add or remove to change the analysis %r" % found.Name)
    else:
        found = ObjectsFem.makeAnalysis(doc, "Analysis")
        if "name" in params:
            found.Label = params["name"]
    for i, ref in enumerate(params.get("add", [])):
        fc.add_to_analysis(found, _member(doc, found, ref, "params.add[%d]" % i))
    for i, ref in enumerate(params.get("remove", [])):
        obj = refs.find_object(doc, ref, "params.remove[%d]" % i)
        if obj not in found.Group:
            raise invalid("params.remove[%d]" % i, "%r is not a member of %r" % (obj.Name, found.Name))
        found.removeObject(obj)
    doc.recompute()
    return {"name": found.Name, "label": found.Label, "type": found.TypeId, "members": [o.Name for o in found.Group]}


# --- fem.material --------------------------------------------------------------------------------------------------


def _model_properties():
    """{property name: (type, units)} of every material model."""
    found = {}
    for model in Materials.ModelManager().Models.values():
        for name, prop in model.Properties.items():
            found.setdefault(name, (prop.Type, prop.Units))
    return found


def _card(params, prefix):
    """``material.find_card`` of ``params``, its error paths under ``prefix``."""
    try:
        return find_card(params)
    except ToolError as err:
        if prefix == "params.":
            raise
        details = dict(err.details or {}, path=prefix + err.details["path"][len("params."):])
        raise ToolError(err.code, err.message.replace("params.", prefix, 1), details) from None


def _values(values, path):
    """Explicit material values checked against the models' types, as the map's strings."""
    if not values:
        raise invalid(path, "give at least one value, e.g. {\"YoungsModulus\": \"210 GPa\"}")
    types = _model_properties()
    found = {}
    for key, value in values.items():
        where = "%s.%s" % (path, key)
        if key not in types:
            raise ToolError(INVALID_PARAMS, "%s: no material model has the property %r; closest: %s"
                            % (where, key, ", ".join(closest(key, types)) or "none"),
                            {"path": where, "closest": closest(key, types)})  # fmt: skip
        kind, units = types[key]
        if kind == "Quantity":
            unit = read_quantity("1 " + units if units else "1").Unit
            if not isinstance(value, str):
                raise invalid(where, "give the quantity with its unit, e.g. \"%s\"" % ("1 " + units).strip())
            try:
                quantity = read_quantity(value)
            except ValueError as exc:
                raise invalid(where, "%r is not a quantity: %s" % (value, exc)) from None
            if quantity.Unit != unit:
                raise invalid(where, "%r is not in units of %s" % (value, units or "a ratio"))
            found[key] = value
        elif kind in ("Float", "Integer"):
            if not _number(value):
                raise invalid(where, "must be a number, got %r" % (value,))
            if kind == "Integer" and not float(value).is_integer():
                raise invalid(where, "must be a whole number, got %r" % (value,))
            found[key] = repr(int(value) if kind == "Integer" else value)
        elif kind == "String":
            if not isinstance(value, str):
                raise invalid(where, "must be text, got %r" % (value,))
            found[key] = value
        else:
            raise invalid(where, "is a %s property; fem.material takes quantities, numbers and text" % kind)
    return found


def _material_map(params, prefix, default_name):
    """(the material map, the card's UUID or "") from a card and/or explicit values."""
    has_card = any(k in params for k in _CARD_KEYS)
    if not has_card and "values" not in params:
        raise invalid(prefix + "uuid", "give a material card (uuid, or library and path; find them with "
                      "material.list) or values")  # fmt: skip
    card = _card(params, prefix) if has_card else None
    values = _values(params["values"], prefix + "values") if "values" in params else {}
    found = dict(card.Properties) if card is not None else {"Name": default_name}
    found.update(values)
    return found, card.UUID if card is not None and not values else ""


def _summary(values, uuid):
    types = _model_properties()
    return {"name": values.get("Name", ""), "uuid": uuid or None,
            "values": {k: v for k, v in sorted(values.items()) if types.get(k, ("",))[0] in _VALUE_TYPES}}


def _material(doc, params):
    import ObjectsFem

    kind = params["kind"]
    material, uuid = _material_map(params, "params.", params.get("name", "Material"))
    if kind == "reinforced":
        if "reinforcement" not in params:
            raise invalid("params.reinforcement", "give the reinforcement's card or values")
        reinforcement, reinforcement_uuid = _material_map(params["reinforcement"], "params.reinforcement.",
                                                          "Reinforcement")  # fmt: skip
        obj = ObjectsFem.makeMaterialReinforced(doc, "MaterialReinforced")
        obj.Reinforcement, obj.ReinforcementUUID = reinforcement, reinforcement_uuid
    elif kind == "fluid":
        obj = ObjectsFem.makeMaterialFluid(doc, "MaterialFluid")
    else:
        obj = ObjectsFem.makeMaterialSolid(doc, "MaterialSolid")
    obj.Material, obj.UUID = material, uuid
    if "references" in params:
        obj.References = fc.references(doc, params["references"], "params.references", ("Solid", "Face", "Edge"))

    def extra(obj):
        found = {"category": obj.Category, "material": _summary(obj.Material, obj.UUID)}
        if kind == "reinforced":
            found["reinforcement"] = _summary(obj.Reinforcement, obj.ReinforcementUUID)
        return found

    return obj, extra


def _yield_points(params):
    points = params.get("yield_points")
    if not points:
        raise invalid("params.yield_points", "give at least one [stress MPa, plastic strain] point")
    found, last = [], None
    for i, point in enumerate(points):
        where = "params.yield_points[%d]" % i
        if len(point) != 2:
            raise invalid(where, "give [stress MPa, plastic strain], got %r" % (point,))
        stress, strain = point
        if stress <= 0 or strain < 0:
            raise invalid(where, "the stress must be > 0 and the plastic strain >= 0, got %r" % (point,))
        if last is not None and strain <= last:
            raise invalid(where, "the plastic strains must increase, got %s after %s" % (strain, last))
        last = strain
        found.append("%r, %r" % (stress, strain))  # full precision: the strains checked are the strains stored
    return found


def _nonlinear(params):
    import ObjectsFem

    doc = refs.find_document(params.get("document"))
    if "base" not in params:
        raise invalid("params.base", "give the solid FEM material (fem.material kind solid) it makes nonlinear")
    base = refs.find_object(doc, params["base"], "params.base")
    if not base.isDerivedFrom("App::MaterialObjectPython") or getattr(base, "Category", None) != "Solid":
        raise invalid("params.base", "%r (%s) is not a solid FEM material" % (base.Name, fc.fem_type(base)))
    if base.Nonlinear is not None:
        raise invalid("params.base", "%r already has the nonlinear material %r" % (base.Name, base.Nonlinear.Name))
    points = _yield_points(params)
    obj = ObjectsFem.makeMaterialMechanicalNonlinear(doc, base, "MaterialMechanicalNonlinear")
    obj.MaterialModelNonlinearity = params.get("model", _HARDENING[0])
    obj.YieldPoints = points
    if "name" in params:
        obj.Label = params["name"]
    doc.recompute()
    return dict(fc.report(obj), base=base.Name, model=obj.MaterialModelNonlinearity, yield_points=list(points))


_MATERIAL_KEYS = {"solid": ("uuid", "library", "path", "values", "references", "analysis"),
                  "nonlinear": ("base", "model", "yield_points")}  # fmt: skip
_MATERIAL_KEYS["fluid"] = _MATERIAL_KEYS["solid"]
_MATERIAL_KEYS["reinforced"] = _MATERIAL_KEYS["solid"] + ("reinforcement",)
_made_material = fc.run("fem.material", _material)


def material(params):
    kind = params["kind"]
    _only(params, ("document", "kind", "name") + _MATERIAL_KEYS[kind], "kind " + kind)
    return _nonlinear(params) if kind == "nonlinear" else _made_material(params)


# --- fem.vacuum_permittivity ---------------------------------------------------------------------------------------


def _vacuum(doc, params):
    import ObjectsFem

    from femtools import constants

    value = "%r F/m" % float(fc.positive(params, "value")) if "value" in params else constants.vacuum_permittivity()
    obj = ObjectsFem.makeConstantVacuumPermittivity(doc, "ConstantVacuumPermittivity")
    # An expression, as FreeCAD sets it (the property cannot hold so small a value), but with its unit: FreeCAD's
    # own default has none, so it is read in internal units and the Elmer writer gets 8.85e-3 F/m (T1 probe).
    obj.setExpression("VacuumPermittivity", value)
    return obj, lambda obj: {"value": float(obj.VacuumPermittivity.getValueAs("F/m"))}


# --- fem.element_geometry ------------------------------------------------------------------------------------------


def _required(params, key, what):
    if key not in params:
        raise invalid("params." + key, "give %s" % what)
    return fc.positive(params, key)


def _beam(obj, params):
    if "section" not in params:
        raise invalid("params.section", "give the beam section: %s" % ", ".join(_SECTIONS))
    section = params["section"]
    section_type, keys = _SECTIONS[section]
    _only({k: v for k, v in params.items() if k in _ELEMENT_KEYS["beam"][1:]}, keys, "section " + section)
    sizes = {key: _required(params, key, "the %s's %s, mm > 0" % (section, key)) for key in keys}
    if section == "pipe" and sizes["thickness"] >= sizes["diameter"] / 2:
        raise invalid("params.thickness", "must be less than half the diameter (%s mm), got %s"
                      % (sizes["diameter"], sizes["thickness"]))  # fmt: skip
    obj.SectionType = section_type
    for key, value in sizes.items():
        setattr(obj, _SECTION_PROPS.get("%s.%s" % (section, key), _SECTION_PROPS.get(key)), value)
    return lambda obj: dict({"section": section}, **sizes)


def _fluid_value(obj, prop, value, where):
    kind = obj.getTypeIdOfProperty(prop)
    if kind in ("App::PropertyArea", "App::PropertyLength"):
        ok = _number(value) and value > 0
        need = "a number > 0 (%s)" % ("mm²" if kind.endswith("Area") else "mm")
    elif kind == "App::PropertyFloat":
        ok, need = _number(value), "a number"
    elif kind == "App::PropertyBool":
        ok, need = isinstance(value, bool), "true or false"
    else:  # App::PropertyFloatList
        ok, need = isinstance(value, list) and all(map(_number, value)), "a list of numbers"
    if not ok:
        raise invalid(where, "must be %s, got %r" % (need, value))
    setattr(obj, prop, value)


def _fluid(obj, params):
    liquid = params.get("liquid_type", "PIPE INLET")
    obj.LiquidSectionType = liquid
    group = _LIQUID[liquid]
    names = [p for p in obj.PropertiesList if obj.getGroupOfProperty(p) == group]
    for key, value in params.get("settings", {}).items():
        where = "params.settings." + key
        if key not in names:
            owner = obj.getGroupOfProperty(key) if key in obj.PropertiesList else None
            other = next((t for t, g in _LIQUID.items() if g == owner), None)
            raise invalid(where, "%s; the settings of %s are %s" % ("is a setting of " + other if other else
                          "is not a setting", liquid, ", ".join(names)))  # fmt: skip
        _fluid_value(obj, key, value, where)

    def extra(obj):
        values = {n: getattr(obj, n) for n in names}
        return {"liquid_type": liquid, "settings": {n: getattr(v, "Value", v) if not isinstance(v, (list, tuple))
                                                    else list(v) for n, v in values.items()}}  # fmt: skip

    return extra


def _element_geometry(doc, params):
    import ObjectsFem

    kind = params["kind"]
    _only(params, ("document", "kind", "name", "analysis", "references") + _ELEMENT_KEYS[kind], "kind " + kind)
    if kind == "beam":
        obj = ObjectsFem.makeElementGeometry1D(doc, name="ElementGeometry1D")
        extra = _beam(obj, params)
    elif kind == "rotation":
        if "angle" not in params:
            raise invalid("params.angle", "give the rotation of the beam section about its axis, degrees")
        obj = ObjectsFem.makeElementRotation1D(doc, "ElementRotation1D")
        obj.Rotation = params["angle"]
        extra = lambda obj: {"angle": params["angle"]}  # noqa: E731
    elif kind == "shell":
        thickness = _required(params, "thickness", "the shell thickness, mm > 0")
        obj = ObjectsFem.makeElementGeometry2D(doc, thickness, "ElementGeometry2D")
        extra = lambda obj: {"thickness": thickness}  # noqa: E731
    else:
        obj = ObjectsFem.makeElementFluid1D(doc, "ElementFluid1D")
        extra = _fluid(obj, params)
    if "references" in params:
        obj.References = fc.references(doc, params["references"], "params.references", _ELEMENT_REFS[kind])
    return obj, extra


# --- registration --------------------------------------------------------------------------------------------------

_POSITIVE = {"type": "number", "description": "mm > 0."}
_CARD = {"uuid": {"type": "string", "description": "Material card UUID (material.list)."},
         "library": {"type": "string", "description": "Card library, with path; e.g. System."},
         "path": {"type": "string", "description": "Card path in its library, e.g. "
                  "Standard/Metal/Steel/CalculiX-Steel.FCMat."},
         "values": {"type": "object", "description": "Material model properties, overriding the card's: a quantity "
                    "with its unit (\"210 GPa\"), a number (PoissonRatio) or text. E.g. YoungsModulus, PoissonRatio, "
                    "Density, ThermalConductivity, ThermalExpansionCoefficient, SpecificHeat, KinematicViscosity, "
                    "RelativePermittivity."}}  # fmt: skip

_TOOLS = (
    ("fem.analysis", analysis,
     ("FEM analysis container (FEM_Analysis): create one, or give analysis to change it; add and remove members "
      "(materials, constraints, meshes, solvers, element geometry, ...). An object in another analysis or group is "
      "refused.", {"name": "Static", "add": ["MaterialSolid"]}),
     fc.schema([], {"name": fc.NAME_PARAM, "analysis": {"type": "string", "description": "Name or label of an "
                    "existing analysis to change; default: create a new one."},
                    "add": {"type": "array", "items": {"type": "string"}, "description": "Names or labels to add."},
                    "remove": {"type": "array", "items": {"type": "string"}, "description": "Names or labels to "
                               "take out."}})),  # fmt: skip
    ("fem.material", material,
     ("FEM material (FEM_MaterialSolid, Fluid, Reinforced, MechanicalNonlinear) in the analysis: solid or fluid from "
      "a material card and/or values, on the whole model (no references) or on references; reinforced: the matrix "
      "plus reinforcement (a card or values); nonlinear: yield points added to the solid material base.",
      {"kind": "solid", "library": "System", "path": "Standard/Metal/Steel/CalculiX-Steel.FCMat",
       "references": ["Box"]}),
     fc.schema(["kind"], dict(_CARD, name=fc.NAME_PARAM, analysis=fc.ANALYSIS_PARAM,
               kind={"enum": list(_MATERIAL_KINDS), "description": "solid, fluid, reinforced (concrete) or nonlinear "
                     "(of a solid material)."},
               references=fc.ref_schema(("Solid", "Face", "Edge"), "Where it applies (solids, shell faces or beam "
                                        "edges); default: the whole model."),
               reinforcement={"type": "object", "additionalProperties": False, "properties": _CARD,
                              "description": "reinforced: the reinforcement's card or values."},
               base={"type": "string", "description": "nonlinear: the solid FEM material it makes nonlinear."},
               model={"enum": list(_HARDENING), "description": "nonlinear: default isotropic hardening."},
               yield_points={"type": "array", "items": {"type": "array", "items": {"type": "number"}},
                             "description": "nonlinear: [stress MPa > 0, plastic strain >= 0] points, strains "
                                            "increasing; e.g. [[240, 0], [270, 0.025]]."}))),  # fmt: skip
    ("fem.vacuum_permittivity", fc.run("fem.vacuum_permittivity", _vacuum),
     ("FEM constant vacuum permittivity (FEM_ConstantVacuumPermittivity) in the analysis: overrides the default "
      "8.854e-12 F/m for electrostatic solvers.", {"value": 8.854e-12}),
     fc.schema([], {"name": fc.NAME_PARAM, "analysis": fc.ANALYSIS_PARAM, "value": {"type": "number",
                    "description": "F/m > 0; default the physical constant."}})),  # fmt: skip
    ("fem.element_geometry", fc.run("fem.element_geometry", _element_geometry),
     ("FEM element geometry in the analysis: beam section (rectangle width x height, circle or pipe diameter and "
      "thickness), beam rotation 1D (angle), shell thickness 2D, or fluid section 1D (liquid_type and its settings, "
      "FreeCAD's property names, e.g. ManningArea).",
      {"kind": "beam", "section": "rectangle", "width": 10, "height": 20, "references": ["Line"]}),
     fc.schema(["kind"], {"name": fc.NAME_PARAM, "analysis": fc.ANALYSIS_PARAM,
                          "kind": {"enum": list(_ELEMENT_KEYS), "description": "beam (1D section), rotation (1D), "
                                   "shell (2D thickness) or fluid (1D section)."},
                          "references": fc.ref_schema(("Edge", "Face"), "Beam or fluid edges, shell faces; "
                                                      "default: the whole model."),
                          "section": {"enum": list(_SECTIONS), "description": "beam section."},
                          "width": _POSITIVE, "height": _POSITIVE,
                          "diameter": dict(_POSITIVE, description="circle or pipe outer diameter, mm > 0."),
                          "thickness": dict(_POSITIVE, description="pipe wall (less than half the diameter) or "
                                            "shell thickness, mm > 0."),
                          "angle": {"type": "number", "description": "rotation: degrees."},
                          "liquid_type": {"enum": list(_LIQUID), "description": "fluid: default PIPE INLET."},
                          "settings": {"type": "object", "description": "fluid: the liquid type's properties, e.g. "
                                       "ManningArea (mm²), ManningRadius (mm), ManningCoefficient; PumpFlowRate and "
                                       "PumpHeadLoss lists; InletPressureActive true/false."}})),  # fmt: skip
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=True)
