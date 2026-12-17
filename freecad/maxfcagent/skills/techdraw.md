---
name: techdraw
description: "Trigger: making a 2D drawing of a modelled part (TechDraw page, views, dimensions, sections, texts, balloons, PDF or DXF export). Teaches the page-views-dimensions workflow, dimensions by the solid's 3D edges, and how to check the sheet."
---

# TechDraw drawing workflow

Draw a modelled part on a TechDraw page: template, views, dimensions by the solid's 3D edges, sections, texts, balloons, then export to PDF or DXF.

## Workflow

1. **Model first.** A drawing shows a finished solid (read the partdesign skill to model it). Call
   `document.inspect` for the body name and `shape.topology` on it for its edges.
2. **One page per sheet.** `techdraw.page` creates it from a template: `standard` iso (A0-A4 landscape, A4
   portrait) or asme (ANSIA, ANSIB, ...), `orientation`, and title block `fields`. The result lists the fields
   (title, creator, scale, ...) and the sheet size in mm; an unknown size or field lists the valid ones.
3. **Views.** `techdraw.projection_group` draws the standard orthographic views (`projections`, default Front, Top,
   Right; `projection_type` first_angle or third_angle). `direction` says where Front looks from (default front:
   from -Y). `techdraw.view` draws one view from a direction (front, top, right, iso, ... or a vector). Give `scale`
   so the views fit the sheet with room for dimensions, and `x`, `y` (mm from the bottom left) to place them; by
   default a view sits at the page centre.
4. **Dimensions by 3D edges.** `techdraw.dimension` takes `refs` as the solid's own edges and vertices
   (`{object, sub}` from `shape.topology`), and maps them to the view's visible edges:
   - `distance_x` / `distance_y` / `distance` of one edge, or between two refs (vertex, straight edge or circle);
     a circle paired with another ref measures to its centre, which places a hole; an edge the view draws as an
     ellipse (a hole seen at an angle) or a B-spline measures only paired with another ref, to its nearest point;
   - `radius` / `diameter` of one circular edge, seen face-on (a hole in the top view);
   - `angle` between two straight edges.
   The result `value` is the true size in mm or degrees, whatever the scale. The text goes outside the drawing
   (below or above for `distance_x`, beside for `distance_y`, off the circle for radius and diameter); when two
   dimensions would overlap, give `x` and/or `y` (page mm from the view centre, +y up). An edge hidden or seen
   end-on in that view is an error whose `options` list the edges that view shows: dimension it in another view.
   A distance that measures 0 means the wrong axis for that view: the error says which type to use.
5. **Sections, texts and balloons.**
   - `techdraw.section` cuts a part view (`view`) through a 3D point (`origin`, default the centre of the part)
     and looks `right`, `left`, `up` or `down` from it (`direction`), with a `symbol` (default A). It takes the
     base view's scale; give `x`, `y` to put it beside the base view (default: the page centre).
   - `techdraw.text` writes free text on the page (notes, general tolerances); newlines start new lines, `size`
     is the font height in mm.
   - `techdraw.balloon` points an item number at a 3D edge or vertex (`anchor`, mapped like dimension refs);
     without `text` it takes the page's next number (1, 2, ...).
6. **Verify.** Every result has `verification`: `recompute` must be `"ok"` and `invalid_objects` empty.
   To look at the drawing, call `view.screenshot` with `page` (GUI only): it returns the whole sheet as printed,
   template and title block included, as a PNG; `width` sets the size (default 800 px wide). Check overlaps,
   placement and missing dimensions this way instead of exporting a PDF.
7. **Export.** `techdraw.export` writes `dxf` (always) or `pdf` (needs the FreeCAD GUI) to an absolute path. It
   never replaces an existing file unless `overwrite` is true: ask the user before overwriting.

## Example

A 100x60x8 plate on an A4 ISO page with a first angle projection group at scale 1:

```json
{
  "command": "batch",
  "params": {
    "steps": [
      {"command": "partdesign.body", "params": {}},
      {"command": "sketch.create", "params": {
        "body": "Body", "plane": "XY",
        "geometry": [{"type": "rectangle", "corner": [0, 0], "width": 100, "height": 60}],
        "constraints": [
          {"type": "lock", "geo1": 0, "pos1": "start"},
          {"type": "distance", "geo1": 0, "value": 100},
          {"type": "distance", "geo1": 1, "value": 60}
        ]}},
      {"command": "partdesign.pad", "params": {"sketch": "Sketch", "length": 8}},
      {"command": "techdraw.page", "params": {"fields": {"title": "Plate"}}},
      {"command": "techdraw.projection_group", "params": {
        "page": "Page", "objects": ["Body"], "projection_type": "first_angle", "scale": 1, "x": 120, "y": 120}}
    ]
  }
}
```

Then pick edges with `shape.topology` on `Body` and dimension them, e.g. the 100 mm bottom edge in the Front view
(`ProjItem`): `techdraw.dimension` with `{"view": "ProjItem", "type": "distance_x", "refs": [{"object": "Body",
"sub": "<the edge from (0,0,0) to (100,0,0)>"}]}`.
