# SPDX-License-Identifier: LGPL-3.0-only
"""GUI commands: open the agent chat, start and stop the agent bridge, add a note to the selection, open the settings."""

import os

import FreeCAD as App
import FreeCADGui as Gui

from . import annotations, gui_bridge  # annotations: imported at GUI start-up, so FreeCAD restores note proxies
from .i18n import QT_TRANSLATE_NOOP, translate

NOTE_COMMAND = "MaxFCAgent_AddNote"
COMMANDS = ["MaxFCAgent_OpenChat", "MaxFCAgent_StartBridge", "MaxFCAgent_StopBridge", NOTE_COMMAND,
            "MaxFCAgent_Settings"]
ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")


def icon(name):
    """The absolute path of icons/<name>.svg, for a command's Pixmap."""
    return os.path.join(ICON_DIR, name + ".svg")


class OpenChat:
    def GetResources(self):
        return {
            "Pixmap": icon("chat"),
            "MenuText": QT_TRANSLATE_NOOP("MaxFCAgent_OpenChat", "Agent chat"),
            "ToolTip": QT_TRANSLATE_NOOP("MaxFCAgent_OpenChat",
                                         "Open the chat dock: talk to an ACP agent (Claude by default) that drives "
                                         "this FreeCAD. Starts the agent bridge if it is not running."),
        }

    def IsActive(self):
        return True

    def Activated(self):
        from .chat import dock  # PySide widgets load only when the chat is opened

        dock.open_chat()


class StartBridge:
    def GetResources(self):
        return {
            "Pixmap": icon("start_bridge"),
            "MenuText": QT_TRANSLATE_NOOP("MaxFCAgent_StartBridge", "Start agent bridge"),
            "ToolTip": QT_TRANSLATE_NOOP("MaxFCAgent_StartBridge",
                                         "Let an MCP agent (python3 mcp/maxfcagent_mcp.py) drive this FreeCAD over "
                                         "127.0.0.1. The bridge file path is printed in the report view."),
        }

    def IsActive(self):
        return not gui_bridge.is_running()

    def Activated(self):
        from PySide import QtWidgets

        buttons = QtWidgets.QMessageBox.StandardButton
        text = gui_bridge.notice() + "\n\n" + translate("MaxFCAgent", "Start the agent bridge?")
        if QtWidgets.QMessageBox.warning(Gui.getMainWindow(), "MaxFCAgent", text, buttons.Yes | buttons.No,
                                         buttons.No) == buttons.Yes:
            gui_bridge.start()


class StopBridge:
    def GetResources(self):
        return {
            "Pixmap": icon("stop_bridge"),
            "MenuText": QT_TRANSLATE_NOOP("MaxFCAgent_StopBridge", "Stop agent bridge"),
            "ToolTip": QT_TRANSLATE_NOOP("MaxFCAgent_StopBridge", "Stop the agent bridge and remove its bridge file."),
        }

    def IsActive(self):
        return gui_bridge.is_running()

    def Activated(self):
        gui_bridge.stop()


def note_anchor(selection, document):
    """``(object name, subs)`` of the first selected object of ``document``, or ``(None, [])``.

    ``selection``: ``(document name, object name, sub-element names)`` per selected object, in selection order.
    """
    for doc_name, obj_name, subs in selection:
        if doc_name == document:
            return obj_name, list(subs)
    return None, []


def add_note(doc, selection, text):
    """A user note on the first selected object of ``doc`` and its sub-elements, as one undo step.

    Blank text makes no note and returns None.
    """
    if not text.strip():
        return None
    name, subs = note_anchor(selection, doc.Name)
    anchor = doc.getObject(name) if name else None
    doc.openTransaction("Add note")
    try:
        note = annotations.make_note(doc, text, anchor, subs, author="user")
    except BaseException:
        doc.abortTransaction()
        raise
    doc.commitTransaction()
    doc.recompute()
    return note


class AddNote:
    def GetResources(self):
        return {
            "Pixmap": icon("add_note"),
            "MenuText": QT_TRANSLATE_NOOP("MaxFCAgent_AddNote", "Add note"),
            "ToolTip": QT_TRANSLATE_NOOP("MaxFCAgent_AddNote",
                                         "Add a note to the selected object or face, saved in the document. The "
                                         "agent reads notes with annotation.list."),
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        from PySide import QtWidgets

        doc = App.ActiveDocument
        selection = [(s.DocumentName, s.ObjectName, s.SubElementNames) for s in Gui.Selection.getSelectionEx()]
        text, ok = QtWidgets.QInputDialog.getMultiLineText(Gui.getMainWindow(), translate("MaxFCAgent", "Add note"),
                                                         translate("MaxFCAgent", "Note text:"))
        if ok:
            add_note(doc, selection, text)


class OpenSettings:
    def GetResources(self):
        return {
            "Pixmap": icon("settings"),
            "MenuText": QT_TRANSLATE_NOOP("MaxFCAgent_Settings", "Settings…"),
            "ToolTip": QT_TRANSLATE_NOOP("MaxFCAgent_Settings", "Settings: agents, API providers and folders"),
        }

    def IsActive(self):
        return True

    def Activated(self):
        from .chat import dock

        dock.open_settings()


def register():
    Gui.addCommand("MaxFCAgent_OpenChat", OpenChat())
    Gui.addCommand("MaxFCAgent_StartBridge", StartBridge())
    Gui.addCommand("MaxFCAgent_StopBridge", StopBridge())
    Gui.addCommand(NOTE_COMMAND, AddNote())
    Gui.addCommand("MaxFCAgent_Settings", OpenSettings())
