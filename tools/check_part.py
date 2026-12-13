# SPDX-License-Identifier: LGPL-3.0-only
"""Deterministic checker for the S9 reference parts (phase 0 exit criterion S2).

Usage (S10 lock via the wrapper):
    tools/freecadcmd-locked tools/check_part.py <P1|P2|P3|P4> <file.FCStd>

FreeCADCmd 26.3 passes the arguments after the script path through in sys.argv unchanged, so no
environment variables are needed. Prints one JSON line {part, pass, checks: [{name, expected, actual,
pass}]} and exits 0 on pass, 1 on fail, 2 on bad usage.

The checked solid is the shape of the single PartDesign Body (its Tip, with the body placement). Without
exactly one Body it is the union of the visible solids that are not inside a Body.

Holes are counted per radius as distinct axis lines (a hole can be one or two cylindrical faces), and the
count must be exact. P1 and P2 hole positions are measured in the part's own frame, so they do not depend
on how the agent placed or rotated the part:
- the frame axes are the normals of the planar faces, grouped by direction and weighted by area: the
  heaviest direction, the heaviest one orthogonal to it, and their cross product;
- the axes are ordered by the part's extent along them, smallest first (P1: 8, 60, 100; P2: 40, 50, 80);
- a hole's position is its axis line's coordinates along the two frame axes it is not parallel to,
  measured from the part's bounding box in that frame. The sign of each frame axis is arbitrary, so the
  positions may be measured from either end of each axis (the same end for every hole).
The bbox check alone still uses the world axes (sorted world extents).

P4 is a welded frame (phase 2 S6), read through MaxProFrame's describe hook, so it needs MaxProFrame installed;
without it the verdict fails and says so. Its pieces are the MaxProFrame pieces (describe gives them a length)
that no other piece is made from (an empty "derived"): the End Miter, not the profile under it. Each must have
exactly one miter at end A and one at end B at the expected angle and no unresolved treatment, and their lengths
must match the expected multiset. The BOM and cut-list sheets are found by their layout, as MaxProFrame's
create_bom writes them (their names depend on the agent's choices): a BOM has its 14 column titles A2:N2 and its
piece rows from row 3 (Length in E, Quantity in J, Name in N); a cut list has its 8 column titles A1:H1 and its
piece rows below (Length in D, Quantity in H). Every such sheet must list the pieces' lengths, each row counted
Quantity times. Cells may use a decimal comma.
"""

import importlib
import itertools
import json
import math
import os
import sys

import FreeCAD as App

VOLUME_TOLERANCE = 0.005  # relative
BBOX_TOLERANCE = 0.1  # mm
AXIS_DIGITS = 2  # cylinders are grouped by radius rounded to 0.01
AXIS_TOLERANCE = 0.01  # mm: cylinder faces whose axis lines are this close are one hole
PARALLEL_TOLERANCE = 1e-6  # on the dot product of unit vectors
POSITION_TOLERANCE = 0.1  # mm
BOLT_CIRCLE_TOLERANCE = 0.05  # mm
ANGLE_TOLERANCE = 0.1  # degrees
LENGTH_TOLERANCE = 0.05  # mm
FRAME_ADAPTER = "freecad.maxproframe.agent_tools"
# (row of the column titles, columns, Length column, Quantity column) of the sheets create_bom writes, 0-based.
BOM_LAYOUT = (1, 14, 4, 9)
CUT_LIST_LAYOUT = (0, 8, 3, 7)

PI = math.pi
EXPECTED = {
    # Plate minus four R3 holes minus four R5 corner fillets, all 8 deep.
    "P1": {
        "volume": 100 * 60 * 8 - 4 * PI * 9 * 8 - 4 * (25 - 25 * PI / 4) * 8,
        "bbox": [8, 60, 100],
        "radii": {3: 4, 5: 4},
        # Frame axes 0, 1, 2 = thickness (8), width (60), length (100). None marks the hole's own axis.
        "holes": {"radius": 3, "positions": [[None, 10, 10], [None, 10, 90], [None, 50, 90], [None, 50, 10]]},
    },
    # L section (40x5 + 5x45) x 80, minus two R4 holes through 5, plus the R3 inner fillet.
    "P2": {
        "volume": (40 * 5 + 5 * 45) * 80 - 2 * PI * 16 * 5 + (9 - 9 * PI / 4) * 80,
        "bbox": [40, 50, 80],
        "radii": {4: 2, 3: 1},
        # Frame axes 0, 1, 2 = horizontal leg (40), vertical leg (50), extrusion (80). Each hole is centred on
        # its leg's full outside length and at mid-length (phase 0 L13): through the horizontal leg along
        # axis 1 at 20 of 40, through the vertical leg along axis 0 at 25 of 50.
        "holes": {"radius": 4, "positions": [[20, None, 40], [None, 25, 40]]},
    },
    # Flange R30x8 + hub R15x25, minus the R8 bore through 33 and four R3 holes through 8.
    "P3": {
        "volume": PI * 900 * 8 + PI * 225 * 25 - PI * 64 * 33 - 4 * PI * 9 * 8,
        "bbox": [33, 60, 60],
        "radii": {8: 1, 3: 4, 30: 1, 15: 1},
        "bolt_circle": {"bore": 8, "hole": 3, "count": 4, "radius": 22.5},
    },
    # Welded frame: a 600x400 centreline path of 40x40x3 square tube, the four corners mitered at 45 degrees.
    "P4": {"frame": {"pieces": 4, "miter_angle": 45.0, "lengths": [440.0, 440.0, 640.0, 640.0]}},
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


def _canonical(direction):
    """The unit vector along ``direction`` whose first non-zero component is positive."""
    direction = App.Vector(direction).normalize()
    lead = next(c for c in (direction.x, direction.y, direction.z) if abs(c) > 1e-9)
    return direction * -1 if lead < 0 else direction


def _parallel(a, b):
    return abs(a.dot(b)) > 1 - PARALLEL_TOLERANCE


def _axes(shape):
    """{radius: [(point_on_axis, direction)]} of the cylindrical faces, one entry per distinct axis line."""
    found = {}
    for face in shape.Faces:
        surface = face.Surface
        if type(surface).__name__ != "Cylinder":
            continue
        direction = _canonical(surface.Axis)
        center = App.Vector(surface.Center)
        foot = center - direction * center.dot(direction)  # the axis point closest to the origin
        lines = found.setdefault(round(surface.Radius, AXIS_DIGITS), [])
        if not any(_parallel(d, direction) and (f - foot).Length <= AXIS_TOLERANCE for f, d in lines):
            lines.append((foot, direction))
    return found


def _part_frame(shape):
    """(axes, mins, extents) of the part's own frame, axes ordered by extent; None without two plane directions."""
    groups = []  # [direction, area]
    for face in shape.Faces:
        if type(face.Surface).__name__ != "Plane":
            continue
        normal = _canonical(face.Surface.Axis)
        group = next((g for g in groups if _parallel(g[0], normal)), None)
        if group is None:
            groups.append([normal, face.Area])
        else:
            group[1] += face.Area
    groups.sort(key=lambda g: -g[1])
    if not groups:
        return None
    first = groups[0][0]
    second = next((g[0] for g in groups[1:] if abs(g[0].dot(first)) < PARALLEL_TOLERANCE), None)
    if second is None:
        return None
    axes = [first, second, first.cross(second).normalize()]
    rows = [[a.x, a.y, a.z, 0] for a in axes] + [[0, 0, 0, 1]]
    aligned = shape.copy()
    aligned.transformShape(App.Matrix(*[c for row in rows for c in row]))
    box = aligned.optimalBoundingBox(False, False)
    mins = [box.XMin, box.YMin, box.ZMin]
    extents = [box.XLength, box.YLength, box.ZLength]
    order = sorted(range(3), key=lambda i: extents[i])
    return [axes[i] for i in order], [mins[i] for i in order], [extents[i] for i in order]


def _hole_positions(spec, shape, axes):
    """The ``hole_positions`` check: the holes of spec radius match the spec positions one to one."""
    expected = spec["positions"]
    frame = _part_frame(shape)
    if frame is None:
        return _check("hole_positions", expected, "no part frame: fewer than two plane directions", False)
    frame_axes, mins, extents = frame
    measured = []
    for foot, direction in axes.get(round(spec["radius"], AXIS_DIGITS), []):
        along = next((i for i, a in enumerate(frame_axes) if _parallel(a, direction)), None)
        measured.append([None if i == along else a.dot(foot) - m for i, (a, m) in enumerate(zip(frame_axes, mins))])
    passed = False
    for flips in itertools.product((False, True), repeat=3):
        holes = [[c if c is None or not f else e - c for c, f, e in zip(h, flips, extents)] for h in measured]
        if _matches(holes, expected):
            passed = True
            break
    actual = [[None if c is None else round(c, 3) for c in h] for h in measured]
    return _check("hole_positions", expected, actual, passed)


def _matches(holes, expected):
    """Each hole matches a different expected position within POSITION_TOLERANCE, and none is left over."""
    left = list(expected)
    for hole in holes:
        hit = next((e for e in left if _same_position(hole, e)), None)
        if hit is None:
            return False
        left.remove(hit)
    return not left


def _same_position(hole, expected):
    return all(
        (h is None) == (e is None) and (h is None or abs(h - e) <= POSITION_TOLERANCE) for h, e in zip(hole, expected)
    )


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
        actual = len(axes.get(round(radius, AXIS_DIGITS), []))
        checks.append(_check("radius_%g" % radius, count, actual, actual == count))
    if "holes" in spec:
        checks.append(_hole_positions(spec["holes"], shape, axes))
    bolt = spec.get("bolt_circle")
    if bolt:
        bores = axes.get(round(bolt["bore"], AXIS_DIGITS), [])
        holes = axes.get(round(bolt["hole"], AXIS_DIGITS), [])
        distances = sorted(round(_distance_to_line(p, *bores[0]), 3) for p, _d in holes) if bores else []
        passed = (
            bool(bores)
            and len(distances) >= bolt["count"]
            and all(abs(d - bolt["radius"]) <= BOLT_CIRCLE_TOLERANCE for d in distances)
        )
        checks.append(_check("bolt_circle", "%d x %g" % (bolt["count"], bolt["radius"]), distances, passed))
    return checks


def _frame_checks(spec, doc):
    """The P4 checks after ``file``: MaxProFrame, piece count, end miters, lengths, BOM and cut list."""
    try:
        adapter = importlib.import_module(FRAME_ADAPTER)
    except Exception as exc:  # any failure to load the optional workbench is a failing check, not a crash
        actual = "MaxProFrame cannot be imported: %s: %s" % (type(exc).__name__, exc)
        return [_check("maxproframe", "%s importable" % FRAME_ADAPTER, actual, False)]
    checks = [_check("maxproframe", "%s importable" % FRAME_ADAPTER, FRAME_ADAPTER, True)]
    described = [adapter.describe(obj, doc=doc) for obj in doc.Objects]
    pieces = sorted((d for d in described if "length" in d and not d["derived"]), key=lambda d: d["name"])
    checks.append(_check("pieces", spec["pieces"], len(pieces), len(pieces) == spec["pieces"]))
    problems = [problem for piece in pieces for problem in _miter_problems(piece, spec["miter_angle"])]
    expected = "one miter of %s° ±%s at end A and at end B, no unresolved treatment" % (
        spec["miter_angle"], ANGLE_TOLERANCE)
    checks.append(_check("miters", expected, problems, not problems))
    lengths = _sorted_lengths(piece["length"] for piece in pieces)
    checks.append(_check("lengths", spec["lengths"], lengths, _same_lengths(lengths, spec["lengths"])))
    sheets = [o for o in doc.Objects if o.TypeId == "Spreadsheet::Sheet"]
    for name, layout in (("bom", BOM_LAYOUT), ("cut_list", CUT_LIST_LAYOUT)):
        found = {}
        for sheet in sheets:
            rows = _sheet_lengths(_sheet_rows(sheet), *layout)
            if rows is not None:
                found[sheet.Label] = rows
        actual = found or "no %s sheet" % name.replace("_", "-")
        passed = bool(found) and all(_same_lengths(rows, lengths) for rows in found.values())
        checks.append(_check(name, lengths, actual, passed))
    return checks


def _miter_problems(piece, angle):
    """What keeps ``piece`` (describe's dict) from one ``angle`` miter at each end and nothing unresolved."""
    problems = []
    for end in "AB":
        treatments = piece["ends"][end]
        if [t["type"] for t in treatments] == ["miter"] and abs(treatments[0]["angle"] - angle) <= ANGLE_TOLERANCE:
            continue
        has = ", ".join(
            t["type"] if t.get("angle") is None else "%s %g°" % (t["type"], t["angle"]) for t in treatments
        )
        problems.append("%s: end %s has %s; expected one miter of %s°" % (
            piece["name"], end, has or "no treatment", angle))
    for treatment in piece["unresolved_treatments"]:
        problems.append("%s: unresolved %s: %s" % (piece["name"], treatment["type"], treatment["reason"]))
    return problems


def _sorted_lengths(lengths):
    """The lengths rounded to 0.001, sorted, a missing one (None) last."""
    rounded = [None if length is None else round(length, 3) for length in lengths]
    return sorted(rounded, key=lambda length: (length is None, length or 0.0))


def _same_lengths(actual, expected):
    """Both sorted multisets of lengths match one to one within LENGTH_TOLERANCE."""
    return len(actual) == len(expected) and all(
        a is not None and abs(a - e) <= LENGTH_TOLERANCE for a, e in zip(actual, sorted(expected))
    )


def _sheet_rows(sheet):
    """The text of each non-empty cell of ``sheet``: rows[r][c], 0-based, "" for an empty cell."""
    rows = []
    for address in sheet.getNonEmptyCells():
        letters = address.rstrip("0123456789")
        row = int(address[len(letters):]) - 1
        column = 0
        for letter in letters:
            column = column * 26 + ord(letter) - ord("A") + 1
        rows.extend([] for _ in range(row + 1 - len(rows)))
        rows[row].extend("" for _ in range(column - len(rows[row])))
        rows[row][column - 1] = sheet.getContents(address)
    return rows


def _number(text):
    """The number a cell holds as text (a leading quote and a decimal comma allowed), else None."""
    try:
        return float(text.lstrip("'").replace(",", "."))
    except ValueError:
        return None


def _sheet_lengths(rows, titles, columns, length, quantity):
    """The sorted piece lengths of a sheet with this layout, each row ``quantity`` times; None for another layout."""
    if len(rows) <= titles or len(rows[titles]) < columns or not all(rows[titles][:columns]):
        return None
    lengths = []
    for row in rows[titles + 1 :]:
        if len(row) >= columns and row[columns - 1]:
            count = _number(row[quantity])
            lengths += [_number(row[length])] * (int(count) if count else 1)
    return _sorted_lengths(lengths)


def check(part, path):
    """The verdict dict for reference part ``part`` (P1 to P4) saved at ``path``."""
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
        if "frame" in spec:
            checks = [_check("file", "readable .FCStd", os.path.basename(path), True)]
            checks += _frame_checks(spec["frame"], doc)
            return {"part": part, "pass": all(c["pass"] for c in checks), "checks": checks}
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


def _invoked_as_script():
    """True when this file is the script being run, not a module being imported.

    FreeCADCmd runs a script with __name__ set to the file's base name ("check_part"), not "__main__", and
    with sys.argv = [freecadcmd, <script path>, <args>...]. ``import check_part`` gets the same __name__,
    but then this file is not in sys.argv, so the CLI does not run and the process does not exit.
    """
    if __name__ == "__main__":
        return True
    here = os.path.abspath(__file__)
    return __name__ == "check_part" and any(os.path.abspath(arg) == here for arg in sys.argv)


if _invoked_as_script():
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
