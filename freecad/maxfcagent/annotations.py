# SPDX-License-Identifier: LGPL-3.0-only
"""Notes in the document (S6): an App::FeaturePython with a text, an optional anchor, an author and a resolved flag.

FCStd files store this module path and the class names ``Note`` and ``ViewProviderNote``, so other people's files
depend on them: never rename or move them. Both proxies are stateless and store JSON ``null``, never pickled data.
FreeCAD 26.3 restores a proxy only from a module already imported or from an installed addon. Without the addon, a
note opens as a plain App::FeaturePython with its properties and no proxy, and re-saving it there drops the module
and class for good. So every note also carries ``MARKER``, a hidden read-only property that does not depend on the
proxy: a proxy-less App::FeaturePython with it is still a note, and ``restore`` gives it its proxy back.
"""

import FreeCAD as App

AUTHORS = ["user", "agent"]
MARKER = "MaxFCAgentNote"

_PROPERTIES = (
    ("App::PropertyString", "Text", "The note's text."),
    ("App::PropertyLinkSubGlobal", "Anchor", "The object, and optionally its faces, edges or vertices, the note is about."),
    ("App::PropertyEnumeration", "Author", "Who wrote the note: user or agent."),
    ("App::PropertyBool", "Resolved", "Whether the note has been acted on."),
)

_ICON = """/* XPM */
static char *note[] = {
"16 16 3 1",
"  c None",
". c #8A6D00",
"+ c #FFE45C",
"                ",
" .............  ",
" .+++++++++++.  ",
" .+.........+.  ",
" .+++++++++++.  ",
" .+.........+.  ",
" .+++++++++++.  ",
" .+.......+++.  ",
" .+++++++++++.  ",
" .+.....+++++.  ",
" .+++++++++++.  ",
" .++++++++...   ",
" .++++++++.+.   ",
" .++++++++..    ",
" ..........     ",
"                "};
"""


class Note:
    """Proxy of a note document object."""

    def __init__(self, obj):
        obj.Proxy = self

    def dumps(self):
        return None

    def loads(self, state):
        return None


class ViewProviderNote:
    """GUI proxy of a note: its tree icon. Attached only when the GUI is up."""

    def __init__(self, vobj):
        vobj.Proxy = self

    def getIcon(self):
        return _ICON

    def dumps(self):
        return None

    def loads(self, state):
        return None


def is_note(obj):
    """An object with the Note proxy, or a proxy-less App::FeaturePython with the marker; a look-alike never is."""
    proxy = getattr(obj, "Proxy", None)
    if isinstance(proxy, Note):
        return True
    return proxy is None and getattr(obj, "TypeId", None) == "App::FeaturePython" and MARKER in obj.PropertiesList


def _mark(obj):
    obj.addProperty("App::PropertyString", MARKER, "MaxFCAgent", "Marks a MaxFCAgent note.", 0, True, True)


def restore(note):
    """Give a note its marker and proxies back: a note from before the marker gains it, and a note re-saved without
    the addon gets its Note proxy (and its view provider, with the GUI up), so the next save names this module."""
    if MARKER not in note.PropertiesList:
        _mark(note)
    if not isinstance(note.Proxy, Note):
        Note(note)
    if App.GuiUp and note.ViewObject is not None and not isinstance(note.ViewObject.Proxy, ViewProviderNote):
        ViewProviderNote(note.ViewObject)


def make_note(doc, text, anchor=None, subs=(), author="user"):
    """A new note in ``doc`` on ``anchor`` (a document object, or None) and its ``subs`` (e.g. ["Face6"]).

    Raises ValueError, before changing the document, for an unknown author, a blank text, subs without an anchor or
    an anchor from another document.
    """
    if author not in AUTHORS:
        raise ValueError("author: must be one of %s; got %r" % (", ".join(AUTHORS), author))
    if not text.strip():
        raise ValueError("text: must not be empty")
    if anchor is None and subs:
        raise ValueError("subs: need an anchor object")
    if anchor is not None and anchor.Document is not doc:
        raise ValueError("anchor: %s is not in document %r" % (anchor.Name, doc.Name))
    obj = doc.addObject("App::FeaturePython", "Note")
    Note(obj)
    for type_id, name, tooltip in _PROPERTIES:
        obj.addProperty(type_id, name, "Note", tooltip)
    _mark(obj)
    obj.Author = AUTHORS
    obj.Author = author
    obj.Text = text
    obj.Anchor = None if anchor is None else (anchor, list(subs))
    obj.Resolved = False
    if App.GuiUp and obj.ViewObject is not None:
        ViewProviderNote(obj.ViewObject)
    return obj
