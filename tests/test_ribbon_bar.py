import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtTest import QTest

from qualcoder import ribbon_bar
from qualcoder.ribbon_bar import COLLAPSED, COMPACT, FULL, RIGHT_MARGIN, RibbonBar


class TestRibbonBar(TestCase):
    """Ribbon drawn with fixed positions: groups, compact small buttons, collapsed groups and status text."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.host = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(self.host)
        layout.setContentsMargins(0, 0, 0, 0)
        self.bar = QtWidgets.QGroupBox()
        self.bar.setObjectName("groupBox")
        self.bar.setFixedHeight(102)
        layout.addWidget(self.bar)
        layout.addStretch()
        # Filter group: a single field, so it never collapses
        self.search = QtWidgets.QLineEdit(self.bar)
        self.search.setGeometry(8, 4, 120, 24)
        self._caption("label_group_filter", "Filter", 8, 120)
        self._separator(131)
        # Add group: one large button and three small ones
        self.large = self._button("Import files", 146, 4, 60, 76, large=True)
        self.small = [self._button(f"Action {row}", 210, 4 + 26 * row, 90, 24) for row in range(3)]
        self._caption("label_group_add", "Add", 146, 154)
        self._separator(303)
        # View group: two small buttons
        self.view = [self._button(f"View {row}", 318, 4 + 26 * row, 80, 24) for row in range(2)]
        self._caption("label_group_view", "View", 318, 80)
        self._separator(401)
        self.status = QtWidgets.QLabel("Files: 3", self.bar)
        self.status.setGeometry(420, 30, 120, 24)

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        self.qt_app.processEvents()

    def _button(self, text, x, y, width, height, large=False):
        button = QtWidgets.QToolButton(self.bar)
        button.setText(text)
        style = QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon if large \
            else QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        button.setToolButtonStyle(style)
        button.setGeometry(x, y, width, height)
        return button

    def _caption(self, name, text, x, width):
        label = QtWidgets.QLabel(text, self.bar)
        label.setObjectName(name)
        label.setGeometry(x, 82, width, 18)

    def _separator(self, x):
        line = QtWidgets.QFrame(self.bar)
        line.setFrameShape(QtWidgets.QFrame.Shape.VLine)
        line.setGeometry(x, 6, 12, 92)

    def _show(self, width):
        self.host.resize(width, 240)
        self.host.show()
        self.qt_app.processEvents()
        QTest.qWait(10)

    def _group(self, ribbon, caption):
        return next(group for group in ribbon.groups if group.caption and group.caption.widget.text() == caption)

    def test_wide_bar_shows_every_group_in_full(self):
        ribbon = RibbonBar(self.bar)
        self._show(1200)
        self.assertEqual({group.state for group in ribbon.groups}, {FULL})
        self.assertEqual(self.large.text(), "Import\nfiles")
        self.assertEqual(self.small[0].text().strip(), "Action 0")
        self.assertFalse(self.status.isHidden())
        self.assertGreater(self.view[0].geometry().x(), self.small[0].geometry().right())
        self.assertEqual(self.small[0].geometry().x(), self.small[2].geometry().x())

    def test_narrow_bar_drops_small_texts_from_the_right_then_collapses_groups(self):
        ribbon = RibbonBar(self.bar)
        self._show(1200)
        full_width = ribbon._needed_width([group for group in ribbon.groups if not group.is_status()])
        self._show(full_width - 10)
        self.assertEqual(self._group(ribbon, "View").state, COMPACT)
        self.assertEqual(self._group(ribbon, "Add").state, FULL)
        self.assertEqual(self.view[0].text(), "")
        self.assertEqual(self.view[0].accessibleName(), "View 0")
        self.assertTrue(self.status.isHidden())
        self._show(250)
        self.assertEqual(self._group(ribbon, "Add").state, COLLAPSED)
        self.assertEqual(self._group(ribbon, "Filter").state, FULL)
        self.assertIs(self.search.parent(), self.bar)
        self.assertIsNot(self.large.parent(), self.bar)
        self._show(1200)
        self.assertEqual({group.state for group in ribbon.groups}, {FULL})
        self.assertIs(self.large.parent(), self.bar)
        self.assertEqual(self.view[0].text().strip(), "View 0")
        self.assertEqual(self.view[0].accessibleName(), "")

    def test_collapsed_group_opens_below_its_button_and_runs_the_action(self):
        ribbon = RibbonBar(self.bar)
        self._show(250)
        group = self._group(ribbon, "Add")
        self.assertEqual(group.state, COLLAPSED)
        pressed = []
        self.small[1].pressed.connect(lambda: pressed.append(True))
        QTest.mouseClick(group.button, QtCore.Qt.MouseButton.LeftButton)
        self.assertTrue(group.panel.isVisible())
        self.assertEqual(self.small[1].text().strip(), "Action 1")
        QTest.mouseClick(self.small[1], QtCore.Qt.MouseButton.LeftButton)
        self.qt_app.processEvents()
        self.assertFalse(group.panel.isVisible())
        self.assertEqual(pressed, [True])

    def test_group_with_a_text_field_collapses_after_the_other_groups(self):
        clear = self._button("Clear filter", 8, 30, 110, 24)
        ribbon = RibbonBar(self.bar)
        self._show(1200)
        groups = [group for group in ribbon.groups if not group.is_status()]
        filter_group = self._group(ribbon, "Filter")
        self._show(100)
        self.assertEqual(filter_group.state, COLLAPSED)
        self.assertIsNot(clear.parent(), self.bar)
        filter_group.state = FULL
        width_with_filter_open = ribbon._needed_width(groups) + RIGHT_MARGIN
        self._show(width_with_filter_open + 4)
        self.assertEqual(filter_group.state, FULL)
        self.assertEqual(self._group(ribbon, "Add").state, COLLAPSED)
        self._show(width_with_filter_open - 10)
        self.assertEqual(filter_group.state, COLLAPSED)
        self._show(1200)
        self.assertIs(self.search.parent(), self.bar)
        self.assertIs(clear.parent(), self.bar)

    def test_push_button_keeps_the_text_set_by_the_module(self):
        button = QtWidgets.QPushButton("Start segment", self.bar)
        button.setGeometry(318, 56, 120, 24)
        RibbonBar(self.bar)
        self._show(1200)
        button.setText("End segment")
        self._show(250)
        self._show(1200)
        self.assertEqual(button.text(), "End segment")

    def test_bar_with_fields_and_one_small_button_keeps_its_three_rows_when_collapsed(self):
        self.bar.hide()
        bar = QtWidgets.QGroupBox()
        bar.setObjectName("groupBox_fields")
        bar.setFixedHeight(102)
        self.host.layout().insertWidget(0, bar)
        for row in range(3):
            QtWidgets.QLineEdit(bar).setGeometry(8, 4 + 26 * row, 150, 24)
        button = QtWidgets.QToolButton(bar)
        button.setText("Attributes")
        button.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setGeometry(162, 30, 100, 24)
        caption = QtWidgets.QLabel("Select", bar)
        caption.setObjectName("label_group_select")
        caption.setGeometry(8, 82, 254, 18)
        ribbon = RibbonBar(bar)
        self._show(60)
        group = ribbon.groups[0]
        self.assertEqual(group.state, COLLAPSED)
        self.assertGreaterEqual(group.button.height(), 76)
        self.assertGreaterEqual(group.panel.height(), 76)

    def test_small_group_opens_again_when_a_large_group_has_to_collapse(self):
        self.bar.hide()
        bar = QtWidgets.QGroupBox()
        bar.setObjectName("groupBox_options")
        bar.setFixedHeight(102)
        self.host.layout().insertWidget(0, bar)
        for row in range(3):
            QtWidgets.QLineEdit(bar).setGeometry(8, 4 + 26 * row, 300, 24)
        QtWidgets.QLabel("Export as", bar).setGeometry(326, 4, 120, 24)
        QtWidgets.QComboBox(bar).setGeometry(326, 30, 120, 24)
        captions = (("label_group_options", "Options", 8, 300), ("label_group_export", "Export", 326, 120))
        for name, text, x, width in captions:
            caption = QtWidgets.QLabel(text, bar)
            caption.setObjectName(name)
            caption.setGeometry(x, 82, width, 18)
        line = QtWidgets.QFrame(bar)
        line.setFrameShape(QtWidgets.QFrame.Shape.VLine)
        line.setGeometry(311, 6, 12, 92)
        ribbon = RibbonBar(bar)
        self._show(300)
        options, export = ribbon.groups
        self.assertEqual(options.state, COLLAPSED)
        self.assertEqual(export.state, FULL)

    def test_wrapped_status_text_hides_when_its_lines_do_not_fit(self):
        self.status.setWordWrap(True)
        self.status.setText(" ".join(["Code and category frequencies"] * 4))
        self.status.setGeometry(420, 4, 700, 76)
        RibbonBar(self.bar)
        self._show(1300)
        self.assertFalse(self.status.isHidden())
        self.assertGreater(self.status.heightForWidth(95), 76)
        self._show(self.status.x() + 95 + RIGHT_MARGIN)
        self.assertTrue(self.status.isHidden())

    def test_radio_button_is_as_wide_as_its_text(self):
        radio = QtWidgets.QRadioButton("All coders of the project", self.bar)
        radio.setGeometry(318, 56, 40, 24)
        RibbonBar(self.bar)
        self._show(1200)
        self.assertGreaterEqual(radio.width(), radio.fontMetrics().horizontalAdvance(radio.text()))

    def test_label_of_a_field_is_as_wide_as_its_text_with_a_large_font(self):
        self.host.setStyleSheet("font: 20pt;")
        label = QtWidgets.QLabel("Count cut off", self.bar)
        label.setGeometry(318, 56, 99, 24)
        field = QtWidgets.QLineEdit(self.bar)
        field.setGeometry(419, 56, 60, 24)
        RibbonBar(self.bar)
        self._show(1600)
        self.assertGreaterEqual(label.width(), label.fontMetrics().horizontalAdvance(label.text()))
        self.assertGreaterEqual(field.x(), label.geometry().right())

    def _open_dialog_on_press(self, button):
        def open_dialog():
            dialog = QtWidgets.QDialog(self.host)
            QtCore.QTimer.singleShot(50, dialog.accept)
            dialog.exec()

        button.pressed.connect(open_dialog)
        self._show(1200)
        QTest.qWaitForWindowActive(self.host)
        QTest.mousePress(button, QtCore.Qt.MouseButton.LeftButton)
        QTest.qWait(20)

    def test_button_that_opens_a_dialog_when_pressed_does_not_stay_pressed(self):
        RibbonBar(self.bar)
        self._open_dialog_on_press(self.small[1])
        self.assertFalse(self.small[1].isDown())

    def test_icon_bar_button_that_opens_a_dialog_when_pressed_does_not_stay_pressed(self):
        icon_bar = QtWidgets.QGroupBox(self.host)
        self.host.layout().addWidget(icon_bar)
        button = QtWidgets.QToolButton(icon_bar)
        button.setGeometry(4, 4, 28, 28)
        RibbonBar(self.bar, (icon_bar,))
        self._open_dialog_on_press(button)
        self.assertFalse(button.isDown())

    def test_fields_get_a_soft_border_and_check_boxes_rounded_corners(self):
        check_box = QtWidgets.QCheckBox("Case sensitive", self.bar)
        check_box.setGeometry(420, 56, 140, 24)
        RibbonBar(self.bar)
        self._show(1600)
        style = self.bar.styleSheet()
        self.assertIn("QGroupBox#groupBox QLineEdit {border: 1px solid", style)
        self.assertIn("QGroupBox#groupBox QComboBox QLineEdit {border: none;", style)
        self.assertIn("QGroupBox#groupBox QCheckBox::indicator {width:", style)
        self.assertIn("border-radius: 4px", style.split("QCheckBox::indicator {", 1)[1].split("}", 1)[0])
        check_mark = style.split("QCheckBox::indicator:checked {", 1)[1].split('url("', 1)[1].split('")', 1)[0]
        self.assertTrue(Path(check_mark).is_file())
        self.assertFalse(QtGui.QImage(check_mark).isNull())

    def test_status_title_is_hidden_rather_than_cut_when_the_bar_is_narrow(self):
        title = QtWidgets.QLabel("A long report title in the status area of the bar", self.bar)
        title.setProperty("role", "status_title")
        title.setGeometry(420, 4, 400, 50)
        RibbonBar(self.bar)
        for width in (1600, 700):
            with self.subTest(width=width):
                self._show(width)
                if title.isVisible():
                    self.assertLessEqual(title.fontMetrics().horizontalAdvance(title.text()), title.width())
        self.assertFalse(title.isVisible())

    def test_status_title_takes_a_larger_font_that_fits_its_height(self):
        title = QtWidgets.QLabel("SQL reports", self.bar)
        title.setProperty("role", "status_title")
        title.setGeometry(420, 4, 300, 50)
        self.status.setGeometry(420, 56, 120, 24)
        RibbonBar(self.bar)
        self._show(1600)
        self.assertGreater(title.font().pointSizeF(), self.status.font().pointSizeF())
        self.assertLessEqual(title.fontMetrics().height(), title.height())
        self.assertTrue(title.isVisible())

    def _options_group(self):
        """Two labelled fields stacked in rows, with a column of check boxes to their right."""

        rows = []
        for row in range(3):
            label = QtWidgets.QLabel(f"Option {row}", self.bar)
            label.setGeometry(560, 4 + 26 * row, 80, 24)
            field = QtWidgets.QLineEdit(self.bar)
            field.setGeometry(642, 4 + 26 * row, 50, 24)
            rows.append((label, field))
        checks = []
        for row in range(2):
            check = QtWidgets.QCheckBox(f"Check {row}", self.bar)
            check.setGeometry(696, 4 + 26 * row, 90, 24)
            checks.append(check)
        self._caption("label_group_options", "Options", 560, 226)
        self.status.setGeometry(820, 30, 120, 24)
        self._separator(800)
        return rows, checks

    def test_hidden_rows_leave_no_gap_above_the_others_of_their_column(self):
        rows, checks = self._options_group()
        RibbonBar(self.bar)
        rows[0][0].hide()
        rows[0][1].hide()
        self._show(1600)
        self.assertEqual(rows[0][0].y(), rows[1][0].y())
        self.assertEqual(rows[1][0].y(), rows[1][1].y())
        self.assertEqual(rows[2][0].y(), rows[2][1].y())
        self.assertLess(rows[1][1].y(), rows[2][1].y())
        self.assertEqual(4, checks[0].y())
        self.assertGreater(checks[1].y(), checks[0].y())

    def test_label_keeps_its_field_when_only_one_of_them_is_hidden(self):
        rows, checks = self._options_group()
        RibbonBar(self.bar)
        self._show(1600)
        designer = [(label.y(), field.y()) for label, field in rows]
        rows[0][1].hide()
        self._show(1600)
        self.assertEqual(designer[1], (rows[1][0].y(), rows[1][1].y()))
        self.assertEqual(designer[2], (rows[2][0].y(), rows[2][1].y()))

    def test_icon_bar_gets_the_flat_buttons_of_the_ribbon_without_its_frame(self):
        icon_bar = QtWidgets.QGroupBox(self.host)
        icon_bar.setObjectName("groupBox_file_buttons")
        QtWidgets.QToolButton(icon_bar)
        RibbonBar(self.bar, (icon_bar,))
        self._show(1200)
        self.assertIn("#groupBox_file_buttons > QToolButton:hover", icon_bar.styleSheet())
        self.assertNotIn("border-radius: 6px", icon_bar.styleSheet())
        self.assertIn("border-radius: 6px", self.bar.styleSheet())

    def test_widget_hidden_by_the_module_stays_hidden_and_frees_its_place(self):
        self.small[0].hide()
        ribbon = RibbonBar(self.bar)
        self._show(1200)
        self.assertTrue(self.small[0].isHidden())
        self.large.hide()
        QTest.qWait(20)
        self.assertLess(self.small[1].geometry().x(), 210)
        self._show(250)
        self._show(1200)
        self.assertTrue(self.small[0].isHidden())
        self.assertTrue(self.large.isHidden())
        self.assertEqual({group.state for group in ribbon.groups}, {FULL})

    def test_bar_height_follows_the_font(self):
        self.host.setStyleSheet("font: 18pt;")
        RibbonBar(self.bar)
        self._show(1200)
        self.assertGreater(self.bar.height(), 102)
        self.assertGreater(self.large.height(), 76)

    def test_enter_presses_the_button_with_the_focus(self):
        RibbonBar(self.bar)
        self._show(1200)
        presses = []
        self.small[0].clicked.connect(lambda: presses.append("small"))
        self.large.clicked.connect(lambda: presses.append("large"))
        self.small[0].setFocus()
        QTest.keyClick(self.small[0], QtCore.Qt.Key.Key_Return)
        self.large.setFocus()
        QTest.keyClick(self.large, QtCore.Qt.Key.Key_Enter)
        self.assertEqual(["small", "large"], presses)
        # Enter in the text field, or with Ctrl, is left to the module
        QTest.keyClick(self.large, QtCore.Qt.Key.Key_Return, QtCore.Qt.KeyboardModifier.ControlModifier)
        self.search.setFocus()
        QTest.keyClick(self.search, QtCore.Qt.Key.Key_Return)
        self.assertEqual(["small", "large"], presses)

    def test_bar_keeps_its_style_when_the_temporary_folder_has_an_apostrophe(self):
        messages = []
        previous = QtCore.qInstallMessageHandler(lambda mode, context, message: messages.append(message))
        self.addCleanup(QtCore.qInstallMessageHandler, previous)
        ribbon_bar._check_mark_file.cache_clear()
        self.addCleanup(ribbon_bar._check_mark_file.cache_clear)
        with TemporaryDirectory() as parent:
            folder = Path(parent) / "O'Brien"
            folder.mkdir()
            with patch('qualcoder.ribbon_bar._check_mark_folder', return_value=SimpleNamespace(name=str(folder))):
                RibbonBar(self.bar)
                self._show(1200)
        self.assertEqual([], [message for message in messages if 'stylesheet' in message])
