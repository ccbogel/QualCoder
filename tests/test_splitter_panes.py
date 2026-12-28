"""Tests for the side panes of a splitter that close to no size."""

import builtins
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

builtins._ = getattr(builtins, '_', lambda value: value)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from qualcoder.code_text import DialogCodeText
from qualcoder.helpers import hide_collapsed_last_pane, set_splitter_sizes


class TestSplitterPanes(TestCase):

    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.panes = [QtWidgets.QTextEdit() for _ in range(3)]
        for pane in self.panes:
            self.splitter.addWidget(pane)
        self.splitter.resize(900, 300)
        self.splitter.show()
        QTest.qWait(10)

    def tearDown(self):
        self.splitter.close()
        self.splitter.deleteLater()

    def _right_edge_of_middle_pane(self):
        return self.panes[1].geometry().right()

    def test_closed_pane_at_the_edge_leaves_no_divider(self):
        set_splitter_sizes(self.splitter, [200, 700, 0])
        QTest.qWait(10)
        self.assertFalse(self.panes[2].isVisible())
        self.assertFalse(self.splitter.handle(2).isVisible())
        self.assertEqual(self.splitter.width() - 1, self._right_edge_of_middle_pane())

    def test_pane_opens_again_with_a_size(self):
        set_splitter_sizes(self.splitter, [200, 700, 0])
        set_splitter_sizes(self.splitter, [200, 400, 300])
        QTest.qWait(10)
        self.assertTrue(self.panes[2].isVisible())
        self.assertGreater(self.splitter.sizes()[2], 200)

    def test_pane_dragged_to_no_size_is_hidden(self):
        set_splitter_sizes(self.splitter, [200, 400, 300])
        self.splitter.splitterMoved.connect(lambda: hide_collapsed_last_pane(self.splitter))
        self.splitter.moveSplitter(self.splitter.width(), 2)
        QTest.qWait(10)
        self.assertFalse(self.panes[2].isVisible())
        self.assertTrue(self.panes[0].isVisible())

    def test_first_pane_dragged_to_no_size_keeps_its_divider(self):
        set_splitter_sizes(self.splitter, [200, 400, 300])
        self.splitter.splitterMoved.connect(lambda: hide_collapsed_last_pane(self.splitter))
        self.splitter.moveSplitter(0, 1)
        QTest.qWait(10)
        self.assertEqual(0, self.splitter.sizes()[0])
        self.assertTrue(self.panes[0].isVisible())
        self.assertTrue(self.splitter.handle(1).isVisible())

    def test_side_pane_of_code_text_keeps_its_width_when_closed_and_opened(self):
        set_splitter_sizes(self.splitter, [200, 400, 300])
        QTest.qWait(10)
        window = SimpleNamespace(ui=SimpleNamespace(splitter=self.splitter, pushButton_right_side_pane=MagicMock()),
                                 right_pane_size=260)
        sizes = self.splitter.sizes()
        with patch('qualcoder.code_text.qta.icon'):
            for _press in range(6):
                DialogCodeText.show_right_side_pane(window)
                QTest.qWait(5)
        self.assertEqual(sizes, self.splitter.sizes())
