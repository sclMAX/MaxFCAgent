---
name: material
description: "Trigger: giving a part a material (steel, aluminium, PLA, wood...), the density for a mass, reading a material card's properties, or colouring a part (appearance, colour, transparency) (material.libraries, material.list, material.get, material.assign, material.object, material.appearance). Teaches finding a card, assigning it, the density the measure tools use, appearance needing the GUI, and the errors."
---

# Materials and appearance

A material card (`.FCMat`) holds physical properties (density, Young's modulus, thermal values, ...) and often an
appearance (colours, shininess, transparency). FreeCAD ships about 200 cards in the read-only `System` library;
the user's own cards live in the `User` library. A shape's physical material is its `ShapeMaterial`; its colour is
the appearance, which belongs to the 3D view.

## Find a card

1. `material.list` searches the cards, 50 per page (`limit` up to 200, `offset`, `next_offset` is null on the
   last page). Narrow it instead of paging through everything:
   - `name`: part of the card name, any case: `"steel"`, `"PLA"`, `"6061"`;
   - `path`: a folder and its subfolders: `Standard/Metal`, `Standard/Metal/Steel`, `Standard/Thermoplast`,
     `Standard/Wood`, `Appearance` (colours only), `Machining`, `Fluid`;
   - `model`: cards with a material model: `Density` (only cards that have a density), `Basic Rendering` (cards
     with an appearance), `Isotropic Linear Elastic`;
   - `library`: `System` or `User` (`material.libraries` lists them with their card counts).
2. Each card in the result is `{uuid, name, library, path, density}`; `density` is `{value, unit}` in kg/m^3, or
   null when the card has none. Names repeat across folders (`Default`, `Steel-Generic`), so refer to a card by its
   `uuid`, or by `library` and `path`, never by name.
3. `material.get` reads one card in full: `physical` and `appearance` properties, each `{type, value, unit}` (unit
   for quantities only, in the card's unit: Density in kg/m^3, moduli in kPa; colours are [r, g, b, a] from 0 to
   1), the `models` it carries, and `parent`, the card it inherits from (its values are included).

## Assign it

`material.assign` gives one or more shapes a card, in one undo step:

```text
material.assign {"objects": ["Body"], "library": "System", "path": "Standard/Metal/Steel/CalculiX-Steel.FCMat"}
```

- Shapes have a material: Part and PartDesign features, bodies, sketches. An `App::Part`, a group, a link or a mesh
  has none and is refused; give the shapes inside it.
- **A Body and its features share one material.** Assigning it to the Body, or to any feature in it, changes all of
  them; `also_changed` in the result lists every other object whose material changed. Assign the Body.
- `material.object` reads a shape's current material. A new shape has FreeCAD's `Default` card
  (`Standard/Default.FCMat`), which has no density.

## Density for the mass

The measure tools take the density for a mass from the object's material. Before asking for a mass:

1. `material.object` on the shape: if `density` is null (the `Default` card), the mass cannot be computed yet.
2. Pick a card with a density (`material.list` with `model: "Density"` and a `name` or `path`), assign it, or give
   the measure tools an explicit density when the user named one.

## Appearance (needs the GUI)

`material.appearance` sets the colour of whole shapes: from an appearance card (`Appearance/Gold.FCMat`, or any
card with the `Basic Rendering` model), and/or a diffuse `color` `[r, g, b]` from 0 to 1 and a `transparency` in
percent (0 opaque, 100 invisible). `color` and `transparency` override the card; without a card they change the
current appearance. It does not change the physical material.

- The appearance belongs to the view provider: **headless (FreeCADCmd) the call fails with `gui_required` and
  nothing is changed.** Assign the physical material with `material.assign`, which works without the GUI, and tell
  the user the colour needs the GUI.
- In the GUI, assigning a card that has an appearance also recolours the shape, so a separate
  `material.appearance` is only needed for another colour.
- A physical-only card (`Fluid/Air.FCMat`) has no appearance and is refused for `material.appearance`.

## Errors

- `bad_reference` on `params.uuid` or `params.path`: no such card; `details.closest` lists the nearest. Use one of
  them, or search with `material.list`.
- `bad_reference` on `params.library` or `params.model`: unknown library or model; `details.options` lists them.
- `invalid_params` "give a card by uuid, or by library and path": both forms, neither, or a library without a
  path. Give `uuid` alone, or `library` and `path`.
- `invalid_params` "has no physical material (ShapeMaterial)": the object is not a shape (App::Part, group, mesh).
  Give the shapes or bodies inside it.
- `invalid_params` "has no appearance": a physical-only card given to `material.appearance`. Use an appearance
  card, or a `color`.
- `gui_required`: `material.appearance` without the GUI; nothing was changed. Run it in the FreeCAD GUI.

## Worked example

A `batch` call on a new, empty document: a 100 x 60 x 8 plate in a Body, made of CalculiX-Steel (7900 kg/m^3).
`material.object` then reports the density the measure tools use for its mass.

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
      {"command": "material.assign", "params": {"objects": ["Body"], "library": "System",
        "path": "Standard/Metal/Steel/CalculiX-Steel.FCMat"}},
      {"command": "material.object", "params": {"object": "Body"}}
    ]
  }
}
```
