# SPDX-License-Identifier: LGPL-3.0-only
"""Deterministic checker for the S9 reference parts (phase 0 exit criterion S2).

Usage (S10 lock via the wrapper):
    tools/freecadcmd-locked tools/check_part.py <P1|P2|P3> <file.FCStd>

FreeCADCmd 26.3 passes the arguments after the script path through in sys.argv unchanged, so no
environment variables are needed. Prints one JSON line {part, pass, checks: [{name, expected, actual,
pass}]} and exits 0 on pass, 1 on fail, 2 on bad usage.

The checked solid is the shape of the single PartDesign Body (its Tip, with the body placement). Without
exactly one Body it is the union of the visible solids that are not inside a Body.
"""

import json
import math
import os
import sys

import FreeCAD as App

VOLUME_TOLERANCE = 0.005  # relative
BBOX_TOLERANCE = 0.1  # mm
AXIS_DIGITS = 2  # cylinders are grouped by radius and axis line rounded to 0.01
BOLT_CIRCLE_TOLERANCE = 0.05  # mm

PI = math.pi
EXPECTED = {
    # Plate minus four R3 holes minus four R5 corner fillets, all 8 deep.
    "P1": {
        "volume": 100 * 60 * 8 - 4 * PI * 9 * 8 - 4 * (25 - 25 * PI / 4) * 8,
        "bbox": [8, 60, 100],
        "radii": {3: 4, 5: 4},
    },
    # L section (40x5 + 5x45) x 80, minus two R4 holes through 5, plus the R3 inner fillet.
    "P2": {
        "volume": (40 * 5 + 5 * 45) * 80 - 2 * PI * 16 * 5 + (9 - 9 * PI / 4) * 80,
        "bbox": [40, 50, 80],
        "radii": {4: 2, 3: 1},
    },
    # Flange R30x8 + hub R15x25, minus the R8 bore through 33 and four R3 holes through 8.
    "P3": {
        "volume": PI * 900 * 8 + PI * 225 * 25 - PI * 64 * 33 - 4 * PI * 9 * 8,
        "bbox": [33, 60, 60],
        "radii": {8: 1, 3: 4, 30: 1, 15: 1},
        "bolt_circle": {"bore": 8, "hole": 3, "count": 4, "radius": 22.5},
    },
}


def _check(name, expected, actual, passed):
    return {"name": name, "expected": expected, "actual": actual, "pass": bool(passed)}


def _open(path):
    path = os.path.abspath(path)
    for doc in App.listDocuments().values():
        if doc.FileName and os.path.abspath(doc.FileName) == path:
            return doc, False
    return App.openDocument(path), True


def _final_shape(doc):
    bodies = [o for o in doc.Objects if o.isDerivedFrom("PartDesign::Body")]
    if len(bodies) == 1:
        return bodies[0].Shape
    shapes = [
        o.Shape
        for o in doc.Objects
        if getattr(o, "Visibility", False)
        and hasattr(getattr(o, "Shape", None), "Solids")
        and o.Shape.Solids
        and not _in_body(o)
    ]
    if not shapes:
        return None
    return shapes[0].fuse(shapes[1:]) if len(shapes) > 1 else shapes[0]


def _in_body(obj):
    parent = obj.getParentGeoFeatureGroup()
    return parent is not None and parent.isDerivedFrom("PartDesign::Body")


def _axes(shape):
    """{radius: {axis_key: (point_on_axis, direction)}} of the cylindrical faces, one entry per axis line."""
    found = {}
    for face in shape.Faces:
        surface = face.Surface
        if type(surface).__name__ != "Cylinder":
            continue
        direction = App.Vector(surface.Axis).normalize()
        lead = next(c for c in (direction.x, direction.y, direction.z) if abs(c) > 1e-9)
        if lead < 0:
            direction = direction * -1
        center = App.Vector(surface.Center)
        foot = center - direction * center.dot(direction)  # the axis point closest to the origin
        key = tuple(round(c, AXIS_DIGITS) + 0.0 for c in (direction.x, direction.y, direction.z, foot.x, foot.y, foot.z))
        found.setdefault(round(surface.Radius, AXIS_DIGITS), {})[key] = (foot, direction)
    return found


def _distance_to_line(point, line_point, direction):
    offset = point - line_point
    return (offset - direction * offset.dot(direction)).Length


def _shape_checks(spec, shape):
    checks = [_check("valid", True, shape.isValid(), shape.isValid())]
    checks.append(_check("solids", 1, len(shape.Solids), len(shape.Solids) == 1))
    volume = shape.Volume
    checks.append(
        _check(
            "volume",
            round(spec["volume"], 2),
            round(volume, 2),
            abs(volume - spec["volume"]) <= VOLUME_TOLERANCE * spec["volume"],
        )
    )
    box = shape.BoundBox
    dims = sorted([box.XLength, box.YLength, box.ZLength])
    checks.append(
        _check(
            "bbox",
            spec["bbox"],
            [round(d, 3) for d in dims],
            all(abs(a - e) <= BBOX_TOLERANCE for a, e in zip(dims, spec["bbox"])),
        )
    )
    axes = _axes(shape)
    for radius, count in spec["radii"].items():
        actual = len(axes.get(round(radius, AXIS_DIGITS), {}))
        checks.append(_check("radius_%g" % radius, ">= %d" % count, actual, actual >= count))
    bolt = spec.get("bolt_circle")
    if bolt:
        bores = list(axes.get(round(bolt["bore"], AXIS_DIGITS), {}).values())
        holes = list(axes.get(round(bolt["hole"], AXIS_DIGITS), {}).values())
        distances = sorted(round(_distance_to_line(p, *bores[0]), 3) for p, _d in holes) if bores else []
        passed = (
            bool(bores)
            and len(distances) >= bolt["count"]
            and all(abs(d - bolt["radius"]) <= BOLT_CIRCLE_TOLERANCE for d in distances)
        )
        checks.append(_check("bolt_circle", "%d x %g" % (bolt["count"], bolt["radius"]), distances, passed))
    return checks


def check(part, path):
    """The verdict dict for reference part ``part`` (P1, P2 or P3) saved at ``path``."""
    if part not in EXPECTED:
        raise ValueError("unknown part %r; expected one of %s" % (part, ", ".join(sorted(EXPECTED))))
    spec = EXPECTED[part]
    try:
        doc, opened = _open(path)
    except Exception as exc:  # FreeCAD raises plain Exception/OSError for unreadable files
        checks = [_check("file", "readable .FCStd", "%s: %s" % (type(exc).__name__, exc), False)]
        return {"part": part, "pass": False, "checks": checks}
    try:
        doc.recompute()
        shape = _final_shape(doc)
        if shape is None or shape.isNull():
            checks = [_check("file", "a body or visible solid", "no solid found", False)]
        else:
            checks = [_check("file", "readable .FCStd", os.path.basename(path), True)] + _shape_checks(spec, shape)
    finally:
        if opened:
            App.closeDocument(doc.Name)
    return {"part": part, "pass": all(c["pass"] for c in checks), "checks": checks}


def run(part, path):
    """Print the verdict as one JSON line; return the exit code."""
    verdict = check(part, path)
    print(json.dumps(verdict))
    return 0 if verdict["pass"] else 1


def _script_args():
    here = os.path.abspath(__file__)
    for index, arg in enumerate(sys.argv):
        if os.path.abspath(arg) == here:
            return sys.argv[index + 1 :]
    return sys.argv[1:]


def main():
    args = _script_args()
    if len(args) != 2 or args[0] not in EXPECTED:
        print("usage: freecadcmd tools/check_part.py <%s> <file.FCStd>" % "|".join(sorted(EXPECTED)))
        return 2
    return run(args[0], args[1])


# FreeCADCmd runs a script file with __name__ set to the file's base name, not "__main__". The test suite
# loads this file under another module name, so main() does not run there.
if __name__ in ("__main__", "check_part"):
    try:
        code = main()
    except BaseException:
        import traceback

        traceback.print_exc()
        code = 2
    sys.stdout.flush()
    sys.stderr.flush()
    # FreeCADCmd drops buffered output on sys.exit; flush, then leave hard.
    os._exit(code)
