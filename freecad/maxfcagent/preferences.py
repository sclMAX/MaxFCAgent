# SPDX-License-Identifier: LGPL-3.0-only
"""The MaxFCAgent page of Edit > Preferences (S3a, S1a, odd/tasks/security-hardening.md): the folders the tools may
use besides the active document's and the chat session's, which of them are read-only (a check box per folder; S6,
odd/tasks/agent-config.md), and whether the chat's agent runs in its sandbox. init_gui
registers it with ``Gui.addPreferencePage``, which creates the page with no arguments and shows its ``form``; the
folders are read and written by path_policy, the sandbox switch by chat/sandbox.
"""

import os

from PySide import QtCore, QtWidgets

from . import path_policy
from .chat import sandbox
from .i18n import translate


class AllowedFoldersPage:
    def __init__(self):
        self.form = QtWidgets.QWidget()
        self.form.setWindowTitle(translate("MaxFCAgent", "Allowed folders"))
        layout = QtWidgets.QVBoxLayout(self.form)
        label = QtWidgets.QLabel(translate(
            "MaxFCAgent",
            "MaxFCAgent's tools read and write files only in the folder of the active document (once it is saved), "
            "in the chat session folder and in the folders listed here. Any other path is refused.",
        ))  # fmt: skip
        label.setWordWrap(True)
        layout.addWidget(label)
        self.folders = QtWidgets.QListWidget()
        self.folders.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.folders)
        label = QtWidgets.QLabel(translate(
            "MaxFCAgent",
            "A checked folder is read-only: files in it can be read but not written, also when it holds the active "
            "document. A folder listed inside another one follows its own check box.",
        ))  # fmt: skip
        label.setWordWrap(True)
        layout.addWidget(label)
        buttons = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton(translate("MaxFCAgent", "Add…"))
        add.clicked.connect(self._add)
        remove = QtWidgets.QPushButton(translate("MaxFCAgent", "Remove"))
        remove.clicked.connect(self._remove)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.use_sandbox = QtWidgets.QCheckBox(translate("MaxFCAgent", "Run the agent in a sandbox (bwrap, Linux)"))
        layout.addWidget(self.use_sandbox)

    def _items(self):
        return [self.folders.item(row) for row in range(self.folders.count())]

    def _listed(self):
        return [item.text() for item in self._items()]

    def _append(self, folder, read_only):
        self.folders.addItem(folder)
        states = QtCore.Qt.CheckState
        self.folders.item(self.folders.count() - 1).setCheckState(states.Checked if read_only else states.Unchecked)

    def _add(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self.form, translate("MaxFCAgent", "Choose a folder MaxFCAgent may use"))
        # the preference joins folders with os.pathsep (path_policy): a folder holding it would read back as two
        if folder and os.pathsep in folder:
            QtWidgets.QMessageBox.warning(self.form, "MaxFCAgent", translate(
                "MaxFCAgent", "%s cannot be added: its name holds %r, which separates the folders in the list.")
                % (folder, os.pathsep))
        elif folder != folder.strip():  # the list strips it on reading: a mark would fall on another path
            QtWidgets.QMessageBox.warning(self.form, "MaxFCAgent", translate(
                "MaxFCAgent", "%r cannot be added: its name starts or ends with white space, which the list does not "
                              "keep.") % folder)
        elif folder and path_policy.real_folder(folder) not in self._listed():
            self._append(path_policy.real_folder(folder), False)

    def _remove(self):
        for item in self.folders.selectedItems():
            self.folders.takeItem(self.folders.row(item))

    def loadSettings(self):  # noqa: N802 - the name FreeCAD calls
        self.folders.clear()
        for folder in path_policy.preference_folders():
            self._append(folder, False)
        for folder in path_policy.read_only_folders():
            self._append(folder, True)
        self.use_sandbox.setChecked(sandbox.enabled())

    def saveSettings(self):  # noqa: N802 - the name FreeCAD calls
        checked = [item.checkState() == QtCore.Qt.CheckState.Checked for item in self._items()]
        path_policy.set_preference_folders(
            [folder for folder, read_only in zip(self._listed(), checked) if not read_only],
            [folder for folder, read_only in zip(self._listed(), checked) if read_only])
        sandbox.set_enabled(self.use_sandbox.isChecked())
