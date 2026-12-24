# SPDX-License-Identifier: LGPL-3.0-only
"""material.libraries, material.list, material.get, material.assign, material.object and material.appearance
(wave 5, T2: S3, S8 appearance).

Probed in 26.3: ``Materials.MaterialManager()`` gives the libraries as (name, directory, icon) tuples and the
cards as {uuid: Material}; a card's path in its library is "<Directory>/<Name>.FCMat" (true for every shipped
card), and ``getMaterialByPath`` wants it with a leading "/". Every Part::Feature (Part and PartDesign features,
bodies, sketches) has ``ShapeMaterial`` (Materials::PropertyMaterial); App::Part, groups, links, meshes and
spreadsheets do not. A Body and its features share one material: setting it on any of them sets it on all.
The appearance (``ShapeAppearance``, a list of App.Material) lives on the view provider, so it needs the GUI.

material.create and material.edit (T3: S4) write cards only into the library named User. Probed in 26.3:
``MaterialManager.save(library, card, path, overwrite, saveAsCopy)`` writes the file in place (not atomically),
follows ".." out of the library, sets the card's name to the file name, and registers the card at that path at
once. Saving to a new path gives a new UUID, unless saveAsCopy keeps it. A card from ``getMaterial`` is a copy, so
changing it changes no cached card. The setters accept any text for a Float or a Quantity ("abc" is stored), so
the tool checks the values itself. A card is written to a hidden temporary folder next to its place, moved over
it with os.replace, and the manager is refreshed; the loader skips hidden folders, so a temporary folder left by a
killed run is never a card. A shape keeps the values of its card as loaded: a changed card reaches it only when
the card is assigned again or the document is reopened.
"""

import math
import os
import posixpath
import re
import uuid

import FreeCAD as App
import Materials

from .. import fmt, path_policy, refs
from ..errors import BAD_REFERENCE, EXECUTION_ERROR, GUI_REQUIRED, INVALID_PARAMS, ToolError, closest
from .document import DOCUMENT_PARAM
from .partdesign import _with_example
from .safe_write import open_folder
from .units import quantity as read_quantity

EXTENSION = ".FCMat"
DENSITY_UNIT = "kg/m^3"  # the unit of the Density model
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
_SCALARS = ("Float", "Integer", "Boolean", "String", "URL", "MultiLineString")
_APPEARANCE = ("AmbientColor", "DiffuseColor", "SpecularColor", "EmissiveColor", "Shininess", "Transparency")
_NUMBER = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")


def _invalid(path, message):
    return ToolError(INVALID_PARAMS, "%s: %s" % (path, message), {"path": path})


def _bad_reference(path, message, near, options=None):
    details = {"path": path, "closest": near}
    if options is not None:
        details["options"] = options
    return ToolError(BAD_REFERENCE, "%s: %s; closest: %s" % (path, message, ", ".join(near) or "none"), details)


def _path(card):
    """The card's file path in its library, e.g. Standard/Metal/Steel/CalculiX-Steel.FCMat."""
    return "%s/%s%s" % (card.Directory, card.Name, EXTENSION) if card.Directory else card.Name + EXTENSION


def _quantity(value, unit):
    converted = value.getValueAs(unit)
    return fmt.num(getattr(converted, "Value", converted))


def _density(card):
    text = card.PhysicalProperties.get("Density")
    return {"value": _quantity(read_quantity(text), DENSITY_UNIT), "unit": DENSITY_UNIT} if text else None


def _summary(card):
    return {"uuid": card.UUID, "name": card.Name, "library": card.LibraryName, "path": _path(card),
            "density": _density(card)}  # fmt: skip


def _color(text):
    """A card colour "(0.98, 0.98, 0.98, 1.0)" as [0.98, 0.98, 0.98, 1.0]."""
    return [fmt.num(float(n)) for n in _NUMBER.findall(text)]


def _property(prop):
    entry = {"type": prop.Type}
    if prop.Type == "Quantity":
        entry.update(value=_quantity(prop.Value, prop.Units), unit=prop.Units)
    elif prop.Type == "Color":
        entry["value"] = _color(prop.Value)
    elif prop.Type == "Float":
        entry["value"] = fmt.num(prop.Value)
    elif prop.Type in _SCALARS:
        entry["value"] = prop.Value
    return entry  # arrays, images, files and SVG patterns: the type only


def _properties(card, names):
    objects = card.PropertyObjects
    return {name: _property(objects[name]) for name in sorted(names) if not objects[name].Empty}


def _model_names(uuids):
    models = Materials.ModelManager().Models
    return sorted(models[uuid].Name for uuid in uuids if uuid in models)


def _library_names(manager):
    return [library[0] for library in manager.MaterialLibraries]


def _check_library(manager, name, path="params.library"):
    names = _library_names(manager)
    if name not in names:
        raise _bad_reference(path, "no material library %r (libraries: %s)" % (name, ", ".join(names)),
                             closest(name, names), names)  # fmt: skip


def _card_path(text):
    """A card path as the tools report it: no leading "/", with the .FCMat extension."""
    text = text.strip("/")
    return text if text.endswith(EXTENSION) else text + EXTENSION


def find_card(params):
    """The card named by ``uuid``, or by ``library`` and ``path``."""
    by_path = [key for key in ("library", "path") if key in params]
    if "uuid" in params and by_path:
        raise _invalid("params.uuid", "give a card by uuid, or by library and path, not both")
    if "uuid" not in params and len(by_path) != 2:
        missing = "params.path" if by_path == ["library"] else "params.library"
        raise _invalid(missing if by_path else "params.uuid",
                       "give a card by uuid, or by library and path (find them with material.list)")  # fmt: skip
    manager = Materials.MaterialManager()
    if "uuid" in params:
        try:
            return manager.getMaterial(params["uuid"])
        except LookupError:
            near = closest(params["uuid"], manager.Materials)
            raise _bad_reference("params.uuid", "no material card has UUID %r (search cards by name with "
                                 "material.list)" % params["uuid"], near) from None  # fmt: skip
    library = params["library"]
    _check_library(manager, library)
    path = _card_path(params["path"])
    try:
        return manager.getMaterialByPath("/" + path, library)
    except LookupError:
        paths = sorted(_path(c) for c in manager.Materials.values() if c.LibraryName == library)
        raise _bad_reference("params.path", "no card %r in library %s (search cards with material.list)"
                             % (path, library), closest(path, paths)) from None  # fmt: skip


def _shape_object(doc, ref, path):
    obj = refs.find_object(doc, ref, path)
    if "ShapeMaterial" not in obj.PropertiesList:
        raise _invalid(
            path,
            "%s (%s) has no physical material (ShapeMaterial): only shapes have one (Part and PartDesign features, "
            "bodies, sketches). For an App::Part or a group, give the shapes inside it" % (obj.Name, obj.TypeId),
        )
    return obj


def libraries(params):
    manager = Materials.MaterialManager()
    counts = {}
    for card in manager.Materials.values():
        counts[card.LibraryName] = counts.get(card.LibraryName, 0) + 1
    return {"libraries": [{"name": library[0], "directory": library[1], "cards": counts.get(library[0], 0)}
                          for library in manager.MaterialLibraries]}  # fmt: skip


def list_cards(params):
    manager = Materials.MaterialManager()
    if "model" in params:
        models = {model.Name: uuid for uuid, model in Materials.ModelManager().Models.items()}
        name = params["model"]
        if name not in models:
            options = sorted(models)
            raise _bad_reference("params.model", "no material model %r" % name, closest(name, options), options)
        cards = list(manager.materialsWithModel(models[name]).values())
    else:
        cards = list(manager.Materials.values())
    if "library" in params:
        _check_library(manager, params["library"])
        cards = [c for c in cards if c.LibraryName == params["library"]]
    if "path" in params:
        folder = params["path"].strip("/")
        cards = [c for c in cards if c.Directory == folder or c.Directory.startswith(folder + "/")]
    if "name" in params:
        cards = [c for c in cards if params["name"].lower() in c.Name.lower()]
    cards.sort(key=lambda c: (c.LibraryName, _path(c)))
    offset = params.get("offset", 0)
    page = cards[offset : offset + params.get("limit", DEFAULT_LIMIT)]
    following = offset + len(page)
    return {
        "total": len(cards),
        "offset": offset,
        "count": len(page),
        "next_offset": following if following < len(cards) else None,
        "cards": [_summary(c) for c in page],
    }


def get(params):
    card = find_card(params)
    result = _summary(card)
    result.update(
        parent=card.Parent or None,
        description=card.Description,
        author=card.Author,
        license=card.License,
        url=card.URL,
        reference=card.Reference,
        tags=list(card.Tags),
        models={"physical": _model_names(card.PhysicalModels), "appearance": _model_names(card.AppearanceModels)},
        physical=_properties(card, card.PhysicalProperties),
        appearance=_properties(card, card.AppearanceProperties),
    )
    return result


def _materials(doc):
    return {o.Name: o.ShapeMaterial.UUID for o in doc.Objects if "ShapeMaterial" in o.PropertiesList}


def assign(params):
    doc = refs.find_document(params.get("document"))
    if not params["objects"]:
        raise _invalid("params.objects", "give at least one object")
    objects = [_shape_object(doc, ref, "params.objects[%d]" % i) for i, ref in enumerate(params["objects"])]
    card = find_card(params)
    before = _materials(doc)
    for obj in objects:
        obj.ShapeMaterial = card
    after = _materials(doc)
    named = {obj.Name for obj in objects}
    return {
        "material": _summary(card),
        "objects": [_object_material(obj) for obj in objects],
        "also_changed": sorted(n for n in after if n not in named and after[n] != before.get(n)),
    }


def _object_material(obj):
    return {"name": obj.Name, "label": obj.Label, "material": _summary(obj.ShapeMaterial)}


def object_material(params):
    doc = refs.find_document(params.get("document"))
    return _object_material(_shape_object(doc, params["object"], "params.object"))


def _view_object(obj):
    return obj.ViewObject  # a function of its own so tests can stand in for the GUI


def _from_card(card):
    appearance = App.Material()
    values = card.AppearanceProperties
    for name in _APPEARANCE:
        if name in values:
            text = values[name]
            setattr(appearance, name, tuple(_color(text)) if name.endswith("Color") else float(text))
    return appearance


def _copy(current):
    appearance = App.Material()
    for name in _APPEARANCE:
        setattr(appearance, name, getattr(current, name))
    return appearance


def _appearance_result(appearance):
    return {
        "diffuse_color": [fmt.num(v) for v in appearance.DiffuseColor],
        "transparency": fmt.num(appearance.Transparency * 100),
        "shininess": fmt.num(appearance.Shininess),
    }


def appearance(params):
    doc = refs.find_document(params.get("document"))
    if not params["objects"]:
        raise _invalid("params.objects", "give at least one object")
    objects = [refs.find_object(doc, ref, "params.objects[%d]" % i) for i, ref in enumerate(params["objects"])]
    card = find_card(params) if any(key in params for key in ("uuid", "library", "path")) else None
    if card is None and "color" not in params and "transparency" not in params:
        raise _invalid("params", "give an appearance card (uuid, or library and path), a color or a transparency")
    if card is not None and not card.AppearanceProperties:
        raise _invalid("params.uuid" if "uuid" in params else "params.path",
                       "%s has no appearance (it is a physical-only card); pick a card from the Appearance folder or "
                       "one listed by material.list with model \"Basic Rendering\"" % card.Name)  # fmt: skip
    color = params.get("color")
    if color is not None and len(color) != 3:
        raise _invalid("params.color", "give [red, green, blue], each from 0 to 1")
    if not App.GuiUp:
        raise ToolError(
            GUI_REQUIRED,
            "material.appearance needs the FreeCAD GUI: the appearance (ShapeAppearance) belongs to the view "
            "provider, which headless FreeCADCmd does not have, so nothing was changed. The physical material "
            "(material.assign) works without the GUI",
        )
    views = []
    for index, obj in enumerate(objects):
        view = _view_object(obj)
        if view is None or "ShapeAppearance" not in view.PropertiesList:
            raise _invalid("params.objects[%d]" % index, "%s (%s) has no shape appearance; give a shape"
                           % (obj.Name, obj.TypeId))  # fmt: skip
        views.append(view)
    result = []
    for obj, view in zip(objects, views):
        new = _from_card(card) if card is not None else _copy(view.ShapeAppearance[0])
        if color is not None:
            new.DiffuseColor = tuple(float(c) for c in color) + (new.DiffuseColor[3],)
        if "transparency" in params:
            new.Transparency = params["transparency"] / 100.0
        view.ShapeAppearance = [new]
        result.append({"name": obj.Name, "label": obj.Label, "appearance": _appearance_result(view.ShapeAppearance[0])})
    return {"objects": result}


USER_LIBRARY = "User"
_TEMP_PREFIX = ".maxfcagent-"
_TEXT = ("String", "URL", "MultiLineString")


def _user_directory(manager):
    for name, directory, _icon in manager.MaterialLibraries:
        if name == USER_LIBRARY:
            return directory
    raise ToolError(EXECUTION_ERROR, "FreeCAD has no User material library (Material preferences: \"Use materials "
                    "from the config folder\" is off), so no card can be written")  # fmt: skip


def _target(manager, path, where="params.path", card=""):
    """(library directory, absolute file) of a card path in the User library, refused when it leaves it. where is
    the parameter an error names and card a prefix naming the card, for a path the caller did not give."""

    def refuse(message):
        return _invalid(where, card + message)

    rule = "a path inside the User library, e.g. Metal/MySteel.FCMat"
    parts = path.split("/")
    if "\x00" in path:
        raise refuse("%r has a NUL character; give %s" % (path, rule))
    if "\\" in path or path.startswith("/") or not path.endswith(EXTENSION):
        raise refuse("%r is not a relative %s card path; give %s" % (path, EXTENSION, rule))
    if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        raise refuse("%r has an empty, hidden or '..' part; give %s" % (path, rule))
    root = os.path.realpath(_user_directory(manager))
    current = root
    for index, part in enumerate(parts):
        current = os.path.join(current, part)
        if os.path.islink(current):
            raise refuse("%s is a symbolic link; cards are written only to real files and folders inside the User "
                         "library" % current)  # fmt: skip
        if index < len(parts) - 1 and os.path.lexists(current) and not os.path.isdir(current):
            raise refuse("%s is a file, not a folder; give %s" % (current, rule))
    if os.path.isdir(current):
        raise refuse("%s is a folder, not a card file; give another file name" % current)
    try:
        inside = os.path.commonpath([root, os.path.realpath(current)]) == root
    except ValueError:  # Windows: paths on different drives (S8a, odd/tasks/security-followups.md)
        inside = False
    if not inside:
        raise refuse("%r leaves the User library %s" % (path, root))
    return root, current


def _approve(target, where="params.path"):
    """Let the user allow writing the card at target (a _target), named by the parameter where, unless its folder is
    marked read-only. The User library itself is no allowed folder (path_policy)."""
    final = target[1]

    def place():
        mark = path_policy.write_mark(final)
        if mark:
            raise path_policy.read_only_error(final, mark)
        folder = os.path.realpath(os.path.dirname(final))
        return os.path.join(folder, os.path.basename(final)), folder

    path_policy.approve(final, place, True, where)


def _quietly(action, *args):
    """Run a cleanup or refresh step whose failure must not hide the outcome of the write."""
    try:
        action(*args)
    except Exception:  # noqa: BLE001 - best effort: the write's own result or error is what the caller gets
        pass


def _write(manager, card, path, target, keep_uuid, replaced=None):
    """Write the card to path in the User library (target is its _target): to a hidden folder next to it, then
    os.replace, both folders opened from the library without following a link (safe_write.open_folder). On failure
    no new file or folder is left and the file at path is unchanged. replaced is the UUID of the card the file replaces: the new file takes it, because 26.3's refresh keeps a card it loaded once even when
    its file now holds another UUID, so a new UUID would leave the old card listed at the same path. Returns the
    written card's UUID. _approve comes first: manager.save writes the temporary card by its path."""
    root, final = target
    created = []
    folder = os.path.dirname(final)
    while not os.path.isdir(folder):
        created.append(folder)
        folder = os.path.dirname(folder)
    temp_rel = posixpath.join(posixpath.dirname(path), _TEMP_PREFIX + uuid.uuid4().hex)
    temp_dir = os.path.join(root, temp_rel)
    name = posixpath.basename(path)
    temp_file = os.path.join(temp_dir, name)
    try:
        manager.save(USER_LIBRARY, card, posixpath.join(temp_rel, name), False, keep_uuid)
        with open_folder(temp_file, "material", root) as temp_folder, open_folder(final, "material", root) as folder:
            if replaced is not None and replaced != card.UUID:
                with os.fdopen(temp_folder.open(name, os.O_RDWR), "r+", encoding="utf-8", newline="") as handle:
                    text = handle.read().replace('"%s"' % card.UUID, '"%s"' % replaced)
                    handle.seek(0)
                    handle.write(text)
                    handle.truncate()
            folder.replace(name, name, temp_folder)
    except Exception as error:
        if os.path.lexists(temp_file):
            _quietly(os.remove, temp_file)
        for empty in [temp_dir] + created:
            if os.path.isdir(empty) and not os.listdir(empty):
                _quietly(os.rmdir, empty)
        _quietly(manager.refresh)
        raise ToolError(EXECUTION_ERROR, "writing the card %s failed, nothing was written: %s" % (path, error),
                        {"path": "params.path"}) from None  # fmt: skip
    # Committed: the steps below only tidy up, so their failure is not the caller's error.
    _quietly(os.rmdir, temp_dir)
    _quietly(manager.refresh)
    return replaced or card.UUID


def _models(names):
    """The material models named in params.models."""
    by_name = {model.Name: model for model in Materials.ModelManager().Models.values()}
    found = []
    for index, name in enumerate(names):
        path = "params.models[%d]" % index
        if name not in by_name:
            options = sorted(by_name)
            raise _bad_reference(path, "no material model %r" % name, closest(name, options), options)
        found.append(by_name[name])
    return found


def _models_with(name, kind):
    return sorted(m.Name for m in Materials.ModelManager().Models.values() if m.Type == kind and name in m.Properties)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite(number, value, path, name):
    if not math.isfinite(number):
        raise _invalid(path, "%s: %r is not a finite number" % (name, value))
    if name == "Density" and number <= 0:
        raise _invalid(path, "%s: %r must be greater than 0" % (name, value))
    return number


def _value_text(prop, value, path, name):
    """The card text of value for prop, checked against the model's type and unit."""
    kind = prop.Type
    if _number(value) and kind != "Color":
        _finite(float(value), value, path, name)
    if kind == "Quantity":
        unit = prop.Units
        example = "a number in %s or a quantity such as \"2.5 %s\"" % (unit, unit)
        if _number(value):
            return "%r %s" % (float(value), unit)
        if not isinstance(value, str):
            raise _invalid(path, "%s is a Quantity: give %s" % (name, example))
        try:
            quantity = read_quantity(value)
        except ValueError:
            raise _invalid(path, "%s: %r is not a quantity; give %s" % (name, value, example)) from None
        if quantity.Unit != read_quantity("1 " + unit).Unit:
            raise _invalid(path, "%s: %r has no unit compatible with %s; give %s" % (name, value, unit, example))
        return "%r %s" % (_finite(float(_quantity(quantity, unit)), value, path, name), unit)
    if kind == "Float" and _number(value):
        return repr(float(value))
    if kind == "Integer" and isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if kind in _TEXT and isinstance(value, str):
        return value
    if kind == "Color":
        if not isinstance(value, list) or len(value) not in (3, 4) or not all(_number(v) for v in value):
            raise _invalid(path, "%s is a Color: give [r, g, b] or [r, g, b, a], each from 0 to 1" % name)
        if not all(0 <= v <= 1 for v in value):
            raise _invalid(path, "%s: each colour component goes from 0 to 1" % name)
        return "(%s)" % ", ".join("%.4f" % v for v in list(value) + [1.0] * (4 - len(value)))
    wanted = {"Float": "a number", "Integer": "an integer"}.get(kind, "text" if kind in _TEXT else None)
    if wanted is None:
        raise _invalid(path, "%s is a %s property, which this tool cannot set; edit it in FreeCAD's material editor"
                       % (name, kind))  # fmt: skip
    raise _invalid(path, "%s is a %s property: give %s" % (name, kind, wanted))


def _apply(card, params):
    """Add the models of params to card and set its values and description, each value checked."""
    for model in _models(params.get("models", [])):
        if model.Type == "Appearance":
            card.addAppearanceModel(model.UUID)
        else:
            card.addPhysicalModel(model.UUID)
    for section, kind, has, setter in (
        ("physical", "Physical", card.hasPhysicalProperty, card.setPhysicalValue),
        ("appearance", "Appearance", card.hasAppearanceProperty, card.setAppearanceValue),
    ):
        for name, value in params.get(section, {}).items():
            path = "params.%s.%s" % (section, name)
            if not has(name):
                carriers = _models_with(name, kind)
                if carriers:
                    hint = "add a model that has it with models, e.g. %s" % ", ".join(carriers)
                else:
                    other = "physical" if kind == "Appearance" else "appearance"
                    elsewhere = _models_with(name, "Physical" if kind == "Appearance" else "Appearance")
                    names = sorted({p for m in Materials.ModelManager().Models.values() if m.Type == kind
                                    for p in m.Properties})  # fmt: skip
                    hint = ("it is a %s property, give it under %s" % (other, other) if elsewhere else
                            "no %s model has it; closest: %s" % (section, ", ".join(closest(name, names)) or "none"))
                raise _invalid(path, "the card has no %s property %s; %s" % (section, name, hint))
            setter(name, _value_text(card.PropertyObjects[name], value, path, name))
    if "description" in params:
        card.Description = params["description"]


def _written(target, path, card_uuid):
    result = get({"uuid": card_uuid})
    result.update(path=path, file=target[1])  # path: the cache can still hold the temporary one if refresh failed
    return result


def create(params):
    manager = Materials.MaterialManager()
    path = params["path"]
    target = _target(manager, path)
    _approve(target)
    if os.path.lexists(target[1]) and not params.get("overwrite", False):
        raise _invalid("params.path", "the User library already has %s; give overwrite: true to replace it, or "
                       "material.edit to change its values" % path)  # fmt: skip
    if "base" in params:
        try:
            card = manager.getMaterial(params["base"])  # a copy: the cached base is not changed
        except LookupError:
            raise _bad_reference("params.base", "no material card has UUID %r (search cards with material.list)"
                                 % params["base"], closest(params["base"], manager.Materials)) from None  # fmt: skip
    else:
        card = Materials.Material()
    _apply(card, params)
    try:
        replaced = manager.getMaterialByPath("/" + path, USER_LIBRARY).UUID if os.path.lexists(target[1]) else None
    except LookupError:
        replaced = None  # a file the manager could not read as a card
    return _written(target, path, _write(manager, card, path, target, keep_uuid=False, replaced=replaced))


def edit(params):
    if not any(key in params for key in ("models", "physical", "appearance", "description")):
        raise _invalid("params", "give something to change: models, physical, appearance or description")
    card = find_card(params)
    if card.LibraryName != USER_LIBRARY:
        raise _invalid("params.uuid" if "uuid" in params else "params.library",
                       "%s is in the %s library, which is never modified; only User cards are edited. Make a User "
                       "copy with material.create {\"base\": \"%s\", \"path\": \"...\"} and edit that"
                       % (card.Name, card.LibraryName, card.UUID))  # fmt: skip
    manager = Materials.MaterialManager()
    path = _path(card)
    if "uuid" in params:  # the caller gave no path: the error names the card and its path
        target = _target(manager, path, "params.uuid", "the card %s (%s) is at %s in the User library, but "
                         % (card.Name, card.UUID, path))  # fmt: skip
        _approve(target, "params.uuid")
    else:
        target = _target(manager, path)
        _approve(target)
    card_uuid = card.UUID
    _apply(card, params)
    _write(manager, card, path, target, keep_uuid=True)
    return _written(target, path, card_uuid)


_CARD_PARAMS = {
    "uuid": {"type": "string", "description": "Card UUID (from material.list)."},
    "library": {"type": "string", "description": "Library name, e.g. System or User; with path."},
    "path": {"type": "string", "description": "Card path in the library, e.g. Standard/Metal/Steel/"
             "CalculiX-Steel.FCMat (the .FCMat extension is optional); with library."},  # fmt: skip
}
_OBJECTS = {"type": "array", "items": {"type": "string"}, "description": "Object names or labels."}
_SUMMARY = ("A card is {uuid, name, library, path, density}; density is {value, unit} in kg/m^3, or null when the "
            "card has none.")  # fmt: skip

LIBRARIES_DOC = ("List the material libraries: name (System is FreeCAD's read-only cards, User the user's own), "
                 "directory and number of cards.")  # fmt: skip
LIST_DOC = (
    "List or search material cards, sorted by library and path, %d per page by default (up to %d; FreeCAD ships "
    "about 200). Filters: library; path, a folder and its subfolders (Standard/Metal, Appearance, Machining, "
    "Fluid); name, a case-insensitive part of the card name; model, the cards that carry a material model such as "
    "Density (a card with it has a density for the measure tools), \"Basic Rendering\" (an appearance) or "
    "\"Isotropic Linear Elastic\". The result has total, offset, count, next_offset (null on the last page) and "
    "cards. %s" % (DEFAULT_LIMIT, MAX_LIMIT, _SUMMARY)
)
GET_DOC = (
    "Read one material card by uuid, or by library and path: its summary, parent (the UUID it inherits from, or "
    "null), description, author, license, url, reference, tags, models (physical and appearance model names) and "
    "its properties, physical (Density, YoungsModulus, ...) and appearance (DiffuseColor, Transparency, ...): each "
    "{type, value, unit} (unit only for quantities, in the card's unit, e.g. Density in kg/m^3; colours are [r, g, "
    "b, a] from 0 to 1; arrays, images and patterns give the type only). Inherited values are included. %s"
    % _SUMMARY
)
ASSIGN_DOC = (
    "Assign a material card (by uuid, or library and path) to one or more shapes, as their physical material "
    "(ShapeMaterial): Part and PartDesign features, bodies, sketches. Objects without it (App::Part, groups, "
    "meshes, links) are refused; give the shapes inside. A Body and its features share one material, so "
    "assigning it to either changes all of them; also_changed lists every other object whose material changed. "
    "The measure tools take the density for the mass from this material. In the GUI, a card with an appearance "
    "also recolours the shape. The result has material, objects ({name, label, material}) and also_changed. %s"
    % _SUMMARY
)
OBJECT_DOC = ("Read the physical material (ShapeMaterial) of a shape: {name, label, material}. A new shape has "
              "FreeCAD's Default card (Standard/Default.FCMat, no density). %s" % _SUMMARY)  # fmt: skip
APPEARANCE_DOC = (
    "Set the appearance (colour, transparency, shininess) of one or more shapes: from an appearance card (by "
    "uuid, or library and path: the Appearance folder or any card with the Basic Rendering model), and/or a "
    "diffuse color [r, g, b] from 0 to 1 and a transparency in percent; color and transparency override the card, "
    "and without a card they change the current appearance. The whole shape gets one appearance. It does not change "
    "the physical material (material.assign). Needs the FreeCAD GUI: without it the call fails with gui_required "
    "and nothing is changed. The result lists each object's appearance: diffuse_color, transparency (percent) and "
    "shininess."
)
_VALUES = ("{property: value}: a Quantity is a number in the model's unit or a quantity text such as \"7.85 "
           "g/cm^3\", a Float a number, a Color [r, g, b] or [r, g, b, a] from 0 to 1, a String text.")  # fmt: skip
_WRITE_PARAMS = {
    "models": {"type": "array", "items": {"type": "string"}, "description": "Material models to add, physical or "
               "appearance, e.g. Density, Isotropic Linear Elastic, Basic Rendering."},
    "physical": {"type": "object", "additionalProperties": {"type": ["number", "string", "array"]},
                 "description": "Physical values " + _VALUES},
    "appearance": {"type": "object", "additionalProperties": {"type": ["number", "string", "array"]},
                   "description": "Appearance values " + _VALUES},
    "description": {"type": "string", "description": "The card's description."},
}  # fmt: skip
_WRITES = (
    "Only the User library (the user's own cards, material.libraries gives its directory) is written; System cards "
    "are never modified. Each value is checked against its model's type and unit; a bad one is refused naming the "
    "property, and a property the card's models do not have names the models that do. The file is written to a "
    "temporary file and moved into place, so a failed write leaves no file and the old card unchanged. The result "
    "is the card as material.get reads it, plus file, its absolute path."
)
CREATE_DOC = (
    "Create a material card (.FCMat) in the User library at path, e.g. Metal/MySteel.FCMat; the card's name is the "
    "file name. Start from scratch with models and values, or from base, the UUID of any card (a System card too), "
    "which is copied with all its models and values under a new UUID; models, physical, appearance and "
    "description then change the copy. An existing card file is replaced only with overwrite: true; the new card "
    "keeps the replaced card's UUID, so shapes that use it get the new values once the card is assigned again or "
    "the document is reopened (an open document keeps the values it loaded). %s Assign the card with "
    "material.assign; its density gives the measure tools a mass." % _WRITES
)
EDIT_DOC = (
    "Change a card of the User library (by uuid, or library and path): add models, set physical and appearance "
    "values, and the description; it keeps its UUID, path and name, and the other values. Shapes that use it get "
    "the new values once the card is assigned again or the document is reopened. A System card is refused: copy "
    "it with material.create base and edit the copy. %s" % _WRITES
)


def register(registry):
    registry.register(
        "material.libraries",
        _with_example(LIBRARIES_DOC, {}),
        {"type": "object", "additionalProperties": False, "properties": {}},
        libraries,
    )
    registry.register(
        "material.list",
        _with_example(LIST_DOC, {"library": "System", "path": "Standard/Metal", "model": "Density", "limit": 20}),
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "library": {"type": "string", "description": "Only cards of this library."},
                "path": {"type": "string", "description": "Only cards in this folder or below, e.g. Standard/Metal."},
                "name": {"type": "string", "description": "Only cards whose name contains this text (any case)."},
                "model": {"type": "string", "description": "Only cards with this material model, e.g. Density."},
                "offset": {"type": "integer", "minimum": 0, "description": "Cards to skip; default 0."},
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT,
                          "description": "Cards per page; default %d." % DEFAULT_LIMIT},  # fmt: skip
            },
        },
        list_cards,
    )
    registry.register(
        "material.get",
        _with_example(GET_DOC, {"library": "System", "path": "Standard/Metal/Steel/CalculiX-Steel.FCMat"}),
        {"type": "object", "additionalProperties": False, "properties": dict(_CARD_PARAMS)},
        get,
    )
    registry.register(
        "material.assign",
        _with_example(ASSIGN_DOC, {"objects": ["Body"], "uuid": "92589471-a6cb-4bbc-b748-d425a17dea7d"}),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["objects"],
            "properties": dict(_CARD_PARAMS, document=DOCUMENT_PARAM, objects=_OBJECTS),
        },
        assign,
        mutating=True,
    )
    registry.register(
        "material.object",
        _with_example(OBJECT_DOC, {"object": "Body"}),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["object"],
            "properties": {"document": DOCUMENT_PARAM, "object": {"type": "string", "description": "Name or label."}},
        },
        object_material,
    )
    registry.register(
        "material.appearance",
        _with_example(APPEARANCE_DOC, {"objects": ["Box"], "color": [0.8, 0.1, 0.1], "transparency": 30}),
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["objects"],
            "properties": dict(
                _CARD_PARAMS,
                document=DOCUMENT_PARAM,
                objects=_OBJECTS,
                color={"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1},
                       "description": "Diffuse colour [red, green, blue], each from 0 to 1."},
                transparency={"type": "number", "minimum": 0, "maximum": 100, "description": "Percent, 0 to 100."},
            ),  # fmt: skip
        },
        appearance,
        mutating=True,
    )
    registry.register(
        "material.create",
        _with_example(CREATE_DOC, {"path": "Metal/MySteel.FCMat", "base": "92589471-a6cb-4bbc-b748-d425a17dea7d",
                                   "physical": {"Density": "7850 kg/m^3"}}),  # fmt: skip
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["path"],
            "properties": dict(
                _WRITE_PARAMS,
                path={"type": "string", "description": "Card file in the User library, relative, ending in .FCMat, "
                      "e.g. Metal/MySteel.FCMat; folders are created."},
                base={"type": "string", "description": "UUID of a card to copy (from material.list)."},
                overwrite={"type": "boolean", "description": "Replace an existing card file; default false."},
            ),  # fmt: skip
        },
        create,
    )
    registry.register(
        "material.edit",
        _with_example(EDIT_DOC, {"library": "User", "path": "Metal/MySteel.FCMat",
                                 "physical": {"Density": 7800}, "description": "Our steel"}),  # fmt: skip
        {"type": "object", "additionalProperties": False, "properties": dict(_CARD_PARAMS, **_WRITE_PARAMS)},
        edit,
    )
