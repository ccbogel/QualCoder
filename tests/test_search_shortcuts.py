import unittest

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtTest import QTest

from qualcoder.helpers import setup_search_shortcuts


class TestSearchShortcuts(unittest.TestCase):
    """Exercise the central search box shortcuts through Qt's event propagation.

    Ctrl+F is owned solely by the QShortcut installed by setup_search_shortcuts;
    Enter/Shift+Enter are owned by the SearchShortcutsEventFilter on the line edit.
    """

    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def make_widget(self, parent=None):
        widget = QtWidgets.QWidget(parent)
        self.addCleanup(widget.deleteLater)
        return widget

    def make_line_edit(self, parent=None, text=""):
        line_edit = QtWidgets.QLineEdit(parent)
        line_edit.setText(text)
        self.addCleanup(line_edit.deleteLater)
        return line_edit

    def show_window(self, window):
        window.show()
        QtWidgets.QApplication.setActiveWindow(window)
        self.qt_app.processEvents()
        self.addCleanup(window.close)

    def press_ctrl_f(self, widget):
        QTest.keyClick(widget, QtCore.Qt.Key.Key_F, QtCore.Qt.KeyboardModifier.ControlModifier)
        self.qt_app.processEvents()

    def test_enter_calls_next_callback(self):
        parent = self.make_widget()
        line_edit = self.make_line_edit(parent)
        called = []
        setup_search_shortcuts(line_edit, next_callback=lambda: called.append("next"),
                               prev_callback=lambda: called.append("prev"), parent_widget=parent)

        ev = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Return,
                             QtCore.Qt.KeyboardModifier.NoModifier)
        QtWidgets.QApplication.sendEvent(line_edit, ev)

        self.assertEqual(called, ["next"])

    def test_shift_enter_calls_prev_callback(self):
        parent = self.make_widget()
        line_edit = self.make_line_edit(parent)
        called = []
        setup_search_shortcuts(line_edit, next_callback=lambda: called.append("next"),
                               prev_callback=lambda: called.append("prev"), parent_widget=parent)

        ev = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Return,
                             QtCore.Qt.KeyboardModifier.ShiftModifier)
        QtWidgets.QApplication.sendEvent(line_edit, ev)

        self.assertEqual(called, ["prev"])

    def test_shift_enter_without_prev_callback_is_noop(self):
        parent = self.make_widget()
        line_edit = self.make_line_edit(parent)
        called = []
        setup_search_shortcuts(line_edit, next_callback=lambda: called.append("next"),
                               prev_callback=None, parent_widget=parent)

        ev = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Return,
                             QtCore.Qt.KeyboardModifier.ShiftModifier)
        handled = QtWidgets.QApplication.sendEvent(line_edit, ev)

        self.assertTrue(handled)
        self.assertEqual(called, [])

    def test_other_keys_pass_through(self):
        parent = self.make_widget()
        line_edit = self.make_line_edit(parent)
        setup_search_shortcuts(line_edit, parent_widget=parent)

        ev = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_A,
                             QtCore.Qt.KeyboardModifier.NoModifier, "a")
        QtWidgets.QApplication.sendEvent(line_edit, ev)

        self.assertEqual(line_edit.text(), "a")

    def test_return_pressed_signal_not_fired_when_handled(self):
        parent = self.make_widget()
        line_edit = self.make_line_edit(parent)
        signal_fired = []
        line_edit.returnPressed.connect(lambda: signal_fired.append(True))
        called = []
        setup_search_shortcuts(line_edit, next_callback=lambda: called.append("next"),
                               parent_widget=parent)

        ev = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Return,
                             QtCore.Qt.KeyboardModifier.NoModifier)
        QtWidgets.QApplication.sendEvent(line_edit, ev)

        self.assertEqual(called, ["next"])
        self.assertEqual(signal_fired, [])

    def test_parent_widget_is_required(self):
        line_edit = self.make_line_edit()
        with self.assertRaises(TypeError):
            setup_search_shortcuts(line_edit)

    def test_shortcut_context_is_widget_with_children(self):
        parent = self.make_widget()
        line_edit = self.make_line_edit(parent)
        setup_search_shortcuts(line_edit, parent_widget=parent)

        shortcut = getattr(line_edit, "_find_shortcut", None)
        self.assertIsNotNone(shortcut)
        self.assertEqual(shortcut.context(), QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)

    def test_ctrl_f_inside_parent_focuses_and_selects_all(self):
        window = self.make_widget()
        line_edit = self.make_line_edit(window, "test query")
        other = self.make_line_edit(window)
        self.show_window(window)
        setup_search_shortcuts(line_edit, parent_widget=window)

        other.setFocus()
        self.qt_app.processEvents()
        self.assertFalse(line_edit.hasFocus())

        self.press_ctrl_f(other)

        self.assertTrue(line_edit.hasFocus())
        self.assertEqual(line_edit.selectedText(), "test query")

    def test_ctrl_f_outside_parent_widget_does_not_fire(self):
        window = self.make_widget()
        container = self.make_widget(window)
        line_edit = self.make_line_edit(container, "test query")
        outside = self.make_line_edit(window)
        self.show_window(window)
        setup_search_shortcuts(line_edit, parent_widget=container)

        outside.setFocus()
        self.qt_app.processEvents()
        self.press_ctrl_f(outside)

        self.assertFalse(line_edit.hasFocus())
        self.assertTrue(outside.hasFocus())

    def test_before_find_callback_can_unhide_container(self):
        window = self.make_widget()
        container = self.make_widget(window)
        line_edit = self.make_line_edit(container, "test query")
        other = self.make_line_edit(window)
        self.show_window(window)
        container.hide()
        self.qt_app.processEvents()
        setup_search_shortcuts(line_edit, parent_widget=window, before_find_callback=container.show)

        other.setFocus()
        self.qt_app.processEvents()
        self.press_ctrl_f(other)

        self.assertFalse(container.isHidden())
        self.assertTrue(line_edit.hasFocus())
        self.assertEqual(line_edit.selectedText(), "test query")


if __name__ == "__main__":
    unittest.main()
