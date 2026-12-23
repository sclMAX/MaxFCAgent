# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.body, pad, pocket, revolution, groove, loft, pipe, helix, hole, fillet, chamfer, polar_pattern,
linear_pattern, mirrored and scaled."""

import json

import FreeCAD as App

from .. import refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from . import limits
from .document import DOCUMENT_PARAM


def body(params):
    doc = refs.find_document(params.get("document"))
    obj = doc.addObject("PartDesign::Body", "Body")
    return {"name": obj.Name, "label": obj.Label}


def _extrude(kind, params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    owner = refs.body_of(sketch, "params.sketch")
    through_all = params.get("through_all", False)
    if not through_all and "length" not in params:
        raise ToolError(
            INVALID_PARAMS, "params.length: is required unless through_all is true", {"path": "params.length"}
        )
    if through_all and "length" in params:
        raise ToolError(
            INVALID_PARAMS, "params.length: give either length or through_all, not both", {"path": "params.length"}
        )
    if params.get("midplane", False) and params.get("reversed", False):
        raise ToolError(
            INVALID_PARAMS, "params.reversed: has no effect with midplane; give one of them", {"path": "params.reversed"}
        )
    feature = owner.newObject("PartDesign::" + kind, kind)
    feature.Profile = sketch
    if through_all:
        # Pad has no ThroughAll type in FreeCAD 26.3; "to last face" is its equivalent.
        feature.Type = "ThroughAll" if kind == "Pocket" else "UpToLast"
    else:
        feature.Type = "Length"
        feature.Length = params["length"]
    feature.Reversed = params.get("reversed", False)
    if params.get("midplane", False):
        # Midplane is deprecated in 26.3 in favour of SideType.
        feature.SideType = "Symmetric"
    _checked_solid(
        "partdesign." + kind.lower(),
        feature,
        _EXTRUDE_HINTS[kind],
        _miss_hint(kind == "Pocket", "the sketch placement, reversed and the length or through_all"),
    )
    sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


_PROFILE_HINT = "The profile must be closed and not self-intersecting"
_EXTRUDE_HINTS = {
    "Pad": _PROFILE_HINT + ".",
    "Pocket": _PROFILE_HINT + ", or it removes all the material; make it smaller or shallower.",
}


def pad(params):
    return _extrude("Pad", params)


def pocket(params):
    return _extrude("Pocket", params)


# mm^3: a 0.01 mm cube, far below any real feature yet far above the volume noise of a degenerate shape
# (FreeCAD's confusion tolerance is 1e-7 mm). A self-intersecting profile can give a negative volume.
_MIN_VOLUME = 1e-6


def _checked_solid(tool, feature, hint, miss_hint=None):
    """Recompute ``feature`` now; a missing, invalid or empty solid raises, so the call's transaction rolls back.

    ``miss_hint`` marks a subtractive feature: it names what to check when the cut removes no material from the
    solid it builds on (its BaseFeature). Without a base solid nothing is compared.
    """
    base = getattr(feature, "BaseFeature", None) if miss_hint is not None else None
    before = base.Shape.Volume if base is not None and base.Shape.Solids else None
    feature.recompute()
    shape = feature.Shape
    status = feature.getStatusString()
    reasons = []
    if "Invalid" in feature.State or "Error" in feature.State or not feature.isValid():
        reasons.append(status)
    volume = 0 if shape.isNull() or not shape.Solids else shape.Volume
    if volume <= _MIN_VOLUME:
        reasons.append("leaves no material (volume %g mm³)" % volume)
    elif not shape.isValid():
        reasons.append("gives an invalid shape")
    if reasons:
        raise ToolError(
            EXECUTION_ERROR,
            "%s: gives no valid solid: %s. %s" % (tool, "; ".join(reasons), hint),
            {"status": status},
        )
    # The same tolerance bounds the removed volume. In FreeCAD 26.3 a cut touching a B-spline loft or a revolved
    # cylinder removes -9.1e-13 mm³ and a 0.02 mm cube half into the wall removes 4e-6 mm³ (CurvedBaseTest in
    # tests/freecad/test_partdesign_subtractive.py), so this absolute value separates them on curved bases too.
    if before is not None and before - volume <= _MIN_VOLUME:
        raise ToolError(
            EXECUTION_ERROR,
            "%s: removes no material: the cut misses the solid (volume %g mm³ before and %g mm³ after). Check %s, "
            "so the cut overlaps the solid." % (tool, before, volume, miss_hint),
            {"status": status},
        )


_REVOLVE_HINT = (
    "The profile must be closed and lie on one side of the axis, in the same plane as the axis, without "
    "crossing it; move the profile or pick another axis."
)


def _revolve(kind, params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    owner = refs.body_of(sketch, "params.sketch")
    angle = params.get("angle", 360)
    if not 0 < angle <= 360:
        raise ToolError(INVALID_PARAMS, "params.angle: must be > 0 and <= 360, got %s" % angle, {"path": "params.angle"})
    if params.get("symmetric", False) and params.get("reversed", False):
        raise ToolError(
            INVALID_PARAMS, "params.reversed: has no effect with symmetric; give one of them", {"path": "params.reversed"}
        )
    axis = _axis_link(doc, owner, params["axis"], "params.axis", sketch)
    feature = owner.newObject("PartDesign::" + kind, kind)
    feature.Profile = sketch
    feature.ReferenceAxis = axis
    feature.Type = "Angle"
    feature.Angle = angle
    feature.Reversed = params.get("reversed", False)
    if params.get("symmetric", False):
        feature.SideType = "Symmetric"
    _checked_solid(
        "partdesign." + kind.lower(),
        feature,
        _REVOLVE_HINT,
        _miss_hint(kind == "Groove", "the sketch placement, the axis, the angle and reversed"),
    )
    sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def revolution(params):
    return _revolve("Revolution", params)


def groove(params):
    return _revolve("Groove", params)


def _add_or_subtract(params, kind):
    return ("Subtractive" if params.get("subtractive", False) else "Additive") + kind


def _miss_hint(subtractive, what):
    """What to check when a subtractive feature misses the solid; None for an additive one."""
    return what if subtractive else None


def loft(params):
    doc = refs.find_document(params.get("document"))
    names = params["sketches"]
    if len(names) < 2:
        raise ToolError(
            INVALID_PARAMS,
            "params.sketches: a loft needs at least two sketches (the first profile and one more section), got %d"
            % len(names),
            {"path": "params.sketches"},
        )
    sketches = [
        refs.find_object(doc, name, "params.sketches[%d]" % i, refs.SKETCH, "sketch") for i, name in enumerate(names)
    ]
    owner = refs.body_of(sketches[0], "params.sketches[0]")
    feature = owner.newObject("PartDesign::" + _add_or_subtract(params, "Loft"), "Loft")
    feature.Profile = sketches[0]
    feature.Sections = sketches[1:]
    feature.Ruled = params.get("ruled", False)
    feature.Closed = params.get("closed", False)
    _checked_solid(
        "partdesign.loft",
        feature,
        "Each sketch must be one closed profile on its own plane (e.g. offset sketches), listed in order along "
        "the loft; a closed loft needs at least three sections that go around.",
        _miss_hint(params.get("subtractive", False), "where the sketches lie (plane, offset)"),
    )
    for sketch in sketches:
        sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


_TRANSITIONS = {"transformed": "Transformed", "right_corner": "Right corner", "round_corner": "Round corner"}
_ORIENTATIONS = {"standard": "Standard", "fixed": "Fixed", "frenet": "Frenet"}


def pipe(params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    owner = refs.body_of(sketch, "params.sketch")
    path = params["path"]
    if isinstance(path, str):
        spine = (refs.find_object(doc, path, "params.path", refs.SKETCH, "sketch"), [])
    else:
        base = refs.feature(refs.find_object(doc, path["object"], "params.path.object"))
        edges = [
            refs.subelement(base, e, "params.path.edges[%d]" % i, ("Edge",)) for i, e in enumerate(path["edges"])
        ]
        spine = (base, edges)
    feature = owner.newObject("PartDesign::" + _add_or_subtract(params, "Pipe"), "Pipe")
    feature.Profile = sketch
    feature.Spine = spine
    feature.Transition = _TRANSITIONS[params.get("transition", "transformed")]
    feature.Mode = _ORIENTATIONS[params.get("orientation", "standard")]
    _checked_solid(
        "partdesign.pipe",
        feature,
        "The profile must be closed and cross the path (not lie in the path's plane); the path must be one "
        "connected chain of edges whose bends are wider than the profile.",
        _miss_hint(params.get("subtractive", False), "where the profile and the path lie"),
    )
    sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


# Tool mode -> (FreeCAD 26.3 Helix.Mode, the sizes the mode takes).
_HELIX_MODES = {
    "pitch-height": ("pitch-height-angle", ("pitch", "height")),
    "pitch-turns": ("pitch-turns-angle", ("pitch", "turns")),
    "height-turns": ("height-turns-angle", ("height", "turns")),
    "height-turns-growth": ("height-turns-growth", ("height", "turns")),
}
_HELIX_HINT = _REVOLVE_HINT + " The pitch must be at least the profile's size along the axis."


def helix(params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    owner = refs.body_of(sketch, "params.sketch")
    mode = params.get("mode", "pitch-height")
    value, sizes = _HELIX_MODES[mode]
    allowed = sizes + (("growth",) if mode == "height-turns-growth" else ("angle",))
    for name in ("pitch", "height", "turns", "angle", "growth"):
        if name in sizes and name not in params:
            raise ToolError(
                INVALID_PARAMS, "params.%s: is required in mode %s" % (name, mode), {"path": "params." + name}
            )
        if name in params and name not in allowed:
            raise ToolError(
                INVALID_PARAMS,
                "params.%s: is not used in mode %s, which takes %s" % (name, mode, ", ".join(allowed)),
                {"path": "params." + name},
            )
    axis = _axis_link(doc, owner, params["axis"], "params.axis", sketch)
    turns = params["turns"] if "turns" in sizes else limits.ratio(params["height"], params["pitch"])
    limits.within("params.turns" if "turns" in sizes else "params.pitch", turns, limits.TURNS, "turns",
                  "give fewer turns, or make a shorter helix and repeat it with a pattern")  # fmt: skip
    feature = owner.newObject("PartDesign::" + _add_or_subtract(params, "Helix"), "Helix")
    feature.Profile = sketch
    feature.ReferenceAxis = axis
    feature.Mode = value
    for name in allowed:
        if name in params:
            setattr(feature, name.capitalize(), params[name])
    feature.LeftHanded = params.get("left_handed", False)
    feature.Reversed = params.get("reversed", False)
    feature.HasBeenEdited = True  # else the GUI's edit dialog proposes its own pitch
    _checked_solid(
        "partdesign.helix",
        feature,
        _HELIX_HINT,
        _miss_hint(params.get("subtractive", False), "the profile placement, the axis, the height and reversed"),
    )
    _check_turns_apart(feature, sketch)
    sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def _check_turns_apart(feature, sketch):
    """FreeCAD 26.3 gives a valid solid even when the turns overlap: the profile must fit in one pitch."""
    profile = sketch.Shape.copy()
    profile.Placement = App.Placement(App.Vector(), App.Rotation(feature.Axis, App.Vector(0, 0, 1))).multiply(
        profile.Placement
    )
    extent = profile.optimalBoundingBox().ZLength
    pitch = feature.Pitch.Value
    if extent - pitch > 1e-6:
        raise ToolError(
            EXECUTION_ERROR,
            "partdesign.helix: gives no valid solid: the turns overlap (pitch %g mm, the profile is %g mm along "
            "the axis). Give a pitch of at least %g mm (more height or fewer turns), or a smaller profile."
            % (pitch, extent, extent),
        )


_THREAD_TYPES = {
    "iso_metric": "ISOMetricProfile",
    "iso_metric_fine": "ISOMetricFineProfile",
    "unc": "UNC",
    "unf": "UNF",
    "unef": "UNEF",
    "npt": "NPT",
    "bsp": "BSP",
    "bsw": "BSW",
    "bsf": "BSF",
    "iso_tyre": "ISOTyre",
}
_THREAD_PARAMS = ("thread_size", "thread_fit", "thread_class", "thread_direction", "threaded", "model_thread")
_CUT_TYPES = {"none": "None", "counterbore": "Counterbore", "countersink": "Countersink", "counterdrill": "Counterdrill"}
_CUT_SIZES = {"cut_diameter": "HoleCutDiameter", "cut_depth": "HoleCutDepth", "countersink_angle": "HoleCutCountersinkAngle"}
_CUT_NEEDS = {"counterbore": ("cut_diameter", "cut_depth"), "countersink": ("cut_diameter",), "counterdrill": ("cut_diameter", "cut_depth")}
_HOLE_MARKS = ("Part::GeomCircle", "Part::GeomArcOfCircle", "Part::GeomPoint")


def _required(name, condition, prefix="params"):
    path = "%s.%s" % (prefix, name)
    raise ToolError(INVALID_PARAMS, "%s: is required %s" % (path, condition), {"path": path})


def _not_with(name, reason, prefix="params"):
    path = "%s.%s" % (prefix, name)
    raise ToolError(INVALID_PARAMS, "%s: %s" % (path, reason), {"path": path})


def _hole_params(params):
    """Reject missing and contradicting hole parameters before anything is created."""
    if "thread_type" in params:
        if "diameter" in params:
            _not_with("diameter", "comes from thread_size; give either diameter or thread_type")
        if "thread_size" not in params:
            _required("thread_size", "with thread_type")
    else:
        for name in _THREAD_PARAMS:
            if name in params:
                _required("thread_type", "with %s" % name)
        if "diameter" not in params:
            _required("diameter", "unless thread_type is given (then thread_size sets it)")
    if params.get("depth_type", "dimension") == "through_all":
        if "depth" in params:
            _not_with("depth", "give either depth or depth_type through_all, not both")
    elif "depth" not in params:
        _required("depth", "unless depth_type is through_all")
    cut = params.get("cut_type", "none")
    for name in _CUT_SIZES:
        if cut == "none" and name in params:
            _not_with(name, "needs a cut_type")
    for name in _CUT_NEEDS.get(cut, ()):
        if name not in params:
            _required(name, "with cut_type %s" % cut)


def _check_option(feature, prop, value, path, options=None):
    """Raise unless FreeCAD offers ``value`` for enumeration ``prop`` now (its options depend on the thread type)."""
    options = options or feature.getEnumerationsOfProperty(prop)
    if value not in options:
        raise ToolError(
            INVALID_PARAMS,
            "%s: must be one of %s, got %r" % (path, ", ".join(options), value),
            {"path": path, "options": options},
        )


def _thread_turns(owner, sketch, feature, params):
    """About how many turns the thread of one hole has: 26.3 does not tell the pitch, which ISO sizes have in their
    name (M6x1.0) and is about a seventh of the diameter in the others."""
    depth = params.get("depth")
    if depth is None:  # through all: the body, along the holes
        box = owner.Shape.BoundBox
        along = sketch.Placement.Rotation.multVec(App.Vector(0, 0, 1))
        depth = abs(along.x) * box.XLength + abs(along.y) * box.YLength + abs(along.z) * box.ZLength
    try:
        pitch = float(params["thread_size"].rpartition("x")[2])
    except ValueError:
        pitch = feature.Diameter.Value / 7
    return limits.ratio(depth, pitch)


def hole(params):
    doc = refs.find_document(params.get("document"))
    sketch = refs.find_object(doc, params["sketch"], "params.sketch", refs.SKETCH, "sketch")
    owner = refs.body_of(sketch, "params.sketch")
    marks = [
        g for i, g in enumerate(sketch.Geometry) if g.TypeId in _HOLE_MARKS and not sketch.getConstruction(i)
    ]
    if not marks:
        raise ToolError(
            BAD_REFERENCE,
            "params.sketch: %s has no circles, arcs or points; the centre of each circle or arc, and each point, "
            "marks a hole (construction geometry does not count)" % sketch.Name,
            {"path": "params.sketch"},
        )
    _hole_params(params)
    feature = owner.newObject("PartDesign::Hole", "Hole")
    feature.Profile = sketch
    if "thread_type" in params:
        feature.ThreadType = _THREAD_TYPES[params["thread_type"]]
        _check_option(feature, "ThreadSize", params["thread_size"], "params.thread_size")
        feature.ThreadSize = params["thread_size"]
        feature.Threaded = params.get("threaded", False)
        feature.ModelThread = params.get("model_thread", False)
        for name, prop in (("thread_fit", "ThreadFit"), ("thread_class", "ThreadClass")):
            if name in params:
                _check_option(feature, prop, params[name], "params." + name)
                setattr(feature, prop, params[name])
        feature.ThreadDirection = params.get("thread_direction", "right").capitalize()
    else:
        feature.Diameter = params["diameter"]
    if params.get("depth_type", "dimension") == "through_all":
        feature.DepthType = "ThroughAll"
    else:
        feature.DepthType = "Dimension"
        feature.Depth = params["depth"]
    if params.get("threaded") and params.get("model_thread"):
        limits.within("params.model_thread", len(marks) * _thread_turns(owner, sketch, feature, params),
                      limits.THREAD_TURNS, "turns of modelled thread", "leave model_thread out, or drill fewer or "
                      "shorter holes per call")  # fmt: skip
    feature.DrillPoint = params.get("drill_point", "angled").capitalize()
    if "drill_point_angle" in params:
        feature.DrillPointAngle = params["drill_point_angle"]
    cut = params.get("cut_type", "none")
    standards = [c for c in feature.getEnumerationsOfProperty("HoleCutType") if c not in _CUT_TYPES.values()]
    _check_option(feature, "HoleCutType", cut, "params.cut_type", list(_CUT_TYPES) + standards)
    feature.HoleCutType = _CUT_TYPES.get(cut, cut)
    if any(name in params for name in _CUT_SIZES):
        feature.HoleCutCustomValues = True
        for name, prop in _CUT_SIZES.items():
            if name in params:
                setattr(feature, prop, params[name])
    if "taper_angle" in params:
        feature.Tapered = True
        feature.TaperedAngle = params["taper_angle"]
    feature.Reversed = params.get("reversed", False)
    _checked_solid(
        "partdesign.hole",
        feature,
        "The sketch must lie on or above a face of the solid and drill into it (reversed drills the other way); "
        "a tapered hole needs a depth, not through_all.",
        "the sketch placement (on or above a face of the solid), reversed and the depth",
    )
    sketch.Visibility = False
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def _dress_up(kind, size_property, size, params):
    doc = refs.find_document(params.get("document"))
    base = refs.feature(refs.find_object(doc, params["object"]))
    owner = refs.body_of(base, "params.object")
    if owner.Tip != base:
        raise ToolError(
            BAD_REFERENCE,
            "params.object: %s applies to the tip of body %s, which is %s, not %s"
            % (kind.lower(), owner.Name, owner.Tip.Name if owner.Tip else None, base.Name),
            {"path": "params.object", "options": [owner.Name, owner.Tip.Name] if owner.Tip else [owner.Name]},
        )
    if not params["edges"]:
        raise ToolError(INVALID_PARAMS, "params.edges: give at least one edge", {"path": "params.edges"})
    edges = [refs.subelement(base, e, "params.edges[%d]" % i, ("Edge",)) for i, e in enumerate(params["edges"])]
    feature = owner.newObject("PartDesign::" + kind, kind)
    feature.Base = (base, edges)
    setattr(feature, size_property, size)
    _checked_solid(
        "partdesign." + kind.lower(),
        feature,
        "The %s is too large for the edge or the edge is on a lofted/B-spline face; try a smaller %s or other "
        "edges." % (size_property.lower(), size_property.lower()),
    )
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def fillet(params):
    return _dress_up("Fillet", "Radius", params["radius"], params)


def chamfer(params):
    return _dress_up("Chamfer", "Size", params["size"], params)


_ORIGIN_AXES = {"X": "X_Axis", "Y": "Y_Axis", "Z": "Z_Axis"}
_ADD_SUB = "PartDesign::FeatureAddSub"  # pads, pockets and other features a pattern can repeat


def _originals(doc, names):
    """The features to repeat, all in one body; returns (body, features)."""
    if not names:
        raise ToolError(INVALID_PARAMS, "params.features: give at least one feature", {"path": "params.features"})
    owner, features = None, []
    for index, name in enumerate(names):
        path = "params.features[%d]" % index
        obj = refs.find_object(doc, name, path)
        body = refs.body_of(obj, path)
        if owner is None:
            owner = body
        if body != owner:
            raise ToolError(
                BAD_REFERENCE,
                "%s: %s is in body %s, but %s is in body %s; a pattern repeats features of one body"
                % (path, obj.Name, body.Name, features[0].Name, owner.Name),
                {"path": path, "options": _add_sub_names(owner)},
            )
        if not obj.isDerivedFrom(_ADD_SUB):
            options = _add_sub_names(owner)
            raise ToolError(
                BAD_REFERENCE,
                "%s: %s is a %s; a pattern repeats pads, pockets and other additive or subtractive features: %s"
                % (path, obj.Name, obj.TypeId, ", ".join(options) or "none yet"),
                {"path": path, "options": options},
            )
        features.append(obj)
    return owner, features


def _add_sub_names(body):
    return [o.Name for o in body.Group if o.isDerivedFrom(_ADD_SUB)]


_SKETCH_AXES = ("V_Axis", "H_Axis")


def _axis_link(doc, owner, ref, path, sketch=None):
    """A body origin axis "X"/"Y"/"Z", an axis of ``sketch`` "V_Axis"/"H_Axis" (when given), or an edge
    {object, sub}, as a link-sub value."""
    if isinstance(ref, str):
        if sketch is not None and ref in _SKETCH_AXES:
            return (sketch, [ref])
        if ref not in _ORIGIN_AXES:
            named = "X, Y, Z (the body's origin axes)"
            options = list(_ORIGIN_AXES)
            if sketch is not None:
                named = "V_Axis, H_Axis (the sketch's axes), " + named
                options = list(_SKETCH_AXES) + options
            raise ToolError(
                INVALID_PARAMS,
                "%s: must be %s or an edge {object, sub}, got %r" % (path, named, ref),
                {"path": path, "options": options},
            )
        role = _ORIGIN_AXES[ref]
        return ([f for f in owner.Origin.OriginFeatures if f.Role == role][0], [""])
    base = refs.feature(refs.find_object(doc, ref["object"], path + ".object"))
    return (base, [refs.subelement(base, ref["sub"], path + ".sub", ("Edge",))])


# Tool transform -> FreeCAD 26.3 TransformMode: repeat the listed features, or the whole body shape up to them.
_TRANSFORMS = {"features": "Features", "shape": "Whole shape"}
_FEWER = "give fewer occurrences, or put several holes or bosses in one sketch and repeat that feature"
_PATTERN_HINT = "The occurrences overlap the body edge or leave it; reduce occurrences or spacing."


def _suppressed_error(i, message):
    path = "params.suppressed[%d]" % i
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _suppressed(params, count):
    """params' suppressed, the indices 0..count-1 of the occurrences to leave out (0 is the first occurrence),
    checked before anything is created. Every pattern tool takes this convention."""
    indices = params.get("suppressed", [])
    for i, index in enumerate(indices):
        if not 0 <= index < count:
            raise _suppressed_error(
                i, "must be 0..%d (0 is the first occurrence; the pattern makes %d), got %s" % (count - 1, count, index)
            )
    return indices


def _suppressed_made(feature):
    """For a pattern whose occurrences are only known once made (recomputed): FreeCAD 26.3 silently ignores a
    suppressed index past the last occurrence, so putting each index back must change the shape."""
    indices = list(feature.SuppressedIndices)
    volume, faces = feature.Shape.Volume, len(feature.Shape.Faces)
    for i, index in enumerate(indices):
        feature.SuppressedIndices = [other for other in indices if other != index]
        feature.recompute()
        if abs(feature.Shape.Volume - volume) <= _MIN_VOLUME and len(feature.Shape.Faces) == faces:
            raise _suppressed_error(
                i,
                "the pattern made no occurrence %d (0 is the first), or that occurrence adds or removes nothing; "
                "give an index of an occurrence the pattern makes" % index,
            )
    if indices:
        feature.SuppressedIndices = indices
        feature.recompute()


def _transformed(kind, tool, doc, owner, features, params, count, configure, hint=_PATTERN_HINT):
    """Add a checked PartDesign::<kind> repeating ``features`` with params' transform and suppressed (validated
    against ``count`` occurrences, before anything is created); ``configure(feature)`` sets the rest."""
    limits.within("params.occurrences", count * len(features), limits.FEATURE_COPIES, "copies of features", _FEWER)
    suppressed = _suppressed(params, count)
    # Added with its Originals already set: a Transformed feature without Originals is not
    # a solid feature of the body, so Body.newObject would neither link it nor move the Tip.
    feature = doc.addObject("PartDesign::" + kind, kind)
    feature.Originals = features
    feature.TransformMode = _TRANSFORMS[params.get("transform", "features")]
    configure(feature)
    # Only SuppressedIndices is written; FreeCAD 26.3 derives a linear pattern's SuppressedPositions (i, j) from it
    # with the Occurrences2 set at that moment, so it is written after configure. FreeCAD numbers a grid along
    # direction2 first (i * Occurrences2 + j); the tools number it along direction first (i + j * occurrences).
    rows = getattr(feature, "Occurrences2", 1)
    columns = count // rows
    feature.SuppressedIndices = [index % columns * rows + index // columns for index in suppressed]
    owner.addObject(feature)
    _checked_solid(tool, feature, hint)
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def _pattern(kind, tool, axis_property, axis_field, params, configure, count=None, axis2=None):
    """A pattern along an axis link with Occurrences and Reversed; ``count`` defaults to params' occurrences.
    ``axis2`` (property, field) is a second axis link, set when params has the field."""
    doc = refs.find_document(params.get("document"))
    owner, features = _originals(doc, params["features"])
    links = [(axis_property, axis_field)] + ([axis2] if axis2 and axis2[1] in params else [])
    links = [(prop, _axis_link(doc, owner, params[field], "params." + field)) for prop, field in links]

    def setup(feature):
        for prop, link in links:
            setattr(feature, prop, link)
        feature.Occurrences = params["occurrences"]
        feature.Reversed = params.get("reversed", False)
        configure(feature)

    return _transformed(kind, tool, doc, owner, features, params, count or params["occurrences"], setup)


def _size(params, names, suffix, maximum=None, prefix="params"):
    """The one size given for a pattern direction, as (name, value) without ``suffix``, or (None, None).
    Each value must be > 0 (and <= ``maximum``); a ``spacings`` list needs one value per gap. Error paths start
    with ``prefix``."""
    given = [name for name in names if name + suffix in params]
    if len(given) > 1:
        path = "%s.%s" % (prefix, given[1] + suffix)
        raise ToolError(
            INVALID_PARAMS,
            "%s: give one of %s, not several" % (path, ", ".join(n + suffix for n in names)),
            {"path": path},
        )
    if not given:
        return None, None
    name = given[0]
    value = params[name + suffix]
    path = "%s.%s" % (prefix, name + suffix)
    if name == "spacings":
        gaps = params["occurrences" + suffix] - 1
        if len(value) != gaps:
            raise ToolError(
                INVALID_PARAMS,
                "%s: give one spacing per gap, occurrences%s - 1 = %d values, got %d" % (path, suffix, gaps, len(value)),
                {"path": path},
            )
        values = [("%s[%d]" % (path, i), v) for i, v in enumerate(value)]
    else:
        values = [(path, value)]
    for item_path, v in values:
        if v <= 0 or (maximum is not None and v > maximum):
            limit = "> 0" if maximum is None else "> 0 and <= %s" % maximum
            raise ToolError(INVALID_PARAMS, "%s: must be %s, got %s" % (item_path, limit, v), {"path": item_path})
    return name, value


def _polar_setup(params, prefix="params"):
    """Check a polar pattern's angle, spacing or spacings (error paths under ``prefix``) before anything is
    created; returns configure(feature), which sets them."""
    name, value = _size(params, ("angle", "spacing", "spacings"), "", 360, prefix)
    if name is None:
        name, value = "angle", 360
    if name != "angle":
        span = value * (params["occurrences"] - 1) if name == "spacing" else sum(value)
        if span > 360:
            path = "%s.%s" % (prefix, name)
            raise ToolError(
                INVALID_PARAMS,
                "%s: the copies would span %g degrees, past a full turn (360), and wrap onto the first ones; "
                "reduce it or occurrences" % (path, span),
                {"path": path},
            )

    def configure(feature):
        if name == "angle":
            feature.Angle = value  # the default "Extent" mode: angle is the total span
            return
        feature.Mode = "Spacing"
        if name == "spacing":
            feature.Offset = value
        else:
            feature.Spacings = value

    return configure


def polar_pattern(params):
    return _pattern("PolarPattern", "partdesign.polar_pattern", "Axis", "axis", params, _polar_setup(params))


_LINEAR_SIZES = ("spacing", "length", "spacings")


def _linear_direction(feature, suffix, name, value, occurrences):
    """Set Mode, Offset, Length and Spacings of direction ``suffix`` ("" or "2") from its one size."""
    setattr(feature, "Mode" + suffix, "Extent" if name == "length" else "Spacing")
    if name == "spacing":
        setattr(feature, "Offset" + suffix, value)
    elif name == "length":
        setattr(feature, "Length" + suffix, value)
    # -1 takes the Offset; FreeCAD 26.3 starts Spacings2 at [0.0], which would stack the second row on the first.
    if name == "spacings" or suffix:
        setattr(feature, "Spacings" + suffix, value if name == "spacings" else [-1.0] * (occurrences - 1))


def _linear_setup(params, prefix="params"):
    """Check a linear pattern's sizes, and its grid fields with direction2 (error paths under ``prefix``), before
    anything is created; returns (occurrences in all, configure(feature)), which sets all but the direction links."""
    name, value = _size(params, _LINEAR_SIZES, "", prefix=prefix)
    if name is None:
        _required("spacing", "(or length, or spacings)", prefix)
    grid = "direction2" in params
    if not grid:
        for field in ("occurrences2", "reversed2") + tuple(n + "2" for n in _LINEAR_SIZES):
            if field in params:
                _not_with(field, "needs direction2", prefix)
    elif "occurrences2" not in params:
        _required("occurrences2", "with direction2", prefix)
    name2, value2 = _size(params, _LINEAR_SIZES, "2", prefix=prefix) if grid else (None, None)
    if grid and name2 is None:
        _required("spacing2", "(or length2, or spacings2) with direction2", prefix)
    occurrences, occurrences2 = params["occurrences"], params.get("occurrences2", 1)

    def configure(feature):
        _linear_direction(feature, "", name, value, occurrences)
        if grid:
            feature.Occurrences2 = occurrences2
            feature.Reversed2 = params.get("reversed2", False)
            _linear_direction(feature, "2", name2, value2, occurrences2)

    return occurrences * occurrences2, configure


def linear_pattern(params):
    count, configure = _linear_setup(params)
    return _pattern(
        "LinearPattern",
        "partdesign.linear_pattern",
        "Direction",
        "direction",
        params,
        configure,
        count,
        ("Direction2", "direction2"),
    )


_ORIGIN_PLANES = {"XY": "XY_Plane", "XZ": "XZ_Plane", "YZ": "YZ_Plane"}


def _plane_link(doc, owner, ref, path):
    """A body origin plane "XY"/"XZ"/"YZ", {sketch, V_Axis/H_Axis} or {object, planar Face}, as a link-sub value."""
    if isinstance(ref, str):
        if ref not in _ORIGIN_PLANES:
            raise ToolError(
                INVALID_PARAMS,
                "%s: must be XY, XZ, YZ (the body's origin planes) or {object, sub}, got %r" % (path, ref),
                {"path": path, "options": list(_ORIGIN_PLANES)},
            )
        role = _ORIGIN_PLANES[ref]
        return ([f for f in owner.Origin.OriginFeatures if f.Role == role][0], [""])
    obj = refs.find_object(doc, ref["object"], path + ".object")
    if obj.isDerivedFrom(refs.SKETCH):
        if ref["sub"] not in _SKETCH_AXES:
            raise ToolError(
                INVALID_PARAMS,
                "%s.sub: a sketch mirrors across V_Axis or H_Axis (the plane through the axis and the sketch normal), "
                "got %r" % (path, ref["sub"]),
                {"path": path + ".sub", "options": list(_SKETCH_AXES)},
            )
        return (obj, [ref["sub"]])
    base = refs.feature(obj)
    return (base, [refs.subelement(base, ref["sub"], path + ".sub", ("Face",))])


def mirrored(params):
    doc = refs.find_document(params.get("document"))
    owner, features = _originals(doc, params["features"])
    plane = _plane_link(doc, owner, params["plane"], "params.plane")

    def configure(feature):
        feature.MirrorPlane = plane

    return _transformed(
        "Mirrored",
        "partdesign.mirrored",
        doc,
        owner,
        features,
        params,
        count=2,  # the original and its mirror image
        configure=configure,
        hint="The plane must be an origin plane, a sketch's V_Axis or H_Axis, or a planar face; the mirrored copy must "
        "touch the body.",
    )


def scaled(params):
    factor = params["factor"]
    if factor <= 0:
        raise ToolError(INVALID_PARAMS, "params.factor: must be > 0, got %s" % factor, {"path": "params.factor"})
    doc = refs.find_document(params.get("document"))
    owner, features = _originals(doc, params["features"])

    def configure(feature):
        feature.Factor = factor
        feature.Occurrences = params["occurrences"]

    return _transformed(
        "Scaled",
        "partdesign.scaled",
        doc,
        owner,
        features,
        params,
        params["occurrences"],
        configure,
        "The scaled copies overlap the body edge or leave it; reduce factor or occurrences.",
    )


def _extrude_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["sketch"],
        "properties": {
            "document": DOCUMENT_PARAM,
            "sketch": {"type": "string", "description": "Sketch name or label (inside a body)."},
            "length": {"type": "number", "minimum": 0, "description": "mm; required unless through_all, and not allowed with it."},
            "through_all": {"type": "boolean", "description": "Go through the whole solid (pad: up to its last face)."},
            "reversed": {"type": "boolean", "description": "Go against the sketch normal. Not allowed with midplane."},
            "midplane": {"type": "boolean", "description": "Symmetric to the sketch plane."},
        },
    }


def _dress_up_schema(size_name, size_doc):
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["object", "edges", size_name],
        "properties": {
            "document": DOCUMENT_PARAM,
            "object": {"type": "string", "description": "The body or its tip feature."},
            "edges": {"type": "array", "items": {"type": "string"}, "description": 'Edge names such as "Edge3".'},
            size_name: {"type": "number", "minimum": 0, "description": size_doc},
        },
    }


def _axis_schema(description):
    return {
        "type": ["string", "object"],
        "additionalProperties": False,
        "required": ["object", "sub"],
        "properties": {
            "object": {"type": "string", "description": "Feature (or body) that owns the edge."},
            "sub": {"type": "string", "description": 'Edge name such as "Edge3".'},
        },
        "description": description,
    }


_SKETCH_PARAM = {"type": "string", "description": "Profile sketch name or label (inside a body), a closed profile."}
_SUBTRACTIVE_PARAM = {"type": "boolean", "description": "Cut the shape out of the solid instead of adding it."}


def _revolve_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["sketch", "axis"],
        "properties": {
            "document": DOCUMENT_PARAM,
            "sketch": _SKETCH_PARAM,
            "axis": _axis_schema(
                'Revolution axis: "V_Axis" or "H_Axis" (the sketch\'s vertical or horizontal axis), "X", "Y" or '
                '"Z" (the body\'s origin axes), or {object, sub} for a straight edge. The profile must stay on one '
                "side of it."
            ),
            "angle": {"type": "number", "minimum": 0, "maximum": 360, "description": "Degrees, > 0; default 360."},
            "symmetric": {"type": "boolean", "description": "Spread the angle evenly to both sides of the sketch."},
            "reversed": {"type": "boolean", "description": "Turn the other way. Not allowed with symmetric."},
        },
    }


def _with_example(doc, example):
    return "%s Example: %s" % (doc, json.dumps(example))


# Every pattern tool documents suppressed with this one schema.
_SUPPRESSED = {
    "type": "array",
    "items": {"type": "integer", "minimum": 0},
    "description": "Indices of occurrences to leave out, 0 to the number of occurrences - 1. 0 is the first "
    "occurrence: the original, unless the pattern places the first one elsewhere (a path's start, a sketch's first "
    "vertex); leaving it out removes the original. An index past the last occurrence is an error.",
}


def _transformed_schema(required, properties):
    """The input of a pattern tool: features, suppressed and transform, plus ``properties``."""
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": {
            "document": DOCUMENT_PARAM,
            "features": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Pads, pockets or other additive/subtractive features of one body to repeat, "
                'e.g. ["Pocket"] for a hole. Not sketches.',
            },
            "suppressed": dict(_SUPPRESSED),
            "transform": {
                "type": "string",
                "enum": list(_TRANSFORMS),
                "description": "features (default): repeat only the listed features; shape: repeat the whole body "
                "shape up to them.",
            },
        },
    }
    schema["properties"].update(properties)
    return schema


def _pattern_schema(axis_field, axis_doc, size_field, size_schema, required):
    return _transformed_schema(
        required,
        {
            axis_field: _axis_schema(axis_doc),
            "occurrences": {"type": "integer", "minimum": 2, "maximum": limits.FEATURE_COPIES,
                            "description": "Total count, the original included."},  # fmt: skip
            size_field: size_schema,
            "reversed": {"type": "boolean", "description": "Go the other way (default false)."},
        },
    )


def _spacings_schema(unit):
    return {
        "type": "array",
        "items": {"type": "number"},
        "description": "Custom gaps in %s, one per pair of consecutive copies (occurrences - 1 values, each > 0)." % unit,
    }


def _linear_pattern_schema():
    direction_doc = 'Direction: "X", "Y" or "Z" (the body\'s origin axes), or {object, sub} for a straight edge.'
    schema = _pattern_schema(
        "direction",
        direction_doc,
        "spacing",
        {"type": "number", "minimum": 0, "description": "mm between consecutive copies, > 0."},
        ["features", "direction", "occurrences"],
    )
    schema["properties"].update(
        {
            "length": {"type": "number", "minimum": 0, "description": "mm from the first to the last copy, > 0 (instead of spacing)."},
            "spacings": _spacings_schema("mm"),
            "direction2": _axis_schema("Second direction of a grid. " + direction_doc),
            "occurrences2": {"type": "integer", "minimum": 2, "maximum": limits.FEATURE_COPIES,
                             "description": "Count along direction2, the original included."},  # fmt: skip
            "spacing2": {"type": "number", "minimum": 0, "description": "mm between copies along direction2, > 0."},
            "length2": {"type": "number", "minimum": 0, "description": "mm from the first to the last copy along direction2, > 0."},
            "spacings2": _spacings_schema("mm along direction2"),
            "reversed2": {"type": "boolean", "description": "Go against direction2 (default false)."},
        }
    )
    schema["properties"]["suppressed"]["description"] = (
        _SUPPRESSED["description"] + " In a grid the copy i along direction and j along direction2 is "
        "i + j * occurrences."
    )
    return schema


def _polar_pattern_schema():
    schema = _pattern_schema(
        "axis",
        'Rotation axis: "X", "Y" or "Z" (the body\'s origin axes), or {object, sub} for a straight edge or '
        "a circular edge, whose center axis is used.",
        "angle",
        {"type": "number", "minimum": 0, "maximum": 360, "description": "Total angle in degrees, > 0; default 360."},
        ["features", "axis", "occurrences"],
    )
    schema["properties"].update(
        {
            "spacing": {"type": "number", "minimum": 0, "maximum": 360, "description": "Degrees between consecutive copies, > 0 (instead of angle)."},
            "spacings": _spacings_schema("degrees"),
        }
    )
    return schema


def register(registry):
    registry.register(
        "partdesign.body",
        "Create a PartDesign Body, the container for sketches and solid features.",
        {"type": "object", "additionalProperties": False, "properties": {"document": DOCUMENT_PARAM}},
        body,
        mutating=True,
    )
    registry.register(
        "partdesign.pad",
        "Extrude a sketch into a solid (pad): by length or through all, reversed or midplane.",
        _extrude_schema(),
        pad,
        mutating=True,
    )
    registry.register(
        "partdesign.pocket",
        "Cut a sketch profile into the solid (pocket, hole): by length or through all, reversed or midplane.",
        _extrude_schema(),
        pocket,
        mutating=True,
    )
    registry.register(
        "partdesign.revolution",
        _with_example(
            "Revolve a sketch profile about an axis into a solid (revolution, lathe, turned part, vase): full turn "
            "or a partial angle, symmetric or reversed.",
            {"sketch": "Sketch", "axis": "V_Axis", "angle": 360},
        ),
        _revolve_schema(),
        revolution,
        mutating=True,
    )
    registry.register(
        "partdesign.groove",
        _with_example(
            "Cut by revolving a sketch profile about an axis (groove, revolved cut, turned recess): full turn or a "
            "partial angle, symmetric or reversed.",
            {"sketch": "Sketch001", "axis": "Z", "angle": 360},
        ),
        _revolve_schema(),
        groove,
        mutating=True,
    )
    registry.register(
        "partdesign.loft",
        _with_example(
            "Loft a solid through two or more section sketches in order, e.g. a rectangle and a circle on offset "
            "sketches: smooth or ruled, open or closed; subtractive cuts it out of the solid.",
            {"sketches": ["Sketch", "Sketch001"], "ruled": False},
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["sketches"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "sketches": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Two or more closed section sketches of one body, in loft order; the first is "
                    "the profile.",
                },
                "ruled": {"type": "boolean", "description": "Straight faces between sections (default smooth)."},
                "closed": {"type": "boolean", "description": "Loft back from the last section to the first."},
                "subtractive": _SUBTRACTIVE_PARAM,
            },
        },
        loft,
        mutating=True,
    )
    registry.register(
        "partdesign.pipe",
        _with_example(
            "Sweep a sketch profile along a path (pipe, sweep, tube, handle): the path is a sketch or edges; "
            "subtractive cuts it out of the solid.",
            {"sketch": "Sketch", "path": "Sketch001", "orientation": "standard"},
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["sketch", "path"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "sketch": _SKETCH_PARAM,
                "path": {
                    "type": ["string", "object"],
                    "additionalProperties": False,
                    "required": ["object", "edges"],
                    "properties": {
                        "object": {"type": "string", "description": "Sketch or feature (or body) that owns the edges."},
                        "edges": {"type": "array", "items": {"type": "string"}, "description": 'Edge names such as "Edge3".'},
                    },
                    "description": "Path: a sketch name (all its edges), or {object, edges} for connected edges.",
                },
                "transition": {
                    "type": "string",
                    "enum": list(_TRANSITIONS),
                    "description": "How the sweep turns at sharp path corners; default transformed.",
                },
                "orientation": {
                    "type": "string",
                    "enum": list(_ORIENTATIONS),
                    "description": "How the profile turns along the path: standard (default), fixed (never turns) "
                    "or frenet (follows the path's curvature, for helices).",
                },
                "subtractive": _SUBTRACTIVE_PARAM,
            },
        },
        pipe,
        mutating=True,
    )
    registry.register(
        "partdesign.helix",
        _with_example(
            "Sweep a sketch profile along a helix about an axis (helix, spring, coil, screw thread): by pitch, height "
            "or turns, optionally conical; subtractive cuts it out of the solid (a thread groove). The profile must "
            "fit in one pitch along the axis.",
            {"sketch": "Sketch001", "axis": "V_Axis", "pitch": 4, "height": 20},
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["sketch", "axis"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "sketch": _SKETCH_PARAM,
                "axis": _axis_schema(
                    'Helix axis: "V_Axis" or "H_Axis" (the sketch\'s axes), "X", "Y" or "Z" (the body\'s origin '
                    "axes), or {object, sub} for a straight edge. The profile must stay on one side of it."
                ),
                "mode": {
                    "type": "string",
                    "enum": list(_HELIX_MODES),
                    "description": "Which two sizes you give (default pitch-height); the third follows. "
                    "height-turns-growth makes a conical spiral from growth instead of angle.",
                },
                "pitch": {"type": "number", "minimum": 0, "description": "mm between turns along the axis."},
                "height": {"type": "number", "minimum": 0, "description": "mm along the axis."},
                "turns": {"type": "number", "minimum": 0, "description": "Number of turns."},
                "angle": {
                    "type": "number",
                    "minimum": -89,
                    "maximum": 89,
                    "description": "Cone angle in degrees for a conical spiral: positive grows, negative shrinks; "
                    "default 0. Not in mode height-turns-growth.",
                },
                "growth": {"type": "number", "description": "mm the radius grows per turn; only in mode height-turns-growth."},
                "left_handed": {"type": "boolean", "description": "Turn counter-clockwise along the axis."},
                "reversed": {"type": "boolean", "description": "Go against the axis direction."},
                "subtractive": _SUBTRACTIVE_PARAM,
            },
        },
        helix,
        mutating=True,
    )
    registry.register(
        "partdesign.hole",
        _with_example(
            "Drill holes at the centres of a sketch's circles, arcs and points (hole, drilled, tapped, threaded, "
            "counterbore, countersink, counterdrill): plain by diameter or by thread standard and size (clearance "
            "hole by fit, or threaded at the tap drill size), to a depth or through all, flat or angled drill point, "
            "tapered. Put the sketch on the face to drill.",
            {"sketch": "Sketch001", "thread_type": "iso_metric", "thread_size": "M6x1.0", "threaded": True, "depth": 12},
        ),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["sketch"],
            "properties": {
                "document": DOCUMENT_PARAM,
                "sketch": {
                    "type": "string",
                    "description": "Sketch (inside a body) whose circles, arcs and points mark the hole centres.",
                },
                "diameter": {"type": "number", "minimum": 0, "description": "mm; required unless thread_type."},
                "depth_type": {"type": "string", "enum": ["dimension", "through_all"], "description": "Default dimension."},
                "depth": {"type": "number", "minimum": 0, "description": "mm; required unless depth_type through_all."},
                "drill_point": {"type": "string", "enum": ["flat", "angled"], "description": "Bottom of a blind hole; default angled."},
                "drill_point_angle": {"type": "number", "minimum": 0, "maximum": 180, "description": "Degrees; default 118."},
                "thread_type": {
                    "type": "string",
                    "enum": list(_THREAD_TYPES),
                    "description": "Thread standard; thread_size then sets the diameter.",
                },
                "thread_size": {
                    "type": "string",
                    "description": 'Size as FreeCAD 26.3 lists it for thread_type, e.g. "M6x1.0" (iso_metric), '
                    '"M8x1.0" (iso_metric_fine), "1/4" or "#10" (unc, unf); an unknown size lists the options.',
                },
                "threaded": {
                    "type": "boolean",
                    "description": "Tapped hole at the tap drill diameter; default false, a clearance hole by thread_fit.",
                },
                "model_thread": {"type": "boolean", "description": "Model the real helical thread (slow); default false."},
                "thread_fit": {
                    "type": "string",
                    "description": "Clearance fit of an unthreaded hole: Medium, Fine or Coarse (ISO, BSP); Normal, "
                    "Close or Loose (UNC, UNF, UNEF, NPT); Normal, Close or Wide (BSW, BSF, ISOTyre).",
                },
                "thread_class": {"type": "string", "description": 'Tolerance class, e.g. "6H" (ISO) or "2B" (UNC/UNF).'},
                "thread_direction": {"type": "string", "enum": ["right", "left"], "description": "Default right."},
                "cut_type": {
                    "type": "string",
                    "description": "none (default), counterbore, countersink or counterdrill; with iso_metric also a "
                    'screw standard such as "ISO 4762" or "ISO 10642" that sizes the cut.',
                },
                "cut_diameter": {"type": "number", "minimum": 0, "description": "mm; required for the plain cut types."},
                "cut_depth": {"type": "number", "minimum": 0, "description": "mm; required for counterbore and counterdrill."},
                "countersink_angle": {"type": "number", "minimum": 0, "maximum": 180, "description": "Degrees; default 90."},
                "taper_angle": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 180,
                    "description": "Tapered hole: wall angle in degrees; 90 is straight, below 90 narrows with depth.",
                },
                "reversed": {"type": "boolean", "description": "Drill along the sketch normal instead of against it."},
            },
        },
        hole,
        mutating=True,
    )
    registry.register(
        "partdesign.fillet",
        "Round edges of the body's tip feature with a fillet radius. Pick edges with shape.topology.",
        _dress_up_schema("radius", "Fillet radius in mm."),
        fillet,
        mutating=True,
    )
    registry.register(
        "partdesign.chamfer",
        "Bevel edges of the body's tip feature with an equal-distance chamfer. Pick edges with shape.topology.",
        _dress_up_schema("size", "Chamfer size in mm."),
        chamfer,
        mutating=True,
    )
    registry.register(
        "partdesign.polar_pattern",
        _with_example(
            "Repeat features (e.g. a hole pocket) around an axis: polar or circular pattern, bolt circle. "
            "With angle 360 the occurrences are spread evenly (4 gives 90 degrees apart); with a smaller angle the "
            "first and last copies are angle apart; or give spacing (degrees between copies) or spacings (one per "
            "gap) instead of angle. Counter-clockwise about the axis direction unless reversed. "
            "Model one hole, then pattern its pocket around the bore axis.",
            {"features": ["Pocket"], "axis": "Z", "occurrences": 6},
        ),
        _polar_pattern_schema(),
        polar_pattern,
        mutating=True,
    )
    registry.register(
        "partdesign.linear_pattern",
        _with_example(
            "Repeat features (e.g. a hole pocket) in a row along a direction, or in a grid with direction2: linear "
            "or rectangular pattern. Give one of spacing (between consecutive copies), length (first to last) or "
            "spacings (one per gap), and the same with a 2 suffix for direction2. The copies go along the direction "
            "from the original unless reversed.",
            {"features": ["Pocket"], "direction": "X", "occurrences": 3, "spacing": 40, "direction2": "Y", "occurrences2": 2, "spacing2": 40},
        ),
        _linear_pattern_schema(),
        linear_pattern,
        mutating=True,
    )
    registry.register(
        "partdesign.mirrored",
        _with_example(
            "Mirror features (e.g. a boss or a pocket) across a plane: mirrored copy, symmetric part. The plane is a "
            "body origin plane, a sketch's V_Axis or H_Axis (the plane through it and the sketch normal) or a planar "
            "face.",
            {"features": ["Pad001"], "plane": "YZ"},
        ),
        _transformed_schema(
            ["features", "plane"],
            {
                "plane": {
                    "type": ["string", "object"],
                    "additionalProperties": False,
                    "required": ["object", "sub"],
                    "properties": {
                        "object": {"type": "string", "description": "A sketch, or a feature (or body) that owns the face."},
                        "sub": {"type": "string", "description": '"V_Axis" or "H_Axis" of a sketch, or a face such as "Face6".'},
                    },
                    "description": 'Mirror plane: "XY", "XZ" or "YZ" (the body\'s origin planes), or {object, sub} for '
                    "a sketch axis or a planar face.",
                },
            },
        ),
        mirrored,
        mutating=True,
    )
    registry.register(
        "partdesign.scaled",
        _with_example(
            "Repeat features as scaled copies about their centre: scaled pattern, growing copies. The copies grow "
            "evenly up to factor (3 occurrences with factor 2 give 1x, 1.5x and 2x).",
            {"features": ["Pad001"], "factor": 2, "occurrences": 2},
        ),
        _transformed_schema(
            ["features", "factor", "occurrences"],
            {
                "factor": {"type": "number", "minimum": 0, "description": "Scale of the last copy, > 0."},
                "occurrences": {"type": "integer", "minimum": 2, "maximum": limits.FEATURE_COPIES,
                                "description": "Total count, the original included."},  # fmt: skip
            },
        ),
        scaled,
        mutating=True,
    )
