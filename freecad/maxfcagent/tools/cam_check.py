# SPDX-License-Identifier: LGPL-3.0-only
"""CAM check tools: cam.sanity, cam.inspect and cam.simulate (wave 4, T9, odd/tasks/wave4-cam.md). All three
are read-only: they never change the document, open a browser or reach a machine.

26.3 facts these tools rely on (probed headless):
- ``CAMSanity.validate_job`` returns (all, critical) squawks without images or HTML. The HTML report is built
  the same way, with the ``DummyImageBuilder`` and a temp dir as its image location: ``CAMSanity(job, file)``
  in the GUI moves the 3D view to capture PNGs and ``CAM_Sanity`` opens the report in a browser.
- ``PathSimulator.PathSim`` (the CAM_Simulator voxel engine) runs headless. It ignores drilling cycles (a G81
  removed nothing), so they are applied as rapid, plunge and retract like CAM_Simulator does; arcs are applied
  as they are. ``GetResultMesh`` gives two open meshes (uncut and cut surfaces) of a height field: their
  ``Volume`` is not the material volume, so the volume under them is integrated facet by facet. Their points
  are in global coordinates on the simulator's grid (cell edges at the stock's XMin/YMin plus whole cells),
  and flat areas are merged into large facets, so the stock top is read at cell centres by rasterizing them.
"""

import tempfile

import FreeCAD as App
import numpy

from .. import refs
from ..errors import EXECUTION_ERROR, ToolError
from . import cam_common as cam
from .cam_common import invalid
from .document import DOCUMENT_PARAM
from .partdesign import _with_example
from .safe_write import check_target, write_atomic

_MOVES = ("G0", "G00", "G1", "G01", "G2", "G02", "G3", "G03")
_CYCLES = ("G73", "G74", "G81", "G82", "G83", "G84", "G85", "G88", "G89")
_LIMIT = 200


def _job(params):
    return cam.find_job(refs.find_document(params.get("document")), params.get("job"))


def _controller(op):
    return cam.cam_module("Path.Dressup.Utils").toolController(op)


def _active(job, what):
    """The Job's active top-level operations and the names of the inactive ones; none is an error."""
    ops = [op for op in job.Operations.Group if getattr(op, "Active", True)]
    if not ops:
        raise invalid("params.job", "Job %s has no active operations to %s; add one with a cam.* operation tool "
                      "(cam.profile, cam.pocket...) or activate one" % (job.Name, what))  # fmt: skip
    return ops, [op.Name for op in job.Operations.Group if op not in ops]


def sanity(params):
    job = _job(params)
    path = params.get("path")
    if path is not None:
        check_target(path, (".html",), params.get("overwrite", False))
    module = cam.cam_module("Path.Main.Sanity.Sanity")
    squawks, critical = module.CAMSanity.validate_job(job)
    result = {
        "job": job.Name,
        "squawks": [{"type": s["squawkType"], "operator": s["Operator"], "note": s["Note"]} for s in squawks],
        "critical": len(critical),
    }
    if path is not None:
        result["report"] = _report(module, job, path, params.get("overwrite", False))
    return result


def _report(module, job, path, overwrite):
    images = cam.cam_module("Path.Main.Sanity.ImageBuilder")
    with tempfile.TemporaryDirectory(prefix="maxfcagent-sanity-") as folder:
        checker = object.__new__(module.CAMSanity)  # as validate_job: no GUI view capture, no PNG files
        checker.job, checker.output_file, checker.filelocation = job, path, folder
        checker.image_builder = images.DummyImageBuilder(folder)
        checker.data = checker.summarize()
        html = checker.get_output_report()
    if not html:
        raise ToolError(EXECUTION_ERROR, "cam.sanity: the 26.3 report of %s came out empty" % job.Name)

    def write(temp):
        with open(temp, "w", encoding="utf-8") as handle:
            handle.write(html)

    return {"path": path, "bytes": write_atomic(path, write, overwrite, "cam.sanity")}


def inspect(params):
    job = _job(params)
    if params.get("operation") is not None:
        ops, skipped = [cam.operation(job, params["operation"], "params.operation")], []
        lines = ops[0].Path.toGCode().splitlines()
    else:
        ops, skipped = _active(job, "inspect")
        lines, current = [], None
        for op in ops:  # a tool change where the tool controller changes, as a post does
            controller = _controller(op)
            if controller is not None and controller != current:
                lines += controller.Path.toGCode().splitlines()
                current = controller
            lines += op.Path.toGCode().splitlines()
    offset, limit = params.get("offset", 0), params.get("limit", _LIMIT)
    if offset >= len(lines):
        raise invalid("params.offset", "must be < %d, the number of G-code lines" % len(lines))
    shown = lines[offset : offset + limit]
    info = [cam.path_info(op) for op in ops]
    result = {"job": job.Name, "text": "\n".join(shown), "lines": len(lines), "offset": offset,
              "truncated": offset + len(shown) < len(lines), "commands": sum(i["commands"] for i in info),
              "moves": sum(i["moves"] for i in info)}  # fmt: skip
    if params.get("operation") is not None:
        result["operation"] = ops[0].Name
    else:
        result.update(operations=[op.Name for op in ops], skipped=skipped)
    if result["truncated"]:
        result["next_offset"] = offset + len(shown)
    return result


def _material(sim, zmin):
    """Volume under the simulated height field: each facet's xy area times its mean height over the stock
    bottom (walls have no xy area; through cuts have no facet)."""
    volume = 0.0
    for mesh in sim.GetResultMesh():
        for facet in mesh.Facets:
            (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = facet.Points
            area = abs((x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)) / 2
            volume += area * ((z1 + z2 + z3) / 3 - zmin)
    return volume


def _raster(triangles, xs, ys):
    """Highest z of the triangles (n x 3 x 3) over each cell centre (xs by ys); -inf where none covers it.
    Vertical triangles have no xy area and are left out."""
    height = numpy.full((len(ys), len(xs)), -numpy.inf)
    for (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) in triangles:
        det = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)
        if abs(det) < 1e-12:
            continue
        a, b = numpy.searchsorted(xs, min(x1, x2, x3)), numpy.searchsorted(xs, max(x1, x2, x3), side="right")
        c, d = numpy.searchsorted(ys, min(y1, y2, y3)), numpy.searchsorted(ys, max(y1, y2, y3), side="right")
        if a >= b or c >= d:
            continue
        x, y = xs[a:b][None, :], ys[c:d][:, None]
        l2 = ((x - x1) * (y3 - y1) - (x3 - x1) * (y - y1)) / det
        l3 = ((x2 - x1) * (y - y1) - (x - x1) * (y2 - y1)) / det
        l1 = 1 - l2 - l3
        z = numpy.where((l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9), l1 * z1 + l2 * z2 + l3 * z3, -numpy.inf)
        numpy.maximum(height[c:d, a:b], z, out=height[c:d, a:b])
    return height


def _model_floor(job, box, resolution):
    """The simulator's cell centres over the Job model's XY bound box (one more cell on each side) and, at each,
    the lowest model top over that cell and its 8 neighbours (-inf where a cell has no model): a cut that stops at
    a model wall but takes a cell straddling it is no gouge."""
    shapes = [o.Shape for o in job.Model.Group]
    mbox = shapes[0].BoundBox
    for shape in shapes[1:]:
        mbox.add(shape.BoundBox)

    def centres(low, model_low, model_high, length):
        first = max(int((model_low - low) / resolution) - 1, 0)
        last = min(int(numpy.ceil((model_high - low) / resolution)) + 1, int(numpy.ceil(length / resolution)))
        return low + (numpy.arange(first, last) + 0.5) * resolution

    xs = centres(box.XMin, mbox.XMin, mbox.XMax, box.XLength)
    ys = centres(box.YMin, mbox.YMin, mbox.YMax, box.YLength)
    top = numpy.full((len(ys), len(xs)), -numpy.inf)
    for shape in shapes:
        points, facets = shape.tessellate(resolution / 4)
        corners = numpy.array([tuple(p) for p in points])
        if len(facets):
            numpy.maximum(top, _raster(corners[numpy.array(facets)], xs, ys), out=top)
    padded = numpy.pad(top, 1, constant_values=-numpy.inf)
    rows, cols = top.shape
    floor = numpy.min([padded[i : i + rows, j : j + cols] for i in range(3) for j in range(3)], axis=0)
    return xs, ys, floor


def _stock_top(sim, grid, zmin):
    """Simulated stock top at the grid's cell centres; the stock bottom where a through cut left no facet."""
    triangles = [facet.Points for mesh in sim.GetResultMesh() for facet in mesh.Facets]
    top = _raster(numpy.array(triangles).reshape(-1, 3, 3), grid[0], grid[1])
    return numpy.where(numpy.isfinite(top), top, zmin)


def _gouge(op, grid, before, after, tolerance):
    """The gouge entry of ``op``: cells it cut whose stock top is now more than ``tolerance`` below the model."""
    xs, ys, floor = grid
    depth = floor - after
    gouged = numpy.isfinite(floor) & (depth > tolerance) & (after < before - 1e-6)
    samples = int(gouged.sum())
    if not samples:
        return None
    row, col = numpy.unravel_index(numpy.argmax(numpy.where(gouged, depth, -numpy.inf)), depth.shape)
    return {"name": op.Name, "label": op.Label, "samples": samples, "max_depth": round(float(depth[row, col]), 3),
            "location": [round(float(v), 3) for v in (xs[col], ys[row], after[row, col])]}  # fmt: skip


def _apply(sim, pos, command, Path):
    if command.Name in _MOVES:
        return sim.ApplyCommand(pos, command)
    if command.Name in _CYCLES:
        args = command.Parameters
        x, y = args.get("X", pos.Base.x), args.get("Y", pos.Base.y)
        r, z = args.get("R", pos.Base.z), args.get("Z", pos.Base.z)
        for name, target in (("G0", (pos.Base.x, pos.Base.y, r)), ("G0", (x, y, r)), ("G1", (x, y, z)),
                             ("G1", (x, y, r))):  # fmt: skip
            pos = sim.ApplyCommand(pos, Path.Command(name, dict(zip("XYZ", target))))
    return pos


def _sim_ops(job, refs_):
    if refs_ is None:
        ops, skipped = _active(job, "simulate")
        return [op for op in ops if _controller(op) is not None], skipped + [o.Name for o in ops if _controller(o) is None]
    ops = [cam.operation(job, ref, "params.operations[%d]" % i) for i, ref in enumerate(refs_)]
    for i, op in enumerate(ops):
        if _controller(op) is None:
            raise invalid("params.operations[%d]" % i, "%s has no tool controller, so no tool to simulate" % op.Name)
    return ops, []


def simulate(params):
    job = _job(params)
    ops, skipped = _sim_ops(job, params.get("operations"))
    stock = job.Stock.Shape
    box = stock.BoundBox
    side = max(box.XLength, box.YLength)
    resolution = params.get("resolution", side / 1000)
    if not side / 2000 <= resolution <= side / 10:
        raise invalid("params.resolution", "must be %g to %g mm for this %g mm stock (1/2000 to 1/10 of its longer "
                      "side), got %g" % (side / 2000, side / 10, side, resolution))  # fmt: skip
    Path = cam.cam_module("Path")
    util = cam.cam_module("Path.Base.Util")
    sim = cam.cam_module("PathSimulator").PathSim()
    sim.BeginSimulation(stock, resolution)
    start = before = _material(sim, box.ZMin)
    # A gouge: the stock top more than a voxel (plus the tool shape's accuracy) below the model's lowest top over
    # the cell and its neighbours, so a cut to a model floor or wall within the voxel grid is no gouge.
    tolerance = resolution + 5 * resolution / side
    grid = _model_floor(job, box, resolution)
    top = _stock_top(sim, grid, box.ZMin)
    done, warnings, gouges = [], [], []
    for op in ops:
        controller = _controller(op)
        bit = controller.Tool.Shape
        if bit.isNull() or not bit.isValid():
            raise ToolError(EXECUTION_ERROR, "cam.simulate: the tool bit of %s (%s) has no valid solid; replace it "
                            "with cam.toolbit" % (controller.Name, op.Name))  # fmt: skip
        sim.SetToolShape(bit, 5 * resolution / side)  # CAM_Simulator: 0.05 * accuracy, accuracy in % of the side
        pos = App.Placement(App.Vector(0, 0, box.ZMax), App.Rotation())  # CAM_Simulator's start, per op
        for command in util.getPathWithPlacement(op).Commands:
            pos = _apply(sim, pos, command, Path)
        after = _material(sim, box.ZMin)
        removed = round(max(before - after, 0.0), 3)
        before = after
        done.append({"name": op.Name, "label": op.Label, "tool_controller": controller.Name,
                     "removed_volume": removed, "commands": len(op.Path.Commands)})  # fmt: skip
        if removed <= resolution**3:
            warnings.append("%s (%s) removes no stock: check its depths and base against the stock" % (op.Label, op.Name))
        top, previous = _stock_top(sim, grid, box.ZMin), top
        gouge = _gouge(op, grid, previous, top, tolerance)
        if gouge is not None:
            gouges.append(gouge)
            warnings.append("%s (%s) gouges the model: %d samples up to %g mm deep, e.g. at (%g, %g, %g); check its "
                            "side, offsets and depths" % ((op.Label, op.Name, gouge["samples"], gouge["max_depth"])
                                                          + tuple(gouge["location"])))  # fmt: skip
    removed = round(sum(o["removed_volume"] for o in done), 3)
    start = round(start, 3)
    return {"job": job.Name, "resolution": resolution, "stock_volume": start, "removed_volume": removed,
            "remaining_volume": round(start - removed, 3), "operations": done, "skipped": skipped,
            "gouges": gouges, "warnings": warnings}  # fmt: skip


def _schema(properties):
    base = {"document": DOCUMENT_PARAM, "job": cam.JOB_PARAM}
    return {"type": "object", "additionalProperties": False, "properties": dict(base, **properties)}


_TOOLS = (
    ("cam.sanity", sanity, (
        "Sanity check of a CAM Job (CAM_Sanity, read-only): the squawks 26.3 raises (WARNING, CAUTION, NOTE, TIP: "
        "tool controllers with no speeds set, missing stock material, units...) and how many are "
        "critical (WARNING or CAUTION). With path, also writes the HTML setup report there (absolute .html; an "
        "existing one only with overwrite true), without images; it is never opened in a browser.",
        {"job": "Job", "path": "/home/me/setup.html"},
    ), _schema({
        "path": {"type": "string", "description": "Absolute .html path for the HTML report; leave out for squawks only."},
        "overwrite": {"type": "boolean", "description": "Replace an existing report file; default false."},
    })),
    ("cam.inspect", inspect, (
        "Inspect the gcode of a CAM operation (CAM_Inspect, read-only): the G-code text of one operation's path, "
        "or of the whole Job (its active operations in order, with the tool change of each tool controller). "
        "The text is paged: offset and limit (at most 2000 lines) pick the lines, next_offset gives the next page.",
        {"job": "Job", "operation": "Roughing", "offset": 0, "limit": 100},
    ), _schema({
        "operation": {"type": "string", "description": "Operation (or dressup) name or label; default the whole Job."},
        "offset": {"type": "integer", "minimum": 0, "description": "First line, from 0; default 0."},
        "limit": {"type": "integer", "minimum": 1, "maximum": 2000, "description": "Lines to return; default 200."},
    })),
    ("cam.simulate", simulate, (
        "Simulate the cuts of a CAM Job headless (the CAM_Simulator voxel engine, read-only): runs the active "
        "operations (or the ones named) on the stock and returns the removed stock volume of each and in total "
        "(mm3), the voxel stock volume and what remains. A warning names an operation that removes nothing. "
        "gouges lists each operation that cuts into the Job's model (the stock top more than a voxel below the "
        "model top, a cell beside a model wall excepted): its name and label, gouged samples (cells), max_depth "
        "(mm) and one location [x, y, z]; a warning names it too. Approximate: 3-axis, vertical tool, material "
        "removed along Z only; volumes come out a few percent high "
        "(half a voxel on each cut wall) and get closer with a finer resolution.",
        {"job": "Job", "operations": ["Roughing", "Finishing"], "resolution": 0.1},
    ), _schema({
        "operations": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                       "description": "Operations (name or label) in the order to run; default the active ones."},
        "resolution": {"type": "number", "description": "Voxel size, mm: 1/2000 to 1/10 of the stock's longer "
                       "side; default 1/1000 of it."},
    })),
)  # fmt: skip


def register(registry):
    for tool_id, func, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func)
