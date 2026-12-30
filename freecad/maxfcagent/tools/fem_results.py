# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 10 (odd/tasks/wave10-fem.md): results and post-processing (T6, S8).

A result is a FEM post object: the result pipeline a solver run loads (``fem.status``) or one of its filters. Its
data is VTK: a pipeline holds one dataset per frame (a multi-block dataset: the time steps or eigenmodes), a filter
holds its output for the pipeline's current frame. Values are the solver's own (CalculiX: mm, N, MPa, K; Elmer: SI).

- ``fem.results`` reads each field's minimum and maximum per frame, with where they are; ``fem.result_values`` the
  values at a point or along a line (VTK's probe filter, as FreeCAD's data-at-point and along-line filters). Both
  change nothing.
- ``fem.result_filter`` adds one of FreeCAD's filters to a pipeline (FEM_PostFilter* commands): clip region, scalar
  clip, cut, warp, contours, glyph, data along line, data at point, calculator. A clip region or cut takes an
  implicit function (plane, sphere, box, cylinder) made in the pipeline's function provider, as the GUI does. In a
  Serial pipeline (FreeCAD's default) a filter reads the previous filter's output; in a Parallel one, the pipeline's.
- ``fem.results_purge`` is FEM_ResultsPurge (``femresult.resulttools.purge_results``) on an analysis.
- ``fem.result_export`` writes one frame as CSV (a row per point) or legacy VTK, through the wave 5 safe-write rules.
- ``fem.show_result`` picks the field a result is coloured by in the 3D view (GUI only). In 26.3 a new filter shows as
  an outline, which offers no field; the meshed shape and the mesh cover the result; hiding a pipeline hides its
  filters, so a pipeline that would cover its filter becomes an outline.
Other display-only parts (plots, histograms, tables, clipping planes) stay out (L2)."""

import csv
import math

import FreeCAD as App

from .. import fmt, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, GUI_REQUIRED, INVALID_PARAMS, ToolError, closest
from . import fem_common as fc
from . import fem_solver
from .partdesign import _with_example
from .safe_write import check_target, write_atomic

invalid = fc.invalid
PIPELINE = "Fem::FemPostPipeline"
POST = "Fem::FemPostObject"
PROVIDER = "Fem::FemPostFunctionProvider"
# kind: FreeCAD type; the glyph is FEM's Python filter (ObjectsFem.makePostFilterGlyph).
_FILTERS = {"clip_region": "Fem::FemPostClipFilter", "clip_scalar": "Fem::FemPostScalarClipFilter",
            "cut": "Fem::FemPostCutFilter", "warp": "Fem::FemPostWarpVectorFilter",
            "contours": "Fem::FemPostContoursFilter", "glyph": "Fem::PostFilterPython",
            "data_along_line": "Fem::FemPostDataAlongLineFilter", "data_at_point": "Fem::FemPostDataAtPointFilter",
            "calculator": "Fem::FemPostCalculatorFilter"}  # fmt: skip
_WITH_FUNCTION = ("clip_region", "cut")
_FUNCTIONS = {"plane": "Fem::FemPostPlaneFunction", "sphere": "Fem::FemPostSphereFunction",
              "box": "Fem::FemPostBoxFunction", "cylinder": "Fem::FemPostCylinderFunction"}  # fmt: skip
# Not settings: links (a clip's or cut's Function is set from ``function``), and the outputs the GUI's plots fill.
_NOT_SETTINGS = ("XAxisData", "YAxisData", "PointData", "Data", "Proxy")
_LINKS = ("App::PropertyLink", "App::PropertyLinkList")
_VECTORS = ("App::PropertyVector", "App::PropertyVectorDistance")
# The probe output's mask, 1 where the point is inside the mesh: VTK's name, and the one FreeCAD's data at point
# filter gives it.
_MASKS = ("vtkValidPointMask", "ValidPointArray")
_COMPONENTS = {3: ("x", "y", "z"), 6: ("xx", "yy", "zz", "xy", "yz", "xz")}  # VTK's vector and symmetric tensor order
_MAX_SAMPLES = 10000


def _float(value):
    """A JSON number, unrounded (``fmt.num`` rounds to 6 decimals, which would erase strains)."""
    value = float(value)
    return 0.0 if value == 0 else value


# --- the result and its frames -------------------------------------------------------------------------------------


def _pipelines(doc):
    return [o for o in doc.Objects if o.isDerivedFrom(PIPELINE)]


def find_post(doc, ref, path="params.result", type_id=POST, what="FEM result or post filter"):
    """The post object named or labelled ``ref``, or the document's only result pipeline."""
    if ref is not None:
        return refs.find_object(doc, ref, path, type_id, what)
    found = _pipelines(doc)
    if len(found) == 1:
        return found[0]
    if not found:
        raise invalid(path, "the document has no FEM result; run a solver with fem.solve and read it with fem.status")
    names = [o.Name for o in found]
    raise ToolError(INVALID_PARAMS, "%s: the document has %d FEM result pipelines (%s); name one"
                    % (path, len(found), ", ".join(names)), {"path": path, "options": names})  # fmt: skip


def _pipeline_of(obj):
    """The pipeline holding the post filter ``obj`` (through branches), or None."""
    while obj is not None and not obj.isDerivedFrom(PIPELINE):
        obj = next((o for o in obj.InList if o.isDerivedFrom(POST) and obj in getattr(o, "Group", [])), None)
    return obj


def _time_info(data):
    array = data.GetFieldData().GetAbstractArray("TimeInfo") if data is not None else None
    return [array.GetValue(i) for i in range(array.GetNumberOfValues())] if array is not None else []


def _frames(obj):
    """[(1-based index, frame value or None, dataset)] of ``obj``: every frame of a pipeline, the current one of a
    filter."""
    if obj.isDerivedFrom(PIPELINE):
        data = obj.Data
        if data is not None and data.IsA("vtkMultiBlockDataSet"):
            frames = []
            for i in range(data.GetNumberOfBlocks()):
                block = data.GetBlock(i)
                value = block.GetFieldData().GetArray("TimeValue") if block is not None else None
                frames.append((i + 1, _float(value.GetValue(0)) if value is not None else None, block))
            return frames
        return [(1, None, obj.getDataSet())]
    pipeline = _pipeline_of(obj)
    if pipeline is None:
        return [(1, None, obj.getDataSet())]
    index, value, _ = _frame(pipeline, None)
    return [(index, value, obj.getDataSet())]


def _frame(obj, frame, path="params.frame"):
    """``(index, value, dataset)`` of frame ``frame`` (1-based) of ``obj``, by default its current one."""
    frames = _frames(obj)
    if frame is None:
        if obj.isDerivedFrom(PIPELINE) and len(frames) > 1:
            options = obj.getEnumerationsOfProperty("Frame")
            return frames[options.index(obj.Frame)] if obj.Frame in options else frames[0]
        return frames[0]
    if obj.isDerivedFrom(PIPELINE) and 1 <= frame <= len(frames):
        return frames[frame - 1]
    if not obj.isDerivedFrom(PIPELINE) and frame == frames[0][0]:
        return frames[0]
    if obj.isDerivedFrom(PIPELINE):
        raise invalid(path, "%s has %d frame(s); give 1 to %d, got %d" % (obj.Name, len(frames), len(frames), frame))
    raise invalid(path, "the filter %s holds only its pipeline's current frame, %d; change the pipeline's Frame to "
                  "read another" % (obj.Name, frames[0][0]))  # fmt: skip


def _arrays(data):
    """{name: VTK array} of the numeric point data of ``data`` (not VTK's probe mask)."""
    found = {}
    point_data = data.GetPointData() if data is not None else None
    for i in range(point_data.GetNumberOfArrays() if point_data is not None else 0):
        array = point_data.GetArray(i)  # None for a non-numeric array
        if array is not None and array.GetName() and array.GetName() not in _MASKS:
            found[array.GetName()] = array
    return found


def _fields(arrays, fields, path="params.fields"):
    """``arrays`` restricted to ``fields`` (each must be one of them), in their order; all when None."""
    if fields is None:
        return arrays
    for i, name in enumerate(fields):
        if name not in arrays:
            near = closest(name, list(arrays))
            where = "%s[%d]" % (path, i)
            raise ToolError(INVALID_PARAMS, "%s: the result has no field %r; closest: %s; its fields are %s"
                            % (where, name, ", ".join(near) or "none", ", ".join(arrays) or "none"),
                            {"path": where, "closest": near, "options": list(arrays)})  # fmt: skip
    return {name: arrays[name] for name in fields}


def _valid(data):
    """The indices of the points of ``data`` that hold values (all, unless it is a probe output)."""
    import numpy

    count = data.GetNumberOfPoints() if data is not None else 0
    mask = next((m for m in map(data.GetPointData().GetArray, _MASKS) if m is not None), None) if count else None
    if mask is None:
        return numpy.arange(count)
    from vtkmodules.util.numpy_support import vtk_to_numpy

    return numpy.nonzero(vtk_to_numpy(mask))[0]


def _summary(data, array, valid):
    """Minimum and maximum of ``array`` over the ``valid`` points: a scalar's with where they are, a vector's
    magnitude with where, plus each component's range."""
    import numpy

    from vtkmodules.util.numpy_support import vtk_to_numpy

    values = vtk_to_numpy(array)[valid]
    count = array.GetNumberOfComponents()
    result = {"components": count}
    if not len(values):
        return result
    values = values.reshape(len(values), count)
    if count in (1, 3):
        size = values[:, 0] if count == 1 else numpy.linalg.norm(values, axis=1)
        low, high = int(numpy.argmin(size)), int(numpy.argmax(size))
        result.update(min=_float(size[low]), max=_float(size[high]),
                      min_at=[fmt.num(c) for c in data.GetPoint(int(valid[low]))],
                      max_at=[fmt.num(c) for c in data.GetPoint(int(valid[high]))])  # fmt: skip
    if count > 1:
        names = _COMPONENTS.get(count, [str(i) for i in range(count)])
        for i, name in enumerate(names):
            result[name] = [_float(values[:, i].min()), _float(values[:, i].max())]
    return result


def _frame_report(obj, index, value, data, fields):
    valid = _valid(data)
    arrays = _fields(_arrays(data), fields)
    return {"index": index, "value": value, "points": len(valid),
            "fields": {name: _summary(data, array, valid) for name, array in arrays.items()}}  # fmt: skip


def results(params):
    doc = refs.find_document(params.get("document"))
    obj = find_post(doc, params.get("result"))
    frames = _frames(obj) if params.get("frame") is None else [_frame(obj, params["frame"])]
    info = _time_info(obj.Data if obj.isDerivedFrom(PIPELINE) else None)
    result = {"result": obj.Name, "label": obj.Label, "type": obj.TypeId,
              "frames": [_frame_report(obj, i, v, d, params.get("fields")) for i, v, d in frames]}  # fmt: skip
    if info:
        result["frame_type"] = info[0]
        result["frame_unit"] = info[1] if len(info) > 1 else None
    return result


# --- values at points ----------------------------------------------------------------------------------------------


def _probe(data, points):
    """VTK's probe of ``data`` at ``points`` (FreeCAD's data-at-point and along-line filters use it)."""
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkPolyData
    from vtkmodules.vtkFiltersCore import vtkProbeFilter

    where = vtkPoints()
    for point in points:
        where.InsertNextPoint(*point)
    probe_input = vtkPolyData()
    probe_input.SetPoints(where)
    probe = vtkProbeFilter()
    probe.SetInputData(probe_input)
    probe.SetSourceData(data)
    probe.Update()
    return probe.GetOutput()


def _value(array, i):
    values = [_float(v) for v in array.GetTuple(i)]
    return values[0] if len(values) == 1 else values


def _samples(data, fields, start=None):
    """Each point of the probe output ``data``: its point, whether it is inside the mesh, its field values (None
    outside) and, from ``start``, its distance."""
    arrays = _fields(_arrays(data), fields)
    inside = set(int(i) for i in _valid(data))
    found = []
    for i in range(data.GetNumberOfPoints()):
        point = data.GetPoint(i)
        sample = {"point": [fmt.num(c) for c in point], "inside": i in inside,
                  "values": {n: _value(a, i) for n, a in arrays.items()} if i in inside else None}  # fmt: skip
        if start is not None:
            sample = dict({"distance": fmt.num(math.dist(start, point))}, **sample)
        found.append(sample)
    return found


def _vector(value, path):
    if not isinstance(value, list) or len(value) != 3 or not all(fem_solver._number(v) for v in value):
        raise invalid(path, "give [x, y, z] in mm, got %r" % (value,))
    return [float(v) for v in value]


def result_values(params):
    point, line = params.get("point"), params.get("line")
    if (point is None) == (line is None):
        raise invalid("params", "give either point [x, y, z] or line {start, end, samples}")
    doc = refs.find_document(params.get("document"))
    obj = find_post(doc, params.get("result"))
    if point is not None:
        point = _vector(point, "params.point")
    else:
        start, end = _vector(line["start"], "params.line.start"), _vector(line["end"], "params.line.end")
        if start == end:
            raise invalid("params.line.end", "the line's end is its start")
        count = line.get("samples", 10)
        if not 2 <= count <= _MAX_SAMPLES:
            raise invalid("params.line.samples", "give 2 to %d samples, got %d" % (_MAX_SAMPLES, count))
    index, value, data = _frame(obj, params.get("frame"))
    result = {"result": obj.Name, "frame": index, "frame_value": value}
    if data is None or not data.GetNumberOfPoints():
        raise invalid("params.result", "%s holds no data at frame %d" % (obj.Name, index))
    if point is not None:
        (sample,) = _samples(_probe(data, [point]), params.get("fields"))
        return dict(result, **sample)
    points = [[s + (e - s) * i / (count - 1) for s, e in zip(start, end)] for i in range(count)]
    return dict(result, start=start, end=end, samples=_samples(_probe(data, points), params.get("fields"), start))


# --- filters -------------------------------------------------------------------------------------------------------


def _settable(obj):
    """The properties of ``obj`` a call may set: not FreeCAD's base ones, not read-only or hidden, not outputs."""
    return sorted(p for p in obj.PropertiesList if obj.getGroupOfProperty(p) not in ("", "Base")
                  and p not in _NOT_SETTINGS and obj.getTypeIdOfProperty(p) not in _LINKS
                  and not {"ReadOnly", "Hidden"} & set(obj.getEditorMode(p)))  # fmt: skip


def _reported(obj, prop):
    value = getattr(obj, prop)
    return fmt.vec(value) if isinstance(value, App.Vector) else fem_solver._reported(value)


def _set(obj, settings, path, recompute):
    """Set ``settings`` on ``obj`` in their order, recomputing after each (a filter lists a field's choices only once
    its input or another setting is computed). A value FreeCAD changes is refused, as ``fem_solver._set``."""
    names = _settable(obj)
    for prop, value in (settings or {}).items():
        where = "%s.%s" % (path, prop)
        if prop not in names:
            near = closest(prop, names)
            raise ToolError(INVALID_PARAMS, "%s: %r is not a setting of %s; closest: %s; the settings are %s"
                            % (where, prop, obj.TypeId, ", ".join(near) or "none", ", ".join(names)),
                            {"path": where, "closest": near, "options": names})  # fmt: skip
        if obj.getTypeIdOfProperty(prop) in _VECTORS:
            given = App.Vector(*_vector(value, where))
        else:
            given = fem_solver._value(obj, prop, value, where)
        setattr(obj, prop, given)
        got = getattr(obj, prop)
        if (list(got) if isinstance(got, (list, tuple)) else got) != given:
            raise invalid(where, "is out of range: FreeCAD made %r of %r" % (_reported(obj, prop), value))
        recompute()
    return {prop: _reported(obj, prop) for prop in names}


def _function(doc, pipeline, spec, recompute):
    """A new implicit function ``spec`` in ``pipeline``'s function provider (made if it has none)."""
    provider = next((o for o in pipeline.Group if o.isDerivedFrom(PROVIDER)), None)
    if provider is None:
        provider = doc.addObject(PROVIDER, "Functions")
        pipeline.addObject(provider)
    function = doc.addObject(_FUNCTIONS[spec["type"]], spec["type"].capitalize())
    provider.addObject(function)
    recompute()
    settings = _set(function, spec.get("settings"), "params.function.settings", recompute)
    return function, {"name": function.Name, "type": function.TypeId, "provider": provider.Name,
                      "settings": settings}  # fmt: skip


def _input(pipeline, obj):
    """The object ``obj`` reads: the previous filter in a Serial pipeline, else the pipeline."""
    filters = [f.Name for f in pipeline.getFilter()]
    index = filters.index(obj.Name) if obj.Name in filters else 0
    return filters[index - 1] if pipeline.Mode == "Serial" and index > 0 else pipeline.Name


def result_filter(params):
    import ObjectsFem

    kind = params["kind"]
    doc = refs.find_document(params.get("document"))
    pipeline = find_post(doc, params.get("pipeline"), "params.pipeline", PIPELINE, "FEM result pipeline")
    spec = params.get("function")
    if (spec is None) == (kind in _WITH_FUNCTION):
        raise invalid("params.function", "a %s filter %s an implicit function {type, settings}" % (
            kind, "needs" if kind in _WITH_FUNCTION else "takes no"))
    if kind == "glyph":
        obj = ObjectsFem.makePostFilterGlyph(doc, pipeline)
    else:
        obj = doc.addObject(_FILTERS[kind], kind.title().replace("_", ""))
        pipeline.addObject(obj)
    if "name" in params:
        obj.Label = params["name"]
    doc.recompute()
    result = {"name": obj.Name, "label": obj.Label, "kind": kind, "type": obj.TypeId, "pipeline": pipeline.Name}
    if spec is not None:
        function, result["function"] = _function(doc, pipeline, spec, doc.recompute)
        obj.Function = function
        doc.recompute()
    result["settings"] = _set(obj, params.get("settings"), "params.settings", doc.recompute)
    if "Invalid" in obj.State or "Error" in obj.State:
        raise ToolError(EXECUTION_ERROR, "fem.result_filter: %s has an error: %s" % (obj.Name, obj.getStatusString()))
    data = obj.getDataSet()
    if kind == "calculator" and obj.FieldName not in _arrays(data):
        raise ToolError(EXECUTION_ERROR, "params.settings.Function: VTK could not compute %r from the fields of %s "
                        "(%s); nothing was changed" % (obj.Function, _input(pipeline, obj),
                                                        ", ".join(_arrays(data)) or "none"),
                        {"path": "params.settings.Function"})  # fmt: skip
    result.update(input=_input(pipeline, obj), points=len(_valid(data)), fields=list(_arrays(data)))
    if kind == "data_along_line":
        result["samples"] = _samples(data, None, list(obj.Point1))
    elif kind == "data_at_point":
        result.update(_samples(data, None)[0])  # FreeCAD probes a few points at the centre: the first one
    return result


# --- the 3D view ---------------------------------------------------------------------------------------------------


def _view_object(obj):
    return obj.ViewObject


def _covering(pipeline):
    """The visible meshes of the analysis of ``pipeline`` and the shapes they mesh: they are drawn over a result."""
    analysis = next((o for o in pipeline.InListRecursive if o.isDerivedFrom("Fem::FemAnalysis")), None)
    meshes = [o for o in analysis.Group if o.isDerivedFrom("Fem::FemMeshObject")] if analysis is not None else []
    shapes = [mesh.Shape for mesh in meshes if isinstance(getattr(mesh, "Shape", None), App.DocumentObject)]
    return [o for o in dict.fromkeys(meshes + shapes) if o.Visibility]


def show_result(params):
    doc = refs.find_document(params.get("document"))
    obj = find_post(doc, params.get("result"))
    if not App.GuiUp:
        raise ToolError(GUI_REQUIRED, "fem.show_result needs the FreeCAD GUI: headless FreeCADCmd has no 3D view, so "
                        "nothing was changed. fem.results reads the values without the GUI")  # fmt: skip
    pipeline = _pipeline_of(obj)
    outlined, hidden = [], []
    if pipeline is not None:
        for other in (pipeline, *pipeline.getFilter()):
            if other is not obj and _view_object(other).DisplayMode != "Outline":
                _view_object(other).DisplayMode = "Outline"
                outlined.append(other.Name)
        pipeline.Visibility = True
        for other in _covering(pipeline):
            other.Visibility = False
            hidden.append(other.Name)
    obj.Visibility = True
    view, field = _view_object(obj), params["field"]
    # last: the 3D view has one legend, with the range of the last post object that changed
    if view.DisplayMode == "Outline":
        view.DisplayMode = "Surface"
    fields = [name for name in view.getEnumerationsOfProperty("Field") if name != "None"]
    if field not in fields:
        near = closest(field, fields)
        raise ToolError(INVALID_PARAMS, "params.field: %s cannot show %r; closest: %s; its fields are %s"
                        % (obj.Name, field, ", ".join(near) or "none", ", ".join(fields) or "none"),
                        {"path": "params.field", "closest": near, "options": fields})  # fmt: skip
    view.Field = field
    components = view.getEnumerationsOfProperty("Component")
    components = components if "Magnitude" in components else []  # else its only entry is "Not a vector"
    component = params.get("component", "Magnitude" if components else None)
    if component is not None:
        if component not in components:
            raise ToolError(INVALID_PARAMS, "params.component: %s has %s" % (
                field, "the components %s, not %r" % (", ".join(components), component) if components else
                "no components: leave it out"), {"path": "params.component", "options": components})  # fmt: skip
        view.Component = component
    return {"result": obj.Name, "field": view.Field, "component": component, "display_mode": view.DisplayMode,
            "outlined": outlined, "hidden": hidden}  # fmt: skip


# --- purge ---------------------------------------------------------------------------------------------------------


def results_purge(params):
    from femresult import resulttools

    doc = refs.find_document(params.get("document"))
    analysis = fc.find_analysis(doc, params.get("analysis"))
    names = {o.Name for o in doc.Objects}
    resulttools.purge_results(analysis)
    return {"analysis": analysis.Name, "removed": sorted(names - {o.Name for o in doc.Objects})}


# --- export --------------------------------------------------------------------------------------------------------


def _write_csv(path, data, arrays):
    valid = _valid(data)
    header = ["point", "x", "y", "z"]
    for name, array in arrays.items():
        count = array.GetNumberOfComponents()
        header += [name] if count == 1 else ["%s_%s" % (name, c) for c in _COMPONENTS.get(count, range(count))]
    with open(path, "w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(header)
        for i in valid:
            row = [int(i)] + [repr(c) for c in data.GetPoint(int(i))]
            for array in arrays.values():
                row += [repr(v) for v in array.GetTuple(int(i))]
            writer.writerow(row)


def _write_vtk(path, data):
    from vtkmodules.vtkIOLegacy import vtkDataSetWriter

    writer = vtkDataSetWriter()
    writer.SetInputData(data)
    writer.SetFileName(path)
    writer.SetFileTypeToBinary()
    if not writer.Write():
        raise OSError("VTK's writer failed")


def result_export(params):
    path, overwrite = params["path"], params.get("overwrite", False)
    ext = check_target(path, (".csv", ".vtk"), overwrite)
    doc = refs.find_document(params.get("document"))
    obj = find_post(doc, params.get("result"))
    index, _, data = _frame(obj, params.get("frame"))
    if data is None or not data.GetNumberOfPoints():
        raise invalid("params.result", "%s holds no data at frame %d" % (obj.Name, index))
    arrays = _fields(_arrays(data), params.get("fields"))
    if ext == ".csv":
        size = write_atomic(path, lambda temp: _write_csv(temp, data, arrays), overwrite, "fem.result_export")
    else:
        if params.get("fields") is not None:
            raise invalid("params.fields", "a VTK export holds every field; fields is for CSV")
        size = write_atomic(path, lambda temp: _write_vtk(temp, data), overwrite, "fem.result_export")
    return {"path": path, "format": ext[1:], "bytes": size, "result": obj.Name, "frame": index,
            "points": len(_valid(data)), "fields": list(arrays)}  # fmt: skip


# --- registration --------------------------------------------------------------------------------------------------

_RESULT = {"type": "string", "description": "Name or label of a FEM result pipeline or post filter; default: the "
           "document's only result pipeline."}  # fmt: skip
_FRAME = {"type": "integer", "description": "1-based frame (time step or eigenmode) of a pipeline; default: every "
          "frame (fem.results) or the pipeline's current one. A filter holds only the current one."}  # fmt: skip
_FIELD_LIST = {"type": "array", "items": {"type": "string"}, "description": "Only these fields (point data names, "
               "e.g. Displacement, \"von Mises Stress\", Temperature); default: all."}  # fmt: skip
_POINT = {"type": "array", "items": {"type": "number"}, "description": "[x, y, z] in mm."}
_SETTINGS = {"type": "object", "description": "The object's own properties (FreeCAD names): a choice, true/false, a "
             "number, text, [x, y, z] or a quantity with its unit (\"5 mm\"). A value FreeCAD would change is "
             "refused."}  # fmt: skip

_TOOLS = (
    ("fem.results", results, False,
     ("Read a FEM result: per frame (time step or eigenmode), each field's minimum and maximum with where they are "
      "(a vector's magnitude, plus each component's range; a tensor's component ranges): displacement, stress, "
      "von Mises, principal stresses, strain, temperature, heat flux and any other field present. Values in the "
      "solver's units (CalculiX: mm, MPa, K). Works on a pipeline or any post filter. Changes nothing.",
      {"fields": ["Displacement", "von Mises Stress"]}),
     fc.schema([], {"result": _RESULT, "frame": _FRAME, "fields": _FIELD_LIST})),
    ("fem.result_values", result_values, False,
     ("Values of a FEM result at a point or at evenly spaced samples along a line (VTK probe, as FreeCAD's data at "
      "point and data along line filters). A point outside the mesh reports inside false and no values. Changes "
      "nothing.", {"line": {"start": [0, 5, 5], "end": [100, 5, 5], "samples": 11}, "fields": ["Displacement"]}),
     fc.schema([], {"result": _RESULT, "frame": _FRAME, "fields": _FIELD_LIST, "point": _POINT,
                    "line": {"type": "object", "additionalProperties": False, "required": ["start", "end"],
                             "properties": {"start": _POINT, "end": _POINT, "samples": {
                                 "type": "integer", "description": "2 to %d, default 10." % _MAX_SAMPLES}}}})),
    ("fem.result_filter", result_filter, True,
     ("Add a post-processing filter to a FEM result pipeline: clip_region or cut (with a function: plane, sphere, "
      "box or cylinder), clip_scalar (Scalars, Value, InsideOut), warp (Vector, Factor), contours (Field, "
      "NumberOfContours), glyph (OrientationData, ScaleData, Glyph), data_along_line (Point1, Point2, Resolution: "
      "returns the samples), data_at_point (Center: returns the values) or calculator (Function, a VTK expression "
      "of the fields, e.g. \"mag(Displacement)\", and FieldName). In a Serial pipeline (the default) each filter "
      "reads the previous one's output; set the pipeline's Mode to Parallel to read the pipeline itself. Read its "
      "output with fem.results.", {"kind": "clip_region", "function": {"type": "plane", "settings": {
          "PlaneOrigin": [50, 0, 0], "PlaneNormal": [1, 0, 0]}}, "settings": {"CutCells": True}}),
     fc.schema(["kind"], {"pipeline": {"type": "string", "description": "Name or label of the result pipeline; "
                                       "default: the document's only one."},
                          "kind": {"enum": list(_FILTERS)}, "name": fc.NAME_PARAM, "settings": _SETTINGS,
                          "function": {"type": "object", "additionalProperties": False, "required": ["type"],
                                       "description": "clip_region and cut: the implicit function, made in the "
                                       "pipeline's function provider.",
                                       "properties": {"type": {"enum": list(_FUNCTIONS)}, "settings": dict(
                                           _SETTINGS, description="e.g. PlaneOrigin, PlaneNormal; SphereCenter, "
                                           "SphereRadius; BoxCenter, BoxLength, BoxWidth, BoxHeight; "
                                           "CylinderCenter, CylinderAxis, CylinderRadius.")}}})),
    ("fem.show_result", show_result, True,
     ("Choose the field that colours a FEM result (pipeline or filter) in the 3D view, e.g. before view.screenshot. "
      "It shows the result and hides the analysis's mesh and the shape it meshes, which would cover it (listed in "
      "hidden; show them again with object.set Visibility); the result's other post objects become outlines "
      "(outlined). A pipeline shows its current frame. Needs the FreeCAD GUI: without it the call fails with "
      "gui_required and nothing is changed.", {"field": "von Mises Stress"}),
     fc.schema(["field"], {"result": _RESULT,
                           "field": {"type": "string", "description": "A field of the result, as fem.results names "
                                     "it."},
                           "component": {"type": "string", "description": "For a vector, Magnitude (default), X, Y or "
                                         "Z; for a tensor, Magnitude (default), XX, YY, ZZ, XY, YZ or ZX."}})),
    ("fem.results_purge", results_purge, True,
     ("Purge the results of a FEM analysis (FEM_ResultsPurge): its result objects, result meshes, text outputs, "
      "result pipelines with their filters, and post visualizations. One undo step.", {}),
     fc.schema([], {"analysis": fc.ANALYSIS_PARAM})),
    ("fem.result_export", result_export, False,
     ("Export one frame of a FEM result (pipeline or filter) to CSV (a row per point: point, x, y, z, then each "
      "field, vectors and tensors as _x.. columns) or legacy VTK (.vtk, binary, every field). Absolute path; an "
      "existing file is replaced only with overwrite.", {
          # Audited: an example path in the tool's description, nothing is written there (added nosec B108)
          "path": "/tmp/beam.csv", "fields": ["Displacement"]}),  # nosec B108
     fc.schema(["path"], {"result": _RESULT, "frame": _FRAME, "fields": _FIELD_LIST,
                          "path": {"type": "string", "description": "Absolute .csv or .vtk path."},
                          "overwrite": {"type": "boolean", "description": "Replace an existing file; default "
                                        "false."}})),
)  # fmt: skip


def register(registry):
    for tool_id, func, mutating, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
