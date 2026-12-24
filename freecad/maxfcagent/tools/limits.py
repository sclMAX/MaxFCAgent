# SPDX-License-Identifier: LGPL-3.0-only
"""How much one call may ask FreeCAD to make (T9, odd/tasks/agent-config.md).

FreeCAD runs a call in its own thread and nothing can stop it: a count with too many digits freezes it for minutes, or
takes the memory of the whole computer. Each limit is far above real work, with the cost FreeCAD 26.3 had near it on a
simple shape, headless on a desktop computer. "Not measured" ones follow the nearest that was. Where one number decides
it is the ``maximum`` of the schema; where several do, ``within`` checks their product or ratio before the call makes
anything. What these cannot bound is in docs/security.md, "Known limits"."""

import math

from ..errors import INVALID_PARAMS, ToolError

COPIES = 5000  # of a box in a Draft, link or CAM array: 3,000 take 4 s and 230 MB, 10,000 take 15 s and 790 MB
FEATURE_COPIES = 2000  # of a hole in a PartDesign pattern: 48 s, 260 MB (1,000: 14 s)
PANELS = 2000  # of a curtain wall: 1,000 take 23 s, 340 MB
BIM_PARTS = 1000  # levels, axes, steps, truss bays (the slowest: 22 s)
GRID_CELLS = 10000  # of a BIM grid: 5 s, 200 MB; also the points of a probe grid (not measured)
AXIS_POINTS = 100000  # crossings of an axis system: 90,000 take 0.1 s
REBARS = 3000  # 8 s, 110 MB
GROOVES = 100  # of a precast pillar: 12 s
PRECAST_HOLES = 200  # of a precast slab: 100 take 4 s, 300 take 29 s
TEETH = 500  # of a gear (21 s) or a sprocket (28 s)
RING_TEETH = 300  # of an internal gear: 45 s, 650 MB
WIRE_TURNS = 10000  # of a helix wire: 14 s; 26.3 makes no more either
SIDES = 3000  # of a prism or a polygon: 5 s; 10,000 take 40 s
SKETCH_SIDES = 500  # of a sketch polygon: 2.5 s; 1,000 take 23 s and 700 MB
TURNS = 160  # of a spiral (0.3 s) or a swept helix (2 s); past about 165 it is minutes: 200 take 80 s
THREAD_TURNS = 300  # of the modelled threads of a hole feature: 100 take 24 s
SAMPLING = 500  # points around a circle of a mesh sphere: 500,000 triangles, 4 s, 320 MB
FACETS = 1000000  # triangles of a mesh cylinder or cone: 1,200,000 take 11 s, 790 MB
SMOOTHING = 1000000000  # passes x triangles: 500 million take 10 s
MIN_ANGLE = 1  # degrees between the triangles of a sphere: 1.2 take 9 s, 0.7 over a minute
CURVED_FACETS = 300000  # triangles of round and freeform faces, of all the objects together: 150,000 take 4 s, 450 MB
_POINTS = 4  # in each direction of a face, where its curvature is read
MEFISTO_CELLS = 20000  # squares of max_length on the faces: 9,600 take 11 s, 38,000 over a minute
NETGEN_CELLS = 100000  # the same for a Netgen surface mesh: 86,000 take 20 s
SEGMENTS = 100  # Netgen elements per edge or radius: 80 take 10 s, 160 take 32 s
FEM_CELLS = 100000  # cubes of max_size in the shape, for FreeCAD's own Netgen: 64,000 take 17 s
CURVE_POINTS = 400  # per edge of a filling: 3 s; 800 take 31 s
SURFACE_SAMPLES = 1000  # along one direction of an extended face: 0.1 s; 10,000 take 4 s and 790 MB
HATCH_LINES = 10000  # face size / scale of a hatch: 4 s, 220 MB
FRAMES = 10000  # of an assembly simulation (GUI only: not measured)
CAM_PASSES = 2000  # depth steps x side passes of an operation: 1,000 take 12 to 15 s, 3,000 take 44 s
CAM_TURNS = 10000  # of a helix (5 s) or a thread (not measured), all its holes together
DRESSUP_COPIES = 1000  # of a dressup array: 10 s, and the time grows with their square
SURFACE_POINTS = 5000000  # height samples of a 3D surface: 1.1 million take 11 s
WATERLINE_SAMPLES = 2000  # stock side / sample interval of a waterline: 1,560 take 13 s, 630 MB; 5,000 over two minutes
PATH_PIECES = 100000  # pieces a dressup cuts a path into: 35 s


def within(path, count, limit, what, advice):
    """An ``invalid_params`` error at ``path`` unless ``count`` (it may be an estimate) is at most ``limit``."""
    if not count <= limit:  # NaN too
        raise ToolError(
            INVALID_PARAMS,
            "%s: asks for %s %s, more than the limit of %d that keeps FreeCAD from freezing; %s"
            % (path, "about %d" % count if count < 1e15 else "over 1e15", what, limit, advice),
            {"path": path, "limit": limit},
        )


def ratio(size, step):
    """How many times ``step`` fits in ``size``, also for a step so small that its square or cube is 0."""
    return size / step if step else math.inf


def cells(size, step, dimensions):
    """How many squares (2 dimensions) or cubes (3) with the side ``step`` fill ``size``, an area or a volume."""
    for _ in range(dimensions):
        size = ratio(size, step)
    return size


def ring_copies(rings, radial, tangential):
    """Copies of a circular array with ``rings`` rings around the centre copy."""
    return 1 + ratio(math.pi * radial * rings * (rings + 1), tangential)


def _bending(face):
    """The mean curvature that decides the triangles of ``face``, 1/mm. 26.3 cuts a B-spline or an extruded curve as fine
    along its straight direction as along the other, so there it is the larger of the two; else their geometric mean."""
    both = type(face.Surface).__name__ in ("Sphere", "Toroid", "SurfaceOfRevolution")
    low_u, high_u, low_v, high_v = face.ParameterRange
    found = []
    for i in range(_POINTS):
        for j in range(_POINTS):
            u, v = low_u + (high_u - low_u) * (i + 0.5) / _POINTS, low_v + (high_v - low_v) * (j + 0.5) / _POINTS
            try:
                a, b = face.curvatureAt(u, v)
            # Audited: a sample point without a curvature is left out of an estimate, nothing is hidden
            # (added nosec B112)
            except Exception:  # none there: a corner of the surface  # nosec B112
                continue
            found.append(math.sqrt(abs(a * b)) if both else max(abs(a), abs(b)))
    return sum(found) / len(found) if found else 0


def curved_facets(shape, deflection, relative=False):
    """About how many triangles a tessellation makes of round and freeform faces, from half to twice 26.3's count; flat
    faces, cylinders and cones stay cheap at any deflection. With ``relative`` the deflection of a face is that part of
    the mean size of its edges."""
    total = 0
    for face in shape.Faces:
        if type(face.Surface).__name__ in ("Plane", "Cylinder", "Cone"):
            continue
        sizes = [edge.BoundBox.DiagonalLength for edge in face.Edges if edge.Length] if relative else []
        scale = sum(sizes) / len(sizes) if sizes else 1
        total += ratio(0.8 * face.Area * _bending(face), deflection * scale)
    return total
