"""Tests for the page number field of Code PDF."""

import builtins
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

builtins._ = getattr(builtins, '_', lambda value: value)

from PyQt6 import QtWidgets

from qualcoder.code_pdf import DialogCodePdf


class TestCodePdfPageField(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.field = QtWidgets.QLineEdit()
        self.addCleanup(self.field.deleteLater)
        self.window = SimpleNamespace(total_pages=9, view=MagicMock(), ui=SimpleNamespace(lineEdit_page=self.field))
        # The buttons of the bar do not take the focus, so the field keeps it after Enter
        focus = patch.object(self.field, 'hasFocus', return_value=True)
        focus.start()
        self.addCleanup(focus.stop)

    def test_field_follows_the_page_after_its_number_was_used(self):
        self.field.insert("5")
        DialogCodePdf.goto_page_from_edit(self.window)
        self.window.view.goto_page.assert_called_once_with(4)
        DialogCodePdf.update_page_indicator(self.window, 5)
        self.assertEqual("6", self.field.text())

    def test_number_being_typed_is_kept(self):
        self.field.insert("5")
        DialogCodePdf.update_page_indicator(self.window, 2)
        self.assertEqual("5", self.field.text())
