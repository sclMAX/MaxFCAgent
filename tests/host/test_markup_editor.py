"""S4 markup editor (freecad/maxfcagent/chat/markup_editor.py) on stubbed PySide: the toolbar, the tools and the
attached PNG. As in test_chat_dock.py, the stubbed QImage saves as PNG signature + JSON of its size and of what
was painted on it."""

import importlib
import json
import os
import sys
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class Widget:
    """Any Qt widget or layout: unknown methods are mocks."""

    def __init__(self, *args, **kwargs):
        self.args = args

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        attr = mock.MagicMock(name=name)
        setattr(self, name, attr)
        return attr

    def keyPressEvent(self, event):
        Widget.unhandled_keys.append(event)


class QPushButton(Widget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.clicked = Signal()
        self.checked = False

    def setChecked(self, checked):
        self.checked = checked


class QLineEdit(Widget):
    instances = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.editingFinished, self.textChanged = Signal(), Signal()
        self._text = ""
        QLineEdit.instances.append(self)

    def text(self):
        return self._text

    def type(self, text):
        self._text = text
        self.textChanged.emit(text)


class QPointF:
    def __init__(self, x, y):
        self._x, self._y = x, y

    def x(self):
        return self._x

    def y(self):
        return self._y


class QRectF:
    def __init__(self, x, y, w, h):
        self.rect = [x, y, w, h]


class QColor:
    def __init__(self, *rgb):  # r, g, b, or a "#rrggbb" theme color
        self.rgb = list(rgb)


class QPen:
    def __init__(self, color, width, *args):
        self.color, self.width = color, width


class QFont:
    def setPixelSize(self, size):
        self.size = size

    def setBold(self, bold):
        pass


class QFontMetricsF:
    def __init__(self, font):
        self._font = font

    def ascent(self):
        return self._font.size * 0.75


def fake_png(width, height):
    return PNG_SIGNATURE + b"%dx%d" % (width, height)


class QImage:
    Format = mock.MagicMock(name="Format")

    def __init__(self, width, height, ops=(), origin=(0, 0)):
        self._width, self._height, self.ops, self.origin = width, height, list(ops), origin

    @staticmethod
    def fromData(data, fmt):
        width, height = bytes(data)[len(PNG_SIGNATURE):].split(b"x")
        return QImage(int(width), int(height))

    def width(self):
        return self._width

    def height(self):
        return self._height

    def convertToFormat(self, fmt):
        return QImage(self._width, self._height, self.ops)

    def copy(self, *rect):
        if rect:
            x, y, w, h = rect
            return QImage(w, h, self.ops, (x, y))
        return QImage(self._width, self._height, self.ops)

    def save(self, device, fmt):
        assert fmt == "PNG" and device.is_open
        device.write(PNG_SIGNATURE + json.dumps({"size": [self._width, self._height], "origin": list(self.origin),
                                                 "ops": self.ops}).encode())
        return True


class QPainter:
    """Records ops on the QImage it paints, or in ``widget_ops`` for a widget."""

    RenderHint = mock.MagicMock(name="RenderHint")
    widget_ops = []

    def __init__(self, device):
        self.ops = device.ops if isinstance(device, QImage) else QPainter.widget_ops

    def setRenderHint(self, hint, on=True):
        pass

    def translate(self, dx, dy):
        self.ops.append(["translate", dx, dy])

    def scale(self, sx, sy):
        self.ops.append(["scale", sx, sy])

    def setClipRect(self, rect):
        self.ops.append(["clip"] + rect.rect)

    def drawImage(self, point, image):
        self.ops.append(["image", point.x(), point.y(), image.width(), image.height()])

    def setPen(self, pen):
        if isinstance(pen, QPen):
            self.ops.append(["pen", pen.color.rgb, pen.width])
        elif isinstance(pen, QColor):
            self.ops.append(["pen", pen.rgb])
        else:
            self.ops.append(["pen", "none"])

    def setBrush(self, brush):
        self.ops.append(["brush", brush.rgb if isinstance(brush, QColor) else "none"])

    def setFont(self, font):
        self.ops.append(["font", font.size])

    def drawPolyline(self, points):
        self.ops.append(["polyline", [[p.x(), p.y()] for p in points]])

    def drawPoint(self, point):
        self.ops.append(["point", [point.x(), point.y()]])

    def drawLine(self, a, b):
        self.ops.append(["line", [a.x(), a.y()], [b.x(), b.y()]])

    def drawPolygon(self, polygon):
        self.ops.append(["polygon", [[p.x(), p.y()] for p in polygon]])

    def drawEllipse(self, rect):
        self.ops.append(["ellipse"] + rect.rect)

    def drawRect(self, rect):
        self.ops.append(["rect"] + rect.rect)

    def drawText(self, point, text):
        self.ops.append(["text", [point.x(), point.y()], text])

    def end(self):
        self.ops.append(["end"])


class QByteArray:
    def __init__(self, data=b""):
        self._data = data

    def data(self):
        return self._data


class QBuffer:
    def __init__(self, array):
        self._array, self.is_open = array, False

    def open(self, mode):
        self.is_open = True
        return True

    def write(self, data):
        self._array._data += data

    def close(self):
        self.is_open = False


class MarkupEditorTest(unittest.TestCase):
    def setUp(self):
        Widget.unhandled_keys, QLineEdit.instances, QPainter.widget_ops = [], [], []
        self.qt = mock.MagicMock(name="Qt")
        qtcore = types.SimpleNamespace(Qt=self.qt, QPointF=QPointF, QRectF=QRectF, QBuffer=QBuffer,
                                       QByteArray=QByteArray, QIODevice=mock.MagicMock())
        qtgui = types.SimpleNamespace(QImage=QImage, QPainter=QPainter, QPen=QPen, QColor=QColor, QFont=QFont,
                                      QFontMetricsF=QFontMetricsF, QPolygonF=list)
        qtwidgets = types.SimpleNamespace(QPushButton=QPushButton, QLineEdit=QLineEdit, **{
            name: type(name, (Widget,), {}) for name in ("QDialog", "QWidget", "QVBoxLayout", "QHBoxLayout")})
        modules = {"PySide": types.SimpleNamespace(QtCore=qtcore, QtGui=qtgui, QtWidgets=qtwidgets),
                   "PySide.QtCore": qtcore, "PySide.QtGui": qtgui, "PySide.QtWidgets": qtwidgets}
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.modules.pop("freecad.maxfcagent.chat.markup_editor", None)
        self.editor_module = importlib.import_module("freecad.maxfcagent.chat.markup_editor")
        self.markup = importlib.import_module("freecad.maxfcagent.chat.markup")
        self.attached = []
        self.editor = self.editor_module.MarkupEditor(fake_png(800, 600), self.attached.append)
        # 800x600 shown in a 400x400 canvas: scale 0.5, 50 px bands above and below
        self.editor.canvas.width.return_value, self.editor.canvas.height.return_value = 400, 400

    def mouse(self, x, y):
        return types.SimpleNamespace(position=lambda: QPointF(x, y), button=lambda: self.qt.MouseButton.LeftButton)

    def drag(self, *path):
        canvas = self.editor.canvas
        canvas.mousePressEvent(self.mouse(*path[0]))
        for point in path[1:]:
            canvas.mouseMoveEvent(self.mouse(*point))
        canvas.mouseReleaseEvent(self.mouse(*path[-1]))

    def attach(self):
        self.editor.attach_button.clicked.emit()
        [png] = self.attached
        self.assertTrue(png.startswith(PNG_SIGNATURE))
        return json.loads(png[len(PNG_SIGNATURE):])

    def key(self, name):
        key = getattr(self.qt.Key, name)
        event = types.SimpleNamespace(key=lambda: key)
        self.editor.keyPressEvent(event)

    def test_the_toolbar_has_the_tools_the_four_colors_and_the_three_widths(self):
        editor = self.editor
        self.assertEqual(list(editor.tool_buttons), ["select", "pen", "arrow", "text", "crop"])
        self.assertEqual(list(editor.color_buttons), [rgb for _, rgb in self.markup.COLORS])
        self.assertEqual(list(editor.width_buttons), [3, 6, 12])
        checked = [b for group in (editor.tool_buttons, editor.color_buttons, editor.width_buttons)
                   for b in group.values() if b.checked]
        self.assertEqual(checked, [editor.tool_buttons["pen"], editor.color_buttons[(255, 0, 0)],
                                   editor.width_buttons[6]])
        editor.tool_buttons["crop"].clicked.emit()
        self.assertEqual(editor.model.tool, "crop")
        self.assertEqual([t for t, b in editor.tool_buttons.items() if b.checked], ["crop"])

    def test_every_toolbar_button_has_a_tooltip_and_delete_undo_and_clear_are_icons(self):
        editor = self.editor
        tips = {name: button.setToolTip.call_args.args[0] for group in (
            editor.tool_buttons, editor.color_buttons, editor.width_buttons) for name, button in group.items()}
        self.assertEqual(tips, {
            "select": "Select: click a line, an arrow or a text, then drag it to move it",
            "pen": "Pen: drag to draw freehand",
            "arrow": "Arrow: drag from the tail to the point",
            "text": "Text: click where it goes, type, Enter writes it, Esc cancels",
            "crop": "Crop: drag a rectangle; only that part is shown and attached",
            self.markup.RED: "Red", self.markup.YELLOW: "Yellow", self.markup.GREEN: "Green",
            self.markup.BLUE: "Blue", 3: "Thin line and text", 6: "Medium line and text", 12: "Thick line and text"})
        for button, name, tip in (
                (editor.delete_button, "Delete selection", "Delete the selected mark (Delete key)"),
                (editor.undo_button, "Undo", "Undo the last stroke, arrow, text, crop, move, delete or change"),
                (editor.clear_button, "Clear", "Clear all")):
            self.assertEqual(button.args, ("",), "an icon, no text")
            button.setAccessibleName.assert_called_with(name)
            button.setToolTip.assert_called_with(tip)
        editor.attach_button.setToolTip.assert_called_with("Attach the marked view to the next message")
        self.assertEqual((editor.cancel_button.args, editor.attach_button.args), (("Cancel",), ("Attach",)))

    def test_the_icons_come_from_svg_files_including_select_delete_undo_and_clear(self):
        names = []

        def icon_svg(name, color):
            names.append((name, color))
            return "<svg/>"

        qtsvg = types.SimpleNamespace(QSvgRenderer=mock.MagicMock(name="QSvgRenderer"))
        sys.modules["PySide"].QtSvg = qtsvg
        sys.modules["PySide"].QtGui.QPixmap = mock.MagicMock(name="QPixmap")
        sys.modules["PySide"].QtGui.QIcon = mock.MagicMock(name="QIcon")
        sys.modules["PySide"].QtCore.QSize = mock.MagicMock(name="QSize")
        with mock.patch.dict(sys.modules, {"PySide.QtSvg": qtsvg, "freecad.maxfcagent.chat.composer":
                                           types.SimpleNamespace(icon_svg=icon_svg)}):
            self.editor.devicePixelRatioF = lambda: 1.0
            self.editor._paint_icons({"button_text": "#eeeeee", "border": "#555555"})
        self.assertEqual(names, [(name, "#eeeeee") for name in ("select", "pen", "arrow", "text", "crop", "delete",
                                                                 "undo", "clear")])
        icons = os.path.join(REPO, "freecad", "maxfcagent", "chat", "icons")
        for name, _ in names:
            with open(os.path.join(icons, name + ".svg"), encoding="utf-8") as svg:
                self.assertIn('stroke="currentColor"', svg.read())
        for button in (self.editor.delete_button, self.editor.undo_button, self.editor.clear_button):
            button.setIcon.assert_called_once()

    def select_stroke(self):
        """A red medium stroke from image (200, 100) to (300, 100), selected with the Select tool."""
        self.drag((100, 100), (150, 100))
        self.editor.tool_buttons["select"].clicked.emit()
        self.drag((125, 100))
        self.assertIsNotNone(self.editor.model.selected)

    def test_the_delete_button_is_enabled_only_with_a_selection(self):
        button = self.editor.delete_button
        button.setEnabled.assert_called_with(False)
        self.select_stroke()
        button.setEnabled.assert_called_with(True)
        self.drag((300, 300))  # empty space
        button.setEnabled.assert_called_with(False)

    def test_the_delete_key_backspace_and_the_button_remove_the_selected_stroke_from_the_attached_png(self):
        for remove in (lambda: self.key("Key_Delete"), lambda: self.key("Key_Backspace"),
                       self.editor.delete_button.clicked.emit):
            self.drag((10, 300))  # image (20, 500), kept
            self.editor.tool_buttons["pen"].clicked.emit()
            self.select_stroke()
            remove()
            self.assertEqual(Widget.unhandled_keys, [])
            self.editor.delete_button.setEnabled.assert_called_with(False)
            self.editor.tool_buttons["pen"].clicked.emit()
        self.assertEqual(self.attach()["ops"], [["pen", [255, 0, 0], 6], ["point", [20, 500]]] * 3 + [["end"]])

    def test_after_deleting_every_mark_attach_is_disabled_and_does_nothing(self):
        self.select_stroke()
        self.editor.delete_button.clicked.emit()
        self.editor.attach_button.setEnabled.assert_called_with(False)
        self.editor.undo_button.setEnabled.assert_called_with(True)
        self.editor.clear_button.setEnabled.assert_called_with(True)
        self.editor.attach_button.clicked.emit()
        self.assertEqual(self.attached, [])
        self.editor.accept.assert_not_called()
        self.editor.undo_button.clicked.emit()
        self.editor.attach_button.setEnabled.assert_called_with(True)

    def test_the_delete_key_without_a_selection_reaches_the_dialog(self):
        self.drag((100, 100))
        self.key("Key_Delete")
        self.assertEqual(len(Widget.unhandled_keys), 1)
        self.assertEqual(len(self.editor.model.items), 1)

    def test_the_delete_keys_do_not_delete_while_a_text_is_typed(self):
        self.select_stroke()
        stroke = self.editor.model.selected
        self.editor.tool_buttons["text"].clicked.emit()
        self.editor.canvas.mousePressEvent(self.mouse(300, 300))
        self.editor.model.selected = stroke  # even if a selection were left
        for name in ("Key_Delete", "Key_Backspace"):
            self.key(name)
        self.assertEqual(self.editor.model.items, [stroke])
        self.assertTrue(self.editor.canvas.editing_text)

    def test_a_color_or_width_button_restyles_the_selected_stroke_in_the_attached_png(self):
        self.select_stroke()
        self.editor.color_buttons[self.markup.BLUE].clicked.emit()
        self.editor.width_buttons[12].clicked.emit()
        self.assertEqual([c for c, b in self.editor.color_buttons.items() if b.checked], [self.markup.BLUE])
        self.assertEqual([w for w, b in self.editor.width_buttons.items() if b.checked], [12])
        self.assertIsNotNone(self.editor.model.selected, "still selected")
        QPainter.widget_ops.clear()
        self.editor.canvas.paintEvent(None)
        self.assertIn(["rect", 194.0, 94.0, 112, 12], QPainter.widget_ops, "the outline redrawn at the new width")
        self.assertEqual(self.attach()["ops"], [
            ["pen", list(self.markup.BLUE), 12], ["polyline", [[200, 100], [300, 100]]], ["end"]])

    def test_selecting_a_mark_checks_its_color_and_width(self):
        self.drag((100, 100), (150, 100))  # red, medium
        self.editor.color_buttons[self.markup.GREEN].clicked.emit()
        self.editor.width_buttons[3].clicked.emit()
        self.editor.tool_buttons["select"].clicked.emit()
        self.drag((125, 100))
        self.assertEqual([c for c, b in self.editor.color_buttons.items() if b.checked], [self.markup.RED])
        self.assertEqual([w for w, b in self.editor.width_buttons.items() if b.checked], [6])

    def test_select_drag_moves_a_stroke_in_the_attached_png(self):
        self.drag((100, 100), (150, 100))  # image (200, 100) to (300, 100)
        self.editor.tool_buttons["select"].clicked.emit()
        self.assertEqual(self.editor.model.tool, "select")
        canvas = self.editor.canvas
        canvas.mousePressEvent(self.mouse(125, 100))
        canvas.mouseMoveEvent(self.mouse(135, 120))  # 20, 40 image pixels
        QPainter.widget_ops.clear()
        canvas.paintEvent(None)
        self.assertIn(["polyline", [[220, 140], [320, 140]]], QPainter.widget_ops)
        self.assertIn(["rect", 217.0, 137.0, 106, 6], QPainter.widget_ops, "the selection's dashed outline")
        canvas.mouseReleaseEvent(self.mouse(135, 120))
        self.editor.undo_button.setEnabled.assert_called_with(True)
        self.assertEqual(self.attach()["ops"], [
            ["pen", [255, 0, 0], 6], ["polyline", [[220, 140], [320, 140]]], ["end"]])

    def test_undo_puts_a_moved_stroke_back(self):
        self.drag((100, 100), (150, 100))
        self.editor.tool_buttons["select"].clicked.emit()
        self.drag((125, 100), (135, 120))
        self.editor.undo_button.clicked.emit()
        self.assertEqual(self.attach()["ops"], [
            ["pen", [255, 0, 0], 6], ["polyline", [[200, 100], [300, 100]]], ["end"]])

    def test_a_color_or_width_change_applies_to_the_next_stroke_only(self):
        self.drag((100, 100), (150, 150))
        self.editor.color_buttons[self.markup.BLUE].clicked.emit()
        self.editor.width_buttons[12].clicked.emit()
        self.assertTrue(self.editor.color_buttons[self.markup.BLUE].checked)
        self.assertFalse(self.editor.color_buttons[self.markup.RED].checked)
        self.assertTrue(self.editor.width_buttons[12].checked)
        self.drag((200, 200))
        self.assertEqual(self.attach()["ops"], [
            ["pen", [255, 0, 0], 6], ["polyline", [[200, 100], [300, 200]]],
            ["pen", list(self.markup.BLUE), 12], ["point", [400, 300]], ["end"]])

    def test_an_arrow_lands_in_the_attached_png(self):
        self.editor.tool_buttons["arrow"].clicked.emit()
        self.editor.color_buttons[self.markup.GREEN].clicked.emit()
        self.drag((100, 150), (200, 150), (300, 150))  # image (200, 200) to (600, 200)
        self.drag((250, 250))  # a click: no arrow
        green = list(self.markup.GREEN)
        self.assertEqual(self.attach()["ops"], [
            ["pen", green, 6], ["line", [200, 200], [568, 200]], ["pen", "none"], ["brush", green],
            ["polygon", [[568, 216], [600, 200], [568, 184]]], ["brush", "none"], ["end"]])

    def test_the_arrow_shows_while_it_is_dragged(self):
        self.editor.tool_buttons["arrow"].clicked.emit()
        canvas = self.editor.canvas
        canvas.mousePressEvent(self.mouse(100, 150))
        canvas.mouseMoveEvent(self.mouse(300, 150))
        QPainter.widget_ops.clear()
        canvas.paintEvent(None)
        self.assertIn(["line", [200, 200], [568, 200]], QPainter.widget_ops)

    def test_an_arrow_without_length_paints_nothing(self):
        self.editor.tool_buttons["arrow"].clicked.emit()
        canvas = self.editor.canvas
        canvas.mousePressEvent(self.mouse(100, 150))
        QPainter.widget_ops.clear()
        canvas.paintEvent(None)  # right after the press
        canvas.mouseMoveEvent(self.mouse(300, 150))
        canvas.mouseMoveEvent(self.mouse(100, 150))
        canvas.paintEvent(None)  # dragged back to its start
        self.assertEqual([op for op in QPainter.widget_ops if op[0] in ("line", "polygon")], [])
        self.assertEqual([op for op in QPainter.widget_ops if op == ["end"]], [["end"], ["end"]])

    def test_a_painting_error_still_ends_the_painter(self):
        self.drag((100, 100))
        QPainter.widget_ops.clear()
        with mock.patch.object(self.editor_module, "_paint_items", side_effect=RuntimeError("boom")), \
                mock.patch.object(QPainter, "end", autospec=True, side_effect=QPainter.end) as end:
            with self.assertRaises(RuntimeError):
                self.editor.canvas.paintEvent(None)
            self.assertEqual(end.call_count, 1, "the canvas painter")
            with self.assertRaises(RuntimeError):
                self.editor.attach_button.clicked.emit()
            self.assertEqual(end.call_count, 2, "the attached image's painter")
        self.assertEqual(self.attached, [])

    def test_a_text_is_typed_where_clicked_and_lands_in_the_attached_png(self):
        self.editor.tool_buttons["text"].clicked.emit()
        self.editor.color_buttons[self.markup.YELLOW].clicked.emit()
        self.editor.width_buttons[3].clicked.emit()
        self.editor.canvas.mousePressEvent(self.mouse(100, 100))  # image (200, 100)
        [field] = QLineEdit.instances
        field.move.assert_called_with(100, 100)
        field.show.assert_called_with()
        field.setFocus.assert_called_with()
        self.assertTrue(self.editor.model.is_empty, "nothing is written before Enter")
        field.type("agujero")
        field.editingFinished.emit()  # Enter
        field.deleteLater.assert_called_with()
        self.assertFalse(self.editor.model.is_empty)
        self.assertEqual(self.attach()["ops"], [
            ["font", 24], ["pen", list(self.markup.YELLOW)], ["text", [200, 118.0], "agujero"], ["end"]])

    def test_esc_cancels_the_text_and_keeps_the_window_open(self):
        self.editor.tool_buttons["text"].clicked.emit()
        self.editor.canvas.mousePressEvent(self.mouse(100, 100))
        [field] = QLineEdit.instances
        field.type("borrar")
        self.key("Key_Escape")
        field.editingFinished.emit()  # the hidden field losing focus
        self.assertTrue(self.editor.model.is_empty)
        self.assertEqual(Widget.unhandled_keys, [], "Esc did not reach the dialog: it stays open")
        self.key("Key_Escape")  # no text being typed: the dialog's Esc closes it
        self.assertEqual(len(Widget.unhandled_keys), 1)

    def test_enter_never_attaches(self):
        self.drag((100, 100))
        self.key("Key_Return")
        self.assertEqual(Widget.unhandled_keys, [])
        self.assertEqual(self.attached, [])

    def test_a_click_elsewhere_writes_the_text_being_typed(self):
        self.editor.tool_buttons["text"].clicked.emit()
        self.editor.canvas.mousePressEvent(self.mouse(100, 100))
        QLineEdit.instances[0].type("uno")
        self.editor.canvas.mousePressEvent(self.mouse(200, 200))
        QLineEdit.instances[1].type("   ")
        self.editor.attach_button.clicked.emit()  # the blank second text is not written
        self.assertEqual([item.text for item in self.editor.model.items], ["uno"])

    def test_a_crop_alone_attaches_the_crop_at_full_resolution(self):
        self.assertEqual([b for b in (self.editor.attach_button, self.editor.undo_button)
                          if b.setEnabled.call_args != mock.call(False)], [])
        self.editor.tool_buttons["crop"].clicked.emit()
        self.drag((50, 100), (250, 250))  # image (100, 100) to (500, 400)
        self.editor.attach_button.setEnabled.assert_called_with(True)
        self.assertEqual(self.attach(), {"size": [400, 300], "origin": [100, 100], "ops": [
            ["translate", -100, -100], ["end"]]})

    def test_marks_after_a_crop_map_through_it_and_the_canvas_shows_only_the_crop(self):
        self.editor.tool_buttons["crop"].clicked.emit()
        self.drag((50, 100), (250, 250))  # the 400x300 region at (100, 100): scale 1, 50 px bands
        self.editor.tool_buttons["pen"].clicked.emit()
        self.drag((0, 50), (400, 350))
        QPainter.widget_ops.clear()
        self.editor.canvas.paintEvent(None)
        self.assertEqual(QPainter.widget_ops, [
            ["translate", 0.0, 50.0], ["scale", 1.0, 1.0], ["translate", -100, -100], ["clip", 100, 100, 400, 300],
            ["image", 0, 0, 800, 600], ["pen", [255, 0, 0], 6], ["polyline", [[100.0, 100.0], [499, 399]]],
            ["end"]])
        self.assertEqual(self.attach(), {"size": [400, 300], "origin": [100, 100], "ops": [
            ["translate", -100, -100], ["pen", [255, 0, 0], 6], ["polyline", [[100.0, 100.0], [499, 399]]],
            ["end"]]})

    def test_undo_removes_the_crop(self):
        self.editor.tool_buttons["crop"].clicked.emit()
        self.drag((50, 100), (250, 250))
        self.editor.tool_buttons["pen"].clicked.emit()
        self.drag((200, 200))
        self.editor.undo_button.clicked.emit()
        self.editor.undo_button.clicked.emit()
        self.editor.attach_button.setEnabled.assert_called_with(False)
        self.drag((100, 100))
        self.assertEqual(self.attach(), {"size": [800, 600], "origin": [0, 0], "ops": [
            ["pen", [255, 0, 0], 6], ["point", [200, 100]], ["end"]]})


if __name__ == "__main__":
    unittest.main()
