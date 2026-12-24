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
that no other piece is made from (an empty "derived"): the End Miter, not the profile under it. Each must be of the
requested tube (describe's catalog "family" and "size"), have exactly one miter at end A and one at end B at the
expected angle and no unresolved treatment, and their lengths must match the expected multiset. The agent may leave any object in the document: a describe that raises or
gives no dict, a piece without its lists, or any other error is a failing check naming the object, never a crash.
The BOM and cut-list sheets are found by their layout, as MaxProFrame's create_bom writes them (their names depend
on the agent's choices); see BOM_LAYOUT and CUT_LIST_LAYOUT. Every such sheet must list the pieces' lengths, each
row counted Quantity times; a Quantity that is not a whole number of at least 1, or a Length that is not a number,
is a failing check naming the sheet and the row. Cells may use a decimal comma.
"""

import collections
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
# A sheet as MaxProFrame's create_bom writes it (make_bom, make_cut_list), rows and columns 0-based. The sheet has
# this layout when its ``titles`` row fills its first ``columns`` cells and the ``length`` and ``quantity`` cells of
# that row hold the titles "Length" and "Quantity" (as create_bom writes them, maybe translated). Its piece rows are
# the rows below that fill any of the ``sentinel`` cells; the other rows of the sheet (a Parts table, stock
# statistics, the legend, blank separators) leave them all empty.
Layout = collections.namedtuple("Layout", "titles columns length quantity sentinel")
# BOM: "Profiles" in A1, 14 titles in A2:N2, piece rows from row 3 recognised by their Name in N.
BOM_LAYOUT = Layout(titles=1, columns=14, length=4, quantity=9, sentinel=(13,))
# Cut list: 8 titles in A1:H1, piece rows below recognised by a cell right of Length (E:H: both cut angles, Ends,
# Quantity), so a row with an empty Quantity is still one; stock statistics and the legend fill only A:D.
CUT_LIST_LAYOUT = Layout(titles=0, columns=8, length=3, quantity=7, sentinel=(4, 5, 6, 7))
LENGTH_TITLE = "Length"
QUANTITY_TITLE = "Quantity"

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
    # Welded frame: a 600x400 centreline path of 40x40x3 square tube, the four corners mitered at 45 degrees. Each
    # mitered piece runs out to the outer corners, so its length is its path length plus the 40 mm tube width. The tube
    # is named as MaxProFrame's catalog names 40x40x3 square hollow tube.
    "P4": {"frame": {"pieces": 4, "tube": {"family": "Square Hollow", "size": "40x3.0"}, "miter_angle": 45.0,
                     "lengths": [440.0, 440.0, 640.0, 640.0]}},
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
    """The P4 checks after ``file``: MaxProFrame, describe, piece count, tube, end miters, lengths, BOM and cut list.

    An unexpected error ends the checks with a failing ``frame`` check naming the object it was checking.
    """
    try:
        adapter = importlib.import_module(FRAME_ADAPTER)
    except Exception as exc:  # any failure to load the optional workbench is a failing check, not a crash
        actual = "MaxProFrame cannot be imported: %s: %s" % (type(exc).__name__, exc)
        return [_check("maxproframe", "%s importable" % FRAME_ADAPTER, actual, False)]
    checks = [_check("maxproframe", "%s importable" % FRAME_ADAPTER, FRAME_ADAPTER, True)]
    where = doc.Name
    try:
        pieces, describe_problems = [], []
        for obj in doc.Objects:
            where = obj.Name
            piece = _described_piece(adapter, obj, doc, describe_problems)
            if piece is not None:
                pieces.append(piece)
        pieces.sort(key=lambda piece: str(piece["name"]))
        expected = "a dict for every object; a list of derived and a numeric length for every piece"
        checks.append(_check("describe", expected, describe_problems, not describe_problems))
        checks.append(_check("pieces", spec["pieces"], len(pieces), len(pieces) == spec["pieces"]))
        tube_problems = []
        for piece in pieces:
            where = piece["name"]
            tube_problems += _tube_problems(piece, spec["tube"])
        checks.append(_check("tube", _tube_text(spec["tube"]), tube_problems, not tube_problems))
        miter_problems = []
        for piece in pieces:
            where = piece["name"]
            miter_problems += _miter_problems(piece, spec["miter_angle"])
        expected = "one miter of %s° ±%s at end A and at end B, no unresolved treatment" % (
            spec["miter_angle"], ANGLE_TOLERANCE)
        checks.append(_check("miters", expected, miter_problems, not miter_problems))
        piece_lengths = _sorted_lengths(piece["length"] for piece in pieces)
        checks.append(_check("lengths", spec["lengths"], piece_lengths,
                             _same_lengths(piece_lengths, spec["lengths"])))
        sheets = [o for o in doc.Objects if o.TypeId == "Spreadsheet::Sheet"]
        for name, layout in (("bom", BOM_LAYOUT), ("cut_list", CUT_LIST_LAYOUT)):
            found, passed = {}, True
            for sheet in sheets:
                where = sheet.Label
                result = _sheet_lengths(sheet, layout)
                if result is not None:
                    listed_lengths, row_problems = result
                    found[sheet.Label] = row_problems or listed_lengths
                    passed = passed and not row_problems and _same_lengths(listed_lengths, piece_lengths)
            actual = found or "no %s sheet" % name.replace("_", "-")
            checks.append(_check(name, piece_lengths, actual, bool(found) and passed))
    except Exception as exc:  # whatever the agent left in the document, the verdict names it instead of crashing
        checks.append(_check("frame", "no error while checking the frame", "%s: %s: %s" % (
            where, type(exc).__name__, exc), False))
    return checks


def _described_piece(adapter, obj, doc, problems):
    """describe's dict of ``obj`` if it is a frame piece (a length, no derived), else None; adds to ``problems``."""
    try:
        described = adapter.describe(obj, doc=doc)
    except Exception as exc:
        problems.append("%s: describe raised %s: %s" % (obj.Name, type(exc).__name__, exc))
        return None
    if not isinstance(described, dict):
        problems.append("%s: describe returned %s, not a dict" % (obj.Name, type(described).__name__))
        return None
    if "length" not in described:
        return None  # not a frame piece
    if not isinstance(described.get("derived"), list):
        problems.append("%s: describe gave a length but no list of derived" % obj.Name)
        return None
    if described["derived"]:
        return None  # another piece is made from it: the profile under an End Miter
    piece = dict(described, name=described.get("name", obj.Name))
    if not _is_number(piece["length"]):
        problems.append("%s: describe gave the length %r, not a number" % (obj.Name, piece["length"]))
        piece["length"] = None
    return piece


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _tube_text(tube):
    """"Square Hollow 40x3.0": the family and size of a tube spec or a describe dict, for a report."""
    return "%s %s" % (tube.get("family"), tube.get("size"))


def _tube_problems(piece, tube):
    """["<piece>: <found tube>"] if ``piece`` (describe's dict) is not of family and size ``tube``, else []."""
    if piece.get("family") == tube["family"] and piece.get("size") == tube["size"]:
        return []
    return ["%s: %s" % (piece.get("name"), _tube_text(piece))]


def _miter_problems(piece, angle):
    """What keeps ``piece`` (describe's dict) from one ``angle`` miter at each end and nothing unresolved."""
    name = piece.get("name")
    problems = []
    ends = piece.get("ends")
    for end in "AB":
        treatments = ends.get(end) if isinstance(ends, dict) else None
        if not isinstance(treatments, list) or not all(isinstance(t, dict) for t in treatments):
            problems.append("%s: describe gave no list of treatments for end %s" % (name, end))
            continue
        found = treatments[0].get("angle") if [t.get("type") for t in treatments] == ["miter"] else None
        if _is_number(found) and abs(found - angle) <= ANGLE_TOLERANCE:
            continue
        has = ", ".join(_treatment_text(t) for t in treatments)
        problems.append("%s: end %s has %s; expected one miter of %s°" % (name, end, has or "no treatment", angle))
    unresolved = piece.get("unresolved_treatments")
    if not isinstance(unresolved, list):
        problems.append("%s: describe gave no list of unresolved_treatments" % name)
        unresolved = []
    for treatment in unresolved:
        if isinstance(treatment, dict):
            problems.append("%s: unresolved %s: %s" % (name, treatment.get("type"), treatment.get("reason")))
        else:
            problems.append("%s: unresolved %r" % (name, treatment))
    return problems


def _treatment_text(treatment):
    """"miter 45°", "miter without angle" or the type alone, for a problem message."""
    kind, angle = treatment.get("type"), treatment.get("angle")
    if _is_number(angle):
        return "%s %g°" % (kind, angle)
    if kind == "miter":
        return "miter without angle" if angle is None else "miter with angle %r" % (angle,)
    return str(kind)


def _sorted_lengths(lengths):
    """The lengths rounded to 0.001, sorted, a missing one (None) last."""
    rounded = [None if length is None else round(length, 3) for length in lengths]
    return sorted(rounded, key=lambda length: (length is None, length or 0.0))


def _same_lengths(actual, expected):
    """Both sorted multisets of lengths match one to one within LENGTH_TOLERANCE; a missing one (None) never does."""
    return len(actual) == len(expected) and all(
        a is not None and e is not None and abs(a - e) <= LENGTH_TOLERANCE
        for a, e in zip(actual, _sorted_lengths(expected))
    )


def _sheet_rows(sheet):
    """The text of each non-empty cell of ``sheet``: rows[r][c], 0-based, "" for an empty cell.

    getContents gives a text cell with a leading quote ("'Length"); it is dropped, as MaxProFrame's make_bom does.
    """
    rows = []
    for address in sheet.getNonEmptyCells():
        letters = address.rstrip("0123456789")
        row = int(address[len(letters):]) - 1
        column = 0
        for letter in letters:
            column = column * 26 + ord(letter) - ord("A") + 1
        rows.extend([] for _ in range(row + 1 - len(rows)))
        rows[row].extend("" for _ in range(column - len(rows[row])))
        rows[row][column - 1] = sheet.getContents(address).removeprefix("'")
    return rows


def _number(text):
    """The finite number a cell holds as text (a leading quote and a decimal comma allowed), else None."""
    try:
        number = float(text.lstrip("'").replace(",", "."))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _title(text):
    """The column titles create_bom may write for ``text``: as is, or as FreeCAD translates it for MaxProFrame."""
    return {text, App.Qt.translate("MaxProFrame", text)}


def _sheet_lengths(sheet, layout):
    """(sorted piece lengths, problems) of ``sheet`` if it has ``layout``, each row Quantity times; else None.

    A row whose Quantity is not a whole number of at least 1 or whose Length is not a number adds a problem naming
    the sheet and the row instead of lengths.
    """
    rows = _sheet_rows(sheet)
    titles = rows[layout.titles] if len(rows) > layout.titles else []
    if (
        len(titles) < layout.columns
        or not all(titles[: layout.columns])
        or titles[layout.length] not in _title(LENGTH_TITLE)
        or titles[layout.quantity] not in _title(QUANTITY_TITLE)
    ):
        return None
    lengths, problems = [], []
    for index in range(layout.titles + 1, len(rows)):
        row = rows[index] + [""] * (layout.columns - len(rows[index]))
        if not any(row[column] for column in layout.sentinel):
            continue
        count, length = _number(row[layout.quantity]), _number(row[layout.length])
        if count is None or count < 1 or count != int(count):
            problems.append("%s row %d: Quantity %r is not a whole number of at least 1" % (
                sheet.Label, index + 1, row[layout.quantity]))
        elif length is None:
            problems.append("%s row %d: Length %r is not a number" % (sheet.Label, index + 1, row[layout.length]))
        else:
            lengths += [length] * int(count)
    return _sorted_lengths(lengths), problems


def check(part, path):
    """The verdict dict for reference part ``part`` (P1 to P4) saved at ``path``."""
    if part not in EXPECTED:
        raise ValueError("unknown part %r; expected one of %s" % (part, ", ".join(sorted(EXPECTED))))
    spec = EXPECTED[part]
    try:
        doc, opened = _open(path)
    except Exception as exc:  # FreeCAD raises plain Exception/OSError for unreadable files
        checks = [_check("file", "readable .FCStd", "%s: %s" % (type(exc).__name__, exc), False)]
        # Audited: "pass" is the key of a verdict, not a password (added nosec B105)
        return {"part": part, "pass": False, "checks": checks}  # nosec B105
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
