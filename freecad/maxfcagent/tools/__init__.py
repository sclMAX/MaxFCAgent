# SPDX-License-Identifier: LGPL-3.0-only
"""Core tools of the spike (S7)."""

from .. import adapters, context
from ..registry import Registry
from . import annotations, batch, cam_job, cam_tools, cam_ops_2d, cam_ops_holes, cam_ops_3d, cam_dressup, cam_post, cam_check, describe, document, gui, objects, partdesign, partdesign_body, partdesign_dressup, partdesign_patterns, partdesign_primitives, partdesign_reference, part_boolean, part_create, part_dressup, part_primitives, part_surface, part_compound, part_shape, part_attach, part_arrays, part_mesh, sketch, sketch_bspline, sketch_edit, skills, spreadsheet, spreadsheet_format, spreadsheet_io, spreadsheet_structure, expressions, varset, techdraw, techdraw_export, topology, measure, material, model_io, mesh, assembly, assembly_joint, assembly_output, assembly_motion, draft_create, draft_annotate, draft_modify, draft_convert, draft_array, draft_layer, surface_fill, surface_edit, surface_sew, bim_spatial, bim_walls, bim_structure, bim_building, bim_systems, bim_data, bim_ifc, fem_analysis, fem_constraints, fem_mesh, fem_solver, fem_run, fem_results


def build_registry():
    """A registry with every core tool and the workbench adapters' tools (S11); installs the S10 observer once."""
    context.install()
    registry = Registry()
    for module in (document, partdesign, partdesign_body, partdesign_dressup, partdesign_patterns, partdesign_primitives, partdesign_reference, part_primitives, part_boolean, part_create, part_dressup, part_surface, part_compound, part_shape, part_attach, part_arrays, part_mesh, sketch, sketch_bspline, sketch_edit, spreadsheet, spreadsheet_structure, spreadsheet_format, spreadsheet_io, expressions, varset, techdraw, techdraw_export, cam_job, cam_tools, cam_ops_2d, cam_ops_holes, cam_ops_3d, cam_dressup, cam_post, cam_check, topology, objects, gui, batch, annotations, measure, material, model_io, mesh, assembly, assembly_joint, assembly_output, assembly_motion, draft_create, draft_annotate, draft_modify, draft_convert, draft_array, draft_layer, surface_fill, surface_edit, surface_sew, bim_spatial, bim_walls, bim_structure, bim_building, bim_systems, bim_data, bim_ifc, fem_analysis, fem_constraints, fem_mesh, fem_solver, fem_run, fem_results):
        module.register(registry)
    loaded = adapters.register(registry)
    describe.register(registry, loaded)
    skills.register(registry, loaded)
    return registry
