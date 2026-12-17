# SPDX-License-Identifier: LGPL-3.0-only
"""partdesign.draft, thickness and defeaturing: dress-ups on faces of the body's tip (wave 1, T6)."""

from .. import refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, INVALID_PARAMS, ToolError
from .document import DOCUMENT_PARAM
from .partdesign import _MIN_VOLUME, _axis_link, _axis_schema, _checked_solid, _plane_link, _with_example

# Tool names -> FreeCAD 26.3 Thickness enumerations.
_MODES = {"skin": "Skin", "pipe": "Pipe", "recto_verso": "RectoVerso"}
_JOINS = {"arc": "Arc", "intersection": "Intersection"}

_DRAFT_HINT = (
    "The angle is too steep or the neutral plane does not cut the faces (or the pull direction lies along "
    "them); use a smaller angle, another neutral plane or no pull direction."
)
_THICKNESS_HINT = "The wall is too thick for the part or the faces are not adjacent; reduce value or pick other faces."
_DEFEATURING_HINT = (
    "The faces cannot be removed cleanly; pick all the faces of one feature (e.g. a fillet's round face or a "
    "hole's wall) so the neighbouring faces can close the gap."
)


def _tip_faces(doc, params, kind):
    """(body, tip feature, face names) for a dress-up of ``kind`` on the faces of the body's tip."""
    base = refs.feature(refs.find_object(doc, params["object"]))
    owner = refs.body_of(base, "params.object")
    if owner.Tip != base:
        raise ToolError(
            BAD_REFERENCE,
            "params.object: %s applies to the tip of body %s, which is %s, not %s"
            % (kind, owner.Name, owner.Tip.Name if owner.Tip else None, base.Name),
            {"path": "params.object", "options": [owner.Name, owner.Tip.Name] if owner.Tip else [owner.Name]},
        )
    if not params["faces"]:
        raise ToolError(INVALID_PARAMS, "params.faces: give at least one face", {"path": "params.faces"})
    faces = [refs.subelement(base, f, "params.faces[%d]" % i, ("Face",)) for i, f in enumerate(params["faces"])]
    return owner, base, faces


def _changed(tool, feature, base, hint):
    """FreeCAD 26.3 returns the base shape unchanged when a thickness or defeaturing fails; that is an error."""
    shape, before = feature.Shape, base.Shape
    if abs(shape.Volume - before.Volume) <= _MIN_VOLUME and len(shape.Faces) == len(before.Faces):
        raise ToolError(EXECUTION_ERROR, "%s: leaves the shape unchanged. %s" % (tool, hint), {"status": "unchanged"})


def _result(feature, owner):
    return {"name": feature.Name, "label": feature.Label, "body": owner.Name}


def draft(params):
    angle = params["angle"]
    if not 0 < angle < 90:
        raise ToolError(INVALID_PARAMS, "params.angle: must be > 0 and < 90, got %s" % angle, {"path": "params.angle"})
    doc = refs.find_document(params.get("document"))
    owner, base, faces = _tip_faces(doc, params, "draft")
    ref = params["neutral_plane"]
    if isinstance(ref, str):
        plane = _plane_link(doc, owner, ref, "params.neutral_plane")
    else:
        face_owner = refs.feature(refs.find_object(doc, ref["object"], "params.neutral_plane.object"))
        plane = (face_owner, [refs.subelement(face_owner, ref["sub"], "params.neutral_plane.sub", ("Face",))])
    pull = params.get("pull_direction")
    pull = None if pull is None else _axis_link(doc, owner, pull, "params.pull_direction")
    feature = owner.newObject("PartDesign::Draft", "Draft")
    feature.Base = (base, faces)
    feature.Angle = angle
    feature.NeutralPlane = plane
    if pull is not None:
        feature.PullDirection = pull
    feature.Reversed = params.get("reversed", False)
    _checked_solid("partdesign.draft", feature, _DRAFT_HINT)
    return _result(feature, owner)


def thickness(params):
    value = params["value"]
    if value <= 0:
        raise ToolError(INVALID_PARAMS, "params.value: must be > 0, got %s" % value, {"path": "params.value"})
    doc = refs.find_document(params.get("document"))
    owner, base, faces = _tip_faces(doc, params, "thickness")
    feature = owner.newObject("PartDesign::Thickness", "Thickness")
    feature.Base = (base, faces)
    feature.Value = value
    feature.Mode = _MODES[params.get("mode", "skin")]
    feature.Join = _JOINS[params.get("join", "arc")]
    feature.Intersection = params.get("intersection", False)
    # FreeCAD's Reversed=True (its default) keeps the outer faces and grows the wall inward.
    feature.Reversed = not params.get("reversed", False)
    _checked_solid("partdesign.thickness", feature, _THICKNESS_HINT)
    _changed("partdesign.thickness", feature, base, _THICKNESS_HINT)
    return _result(feature, owner)


def defeaturing(params):
    doc = refs.find_document(params.get("document"))
    owner, base, faces = _tip_faces(doc, params, "defeaturing")
    feature = owner.newObject("PartDesign::Defeaturing", "Defeaturing")
    feature.Base = (base, faces)
    _checked_solid("partdesign.defeaturing", feature, _DEFEATURING_HINT)
    _changed("partdesign.defeaturing", feature, base, _DEFEATURING_HINT)
    return _result(feature, owner)


_OBJECT = {"type": "string", "description": "The body or its tip feature."}
_FACES = {"type": "array", "items": {"type": "string"}, "description": 'Face names such as "Face3"; pick with shape.topology.'}


def _faces_schema(required, properties):
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["object", "faces"] + required,
        "properties": dict({"document": DOCUMENT_PARAM, "object": _OBJECT, "faces": _FACES}, **properties),
    }


def register(registry):
    registry.register(
        "partdesign.draft",
        _with_example(
            "Tilt faces of the body's tip by a draft angle about a neutral plane, e.g. side walls of a moulded or "
            "cast part. The faces keep their line on the neutral plane and lean inward away from it (reversed "
            "leans them outward). The pull direction defaults to the neutral plane's normal.",
            {"object": "Pad", "faces": ["Face1", "Face2", "Face3", "Face4"], "angle": 5, "neutral_plane": "XY"},
        ),
        _faces_schema(
            ["angle", "neutral_plane"],
            {
                "angle": {"type": "number", "description": "Degrees, > 0 and < 90."},
                "neutral_plane": {
                    "type": ["string", "object"],
                    "additionalProperties": False,
                    "required": ["object", "sub"],
                    "properties": {
                        "object": {"type": "string", "description": "Feature (or body) that owns the face."},
                        "sub": {"type": "string", "description": 'A planar face such as "Face5".'},
                    },
                    "description": 'Plane where the faces keep their size: "XY", "XZ" or "YZ" (the body\'s origin '
                    "planes), or {object, sub} for a planar face. It must cut or touch the faces.",
                },
                "pull_direction": _axis_schema(
                    'Optional: "X", "Y" or "Z" (the body\'s origin axes) or {object, sub} for a straight edge, '
                    "across the faces."
                ),
                "reversed": {"type": "boolean", "description": "Lean the faces outward instead of inward."},
            },
        ),
        draft,
        mutating=True,
    )
    registry.register(
        "partdesign.thickness",
        _with_example(
            "Hollow the body's tip into a shell with walls of thickness value, removing the given faces to open "
            "it: thickness, shell, hollow box. The wall grows inward from the outer faces unless reversed.",
            {"object": "Pad", "faces": ["Face6"], "value": 1},
        ),
        _faces_schema(
            ["value"],
            {
                "value": {"type": "number", "minimum": 0, "description": "Wall thickness in mm, > 0."},
                "mode": {
                    "type": "string",
                    "enum": list(_MODES),
                    "description": "skin (default): a wall from the faces; pipe: tube-like offset; recto_verso: the "
                    "wall is centred on the faces.",
                },
                "join": {
                    "type": "string",
                    "enum": list(_JOINS),
                    "description": "How offset faces meet: arc (default, rounded outer corners) or intersection "
                    "(sharp corners).",
                },
                "intersection": {"type": "boolean", "description": "Let the offset handle self-intersections."},
                "reversed": {"type": "boolean", "description": "Grow the wall outward instead of inward."},
            },
        ),
        thickness,
        mutating=True,
    )
    registry.register(
        "partdesign.defeaturing",
        _with_example(
            "Remove faces from the body's tip and heal the solid: defeaturing, delete a fillet, chamfer, hole or "
            "boss by its faces, e.g. on an imported part. The neighbouring faces grow to close the gap.",
            {"object": "Fillet", "faces": ["Face3"]},
        ),
        _faces_schema([], {}),
        defeaturing,
        mutating=True,
    )
