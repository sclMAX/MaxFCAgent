# SPDX-License-Identifier: LGPL-3.0-only
"""Wave 10 (odd/tasks/wave10-fem.md): FEM meshes, their refinements and mesh data (T3, S5).

Gmsh meshes through FEM's own ``GmshTools`` (the .geo with every refinement and group), but the gmsh program found
by ``fem_common`` runs here, synchronously with a timeout, in a working directory of its own that is removed after
the run. Netgen has two engines: FreeCAD's built-in one (``Fem::FemMeshShapeNetgenObject``, FEM_MeshNetgenFromShape's
default), which meshes on recompute inside FreeCAD, and the Python one (``makeMeshNetgen``), run by a Python that
imports netgen (the S2 rule). A FEM mesh is only replaced once a run made one, and is put back if the call fails
afterwards: FreeCAD's undo does not restore a FemMesh, so a remesh or clear says so in its result (``note``).

FEM's ``GmshTools`` writes text settings into the .geo between quotes without escaping them, and gmsh runs any
``System`` command of the .geo, so text settings refuse the characters that could end the string or statement.
``fem.mesh_gmsh`` checks them again, on every refinement the .geo is written from, before anything changes: a value
set with ``object.set`` or stored in a saved document never went through ``fem.mesh_refinement``.

FEM's tools open preference groups as they run (``ParamGet`` creates a missing group; ``femmesh.netgentools`` does
it when imported), so they run inside ``_no_new_fem_preferences``, which removes the empty FEM groups they made.
Values in existing groups are read, never written."""

import contextlib
import os
import shutil
# Audited: only runs gmsh or a Python with netgen, with argument lists and no shell (added nosec B404)
import subprocess  # nosec B404

import FreeCAD as App

from .. import refs
from ..errors import EXECUTION_ERROR, INVALID_PARAMS, ToolError
from . import fem_common as fc
from . import limits
from .partdesign import _with_example

invalid = fc.invalid
MESH = "Fem::FemMeshObject"
GMSH, NETGEN, BUILTIN = "Fem::FemMeshGmsh", "Fem::FemMeshNetgen", "Fem::FemMeshShapeNetgenObject"
_ENGINES = {"builtin": BUILTIN, "python": NETGEN}
_TIMEOUT = 300  # seconds, as mesh.remesh_gmsh
_BASE = "User parameter:BaseApp"
_FEM = ("Preferences", "Mod", "Fem")
_DIMENSIONS = ["From Shape", "1D", "2D", "3D"]
_ALGORITHMS_2D = ["Automatic", "MeshAdapt", "Delaunay", "Frontal", "BAMG", "DelQuad", "Packing Parallelograms",
                  "Quasi-structured Quad"]  # fmt: skip
_ALGORITHMS_3D = ["Automatic", "Delaunay", "New Delaunay", "Frontal", "MMG3D", "R-tree", "HXT"]
_FINENESS = ["VeryCoarse", "Coarse", "Moderate", "Fine", "VeryFine", "UserDefined"]
_ANY = ("Solid", "Face", "Edge", "Vertex")
# kind: (ObjectsFem factory, reference kinds (None: takes none), references required, settings required > 0)
_REFINEMENTS = {
    "region": ("makeMeshRegion", _ANY, True, ("CharacteristicLength",)),
    "boundary_layer": ("makeMeshBoundaryLayer", ("Face", "Edge"), True, ("MinimumThickness",)),
    "group": ("makeMeshGroup", _ANY, True, ()),
    "distance": ("makeMeshDistance", ("Face", "Edge", "Vertex"), True, ()),
    "manipulate": ("makeMeshManipulate", _ANY, False, ("Refinement",)),
    "advanced": ("makeMeshAdvanced", ("Face", "Edge", "Vertex"), False, ()),
    "shape": ("makeMeshShape", None, False, ()),
    "transfinite_curve": ("makeMeshTransfiniteCurve", ("Edge",), True, ()),
    "transfinite_surface": ("makeMeshTransfiniteSurface", ("Face",), True, ()),
    "transfinite_volume": ("makeMeshTransfiniteVolume", ("Solid",), True, ()),
}  # fmt: skip
_ELEMENT_COUNTS = (("edges", "EdgeCount"), ("faces", "FaceCount"), ("volumes", "VolumeCount"))
# FreeCAD's undo does not restore a FemMesh (L7): the result of a remesh or clear says what undo leaves.
_UNDO = "FreeCAD's undo does not restore a FEM mesh"
_REMESH_NOTE = _UNDO + ": undoing this remesh puts the mesh's settings back but keeps the new nodes and elements"
_CLEAR_NOTE = (_UNDO + ": undoing this clear does not bring the cleared nodes, elements or groups back; remesh it "
               "(fem.mesh_gmsh or fem.mesh_netgen with mesh) to rebuild it")  # fmt: skip
_REMESH_DOC = " %s: undoing a remesh puts its settings back but keeps the new nodes and elements." % _UNDO
# Characters that end or escape a .geo string or statement: GmshTools writes text settings as '<text>' unescaped.
_GEO_BREAKOUT = ("'", '"', ";", "\\")
_INFO_COUNTS = _ELEMENT_COUNTS + (("triangles", "TriangleCount"), ("quadrangles", "QuadrangleCount"),
                                  ("tetrahedra", "TetraCount"), ("hexahedra", "HexaCount"),
                                  ("pyramids", "PyramidCount"), ("prisms", "PrismCount"))  # fmt: skip


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _geo_safe(text):
    """True when ``text`` cannot end or escape the .geo string GmshTools writes it into."""
    return not any(c in _GEO_BREAKOUT or ord(c) < 32 or ord(c) == 127 for c in text)


def _check_geo_text(mesh):
    """Refuse ``mesh`` when a text setting of a refinement GmshTools writes into the .geo (its MeshRefinementList and
    the refinements they link, as ``GmshTools._get_recursive_size_field_data`` follows them) is not ``_geo_safe``."""
    seen, todo = [], list(mesh.MeshRefinementList)
    while todo:
        obj = todo.pop(0)
        if obj is None or obj in seen:
            continue
        seen.append(obj)
        for prop in _settings_of(obj):
            if obj.getTypeIdOfProperty(prop) == "App::PropertyString" and not _geo_safe(getattr(obj, prop)):
                raise ToolError(INVALID_PARAMS, "params.mesh: the refinement %r of %r has %s %r, with a quote, "
                                "semicolon, backslash or control character that would end its string in the Gmsh "
                                ".geo file, which gmsh runs. Set %s to plain text (object.set) and remesh; nothing "
                                "was changed" % (obj.Name, mesh.Name, prop, getattr(obj, prop), prop),
                                {"path": "params.mesh", "refinement": obj.Name, "property": prop})  # fmt: skip
        todo.extend(getattr(obj, "Refinements", None) or [])
        todo.append(getattr(obj, "Refinement", None))


# --- preferences, runs and the mesh --------------------------------------------------------------------------------


def _groups(node, path=()):
    found = {path}
    for name in node.GetGroups():
        found |= _groups(node.GetGroup(name), path + (name,))
    return found


@contextlib.contextmanager
def _no_new_fem_preferences():
    """Remove the empty FEM preference groups (BaseApp/Preferences/Mod/Fem/...) made inside the block."""
    root = App.ParamGet(_BASE)
    before = _groups(root)
    try:
        yield
    finally:
        made = [p for p in _groups(root) - before if p[: len(_FEM)] == _FEM]
        for path in sorted(made, key=len, reverse=True):
            parent = root
            for name in path[:-1]:
                parent = parent.GetGroup(name)
            group = parent.GetGroup(path[-1])
            if not group.GetContents() and not group.GetGroups():
                parent.RemGroup(path[-1])


def _run(tool, what, command, folder, timeout):
    """Run ``command`` in ``folder``; a timeout or a failed start is an execution error."""
    try:
        # Audited: the program is one fem_common.require_binary found, the file is FEM's own in a new folder, no shell
        # (added nosec B603)
        return subprocess.run(command, cwd=folder, capture_output=True, text=True, errors="replace",  # nosec B603
                              timeout=timeout)  # fmt: skip
    except subprocess.TimeoutExpired:
        raise ToolError(EXECUTION_ERROR, "%s: %s timed out after %s s; give a larger timeout or a coarser mesh. "
                        "Nothing was changed" % (tool, what, timeout)) from None  # fmt: skip
    except OSError as exc:
        raise ToolError(EXECUTION_ERROR, "%s: %s failed to start (%s): %s" % (tool, what, command[0], exc)) from None


def _no_mesh(tool, what, obj, run):
    lines = [line.strip() for line in (run.stdout + run.stderr).splitlines() if line.strip()]
    errors = [line for line in lines if "rror" in line] or lines[-3:]
    return ToolError(EXECUTION_ERROR, "%s: %s made no mesh of %r (exit code %d): %s. Nothing was changed"
                     % (tool, what, obj.Shape.Name, run.returncode, "; ".join(errors[:3]) or "no output"))  # fmt: skip


@contextlib.contextmanager
def _working_dir(obj, solver):
    """``obj.WorkingDirectory`` set to a new directory under the system temp dir for the block, then put back; the
    directory is removed."""
    folder, previous = fc.working_dir(solver), obj.WorkingDirectory
    try:
        obj.WorkingDirectory = folder
        yield folder
    finally:
        obj.WorkingDirectory = previous
        shutil.rmtree(folder, True)


def _gmsh(obj, program, timeout):
    from femmesh.gmshtools import GmshTools

    with _no_new_fem_preferences(), _working_dir(obj, "gmsh") as folder:
        tools = GmshTools(obj)  # its prepare() without get_gmsh_command, which reads the preference and PATH only
        tools.update_mesh_data()
        tools.get_tmp_file_paths()
        tools.gmsh_bin = program
        tools.write_gmsh_input_files()
        tools.convert()
        run = _run("fem.mesh_gmsh", "gmsh", [program, "-", tools.model_file], folder, timeout)
        if run.returncode or not os.path.isfile(tools.temp_file_mesh):
            raise _no_mesh("fem.mesh_gmsh", "gmsh", obj, run)
        tools.update_properties()


def _python_netgen(obj, python, timeout):
    with _no_new_fem_preferences(), _working_dir(obj, "netgen") as folder:
        from femmesh.netgentools import NetgenTools  # opens its preference group when first imported

        tools = NetgenTools(obj)
        tools.prepare()
        run = _run("fem.mesh_netgen", "Netgen", [python, "-X", "utf8", "-E", tools.model_file], folder, timeout)
        if run.returncode or not os.path.isfile(tools.result_file):
            raise _no_mesh("fem.mesh_netgen", "Netgen", obj, run)
        tools.update_properties()


def _builtin_netgen(obj):
    """FreeCAD's own Netgen meshes on recompute; when it fails it keeps the previous mesh and marks the object."""
    obj.touch()
    obj.Document.recompute()
    if "Invalid" in obj.State or "Error" in obj.State:
        raise ToolError(EXECUTION_ERROR, "fem.mesh_netgen: Netgen failed on %r: %s. Nothing was changed"
                        % (obj.Shape.Name, obj.getStatusString()))  # fmt: skip


def _mesh_with(tool, what, obj, mesher):
    """Run ``mesher()``; the mesh must have nodes and elements. On any failure the previous FemMesh is put back."""
    before = obj.FemMesh.copy()
    try:
        mesher()
        mesh = obj.FemMesh
        if not mesh.NodeCount or not (mesh.EdgeCount or mesh.FaceCount or mesh.VolumeCount):
            raise ToolError(EXECUTION_ERROR, "%s: %s made no mesh of %r. Nothing was changed"
                            % (tool, what, obj.Shape.Name))  # fmt: skip
    except BaseException:
        obj.FemMesh = before
        raise


def _counts(mesh, names=_ELEMENT_COUNTS):
    return {key: getattr(mesh, attr) for key, attr in names}


def _report(obj, **extra):
    shape = obj.Shape if "Shape" in obj.PropertiesList else None
    return dict(fc.report(obj), shape=shape.Name if shape is not None else None, nodes=obj.FemMesh.NodeCount,
                elements=_counts(obj.FemMesh), **extra)  # fmt: skip


# --- fem.mesh_gmsh and fem.mesh_netgen -----------------------------------------------------------------------------


def _find_mesh(doc, ref, path="params.mesh"):
    return refs.find_object(doc, ref, path, MESH, "FEM mesh")


def _target(doc, params, tool, types):
    """The mesh to remesh, or None for a new one from ``shape``."""
    if "mesh" not in params:
        if "shape" not in params:
            raise invalid("params.shape", "give the shape to mesh, or mesh to remesh an existing %s mesh" % tool)
        return None
    if "shape" in params:
        raise invalid("params.mesh", "give shape (a new mesh) or mesh (remesh it), not both")
    for key in ("analysis", "name"):
        if key in params:
            raise invalid("params." + key, "is for a new mesh; it is not given with mesh")
    obj = _find_mesh(doc, params["mesh"])
    if fc.fem_type(obj) not in types:
        raise invalid("params.mesh", "%r is a %s, not a mesh of %s" % (obj.Name, fc.fem_type(obj), tool))
    if obj.Shape is None:
        raise invalid("params.mesh", "%r has no shape to mesh any more (it was deleted or unlinked); make a new mesh "
                      "with shape" % obj.Name)  # fmt: skip
    return obj


def _analysis(doc, params):
    """The analysis named, or the document's only one, or None when it has none: a mesh may stand alone."""
    if "analysis" in params or any(o.isDerivedFrom(fc.ANALYSIS) for o in doc.Objects):
        return fc.find_analysis(doc, params.get("analysis"))
    return None


def _sizes(params, current_max, current_min, zero_max):
    """``max_size`` and ``min_size`` (mm) checked against each other and the mesh's current values."""
    high, low = params.get("max_size", current_max), params.get("min_size", current_min)
    if "max_size" in params and (high < 0 or (high == 0 and not zero_max)):
        raise invalid("params.max_size", "must be %s mm, got %s" % (">= 0 (0: no limit)" if zero_max else "> 0", high))
    if "min_size" in params and low < 0:
        raise invalid("params.min_size", "must be >= 0 mm, got %s" % low)
    if high and low > high:
        raise invalid("params.min_size", "must not exceed max_size (%s mm), got %s" % (high, low))
    return high, low


def _timeout(params):
    return fc.positive(params, "timeout") if "timeout" in params else _TIMEOUT


def _new_mesh(obj, shape, analysis, params):
    obj.Shape = shape
    if "name" in params:
        obj.Label = params["name"]
    if analysis is not None:
        fc.add_to_analysis(analysis, obj)


def mesh_gmsh(params):
    import ObjectsFem

    doc = refs.find_document(params.get("document"))
    obj = _target(doc, params, "Gmsh", (GMSH,))
    if obj is not None:
        _check_geo_text(obj)
    note = {} if obj is None else {"note": _REMESH_NOTE}
    if obj is None:
        shape, analysis = fc.shaped(doc, params["shape"], "params.shape"), _analysis(doc, params)
    current = (obj.CharacteristicLengthMax.Value, obj.CharacteristicLengthMin.Value) if obj is not None else (0, 0)
    high, low = _sizes(params, current[0], current[1], True)
    timeout = _timeout(params)
    program = fc.require_binary("fem.mesh_gmsh", "gmsh")
    if obj is None:
        obj = ObjectsFem.makeMeshGmsh(doc, "FEMMeshGmsh")
        obj.ElementOrder = "2nd"  # as FEM_MeshGmshFromShape
        _new_mesh(obj, shape, analysis, params)
    obj.CharacteristicLengthMax, obj.CharacteristicLengthMin = high, low
    if "order" in params:
        obj.ElementOrder = ("1st", "2nd")[params["order"] - 1]
    for key, prop in (("dimension", "ElementDimension"), ("algorithm_2d", "Algorithm2D"),
                      ("algorithm_3d", "Algorithm3D")):  # fmt: skip
        if key in params:
            setattr(obj, prop, params[key])
    _mesh_with("fem.mesh_gmsh", "gmsh", obj, lambda: _gmsh(obj, program, timeout))
    doc.recompute()
    return _report(obj, order=1 if obj.ElementOrder == "1st" else 2, max_size=obj.CharacteristicLengthMax.Value,
                   min_size=obj.CharacteristicLengthMin.Value, dimension=obj.ElementDimension,
                   algorithm_2d=obj.Algorithm2D, algorithm_3d=obj.Algorithm3D, **note)  # fmt: skip


def _value(prop):
    return float(getattr(prop, "Value", prop))


def mesh_netgen(params):
    import ObjectsFem

    doc = refs.find_document(params.get("document"))
    obj = _target(doc, params, "Netgen", (BUILTIN, NETGEN))
    note = {} if obj is None else {"note": _REMESH_NOTE}
    if obj is None:
        engine = params.get("engine", "builtin")
        shape, analysis = fc.shaped(doc, params["shape"], "params.shape"), _analysis(doc, params)
    else:
        engine = "builtin" if fc.fem_type(obj) == BUILTIN else "python"
        if params.get("engine", engine) != engine:
            raise invalid("params.engine", "%r is a %s Netgen mesh; it keeps its engine" % (obj.Name, engine))
    if engine == "builtin" and "timeout" in params:
        raise invalid("params.timeout", "the builtin engine meshes inside FreeCAD; timeout is for engine python")
    current = (_value(obj.MaxSize), _value(obj.MinSize)) if obj is not None else (1000, 0)
    high, low = _sizes(params, current[0], current[1], False)
    timeout = _timeout(params)
    meshed = (shape if obj is None else obj.Shape).Shape
    if engine == "builtin" and not meshed.isNull():  # Netgen tells what a null one is
        cells = limits.cells(meshed.Volume, high, 3) if meshed.Solids else limits.cells(meshed.Area, high, 2)
        limits.within("params.max_size", cells, limits.FEM_CELLS, "elements' cells of max_size", "give a larger "
                      "max_size, or mesh with fem.mesh_gmsh, which has a timeout")  # fmt: skip
    python = fc.require_binary("fem.mesh_netgen", "netgen") if engine == "python" else None
    if obj is None:
        if engine == "builtin":
            obj = ObjectsFem.makeMeshNetgenLegacy(doc, "FEMMeshNetgen")
        else:
            obj = ObjectsFem.makeMeshNetgen(doc, "FEMMeshNetgen")
            obj.EndStep = "OptimizeVolume"  # as FEM_MeshNetgenFromShape
        obj.Fineness = "Moderate"
        _new_mesh(obj, shape, analysis, params)
    obj.MaxSize, obj.MinSize = high, low
    if "fineness" in params:
        obj.Fineness = params["fineness"]
    if "second_order" in params:
        obj.SecondOrder = params["second_order"]
    if engine == "builtin":
        _mesh_with("fem.mesh_netgen", "Netgen", obj, lambda: _builtin_netgen(obj))
    else:
        _mesh_with("fem.mesh_netgen", "Netgen", obj, lambda: _python_netgen(obj, python, timeout))
    doc.recompute()
    return _report(obj, engine=engine, fineness=obj.Fineness, max_size=_value(obj.MaxSize),
                   min_size=_value(obj.MinSize), second_order=obj.SecondOrder, **note)  # fmt: skip


# --- fem.mesh_refinement -------------------------------------------------------------------------------------------


def _settings_of(obj):
    """The refinement's own properties: not References, not the base ones."""
    return [p for p in obj.PropertiesList if obj.getGroupOfProperty(p) not in ("", "Base", "Mesh Element")]


def _refinement_of(doc, mesh, ref, where):
    found = refs.find_object(doc, ref, where)
    if found not in mesh.MeshRefinementList:
        raise invalid(where, "%r is not a refinement of the mesh %r" % (found.Name, mesh.Name))
    return found


def _setting(doc, mesh, obj, key, value, where):
    """Check ``value`` against the type of ``obj``'s property ``key`` and set it."""
    kind = obj.getTypeIdOfProperty(key)
    if kind in ("App::PropertyLength", "App::PropertyDistance"):
        ok, need = _number(value) and (value >= 0 or kind.endswith("Distance")), "a number (mm)"
        need += " >= 0" if kind.endswith("Length") else ""
    elif kind in ("App::PropertyFloat", "App::PropertyFloatConstraint"):
        ok, need = _number(value), "a number"
    elif kind in ("App::PropertyInteger", "App::PropertyIntegerConstraint"):
        ok, need = isinstance(value, int) and not isinstance(value, bool), "an integer"
    elif kind == "App::PropertyBool":
        ok, need = isinstance(value, bool), "true or false"
    elif kind == "App::PropertyEnumeration":
        options = obj.getEnumerationsOfProperty(key)
        ok, need = value in options, "one of %s" % ", ".join(options)
    elif kind == "App::PropertyString":  # written into the .geo that gmsh runs
        ok = isinstance(value, str) and _geo_safe(value)
        need = "text without quotes, semicolons, backslashes or control characters (it is written into the Gmsh "
        need += ".geo file)"
    elif kind in ("App::PropertyVector", "App::PropertyVectorDistance"):
        ok = isinstance(value, list) and len(value) == 3 and all(map(_number, value))
        need, value = "[x, y, z] numbers", App.Vector(*value) if ok else value
    elif kind == "App::PropertyLink":
        ok, need = isinstance(value, str), "the name or label of an object"
        if ok:
            value = (_refinement_of(doc, mesh, value, where) if key == "Refinement"
                     else refs.find_object(doc, value, where))  # fmt: skip
    elif kind == "App::PropertyLinkList":  # Refinements
        ok, need = isinstance(value, list) and all(isinstance(v, str) for v in value), "a list of refinement names"
        if ok:
            value = [_refinement_of(doc, mesh, v, "%s[%d]" % (where, i)) for i, v in enumerate(value)]
    else:
        raise invalid(where, "is a %s property; settings take lengths, numbers, true/false, options, text, "
                      "[x, y, z] and refinement names" % kind)  # fmt: skip
    if not ok:
        raise invalid(where, "must be %s, got %r" % (need, value))
    if key in ("Refinement", "Refinements") and obj in (value if isinstance(value, list) else [value]):
        raise invalid(where, "a refinement cannot refer to itself")
    setattr(obj, key, value)


def _reported(value):
    if isinstance(value, App.Vector):
        return [value.x, value.y, value.z]
    if isinstance(value, (list, tuple)):
        return [v.Name for v in value]
    if hasattr(value, "Name"):
        return value.Name
    return getattr(value, "Value", value)


def mesh_refinement(params):
    import ObjectsFem

    doc = refs.find_document(params.get("document"))
    kind = params["kind"]
    factory, kinds, needs_references, required = _REFINEMENTS[kind]
    mesh = _find_mesh(doc, params["mesh"])
    mesh_type = fc.fem_type(mesh)
    if mesh_type != GMSH and not (mesh_type == NETGEN and kind == "region"):
        raise invalid("params.mesh", "%r is a %s: %s" % (mesh.Name, mesh_type, "only a region refines a Python "
                      "Netgen mesh" if mesh_type == NETGEN else "refinements are for Gmsh meshes (fem.mesh_gmsh) "
                      "and regions for Python Netgen ones"))  # fmt: skip
    if kinds is None and "references" in params:
        raise invalid("params.references", "kind %s takes no references: it sets the size in a box, sphere or "
                      "cylinder" % kind)  # fmt: skip
    if needs_references and not params.get("references"):
        raise invalid("params.references", "give the elements kind %s applies to" % kind)
    settings = params.get("settings", {})
    for key in required:
        if key not in settings:
            raise invalid("params.settings." + key, "kind %s needs it" % kind)
    if kind == "group":
        obj = ObjectsFem.makeMeshGroup(doc, mesh, False, "MeshGroup")
    else:
        obj = getattr(ObjectsFem, factory)(doc, mesh)
    own = _settings_of(obj)
    for key, value in settings.items():
        where = "params.settings." + key
        if key not in own:
            raise invalid(where, "is not a setting of kind %s; its settings are %s" % (kind, ", ".join(own)))
        _setting(doc, mesh, obj, key, value, where)
        if key in required and not getattr(obj, key):
            raise invalid(where, "must be > 0, got %r" % (value,))
    if "references" in params:
        obj.References = fc.references(doc, params["references"], "params.references", kinds)
    if "name" in params:
        obj.Label = params["name"]
    doc.recompute()
    return dict(fc.report(obj), mesh=mesh.Name, kind=kind, settings={k: _reported(getattr(obj, k)) for k in own})


# --- fem.mesh_clear, fem.mesh_info, fem.mesh_to_mesh, fem.mesh_node_set --------------------------------------------


def mesh_clear(params):
    import Fem

    doc = refs.find_document(params.get("document"))
    obj = _find_mesh(doc, params["mesh"])
    if params.get("groups"):
        mesh = obj.FemMesh.copy()
        for group in list(mesh.Groups):
            mesh.removeGroup(group)
    else:
        mesh = Fem.FemMesh()
    obj.FemMesh = mesh
    doc.recompute()
    return {"name": obj.Name, "label": obj.Label, "nodes": obj.FemMesh.NodeCount, "elements": _counts(obj.FemMesh),
            "groups": obj.FemMesh.GroupCount, "note": _CLEAR_NOTE}  # fmt: skip


def mesh_info(params):
    doc = refs.find_document(params.get("document"))
    obj = _find_mesh(doc, params["mesh"])
    mesh = obj.FemMesh
    groups = [{"name": mesh.getGroupName(g), "type": mesh.getGroupElementType(g),
               "elements": len(mesh.getGroupElements(g))} for g in mesh.Groups]  # fmt: skip
    lists = {key: [o.Name for o in getattr(obj, prop)] if prop in obj.PropertiesList else []
             for key, prop in (("refinements", "MeshRefinementList"), ("mesh_groups", "MeshGroupList"))}
    return dict(_report(obj), elements=_counts(mesh, _INFO_COUNTS), groups=groups, **lists)


def _filled(doc, params):
    obj = _find_mesh(doc, params["mesh"])
    if not obj.FemMesh.NodeCount:
        raise invalid("params.mesh", "%r has no mesh; make it with fem.mesh_gmsh or fem.mesh_netgen" % obj.Name)
    return obj


def mesh_to_mesh(params):
    import Mesh

    from femmesh import femmesh2mesh

    doc = refs.find_document(params.get("document"))
    source = _filled(doc, params)
    if not (source.FemMesh.FaceCount or source.FemMesh.VolumeCount):
        raise invalid("params.mesh", "%r has no faces or volumes to make a surface of" % source.Name)
    obj = doc.addObject("Mesh::Feature", "Mesh")
    obj.Mesh = Mesh.Mesh(femmesh2mesh.femmesh_2_mesh(source.FemMesh))
    if "name" in params:
        obj.Label = params["name"]
    doc.recompute()
    return {"name": obj.Name, "label": obj.Label, "type": obj.TypeId, "source": source.Name,
            "facets": obj.Mesh.CountFacets, "points": obj.Mesh.CountPoints}  # fmt: skip


def _nodes_on(mesh, obj, sub):
    kind = sub.rstrip("0123456789")
    if kind == "Solid":
        return mesh.getNodesBySolid(obj.Shape.Solids[int(sub[5:]) - 1])
    return getattr(mesh, "getNodesBy" + kind)(obj.Shape.getElement(sub))


def mesh_node_set(params):
    doc = refs.find_document(params.get("document"))
    source = _filled(doc, params)
    mesh = source.FemMesh
    if not params.get("nodes") and not params.get("references"):
        raise invalid("params.nodes", "give node numbers or references (the nodes on those elements)")
    known, nodes = mesh.Nodes, set()
    for i, node in enumerate(params.get("nodes", [])):
        if node not in known:
            raise invalid("params.nodes[%d]" % i, "%r has no node %d; its nodes are 1..%d" % (source.Name, node,
                          max(known)))  # fmt: skip
        nodes.add(node)
    if params.get("references"):
        for obj, subs in fc.references(doc, params["references"], "params.references", _ANY):
            for sub in subs:
                nodes.update(_nodes_on(mesh, obj, sub))
    if not nodes:
        raise invalid("params.references", "no node of %r lies on these elements" % source.Name)
    obj = doc.addObject("Fem::FemSetNodesObject", "NodeSet")
    obj.FemMesh, obj.Nodes = source, sorted(nodes)
    if "name" in params:
        obj.Label = params["name"]
    doc.recompute()
    return {"name": obj.Name, "label": obj.Label, "type": obj.TypeId, "mesh": source.Name, "nodes": len(nodes)}


# --- registration --------------------------------------------------------------------------------------------------

_MESH_PARAM = {"type": "string", "description": "Name or label of the FEM mesh."}
_SIZE = {"type": "number", "description": "mm."}
_TIMEOUT_PARAM = {"type": "number", "description": "Seconds the mesher may run, > 0; default %d." % _TIMEOUT}
_NEW = {"shape": {"type": "string", "description": "Name or label of the object to mesh (a new mesh)."},
        "mesh": {"type": "string", "description": "An existing mesh of this mesher to remesh, with its refinements "
                 "and groups; not with shape."},
        "name": fc.NAME_PARAM,
        "analysis": dict(fc.ANALYSIS_PARAM, description="Name or label of the FEM analysis to add a new mesh to; "
                         "default: the document's only analysis, or none when it has none.")}  # fmt: skip
_REFERENCES = fc.ref_schema(_ANY, "Elements of the meshed shape.")

_TOOLS = (
    ("fem.mesh_gmsh", mesh_gmsh, True,
     ("FEM mesh by Gmsh (FEM_MeshGmshFromShape) from a shape, or remesh an existing Gmsh mesh after adding "
      "refinements (fem.mesh_refinement). Runs the gmsh program (FEM preference gmshBinaryPath, FreeCAD's bin or "
      "PATH) synchronously with a timeout; reports node and element counts. A new mesh is 2nd order." + _REMESH_DOC,
      {"shape": "Box", "max_size": 5, "order": 2}),
     fc.schema([], dict(_NEW, max_size=dict(_SIZE, description="Largest element size, mm >= 0 (0: no limit)."),
                        min_size=dict(_SIZE, description="Smallest element size, mm >= 0."),
                        order={"enum": [1, 2], "description": "Element order; default 2 for a new mesh."},
                        dimension={"enum": _DIMENSIONS, "description": "Element dimension; default From Shape."},
                        algorithm_2d={"enum": _ALGORITHMS_2D, "description": "Default Automatic."},
                        algorithm_3d={"enum": _ALGORITHMS_3D, "description": "Default Automatic."},
                        timeout=_TIMEOUT_PARAM))),
    ("fem.mesh_netgen", mesh_netgen, True,
     ("FEM mesh by Netgen (FEM_MeshNetgenFromShape) from a shape, or remesh an existing one. engine builtin "
      "(default, FreeCAD's own Netgen, as FreeCAD does by default) or python (Netgen's Python module, run by the "
      "FEM preference NetgenPythonPath or a Python that imports netgen; refused when none does). Reports node and "
      "element counts." + _REMESH_DOC,
      {"shape": "Box", "fineness": "Moderate", "max_size": 5, "second_order": True}),
     fc.schema([], dict(_NEW, engine={"enum": list(_ENGINES), "description": "Default builtin; a remesh keeps it."},
                        fineness={"enum": _FINENESS, "description": "Default Moderate."},
                        max_size=dict(_SIZE, description="Largest element size, mm > 0; default 1000."),
                        min_size=dict(_SIZE, description="Smallest element size, mm >= 0."),
                        second_order={"type": "boolean", "description": "Default true."},
                        timeout=dict(_TIMEOUT_PARAM, description="engine python: seconds Netgen may run, > 0; "
                                     "default %d." % _TIMEOUT)))),  # fmt: skip
    ("fem.mesh_refinement", mesh_refinement, True,
     ("Refinement or group of a FEM mesh: region (element size on elements; Gmsh or Python Netgen), boundary "
      "layer, group (named element group in the mesh), distance, manipulate, advanced, shape (box, sphere, "
      "cylinder), transfinite curve, surface and volume (Gmsh). settings are the kind's FreeCAD properties, e.g. "
      "region CharacteristicLength, boundary_layer MinimumThickness/NumberOfLayers/GrowthRate, transfinite Nodes/"
      "Distribution, manipulate Refinement (another refinement's name). Remesh with fem.mesh_gmsh {mesh}.",
      {"mesh": "FEMMeshGmsh", "kind": "region", "references": [{"object": "Box", "sub": "Face1"}],
       "settings": {"CharacteristicLength": 1}}),
     fc.schema(["mesh", "kind"], {"mesh": _MESH_PARAM, "name": fc.NAME_PARAM,
                                  "kind": {"enum": list(_REFINEMENTS), "description": "The refinement."},
                                  "references": _REFERENCES,
                                  "settings": {"type": "object", "description": "The kind's FreeCAD properties: "
                                               "lengths in mm, numbers, true/false, an option name, text (no "
                                               "quotes, ; or \\), [x, y, z] or refinement names."}})),  # fmt: skip
    ("fem.mesh_clear", mesh_clear, True,
     ("Clear a FEM mesh (FEM_MeshClear), or only its groups (FEM_MeshClearGroups). " + _UNDO
      + ": undoing a clear does not bring the mesh back; remesh it.",
      {"mesh": "FEMMeshGmsh", "groups": True}),
     fc.schema(["mesh"], {"mesh": _MESH_PARAM, "groups": {"type": "boolean", "description": "Remove only the "
                          "mesh's groups; default false: remove the whole mesh."}})),  # fmt: skip
    ("fem.mesh_info", mesh_info, False,
     ("FEM mesh information (FEM_MeshDisplayInfo): node and element counts by type, the mesh's groups, its shape, "
      "refinements and analysis.", {"mesh": "FEMMeshGmsh"}),
     fc.schema(["mesh"], {"mesh": _MESH_PARAM})),
    ("fem.mesh_to_mesh", mesh_to_mesh, True,
     ("FEM mesh to Mesh (FEM_FEMMesh2Mesh): a new Mesh::Feature of the FEM mesh's outer surface.",
      {"mesh": "FEMMeshGmsh", "name": "Skin"}),
     fc.schema(["mesh"], {"mesh": _MESH_PARAM, "name": fc.NAME_PARAM})),
    ("fem.mesh_node_set", mesh_node_set, True,
     ("FEM node set (FEM_CreateNodesSet): a Fem::FemSetNodesObject of mesh nodes, by number and/or the nodes on "
      "elements of the meshed shape.", {"mesh": "FEMMeshGmsh", "references": [{"object": "Box", "sub": "Face1"}]}),
     fc.schema(["mesh"], {"mesh": _MESH_PARAM, "name": fc.NAME_PARAM, "references": _REFERENCES,
                          "nodes": {"type": "array", "items": {"type": "integer", "minimum": 1},
                                    "description": "Node numbers (fem.mesh_info gives the count)."}})),  # fmt: skip
)  # fmt: skip


def register(registry):
    for tool_id, func, mutating, (doc, example), schema in _TOOLS:
        registry.register(tool_id, _with_example(doc, example), schema, func, mutating=mutating)
