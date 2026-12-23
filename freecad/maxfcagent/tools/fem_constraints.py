# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 10 (odd/tasks/wave10-fem.md): constraints (T2, S4).

One tool per S4 family (mechanical, thermal, flow, electromagnetic) with a ``type``, as part.primitive and
assembly.create_joint group similar commands. Each constraint is made with ``ObjectsFem`` (headless, L2), on
``references`` (FreeCAD's own element kinds per type, from its task panels), and goes into the analysis.

Its parameters are ``values``: the constraint's own FreeCAD properties by name, checked against their property types
(a quantity needs its unit, of the property's dimension). Properties FreeCAD computes from the references, read-only
and hidden ones are refused. A value that FreeCAD would ignore while its switch or mode is off turns that switch on
(e.g. xDisplacement sets xFree false); giving the switch the opposite value is refused. Contact and tie take the slave
``references`` and one ``master`` element, which FEM reads as the last element of ``References``."""

import json

import FreeCAD as App

from ..errors import closest
from . import fem_common as fc
from .partdesign import _with_example
from .units import quantity as read_quantity

invalid = fc.invalid
_ANY = ("Face", "Edge", "Vertex")
_BODY = ("Solid", "Face")
_ALL = ("Solid", "Face", "Edge", "Vertex")

# type: (family, ObjectsFem factory, reference kinds (the first is taken from a bare name), references). References:
# "required", "optional" (none means the whole model, as FEM's writers read it), "none" (FreeCAD applies it to the
# whole model) or "pair" (slave references plus a master element).
TYPES = {
    "fixed": ("mechanical", "makeConstraintFixed", _ANY, "required"),
    "force": ("mechanical", "makeConstraintForce", _ANY, "required"),
    "pressure": ("mechanical", "makeConstraintPressure", ("Face",), "required"),
    "displacement": ("mechanical", "makeConstraintDisplacement", _ANY, "required"),
    "contact": ("mechanical", "makeConstraintContact", ("Face",), "pair"),
    "tie": ("mechanical", "makeConstraintTie", ("Face", "Edge"), "pair"),
    "spring": ("mechanical", "makeConstraintSpring", ("Face",), "required"),
    "bearing": ("mechanical", "makeConstraintBearing", ("Face",), "required"),
    "gear": ("mechanical", "makeConstraintGear", ("Face",), "required"),
    "pulley": ("mechanical", "makeConstraintPulley", ("Face",), "required"),
    "plane_rotation": ("mechanical", "makeConstraintPlaneRotation", ("Face",), "required"),
    "transform": ("mechanical", "makeConstraintTransform", ("Face",), "required"),
    "rigid_body": ("mechanical", "makeConstraintRigidBody", _ANY, "required"),
    "self_weight": ("mechanical", "makeConstraintSelfWeight", (), "none"),
    "centrifugal": ("mechanical", "makeConstraintCentrif", _BODY, "optional"),
    "section_print": ("mechanical", "makeConstraintSectionPrint", ("Face", "Edge"), "required"),
    "temperature": ("thermal", "makeConstraintTemperature", _ANY, "required"),
    "heat_flux": ("thermal", "makeConstraintHeatflux", ("Face",), "required"),
    "initial_temperature": ("thermal", "makeConstraintInitialTemperature", (), "none"),
    "body_heat_source": ("thermal", "makeConstraintBodyHeatSource", _BODY, "optional"),
    "flow_velocity": ("flow", "makeConstraintFlowVelocity", ("Face", "Edge", "Vertex", "Solid"), "required"),
    "initial_flow_velocity": ("flow", "makeConstraintInitialFlowVelocity", _BODY, "optional"),
    "initial_pressure": ("flow", "makeConstraintInitialPressure", _BODY, "optional"),
    "fluid_boundary": ("flow", "makeConstraintFluidBoundary", ("Face",), "required"),
    "current_density": ("electromagnetic", "makeConstraintCurrentDensity", _BODY, "required"),
    "electric_charge_density": ("electromagnetic", "makeConstraintElectricChargeDensity", _ALL, "required"),
    "electromagnetic": ("electromagnetic", "makeConstraintElectromagnetic", _ALL, "required"),
    "magnetization": ("electromagnetic", "makeConstraintMagnetization", _BODY, "optional"),
}  # fmt: skip

# One element of this surface, as FreeCAD's task panels require (FreeCAD itself accepts any face).
_SURFACE = {"bearing": "Cylinder", "gear": "Cylinder", "pulley": "Cylinder", "plane_rotation": "Plane"}
_SHAFT = ("Axis", "BasePoint", "Height", "Radius")
# Properties FreeCAD computes from the references (a value set here would be overwritten).
_COMPUTED = {"force": ("DirectionVector",), "fluid_boundary": ("DirectionVector",), "bearing": _SHAFT,
             "gear": _SHAFT + ("DirectionVector",),
             "pulley": _SHAFT + ("DirectionVector", "BeltAngle", "BeltForce1", "BeltForce2"),
             "transform": ("Axis", "BasePoint", "NameDispl", "RefDispl")}  # fmt: skip
_REQUIRED = {"centrifugal": ("RotationAxis",)}  # FEM's CalculiX writer reads RotationAxis[0]
# Link properties: the element kinds they take.
_LINK_KINDS = {"Direction": ("Edge", "Face"), "Location": ("Face", "Edge"), "RotationAxis": ("Edge",)}
# String-list properties: rows of numbers, (fewest, most) per row.
_PLURAL = {"Solid": "solids", "Face": "faces", "Edge": "edges", "Vertex": "vertices"}
_ROWS = {"AmplitudeValues": (2, 2), "ThermalContactConductance": (1, 3)}


def _implies():
    """{type: {property: ((switch, value it needs), ...)}}: what a value needs for FreeCAD to read it."""
    found = {t: {} for t in TYPES}
    for kind in ("force", "pressure", "displacement", "temperature", "heat_flux", "initial_temperature",
                 "body_heat_source", "rigid_body"):  # fmt: skip
        found[kind]["AmplitudeValues"] = (("EnableAmplitude", True),)
    # A value and its formula are exclusive: the formula switch makes FreeCAD ignore the value.
    for axis in "xyz":
        found["displacement"].update({
            axis + "Displacement": ((axis + "Free", False), ("has%sFormula" % axis.upper(), False)),
            axis + "DisplacementFormula": (("has%sFormula" % axis.upper(), True), (axis + "Free", False)),
            axis + "Rotation": (("rot%sFree" % axis, False),)})  # fmt: skip
        found["rigid_body"].update({"Force" + axis.upper(): (("TranslationalMode" + axis.upper(), "Load"),),
                                    "Moment" + axis.upper(): (("RotationalMode" + axis.upper(), "Load"),)})
        for kind in ("flow_velocity", "initial_flow_velocity"):
            name = "Velocity" + axis.upper()
            found[kind].update({name: ((name + "Unspecified", False), (name + "HasFormula", False)),
                                name + "Formula": ((name + "HasFormula", True), (name + "Unspecified", False))})
    for i in "123":
        for part in ("re", "im"):
            found["current_density"]["CurrentDensity_%s_%s" % (part, i)] = (("EnableCurrentDensity_" + i, True),
                                                                            ("Mode", "Custom"))  # fmt: skip
            found["magnetization"]["Magnetization_%s_%s" % (part, i)] = (("EnableMagnetization_" + i, True),)
            found["electromagnetic"]["AV_%s_%s" % (part, i)] = (("EnableAV_" + i, True),)
            found["electromagnetic"]["Magnetic_%s_%s" % (part, i)] = (("EnableMagnetic_" + i, True),)
    for part in ("re", "im"):
        found["current_density"]["NormalCurrentDensity_" + part] = (("Mode", "Normal"),)
        found["electromagnetic"]["AV_" + part] = (("EnableAV", True),)
    found["electromagnetic"].update({"Potential": (("PotentialEnabled", True), ("BoundaryCondition", "Dirichlet")),
                                     "CapacitanceBody": (("CapacitanceBodyEnabled", True),),
                                     "ElectricFluxDensity": (("BoundaryCondition", "Neumann"),)})  # fmt: skip
    found["electric_charge_density"].update({"InterfaceChargeDensity": (("Mode", "Interface"),),
                                             "SourceChargeDensity": (("Mode", "Source"),)})  # fmt: skip
    found["body_heat_source"].update({"DissipationRate": (("Mode", "Dissipation Rate"),),
                                      "TotalPower": (("Mode", "Total Power"),)})  # fmt: skip
    found["temperature"].update({"Temperature": (("ConstraintType", "Temperature"),),
                                 "ConcentratedHeatFlux": (("ConstraintType", "Flux"),)})  # fmt: skip
    found["heat_flux"].update({"DistributedHeatFlux": (("ConstraintType", "Flux"),),
                               "FilmCoef": (("ConstraintType", "Convection"),),
                               "Emissivity": (("ConstraintType", "Radiation"),)})  # fmt: skip
    found["initial_temperature"]["FinalTemperature"] = (("EnableFinalTemperature", True),)
    found["contact"].update({"FrictionCoefficient": (("Friction", True),), "StickSlope": (("Friction", True),),
                             "ThermalContactConductance": (("EnableThermalContact", True),)})  # fmt: skip
    for name in ("Sectors", "ConnectedSectors", "SymmetryAxis"):
        found["tie"][name] = (("CyclicSymmetry", True),)
    return found


_IMPLIES = _implies()


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _vector(value, where, what="[x, y, z]"):
    if not (isinstance(value, list) and len(value) == 3 and all(map(_number, value))):
        raise invalid(where, "must be %s numbers, got %r" % (what, value))
    return App.Vector(*value)


def _rotation(value, where):
    if not (isinstance(value, dict) and set(value) == {"axis", "angle"} and _number(value["angle"])):
        raise invalid(where, "must be {axis: [x, y, z], angle: degrees}, got %r" % (value,))
    return App.Rotation(_vector(value["axis"], where + ".axis"), value["angle"])


def _settable(obj, kind):
    """The constraint's own properties a value may set: not the base constraint's, hidden, read-only or computed."""
    return sorted(p for p in obj.PropertiesList if obj.getGroupOfProperty(p) not in ("Base", "Constraint")
                  and p != "Proxy" and not {"Hidden", "ReadOnly"} & set(obj.getPropertyStatus(p))
                  and p not in _COMPUTED.get(kind, ()))  # fmt: skip


def _element(doc, ref, where, kinds):
    """One element reference: (object, sub)."""
    found = fc.references(doc, [ref], where, kinds)
    if len(found) != 1 or len(found[0][1]) != 1:
        raise invalid(where, "give one %s {object, sub}, not %d elements" % (
            " or ".join(k.lower() for k in kinds), sum(len(s) for _, s in found)))  # fmt: skip
    return found[0][0], found[0][1][0]


def _value(doc, obj, prop, value, where):
    """``value`` converted for ``prop`` and its report."""
    kind = obj.getTypeIdOfProperty(prop)
    current = getattr(obj, prop)
    if kind == "App::PropertyEnumeration":
        options = obj.getEnumerationsOfProperty(prop)
        if value not in options:
            raise invalid(where, "must be one of %s, got %r" % (", ".join(options), value))
        return value, value
    if isinstance(current, App.Units.Quantity):
        unit = current.getUserPreferred()[2]
        if not isinstance(value, str):
            raise invalid(where, "give the quantity with its unit, e.g. \"1 %s\"" % unit)
        try:
            quantity = read_quantity(value)
        except ValueError as exc:
            raise invalid(where, "%r is not a quantity: %s" % (value, exc)) from None
        if quantity.Unit != current.Unit:
            raise invalid(where, "%r is not in units of %s" % (value, unit))
        return quantity, value
    if prop in _LINK_KINDS:
        target, sub = _element(doc, value, where, _LINK_KINDS[prop])
        link = (target, [sub]) if kind == "App::PropertyLinkSub" else [(target, (sub,))]
        return link, {"object": target.Name, "subs": [sub]}
    checks = {
        "App::PropertyBool": (lambda v: isinstance(v, bool), "true or false"),
        "App::PropertyFloat": (_number, "a number"),
        "App::PropertyInteger": (lambda v: isinstance(v, int) and not isinstance(v, bool), "an integer"),
        "App::PropertyString": (lambda v: isinstance(v, str), "text"),
        "App::PropertyBoolList": (lambda v: isinstance(v, list) and all(isinstance(b, bool) for b in v),
                                  "a list of true or false"),
    }  # fmt: skip
    if kind in checks:
        ok, need = checks[kind]
        if not ok(value):
            raise invalid(where, "must be %s, got %r" % (need, value))
        return value, value
    if kind in ("App::PropertyVector", "App::PropertyPosition"):
        return _vector(value, where), value
    if kind == "App::PropertyRotation":
        return _rotation(value, where), value
    if kind == "App::PropertyPlacement":
        if not isinstance(value, dict) or set(value) != {"position", "axis", "angle"}:
            raise invalid(where, "must be {position: [x, y, z], axis: [x, y, z], angle: degrees}, got %r" % (value,))
        rotation = _rotation({"axis": value["axis"], "angle": value["angle"]}, where)
        return App.Placement(_vector(value["position"], where + ".position"), rotation), value
    if kind == "App::PropertyStringList" and prop in _ROWS:
        low, high = _ROWS[prop]
        size = "%d" % low if low == high else "%d to %d" % (low, high)
        if not isinstance(value, list) or not value or not all(
                isinstance(row, list) and low <= len(row) <= high and all(map(_number, row)) for row in value):
            raise invalid(where, "must be a list of rows of %s numbers, got %r" % (size, value))
        return [", ".join("%r" % n for n in row) for row in value], value  # full precision, as given
    raise invalid(where, "is a %s property, which this tool does not set" % kind)


def _values(doc, obj, kind, values):
    """Set ``values`` (and the switches they need) on ``obj``; return what was set."""
    settable = _settable(obj, kind)
    for name in _REQUIRED.get(kind, ()):
        if name not in values:
            raise invalid("params.values." + name, "give %s for a %s constraint" % (name, kind))
    switches = {}
    for prop in values:
        where = "params.values." + prop
        if prop not in settable:
            if prop in _COMPUTED.get(kind, ()):
                raise invalid(where, "is computed by FreeCAD from the references; it is not set")
            if prop in obj.PropertiesList and obj.getGroupOfProperty(prop) not in ("Base", "Constraint"):
                raise invalid(where, "is read-only")
            raise invalid(where, "is not a parameter of a %s constraint; closest: %s; it takes %s" % (
                kind, ", ".join(closest(prop, settable)) or "none", ", ".join(settable)))  # fmt: skip
        for switch, needed in _IMPLIES[kind].get(prop, ()):
            given = values.get(switch, switches.get(switch, needed))
            if given != needed:
                raise invalid(where, "is ignored unless %s is %s, but %s is %s" % (switch, json.dumps(needed), switch,
                                                                                  json.dumps(given)))
            switches[switch] = needed
    found = {}
    for switch, needed in switches.items():
        setattr(obj, switch, needed)
        found[switch] = needed
    for prop, value in values.items():
        converted, found[prop] = _value(doc, obj, prop, value, "params.values." + prop)
        setattr(obj, prop, converted)
    return found


def _check_surface(kind, refs, values):
    """Bearing, gear and pulley: one cylindrical face; plane rotation: planar faces; a cylindrical transform:
    cylindrical faces, as FreeCAD's task panels pick them."""
    surface = _SURFACE.get(kind)
    if kind == "transform" and values.get("TransformType") == "Cylindrical":
        surface = "Cylinder"
    if surface is None:
        return
    elements = [(obj, sub) for obj, subs in refs for sub in subs]
    if kind in ("bearing", "gear", "pulley") and len(elements) != 1:
        raise invalid("params.references", "a %s takes one cylindrical face, got %d faces" % (kind, len(elements)))
    for obj, sub in elements:
        found = type(obj.Shape.getElement(sub).Surface).__name__
        if found != surface:
            raise invalid("params.references", "%s.%s is a %s face; a %s%s takes %s faces" % (
                obj.Name, sub, found.lower(), "cylindrical " if kind == "transform" else "",
                kind.replace("_", " "), surface.lower() if surface == "Plane" else "cylindrical"))  # fmt: skip


def _make(doc, params):
    import ObjectsFem

    kind = params["type"]
    _, factory, kinds, mode = TYPES[kind]
    refs = []
    if mode == "none":
        if "references" in params:
            raise invalid("params.references", "a %s constraint applies to the whole model; it takes no "
                          "references" % kind)  # fmt: skip
    elif "references" in params:
        if not params["references"] and mode != "optional":
            raise invalid("params.references", "give at least one %s" % " or ".join(k.lower() for k in kinds))
        refs = fc.references(doc, params["references"], "params.references", kinds)
    elif mode != "optional":
        raise invalid("params.references", "give the %s a %s constraint applies to" % (
            " or ".join(_PLURAL[k] for k in kinds), kind.replace("_", " ")))  # fmt: skip
    master = None
    if mode == "pair":
        if "master" not in params:
            raise invalid("params.master", "give the master (independent) %s of the %s" % (kinds[0].lower(),
                                                                                            kind))  # fmt: skip
        master = _element(doc, params["master"], "params.master", kinds)
        # A tie's master and slave must be separate faces; a contact may use one face as both (self contact), as
        # FEM's meshsetsgetter notes.
        if kind == "tie" and any(obj == master[0] and master[1] in subs for obj, subs in refs):
            raise invalid("params.master", "%s.%s is also a slave of the tie; give a separate master" % (
                master[0].Name, master[1]))  # fmt: skip
    elif "master" in params:
        raise invalid("params.master", "only contact and tie take a master")
    values = params.get("values", {})
    _check_surface(kind, refs, values)
    obj = getattr(ObjectsFem, factory)(doc)
    if refs or master:
        obj.References = refs + ([(master[0], (master[1],))] if master else [])
    found = _values(doc, obj, kind, values)

    def extra(obj):
        result = {"constraint_type": kind, "values": found}
        if master:
            result["master"] = {"object": master[0].Name, "subs": [master[1]]}
        return result

    return obj, extra


# --- registration --------------------------------------------------------------------------------------------------

_DOCS = {
    "mechanical": ("FEM mechanical constraint in the analysis (FEM_Constraint*): fixed, force (Force \"1000 N\", "
                   "Direction an edge or face, Reversed), pressure (Pressure \"1 MPa\", Reversed), displacement "
                   "(xDisplacement \"0.1 mm\" or xDisplacementFormula, xRotation \"1 deg\"; a value fixes its axis), "
                   "contact (slave references + master face; SurfaceBehavior, Slope, FrictionCoefficient, StickSlope), "
                   "tie (slave + a separate master; Tolerance, cyclic symmetry), spring (NormalStiffness, "
                   "TangentialStiffness \"N/mm\", ElmerStiffness), bearing, gear and pulley (one cylindrical face; "
                   "Location, Dist, AxialFree, Diameter, Force, ForceAngle, Direction, ...), plane_rotation (planar "
                   "faces), transform (TransformType Rectangular or Cylindrical, Rotation), rigid_body "
                   "(ReferenceNode [x,y,z], ForceX \"N\", MomentX \"N*m\", modes Free/Constraint/Load), self_weight "
                   "(no references; GravityAcceleration, GravityDirection), centrifugal (RotationAxis edge, "
                   "RotationFrequency \"Hz\"; no references: the whole model), section_print (Variable). "
                   "AmplitudeValues [[time, factor], ...] turn the amplitude on.",
                   {"type": "force", "references": [{"object": "Box", "sub": "Face2"}],
                    "values": {"Force": "1000 N", "Direction": {"object": "Box", "sub": "Edge1"}}}),
    "thermal": ("FEM thermal constraint in the analysis: temperature (Temperature \"300 K\", or ConcentratedHeatFlux "
                "\"W\"), heat_flux (faces; DistributedHeatFlux \"W/m^2\", FilmCoef \"W/m^2/K\" with AmbientTemp, or "
                "Emissivity; the value sets ConstraintType), initial_temperature (no references; InitialTemperature, "
                "FinalTemperature), body_heat_source (solids, none: the whole model; DissipationRate \"W/kg\" or "
                "TotalPower \"W\"). AmplitudeValues [[time, factor], ...] turn the amplitude on.",
                {"type": "temperature", "references": [{"object": "Box", "sub": "Face1"}],
                 "values": {"Temperature": "350 K"}}),
    "flow": ("FEM flow constraint in the analysis: flow_velocity (VelocityX \"m/s\" or VelocityXFormula, ...; a "
             "value makes its component specified; NormalToBoundary), initial_flow_velocity and initial_pressure "
             "(Pressure \"kPa\"; solids, none: the whole model), fluid_boundary (faces; BoundaryType "
             "inlet/wall/outlet/interface/freestream, Subtype, BoundaryValue, Direction, ThermalBoundaryType, "
             "TemperatureValue, HeatFluxValue, HTCoeffValue, Turbulence*).",
             {"type": "flow_velocity", "references": [{"object": "Box", "sub": "Face1"}],
              "values": {"VelocityX": "1 m/s"}}),
    "electromagnetic": ("FEM electromagnetic constraint in the analysis: current_density (CurrentDensity_re_1..3, "
                        "_im_ \"A/m^2\", or NormalCurrentDensity_re/_im on faces), electric_charge_density "
                        "(InterfaceChargeDensity \"C/m^2\", SourceChargeDensity \"C/m^3\", or Mode Total Interface/"
                        "Total Source with TotalCharge \"C\"), electromagnetic (FEM_ConstraintElectromagnetic, the "
                        "former electrostatic potential: Potential \"V\", PotentialConstant, FarField, "
                        "ElectricFluxDensity (Neumann), CapacitanceBody, ElectricForcecalculation, AV_*, "
                        "Magnetic_*), magnetization (Magnetization_re_1..3, _im_ \"A/m\"; solids, none: the whole "
                        "model). A value turns its Enable* switch on.",
                        {"type": "electromagnetic", "references": [{"object": "Box", "sub": "Face1"}],
                         "values": {"Potential": "10 V"}}),
}  # fmt: skip


def _schema(family):
    types = [t for t, spec in TYPES.items() if spec[0] == family]
    kinds = []
    for t in types:
        kinds.extend(k for k in TYPES[t][2] if k not in kinds)
    properties = {"name": fc.NAME_PARAM, "analysis": fc.ANALYSIS_PARAM,
                  "type": {"enum": types, "description": "The constraint type."},
                  "references": fc.ref_schema(kinds, "Where it applies; the elements each type takes are FreeCAD's."),
                  "values": {"type": "object", "description": "The constraint's FreeCAD properties by name: a "
                             "quantity with its unit (\"10 N\"), a number, true/false, an enumeration value, text, "
                             "[x, y, z], {axis, angle}, a reference {object, sub} for Direction, Location or "
                             "RotationAxis. Computed and read-only ones are refused."}}  # fmt: skip
    if family == "mechanical":
        properties["master"] = dict(properties["references"]["items"], description="contact and tie: the master "
                                    "(independent) face, {object, sub}; references are the slave.")  # fmt: skip
    return fc.schema(["type"], properties)


def register(registry):
    for family, (doc, example) in _DOCS.items():
        tool = "fem.%s_constraint" % family
        registry.register(tool, _with_example(doc, example), _schema(family), fc.run(tool, _make),
                          mutating=True)
