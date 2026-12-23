# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.boolean, move_tip, move_feature, duplicate, gear and sprocket: operations on whole bodies and their
feature order, and the two profile generators of PartDesign (wave 1, T7b)."""

import FreeCAD as App

from .. import refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from . import limits
from .document import DOCUMENT_PARAM
from .partdesign import _checked_solid, _with_example
from .partdesign_primitives import INPUT as _PRIMITIVE_INPUT
from .partdesign_primitives import _offset, _vector
from .sketch import _support

_OPERATIONS = {"fuse": "Fuse", "cut": "Cut", "common": "Common"}
# Tool names -> InvoluteGear properties of FreeCAD 26.3; unset ones keep FreeCAD's defaults.
_GEAR_PROPERTIES = {
    "pressure_angle": "PressureAngle",
    "high_precision": "HighPrecision",
    "addendum": "AddendumCoefficient",
    "dedendum": "DedendumCoefficient",
    "root_fillet": "RootFilletCoefficient",
    "profile_shift": "ProfileShiftCoefficient",
}
# FreeCAD 26.3's chain table (SprocketFeature.Sprocket.SprocketReferenceRollerTable), copied so the registry does
# not import SprocketFeature: name -> (pitch, roller diameter, thickness) in inches. A test checks it against FreeCAD's.
CHAINS = {
    "ANSI 25": (0.250, 0.130, 0.110),
    "ANSI 35": (0.375, 0.200, 0.168),
    "ANSI 41": (0.500, 0.306, 0.227),
    "ANSI 40": (0.500, 0.312, 0.284),
    "ANSI 50": (0.625, 0.400, 0.343),
    "ANSI 60": (0.750, 0.469, 0.459),
    "ANSI 80": (1.000, 0.625, 0.575),
    "ANSI 100": (1.250, 0.750, 0.692),
    "ANSI 120": (1.500, 0.875, 0.924),
    "ANSI 140": (1.750, 1.000, 0.924),
    "ANSI 160": (2.000, 1.125, 1.156),
    "ANSI 180": (2.250, 1.460, 1.301),
    "ANSI 200": (2.500, 1.562, 1.389),
    "ANSI 240": (3.000, 1.875, 1.738),
    "Bicycle with Derailleur": (0.500, 0.3125, 0.11),
    "Bicycle without Derailleur": (0.500, 0.3125, 0.084),
    "ISO 606 06B": (0.375, 6.35 / 25.4, 5.2 / 25.4),
    "ISO 606 08B": (0.500, 8.51 / 25.4, 7.0 / 25.4),
    "ISO 606 10B": (0.625, 10.16 / 25.4, 9.1 / 25.4),
    "ISO 606 12B": (0.750, 12.07 / 25.4, 11.1 / 25.4),
    "ISO 606 16B": (1.000, 15.88 / 25.4, 16.2 / 25.4),
    "ISO 606 20B": (1.250, 19.05 / 25.4, 18.5 / 25.4),
    "ISO 606 24B": (1.500, 25.4 / 25.4, 24.1 / 25.4),
    "Motorcycle 420": (0.500, 7.77 / 25.4, 0.227),
    "Motorcycle 425": (0.500, 0.3125, 0.284),
    "Motorcycle 428": (0.500, 0.335, 0.284),
    "Motorcycle 520": (0.625, 0.400, 0.227),
    "Motorcycle 525": (0.625, 0.400, 0.284),
    "Motorcycle 530": (0.625, 0.400, 0.343),
    "Motorcycle 630": (0.750, 0.400, 0.343),
}
_INCH = 25.4
_MIN_TEETH = 3  # the minimum of FreeCAD's gear and sprocket dialogs; 2 gives an invalid sprocket, 1 fails


def _invalid(path, message, options=None):
    details = {"path": path}
    if options is not None:
        details["options"] = options
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), details)


def _is_solid(obj):
    """A feature that can be a body's tip: not a sketch, datum or binder, nor a step of a MultiTransform."""
    return obj.isDerivedFrom("PartDesign::Feature") and not any(
        o.isDerivedFrom("PartDesign::MultiTransform") for o in obj.InList
    )


def _last_solid(owner):
    solids = [o for o in owner.Group if _is_solid(o)]
    return solids[-1] if solids else None


def _members(doc, params, field):
    """The objects named in params[field], all members of one body, in that body's order; the body; and each
    object's path in the caller's list (its first mention)."""
    if not params[field]:
        raise _invalid("params." + field, "give at least one feature")
    objects = []
    paths = {}
    owner = None
    for i, ref in enumerate(params[field]):
        path = "params.%s[%d]" % (field, i)
        obj = refs.find_object(doc, ref, path)
        parent = refs.body_of(obj, path)
        if obj == parent or obj not in parent.Group:
            raise _invalid(path, "%s is not a feature inside a body" % obj.Name)
        if owner is None:
            owner = parent
        elif parent != owner:
            raise _invalid(path, "%s is in body %s, not in %s; give features of one body" % (obj.Name, parent.Name, owner.Name))
        if obj not in objects:
            objects.append(obj)
            paths[obj.Name] = path
    order = [o.Name for o in owner.Group]
    return sorted(objects, key=lambda o: order.index(o.Name)), owner, paths


def boolean(params):
    doc = refs.find_document(params.get("document"))
    owner = refs.find_object(doc, params["body"], "params.body", refs.BODY, "body")
    if not params["bodies"]:
        raise _invalid("params.bodies", "give at least one body")
    tools = []
    for i, ref in enumerate(params["bodies"]):
        path = "params.bodies[%d]" % i
        obj = refs.find_object(doc, ref, path)
        if obj == owner or obj in owner.Group or owner in obj.OutListRecursive:
            # FreeCAD 26.3 accepts this and leaves a cyclic dependency that never recomputes.
            raise _invalid(path, "%s is body %s itself, one of its features or depends on it; give another body"
                           % (obj.Name, owner.Name))  # fmt: skip
        if not obj.isDerivedFrom(refs.BODY):
            raise _invalid(path, "%s is not a body; give a PartDesign Body" % obj.Name)
        # FreeCAD 26.3 takes the body from an App::Part or group, and lets two Booleans share it, without a word.
        # A body in the receiving body's own App::Part stays there (L35 spike), so that holder is allowed.
        part = owner.getParentGeoFeatureGroup()
        holder = obj.getParentGroup() or obj.getParentGeoFeatureGroup()
        if holder is not None and holder == part:
            holder = None
        holder = holder or next((o for o in obj.InList if o.isDerivedFrom("PartDesign::Boolean")), None)
        if holder is not None:
            where = "the document root" if part is None else "the document root or in %s's App::Part" % owner.Name
            raise _invalid(path, "%s already belongs to %s, which a Boolean would take it from; give a body at %s, "
                           "or a partdesign.clone of it" % (obj.Name, holder.Name, where))  # fmt: skip
        if obj.Shape.isNull() or not obj.Shape.Solids:
            raise ToolError(BAD_REFERENCE, "%s: %s has no solid; give a body with a solid" % (path, obj.Name),
                            {"path": path})  # fmt: skip
        tools.append(obj)
    operation = params.get("operation", "fuse")
    feature = owner.newObject("PartDesign::Boolean", "Boolean")
    feature.addObjects(tools)
    feature.Type = _OPERATIONS[operation]
    _checked_solid(
        "partdesign.boolean",
        feature,
        "The body needs a solid before the boolean, and the bodies must overlap it for common, or leave material for cut.",
    )
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name, "operation": operation}


def move_tip(params):
    doc = refs.find_document(params.get("document"))
    feature = refs.find_object(doc, params["feature"], "params.feature")
    owner = refs.body_of(feature, "params.feature")
    if not _is_solid(feature) or feature not in owner.Group:
        options = [o.Name for o in owner.Group if _is_solid(o)]
        raise _invalid("params.feature", "%s is not a solid feature of body %s; give one of: %s"
                       % (feature.Name, owner.Name, ", ".join(options) or "none"), options)  # fmt: skip
    previous = owner.Tip
    owner.Tip = feature
    # What PartDesign_MoveTip shows; the old tip is hidden as Body.addObject does.
    if previous is not None and previous != feature:
        previous.Visibility = False
    feature.Visibility = True
    _checked_solid("partdesign.move_tip", feature, "Pick a feature whose result is a valid solid.")
    return {"body": owner.Name, "tip": feature.Name, "previous_tip": previous.Name if previous else None}


def _order_violations(owner):
    """(object, dependency) name pairs where an object of the body comes before something of it that it uses."""
    names = [o.Name for o in owner.Group]
    pairs = set()
    for i, obj in enumerate(owner.Group):
        for dep in obj.OutList:
            if dep.Name in names[i + 1 :]:
                pairs.add((obj.Name, dep.Name))
    return pairs


def _check_split(source, moved, paths):
    """No object left in ``source`` may use a moved one, and no moved one may use what stays behind."""
    staying = [o for o in source.Group]
    for obj in staying:
        for dep in obj.OutList:
            if dep in moved:
                raise _invalid(paths[dep.Name], "%s stays in body %s and uses %s; move %s too"
                               % (obj.Name, source.Name, dep.Name, obj.Name), [obj.Name])  # fmt: skip
    for obj in moved:
        for dep in obj.OutList:
            if dep in staying:
                raise _invalid(paths[obj.Name], "%s uses %s, which stays in body %s; move %s too"
                               % (obj.Name, dep.Name, source.Name, dep.Name), [dep.Name])  # fmt: skip


def _anchor(doc, owner, ref, moved):
    """The object to place the moved ones after; None is the start of the body (its origin)."""
    if ref in ("Origin", owner.Origin.Name):
        return None
    anchor = refs.find_object(doc, ref, "params.after")
    if anchor not in owner.Group:
        options = ["Origin"] + [o.Name for o in owner.Group if o not in moved]
        raise _invalid("params.after", "%s is not in body %s; give one of: %s" % (anchor.Name, owner.Name, ", ".join(options)),
                       options)  # fmt: skip
    if anchor in moved:
        raise _invalid("params.after", "%s is one of the moved features; place them after another one" % anchor.Name)
    return anchor


def move_feature(params):
    doc = refs.find_document(params.get("document"))
    if "body" not in params and "after" not in params:
        raise _invalid("params", "give body (move to another body), after (reorder), or both")
    moved, source, paths = _members(doc, params, "features")
    target = source
    if "body" in params:
        target = refs.find_object(doc, params["body"], "params.body", refs.BODY, "body")
        if target == source:
            raise _invalid("params.body", "the features are already in %s; leave body out to reorder" % source.Name)
        # What PartDesign_MoveFeature does: the sketches and other non-solid objects they use go along.
        for obj in list(moved):
            for dep in obj.OutList:
                if dep in source.Group and not _is_solid(dep) and dep not in moved:
                    moved.append(dep)
                    paths[dep.Name] = paths[obj.Name]
        order = [o.Name for o in source.Group]
        moved.sort(key=lambda o: order.index(o.Name))
        # Body.removeObject and addObject relink BaseFeature, Tip and origin references (removeObjects does not).
        for obj in moved:
            source.removeObject(obj)
        for obj in moved:
            target.addObject(obj)
        _check_split(source, moved, paths)
    if "after" in params:
        anchor = _anchor(doc, target, params["after"], moved)
        before = _order_violations(target)
        tip, was_last = target.Tip, target.Tip is not None and target.Tip == _last_solid(target)
        previous = anchor
        for obj in moved:
            target.removeObject(obj)
            target.insertObject(obj, previous, True)
            previous = obj
        # A body that showed its last feature still does; a tip set further back stays where it was.
        target.Tip = _last_solid(target) if was_last else tip
        for obj, dep in sorted(_order_violations(target) - before):
            path = paths.get(obj, paths.get(dep))
            raise _invalid(path, "%s would come before %s, which it uses; place it after %s, or move both"
                           % (obj, dep, dep), [dep])  # fmt: skip
    hint = "The moved features give no valid solid in their new place; move them elsewhere or move the features they build on too."
    for owner in (target,) if target == source else (target, source):
        if owner.Tip is not None:
            _checked_solid("partdesign.move_feature", owner.Tip, hint)
    return {"body": target.Name, "moved": [o.Name for o in moved], "tip": target.Tip.Name if target.Tip else None}


def _shift(obj, vector):
    """Move ``obj`` by ``vector`` in global axes: through its attachment offset if attached, else its placement."""
    if getattr(obj, "MapMode", "Deactivated") == "Deactivated":
        obj.Placement = App.Placement(obj.Placement.Base + vector, obj.Placement.Rotation)
        return
    offset = obj.AttachmentOffset
    # Placement = attachment * offset, so a global shift v is attachment.Rotation⁻¹·v added to the offset.
    attached = obj.Placement.Rotation.multiply(offset.Rotation.inverted())
    obj.AttachmentOffset = App.Placement(offset.Base + attached.inverted().multVec(vector), offset.Rotation)


def duplicate(params):
    doc = refs.find_document(params.get("document"))
    originals, owner, _ = _members(doc, params, "features")
    vector = _vector(params["offset"], "params.offset") if "offset" in params else None
    # What PartDesign_DuplicateSelection does: copy the objects (links among them go to the copies), add to the body.
    copies = list(doc.copyObject(originals, False))
    for copy in copies:
        owner.addObject(copy)
    if vector is not None:
        movable = [c for c in copies if hasattr(c, "AttachmentOffset")]  # sketches, datums and primitives
        # A copy attached to another copy follows it.
        movable = [c for c in movable if not any(s[0] in copies for s in getattr(c, "AttachmentSupport", []))]
        # Any other copy moves only through a copy it uses (a pad's sketch, a pattern's original), in body order;
        # the solid it builds on (BaseFeature) does not place it.
        moving = set(movable)
        for original, copy in zip(originals, copies):
            uses = [dep for dep in copy.OutList if dep != getattr(copy, "BaseFeature", None)]
            if copy in moving or any(dep in moving for dep in uses):
                moving.add(copy)
                continue
            source = getattr(original, "Profile", None)
            fix = "include %s in features" % source[0].Name if source else "include what places it in features"
            raise _invalid("params.offset", "the copy of %s cannot be moved, because what places it is not copied; %s, "
                           "or leave offset out" % (original.Name, fix))  # fmt: skip
        for copy in movable:
            _shift(copy, vector)
    if any(_is_solid(c) for c in copies):
        _checked_solid("partdesign.duplicate", owner.Tip, "Move the copies with offset so they meet the solid.")
    return {
        "body": owner.Name,
        "copies": {o.Name: c.Name for o, c in zip(originals, copies)},
        "tip": owner.Tip.Name if owner.Tip else None,
    }


def _profile(tool, doc, params, type_name, setup):
    """A Part2DObjectPython profile of ``setup`` attached like a primitive; returns (body, profile, outer diameter)."""
    if params["teeth"] < _MIN_TEETH:
        raise _invalid("params.teeth", "must be >= %d, got %s" % (_MIN_TEETH, params["teeth"]))
    offset = _offset(params)
    where = dict(params)
    if "plane" not in where and "face" not in where:
        where["plane"] = "XY"
    owner, support, sub = _support(doc, where)
    profile = owner.newObject("Part::Part2DObjectPython", type_name)
    setup(profile)
    profile.AttachmentSupport = [(support, [sub])]
    profile.MapMode = "FlatFace"
    profile.AttachmentOffset = offset
    profile.recompute()
    if "Invalid" in profile.State or profile.Shape.isNull():
        status = profile.getStatusString()
        raise ToolError(EXECUTION_ERROR, "%s: the tooth profile fails: %s. Check the sizes." % (tool, status),
                        {"status": status})  # fmt: skip
    center = profile.Placement.Base
    outer = 2 * max((p - center).Length for e in profile.Shape.Edges for p in e.discretize(16))
    return owner, profile, outer


def _extrude(owner, kind, profile, length, reversed_=False):
    feature = owner.newObject("PartDesign::" + kind, kind)
    feature.Profile = profile
    feature.Type = "Length"
    feature.Length = length
    feature.Reversed = reversed_
    return feature


def gear(params):
    import InvoluteGearFeature  # here, so a FreeCAD without it loses only this tool

    doc = refs.find_document(params.get("document"))
    internal = params.get("internal", False)
    if internal and "rim_diameter" not in params:
        raise _invalid("params.rim_diameter", "is required with internal: the teeth are cut into a ring of this diameter")
    if not internal and "rim_diameter" in params:
        raise _invalid("params.rim_diameter", "is only for an internal gear; leave it out or set internal")
    if internal:
        limits.within("params.teeth", params["teeth"], limits.RING_TEETH, "teeth of an internal gear", "give fewer "
                      "teeth, or model a sector and repeat it with partdesign.polar_pattern")  # fmt: skip

    def setup(obj):
        InvoluteGearFeature._InvoluteGear(obj)
        if App.GuiUp:
            InvoluteGearFeature._ViewProviderInvoluteGear(obj.ViewObject)  # the GUI's edit dialog
        obj.NumberOfTeeth = params["teeth"]
        obj.Modules = params["module"]
        obj.ExternalGear = not internal
        for field, prop in _GEAR_PROPERTIES.items():
            if field in params:
                setattr(obj, prop, params[field])

    owner, profile, outer = _profile("partdesign.gear", doc, params, "InvoluteGear", setup)
    result = {"gear": profile.Name, "body": owner.Name, "outer_diameter": outer}
    hint = "Check the module and the coefficients; a large profile shift or addendum makes teeth cross."
    if internal:
        if params["rim_diameter"] <= outer:
            raise _invalid("params.rim_diameter", "must be larger than the tooth spaces, which reach a diameter of %.3f mm"
                           % outer)  # fmt: skip
        rim = owner.newObject("PartDesign::AdditiveCylinder", "Cylinder")
        rim.Radius = params["rim_diameter"] / 2
        rim.Height = params["height"]
        rim.AttachmentSupport = profile.AttachmentSupport
        rim.MapMode = "FlatFace"
        rim.AttachmentOffset = profile.AttachmentOffset
        _checked_solid("partdesign.gear", rim, hint)
        # A pocket cuts against the plane's normal; reversed, it cuts the rim, which grows along it.
        feature = _extrude(owner, "Pocket", profile, params["height"], reversed_=True)
        result["rim"] = rim.Name
    else:
        feature = _extrude(owner, "Pad", profile, params["height"])
    _checked_solid("partdesign.gear", feature, hint)
    profile.Visibility = False
    result.update(name=feature.Name, label=feature.Label)
    return result


def _sprocket_proxy(obj, SprocketFeature):
    """SprocketFeature.Sprocket's set-up without its __init__, which loads a .ui file through FreeCADGui."""
    proxy = SprocketFeature.Sprocket.__new__(SprocketFeature.Sprocket)
    proxy.Type = "Sprocket"
    proxy._ensure_properties(obj, is_restore=False)
    obj.addProperty("App::PropertyEnumeration", "SprocketReference", "Sprocket", "Sprocket Reference", locked=True)
    obj.SprocketReference = list(CHAINS)
    obj.Proxy = proxy
    if App.GuiUp:
        SprocketFeature.ViewProviderSprocket(obj.ViewObject)  # the GUI's edit dialog


def sprocket(params):
    import SprocketFeature  # here, so a FreeCAD without it loses only this tool

    doc = refs.find_document(params.get("document"))
    sizes = {}
    chain = params.get("chain")
    if chain is not None:
        if chain not in CHAINS:
            raise _invalid("params.chain", "unknown chain size %r; options: %s" % (chain, ", ".join(CHAINS)), list(CHAINS))
        sizes = {f: v * _INCH for f, v in zip(("pitch", "roller_diameter", "thickness"), CHAINS[chain])}
    for field in ("pitch", "roller_diameter", "thickness"):
        if field in params:
            sizes[field] = params[field]
        elif field not in sizes:
            raise _invalid("params." + field, "is required without chain")

    def setup(obj):
        _sprocket_proxy(obj, SprocketFeature)
        if chain is not None:
            obj.SprocketReference = chain
        obj.NumberOfTeeth = params["teeth"]
        obj.Pitch = sizes["pitch"]
        obj.RollerDiameter = sizes["roller_diameter"]
        obj.Thickness = sizes["thickness"]

    owner, profile, outer = _profile("partdesign.sprocket", doc, params, "Sprocket", setup)
    feature = _extrude(owner, "Pad", profile, sizes["thickness"])
    _checked_solid("partdesign.sprocket", feature, "The roller diameter must be well below the pitch.")
    profile.Visibility = False
    result = {"name": feature.Name, "label": feature.Label, "sprocket": profile.Name, "body": owner.Name, "chain": chain,
              "outer_diameter": outer}  # fmt: skip
    result.update(sizes)
    return result


_NAMES = {"type": "array", "items": {"type": "string"}}
_PLACE = {k: _PRIMITIVE_INPUT["properties"][k] for k in ("body", "plane", "position")}
_PLACE["face"] = dict(_PRIMITIVE_INPUT["properties"]["face"], description="Planar face to place the profile on, instead of plane.")
_PLACE["rotation"] = dict(_PRIMITIVE_INPUT["properties"]["rotation"], description="Turn the profile about its center, after position.")
_PLACE_DOC = (
    "It sits on the body's XY plane, or plane XZ/YZ, or a planar face {object, sub}, centred on its origin; position "
    "and rotation move and turn it there."
)


def _schema(required, properties):
    return {
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": dict({"document": DOCUMENT_PARAM}, **properties),
    }


def _number(description):
    return {"type": "number", "description": description}


BOOLEAN_INPUT = _schema(["body", "bodies"], {
    "body": {"type": "string", "description": "Body that receives the result."},
    "bodies": dict(_NAMES, description="Other bodies at the document root, or in this body's App::Part, to combine "
                   "with it; not itself, nor a body already in a Boolean, another App::Part or a group."),
    "operation": {"type": "string", "enum": list(_OPERATIONS), "description": "Default fuse."},
})  # fmt: skip

MOVE_TIP_INPUT = _schema(["feature"], {"feature": {"type": "string", "description": "Solid feature of a body."}})

MOVE_FEATURE_INPUT = _schema(["features"], {
    "features": dict(_NAMES, description="Features and sketches of one body."),
    "body": {"type": "string", "description": "Another body to move them to; they go after its tip."},
    "after": {"type": "string", "description": 'Feature of the (target) body to place them after, in their order; '
              '"Origin" for the start.'},
})  # fmt: skip

DUPLICATE_INPUT = _schema(["features"], {
    "features": dict(_NAMES, description="Features and sketches of one body; links among them go to the copies."),
    "offset": dict(_NAMES, items={"type": "number"}, description="[x, y, z] in mm to move the copied sketches, "
                   "datums and primitives by, in body axes."),
})  # fmt: skip

GEAR_INPUT = _schema(["teeth", "module", "height"], dict(_PLACE, **{
    "teeth": {"type": "integer", "maximum": limits.TEETH, "description": "Number of teeth, >= 3; at most %d with "
              "internal." % limits.RING_TEETH},
    "module": _number("Module in mm: pitch diameter / teeth."),
    "height": _number("Face width (pad length) in mm."),
    "pressure_angle": _number("Degrees; default 20."),
    "high_precision": {"type": "boolean", "description": "Two B-spline arcs per flank instead of one; default true."},
    "internal": {"type": "boolean", "description": "An internal (ring) gear, cut into a cylinder of rim_diameter."},
    "rim_diameter": _number("internal only, required: outer diameter of the ring in mm."),
    "addendum": _number("Tooth height above the pitch circle, in modules; default 1."),
    "dedendum": _number("Tooth depth below the pitch circle, in modules; default 1.25."),
    "root_fillet": _number("Root fillet radius in modules; default 0.38."),
    "profile_shift": _number("Outward shift of the profile in modules; default 0."),
}))  # fmt: skip

SPROCKET_INPUT = _schema(["teeth"], dict(_PLACE, **{
    "teeth": {"type": "integer", "maximum": limits.TEETH, "description": "Number of teeth, >= 3."},
    "chain": {"type": "string", "description": "Chain size, which sets pitch, roller_diameter and thickness: "
              + ", ".join(CHAINS) + "."},
    "pitch": _number("Chain pitch in mm; required without chain, else overrides it."),
    "roller_diameter": _number("Roller diameter in mm; required without chain, else overrides it."),
    "thickness": _number("Sprocket thickness (pad length) in mm; required without chain, else overrides it."),
}))  # fmt: skip


def register(registry):
    registry.register(
        "partdesign.boolean",
        _with_example(
            "Combine other bodies into a body as a Boolean feature: fuse (union), cut (subtract them) or common "
            "(intersection). The other bodies stay and the result follows their changes.",
            {"body": "Body", "bodies": ["Body001"], "operation": "cut"},
        ),
        BOOLEAN_INPUT,
        boolean,
        mutating=True,
    )
    registry.register(
        "partdesign.move_tip",
        _with_example(
            "Set the tip of a body to one of its features: the body's shape becomes that feature's, the later "
            "features stay but are left out, and new features are inserted right after the tip.",
            {"feature": "Pad"},
        ),
        MOVE_TIP_INPUT,
        move_tip,
        mutating=True,
    )
    registry.register(
        "partdesign.move_feature",
        _with_example(
            "Move features to another body and/or reorder them within the body: body moves them (with the "
            "sketches they use) after the target's tip; after places them after a feature. A feature cannot come "
            "before what it uses (its sketch, or the face its sketch sits on), and moved features cannot leave "
            "behind something that uses them. A body showing its last feature keeps showing the last one.",
            {"features": ["Sketch001", "Pad001"], "after": "Pad"},
        ),
        MOVE_FEATURE_INPUT,
        move_feature,
        mutating=True,
    )
    registry.register(
        "partdesign.duplicate",
        _with_example(
            "Duplicate features of a body, as PartDesign Duplicate does: the copies go after the tip, and a copied "
            "feature uses the copied sketch if both are given. offset moves the copies, e.g. a second pocket.",
            {"features": ["Sketch001", "Pocket"], "offset": [20, 0, 0]},
        ),
        DUPLICATE_INPUT,
        duplicate,
        mutating=True,
    )
    registry.register(
        "partdesign.gear",
        _with_example(
            "Add an involute spur gear to a body: the gear profile, padded to height. Its tip diameter is "
            "module·(teeth + 2) with the default addendum. internal makes a ring gear: a cylinder of rim_diameter "
            "with the teeth cut in. " + _PLACE_DOC + " Returns the feature, the gear profile and outer_diameter.",
            {"teeth": 20, "module": 2, "height": 10},
        ),
        GEAR_INPUT,
        gear,
        mutating=True,
    )
    registry.register(
        "partdesign.sprocket",
        _with_example(
            "Add a roller chain sprocket to a body: the sprocket profile, padded to its thickness. Give a chain size "
            "(ANSI, ISO 606, bicycle, motorcycle) or pitch, roller_diameter and thickness. " + _PLACE_DOC,
            {"teeth": 20, "chain": "ANSI 40"},
        ),
        SPROCKET_INPUT,
        sprocket,
        mutating=True,
    )
