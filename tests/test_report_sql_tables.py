"""SQL reports: the list of tables marks views with their own icon, readable in every theme."""

import os
import sqlite3
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from PyQt6 import QtGui, QtWidgets, sip

from qualcoder.report_sql import DialogSQL


class TestSqlTableList(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        translation = patch('builtins._', side_effect=lambda text: text, create=True)
        translation.start()
        self.addCleanup(translation.stop)
        self.icons = {}
        icons = patch('qualcoder.report_sql.qta.icon', side_effect=self._icon)
        icons.start()
        self.addCleanup(icons.stop)
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.executescript(
            "create table code_text (ctid integer primary key, owner text);"
            "create table coder_names (name text, visibility integer);"
            "create table stored_sql (title text, description text, grouper text, ssql text);"
            "create view code_text_visible as select * from code_text where owner in "
            "(select name from coder_names where visibility = 1);")
        settings = {'fontsize': 12, 'docfontsize': 12, 'font': 'Noto Sans'}
        self.dialog = DialogSQL(SimpleNamespace(conn=conn, settings=settings), QtWidgets.QTextEdit())
        self.addCleanup(sip.delete, self.dialog)

    def _icon(self, name, **_options):
        return self.icons.setdefault(name, QtGui.QIcon(QtGui.QPixmap(4, 4)))

    def _top_item(self, text):
        tree = self.dialog.ui.treeWidget
        return next(tree.topLevelItem(row) for row in range(tree.topLevelItemCount())
                    if tree.topLevelItem(row).text(0) == text)

    def test_views_and_tables_have_their_own_icons_and_no_patterned_background(self):
        table, view = self._top_item('code_text'), self._top_item('code_text_visible')
        self.assertEqual(table.icon(0).cacheKey(), self.icons['mdi6.table'].cacheKey())
        self.assertEqual(view.icon(0).cacheKey(), self.icons['mdi6.table-eye'].cacheKey())
        for item in (table, view, view.child(0)):
            self.assertEqual(item.background(0).style(), QtGui.QBrush().style())
