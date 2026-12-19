---
name: material
description: "Trigger: giving a part a material (steel, aluminium, PLA, wood...), the density for a mass, reading a material card's properties, colouring a part (appearance, colour, transparency), or making or changing the user's own material card (material.libraries, material.list, material.get, material.assign, material.object, material.appearance, material.create, material.edit). Teaches finding a card, assigning it, the density the measure tools use, appearance needing the GUI, creating and editing User cards, and the errors."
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
- In the GUI, `material.assign` also recolours the shape: a card that has an appearance gives its colour, and a
  card without one (`Fluid/Air`, most Thermoplast and Glass cards) keeps the shape's colour. Every
  `Standard/Metal/Steel` card, Iron-Generic and `Appearance/Steel` carry a near-black diffuse colour (a specular
  metal look), so the shape looks black. Follow it with `material.appearance` when the user wants another colour;
  undo of the assign restores the old colour too.
- A physical-only card (`Fluid/Air.FCMat`) has no appearance and is refused for `material.appearance`.

## Your own cards (User library)

`material.create` writes a new `.FCMat` card into the user's `User` library; `material.edit` changes one of its
cards. Only the `User` library is ever written: `System` cards are never modified.

```text
material.create {"path": "Metal/MySteel.FCMat", "base": "92589471-a6cb-4bbc-b748-d425a17dea7d",
                 "physical": {"Density": "7850 kg/m^3"}, "description": "Our S235 stock"}
material.create {"path": "Resins/Casting.FCMat", "models": ["Density", "Basic Rendering"],
                 "physical": {"Density": 1150}, "appearance": {"DiffuseColor": [0.9, 0.8, 0.2]}}
material.edit   {"library": "User", "path": "Metal/MySteel.FCMat", "physical": {"Density": 7800}}
```

- `path` is relative to the User library and ends in `.FCMat`; folders are created. The card's name is the file
  name (`MySteel`). Absolute paths, `..`, hidden parts and symbolic links are refused.
- `base` copies any card (a System card too) with all its models and values under a new UUID; the values you give
  then change the copy. Without `base`, list the `models` the card needs: `Density` for a mass, `Isotropic Linear
  Elastic`, `Thermal`, `Basic Rendering` for a colour.
- Values: a Quantity is a number in the model's unit (Density in kg/m^3) or a text with a unit (`"7.85 g/cm^3"`);
  a Float is a number; a Color is `[r, g, b]` or `[r, g, b, a]` from 0 to 1; a String is text. Numbers must be
  finite (no NaN or infinity), and a Density must be greater than 0.
- An existing card file is replaced only with `overwrite: true`; the card keeps the replaced card's UUID. Without
  it the call is refused and the file is untouched; to change a few values, use `material.edit` instead.
- **Shapes that already use a card keep the values they loaded.** After `material.create` with `overwrite` or
  `material.edit`, an open document still has the old values (and the old density for a mass) until the card is
  assigned again with `material.assign` or the document is reopened. Reassign it when the user wants the new values
  now.
- `material.edit` keeps the card's UUID, path, name and every value you do not give; it can add `models` and set
  `description`. To change a System card, copy it with `material.create` `base` and edit the copy.
- The card is ready at once: `material.get`, `material.list` (`library: "User"`) and `material.assign` find it,
  and its density gives the measure tools a mass. The result is the card as `material.get` reads it, plus `file`.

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
- `invalid_params` on `params.path` from `material.create`: the path is absolute, leaves the library, is not a
  `.FCMat`, has a NUL character, a hidden part or a symbolic link, goes through a file, names a folder, or the card
  exists (give `overwrite: true` only when the user wants it replaced).
- `invalid_params` on `params.uuid` from `material.edit`, "the card ... is at ... in the User library, but ...":
  the card's own file is behind a symbolic link (or another path the tool does not write); the message names the
  card and its path. Copy it with `material.create` `base` to a real folder and edit the copy.
- `execution_error` "FreeCAD has no User material library": the Material preference "Use materials from the config
  folder" is off, so no card can be written. Tell the user to turn it on in the Material preferences; nothing
  was written.
- `invalid_params` "is in the System library, which is never modified": `material.edit` on a System card. Copy it
  with `material.create` `base` and edit the copy.
- `invalid_params` on `params.physical.<Property>` or `params.appearance.<Property>`: a bad value (wrong unit or
  type, not a finite number, a Density of 0 or less) or a property the card's models do not have; the message names
  the unit or the models that have it.
- `execution_error` "writing the card ... failed, nothing was written": a disk error; no file was left and an
  existing card is unchanged.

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
