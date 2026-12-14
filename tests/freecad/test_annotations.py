# SPDX-License-Identifier: LGPL-3.0-only
"""S6 notes in the document: the note object, the annotation.* tools, persistence and the skill guidance."""

import base64
import json
import os
import re
import shutil
import tempfile
import zipfile

import FreeCAD as App

from _support import DocTestCase

from freecad.maxfcagent import annotations

NOTE_MODULE = "freecad.maxfcagent.annotations"


class NoteObjectTest(DocTestCase):
    def test_make_note_holds_text_anchor_author_and_resolved_flag(self):
        body, _, pad = self.make_plate()
        top = self.find_face(pad, [0, 0, 1])
        note = annotations.make_note(self.doc, "agrandar este agujero", self.doc.getObject(pad), [top], author="agent")
        self.assertEqual(note.TypeId, "App::FeaturePython")
        self.assertIsInstance(note.Proxy, annotations.Note)
        self.assertTrue(annotations.is_note(note))
        self.assertEqual(note.Text, "agrandar este agujero")
        self.assertEqual(note.Anchor, (self.doc.getObject(pad), [top]))
        self.assertEqual(note.Author, "agent")
        self.assertEqual(note.getEnumerationsOfProperty("Author"), ["user", "agent"])
        self.assertIs(note.Resolved, False)
        self.assertIsNone(note.ViewObject, "headless: no view provider")
        self.assertFalse(annotations.is_note(self.doc.getObject(body)))

    def test_make_note_defaults_to_a_user_note_without_anchor(self):
        note = annotations.make_note(self.doc, "revisar tolerancias")
        self.assertEqual((note.Text, note.Anchor, note.Author, note.Resolved), ("revisar tolerancias", None, "user", False))

    def test_make_note_anchored_to_a_whole_object(self):
        body, _, _ = self.make_plate()
        note = annotations.make_note(self.doc, "pieza principal", self.doc.getObject(body))
        self.assertEqual(note.Anchor[0].Name, body)
        self.assertEqual([s for s in note.Anchor[1] if s], [])

    def test_make_note_rejects_bad_input_with_the_valid_options(self):
        body, _, _ = self.make_plate()
        other = App.newDocument("OtherDoc")
        self.addCleanup(App.closeDocument, other.Name)
        foreign = other.addObject("App::FeaturePython", "Foreign")
        before = sorted(o.Name for o in self.doc.Objects)
        cases = [
            (dict(text="x", author="bot"), "author: must be one of user, agent; got 'bot'"),
            (dict(text="  "), "text: must not be empty"),
            (dict(text="x", subs=["Face1"]), "subs: need an anchor object"),
            (dict(text="x", anchor=foreign), "anchor: Foreign is not in document %r" % self.doc.Name),
        ]
        for kwargs, message in cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError) as cm:
                    annotations.make_note(self.doc, **kwargs)
                self.assertEqual(str(cm.exception), message)
                self.assertEqual(sorted(o.Name for o in self.doc.Objects), before)

    def test_proxy_is_stored_as_json_under_a_stable_module_path(self):
        annotations.make_note(self.doc, "nota")
        path = os.path.join(self.folder(), "note.FCStd")
        self.doc.saveAs(path)
        xml = zipfile.ZipFile(path).read("Document.xml").decode("utf-8")
        proxies = re.findall(r'<Python value="([^"]*)" encoded="yes" module="([^"]*)" class="([^"]*)"', xml)
        self.assertEqual([(m, c) for _, m, c in proxies], [(NOTE_MODULE, "Note")])
        self.assertIsNone(json.loads(base64.b64decode(proxies[0][0])), "the proxy stores no state")

    def folder(self):
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.addCleanup(shutil.rmtree, folder)
        return folder


class AnnotationToolsTest(DocTestCase):
    def plate_with_top(self):
        body, _, pad = self.make_plate()
        return body, pad, self.find_face(pad, [0, 0, 1])

    def test_list_returns_every_note_with_its_anchor_and_global_position(self):
        body, pad, top = self.plate_with_top()
        self.doc.getObject(body).Placement = App.Placement(App.Vector(0, 0, 10), App.Rotation())
        self.doc.recompute()
        on_face = annotations.make_note(self.doc, "agujero acá", self.doc.getObject(pad), [top])
        on_body = annotations.make_note(self.doc, "toda la pieza", self.doc.getObject(body), author="agent")
        loose = annotations.make_note(self.doc, "sin ancla")
        loose.Resolved = True
        self.doc.recompute()
        undo_count = self.doc.UndoCount
        result = self.call("annotation.list", {})
        self.assertEqual(result["document"], self.doc_name)
        notes = {n["name"]: n for n in result["notes"]}
        self.assertEqual(list(notes), [on_face.Name, on_body.Name, loose.Name])
        face_note = notes[on_face.Name]
        self.assertEqual(
            {k: v for k, v in face_note.items() if k != "anchor"},
            {"name": on_face.Name, "label": on_face.Label, "text": "agujero acá", "author": "user", "resolved": False},
        )
        self.assertEqual({k: v for k, v in face_note["anchor"].items() if k != "position"},
                         {"object": pad, "label": self.doc.getObject(pad).Label, "subs": [top]})
        self.assertVectorAlmostEqual(face_note["anchor"]["position"], [50, 30, 18])
        body_anchor = notes[on_body.Name]["anchor"]
        self.assertEqual((body_anchor["object"], body_anchor["subs"], notes[on_body.Name]["author"]), (body, [], "agent"))
        self.assertVectorAlmostEqual(body_anchor["position"], [50, 30, 14])
        self.assertEqual((notes[loose.Name]["anchor"], notes[loose.Name]["resolved"]), (None, True))
        self.assertEqual(self.doc.UndoCount, undo_count, "listing is read-only")

    def test_list_of_a_document_without_notes(self):
        self.make_plate()
        self.assertEqual(self.call("annotation.list", {})["notes"], [])

    def test_create_makes_an_agent_note_by_label_as_one_undo_step(self):
        body, pad, top = self.plate_with_top()
        self.doc.getObject(pad).Label = "Placa"
        before = self.doc.UndoCount
        result = self.call("annotation.create", {"text": "redondeé este borde", "object": "Placa", "subs": [top]})
        self.assertEqual(self.doc.UndoCount, before + 1)
        self.assertEqual(result["verification"]["recompute"], "ok")
        note = self.doc.getObject(result["name"])
        self.assertTrue(annotations.is_note(note))
        self.assertEqual((note.Text, note.Author, note.Resolved), ("redondeé este borde", "agent", False))
        self.assertEqual(note.Anchor, (self.doc.getObject(pad), [top]))
        self.assertEqual((result["text"], result["author"], result["anchor"]["object"], result["anchor"]["subs"]),
                         ("redondeé este borde", "agent", pad, [top]))
        self.call("document.undo", {})
        self.assertIsNone(self.doc.getObject(result["name"]))

    def test_create_without_anchor(self):
        result = self.call("annotation.create", {"text": "falta definir material"})
        self.assertIsNone(result["anchor"])
        self.assertEqual(self.doc.getObject(result["name"]).Author, "agent")

    def test_create_rejects_bad_references_and_params_leaving_the_document_unchanged(self):
        body, pad, _ = self.plate_with_top()
        cases = [
            ({"text": "x", "object": "Padd"}, "bad_reference", "params.object", "options"),
            ({"text": "x", "object": pad, "subs": ["Face99"]}, "bad_reference", "params.subs[0]", "valid"),
            ({"text": "x", "object": annotations.make_note(self.doc, "n").Name, "subs": ["Face1"]},
             "bad_reference", "params.subs", None),
            ({"text": "x", "subs": ["Face1"]}, "invalid_params", "params.subs", None),
            ({"text": " "}, "invalid_params", "params.text", None),
            ({"text": "x", "author": "user"}, "invalid_params", "params.author", None),
        ]
        for params, code, path, listed in cases:
            with self.subTest(params=params):
                before = self.snapshot()
                err = self.call_error("annotation.create", params)
                self.assertEqual(err.code, code)
                if listed:
                    self.assertEqual(err.details["path"], path)
                    self.assertTrue(err.details[listed], err.details)
                else:
                    self.assertIn(path, err.message)
                self.assertEqual(self.snapshot(), before)
        err = self.call_error("annotation.create", {"text": "x", "object": "Padd"})
        self.assertIn(pad, err.details["closest"])

    def test_resolve_sets_and_clears_the_flag_one_undo_step_each(self):
        note = self.call("annotation.create", {"text": "revisar"})["name"]
        self.doc.getObject(note).Label = "Revisar"
        before = self.doc.UndoCount
        result = self.call("annotation.resolve", {"note": "Revisar"})
        self.assertEqual((result["name"], result["resolved"]), (note, True))
        self.assertIs(self.doc.getObject(note).Resolved, True)
        self.assertEqual(self.doc.UndoCount, before + 1)
        result = self.call("annotation.resolve", {"note": note, "resolved": False})
        self.assertIs(result["resolved"], False)
        self.assertIs(self.doc.getObject(note).Resolved, False)
        self.assertEqual(self.doc.UndoCount, before + 2)
        self.call("document.undo", {})
        self.assertIs(self.doc.getObject(note).Resolved, True)

    def test_delete_removes_the_note_as_one_undo_step(self):
        note = self.call("annotation.create", {"text": "temporal"})["name"]
        before = self.doc.UndoCount
        self.assertEqual(self.call("annotation.delete", {"note": note})["deleted"], note)
        self.assertIsNone(self.doc.getObject(note))
        self.assertEqual(self.doc.UndoCount, before + 1)
        self.call("document.undo", {})
        self.assertTrue(annotations.is_note(self.doc.getObject(note)))

    def test_resolve_and_delete_name_the_notes_when_the_reference_is_wrong(self):
        body, _, _ = self.plate_with_top()
        note = self.call("annotation.create", {"text": "una"})["name"]
        for tool in ("annotation.resolve", "annotation.delete"):
            for ref in ("Notee", body):
                with self.subTest(tool=tool, ref=ref):
                    before = self.snapshot()
                    err = self.call_error(tool, {"note": ref})
                    self.assertEqual(err.code, "bad_reference")
                    self.assertEqual(err.details["path"], "params.note")
                    self.assertEqual(err.details["options"], [note])
                    self.assertEqual(self.snapshot(), before)
        other = self.doc.addObject("App::FeaturePython", "OtherAddonObject")  # not a note: never touched
        for tool in ("annotation.resolve", "annotation.delete"):
            with self.subTest(tool=tool, ref=other.Name):
                before = self.snapshot()
                err = self.call_error(tool, {"note": other.Name})
                self.assertEqual(err.code, "bad_reference")
                self.assertEqual(err.details, {"path": "params.note", "options": [note]})
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(hasattr(other, "Resolved"))


class NotePersistenceTest(DocTestCase):
    def save_and_reopen(self, path):
        self.doc.saveAs(path)
        App.closeDocument(self.doc_name)
        self.doc = App.openDocument(path)
        self.doc_name = self.doc.Name
        return self.doc

    def test_notes_survive_save_and_reopen(self):
        body, _, pad = self.make_plate()
        top = self.find_face(pad, [0, 0, 1])
        self.call("annotation.create", {"text": "hacer un agujero de 10 mm acá", "object": pad, "subs": [top]})
        user = annotations.make_note(self.doc, "material: aluminio", self.doc.getObject(body))
        user.Resolved = True
        self.doc.recompute()
        before = self.call("annotation.list", {})["notes"]
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.addCleanup(shutil.rmtree, folder)
        doc = self.save_and_reopen(os.path.join(folder, "notes.FCStd"))
        notes = [o for o in doc.Objects if o.TypeId == "App::FeaturePython"]
        self.assertEqual(len(notes), 2)
        for note in notes:
            self.assertIsInstance(note.Proxy, annotations.Note, "the proxy restores")
            self.assertEqual(note.getEnumerationsOfProperty("Author"), ["user", "agent"])
        self.assertEqual(doc.getObject(notes[0].Name).Anchor, (doc.getObject(pad), [top]))
        self.assertEqual(self.call("annotation.list", {})["notes"], before)
        self.call("annotation.resolve", {"note": notes[0].Name})  # the tools keep working on the reopened file

    def test_a_file_whose_note_module_is_missing_opens_with_the_notes_data(self):
        """What FreeCAD 26.3 does without the addon: the note opens as a plain App::FeaturePython, no proxy."""
        body, _, _ = self.make_plate()
        annotations.make_note(self.doc, "sin addon", self.doc.getObject(body), author="agent")
        folder = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.addCleanup(shutil.rmtree, folder)
        saved, missing = os.path.join(folder, "saved.FCStd"), os.path.join(folder, "missing.FCStd")
        self.doc.saveAs(saved)
        with zipfile.ZipFile(saved) as src, zipfile.ZipFile(missing, "w") as dst:
            for item in src.infolist():
                data = src.read(item.filename)
                if item.filename == "Document.xml":
                    data = data.replace(b'module="%s"' % NOTE_MODULE.encode(), b'module="maxfcagent_not_installed.annotations"')
                dst.writestr(item, data)
        doc = App.openDocument(missing)
        self.addCleanup(App.closeDocument, doc.Name)
        note = doc.getObject("Note")
        self.assertEqual(note.TypeId, "App::FeaturePython")
        self.assertIsNone(note.Proxy)
        self.assertEqual((note.Text, note.Author, note.Resolved), ("sin addon", "agent", False))
        self.assertEqual(note.Anchor[0].Name, body)
        doc.recompute()
        self.assertTrue(note.isValid())


class NoteSkillTest(DocTestCase):
    def test_partdesign_skill_tells_the_agent_to_read_and_resolve_notes(self):
        markdown = self.call("skill_reference", {"name": "partdesign"})["markdown"]
        for tool in ("annotation.list", "annotation.resolve", "annotation.create"):
            self.assertIn("`%s`" % tool, markdown)
