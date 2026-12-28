# -*- coding: utf-8 -*-

"""
This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Authors: Colin Curtain C, Kai Dröge, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder-org.github.io
https://qualcoder.org/
"""

import logging
import os
from pathlib import Path
import time

from PyQt6 import QtCore, QtWidgets, QtGui
import qtawesome as qta

from .code_text import DialogCodeText  # for isinstance()
from .confirm_delete import DialogConfirmDelete
from .GUI.ui_dialog_manage_links import Ui_Dialog_manage_links
from .helpers import Message, select_file_to_open
from .ribbon_bar import RibbonBar
from .code_av import DialogCodeAV  # for isinstance()
from .view_image import DialogCodeImage  # DialogCodeImage for isinstance()

logger = logging.getLogger(__name__)


class DialogManageLinks(QtWidgets.QDialog):
    """ Fix bad file links. Can browse to correct location to set a new file path.
    """

    def __init__(self, app, parent_text_edit, tab_coding):

        self.app = app
        self.parent_textEdit = parent_text_edit
        self.tab_coding = tab_coding
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_manage_links()
        self.ui.setupUi(self)
        try:
            w = int(self.app.settings['dialogmanagelinks_w'])
            h = int(self.app.settings['dialogmanagelinks_h'])
            if h > 50 and w > 50:
                self.resize(w, h)
        except KeyError:
            pass
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.ui.tableWidget.cellClicked.connect(self.cell_selected)
        self.ui.tableWidget.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget.customContextMenuRequested.connect(self.table_menu)
        self.ui.tableWidget.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.links = self.app.check_bad_file_links()
        for link in self.links:
            link['filepaths'] = []
        self.home = Path('~').expanduser()
        self.fill_table()
        self.ui.pushButton_search_folders.pressed.connect(self.find_filepaths)
        self.ui.pushButton_bulk.pressed.connect(self.bulk_path_rename)
        self.ui.pushButton_search_folders.setIcon(
            qta.icon('mdi6.folder-search-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_bulk.setIcon(qta.icon('mdi6.find-replace', options=[{'scale_factor': 1.4}]))
        self.ribbon = RibbonBar(self.ui.groupBox)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def _emit_project_table_changes(self, tables):
        """Notify other open dialogs about changed project tables."""

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def bulk_path_rename(self):
        """ Update all the linked by changing the path.
        Typically occurs when moving to another computer. """

        msg = _("It is best to save a copy of the project first.\n")
        msg += _("Select the section of the path you want to replace.\n")
        msg += _("e.g. C:/Users/olduser/Images  To replace olduser enter: olduser\n")
        msg += _("The put in the replacement value: newuser\n")
        msg += _("The result will be: C:/newuser/Images\n")
        msg += _("NOTE: The original text must occur only once in the path that is being updated.\n")
        msg += _("NOTE: For Windows use forward slashes to represent backslashes for folder paths")
        Message(self.app, _("Replace the folder path"), msg).exec()
        old_text, ok = QtWidgets.QInputDialog.getText(None, "original text", _("Old value:"))
        if not ok or old_text == "":
            Message(self.app, _("Bulk edit"), _("Aborted")).exec()
            return
        old_text = old_text.replace("\\", "/")
        new_text, ok = QtWidgets.QInputDialog.getText(None, "Replacement text", _("Replace with:"))
        if not ok or new_text == "":
            Message(self.app, _("Bulk edit"), _("Aborted")).exec()
            return
        new_text = new_text.replace("\\", "/")

        # Must ensure the links only contain old_text ONCE.
        cur = self.app.conn.cursor()
        multiples = 0
        example = ""
        for link in self.links:
            type_and_path = link['mediapath'].split(':', 1)
            instances = type_and_path[1].count(old_text)
            if instances == 1:
                example = type_and_path[1] + "\n" + type_and_path[1].replace(old_text, new_text)
        if example == "":
            Message(self.app, _("No matches"), old_text).exec()
            return
        else:
            ui = DialogConfirmDelete(self.app, example, _("Confirm this change"))
            ok = ui.exec()
            if not ok:
                return

        try:
            for link in self.links:
                type_and_path = link['mediapath'].split(':', 1)
                instances = type_and_path[1].count(old_text)
                if instances == 1:
                    new_path = type_and_path[0] + ":" + type_and_path[1].replace(old_text, new_text)
                    cur.execute("update source set mediapath=? where id=?", [new_path, link['id']])
                if instances > 1:
                    multiples += 1
            self.app.conn.commit()
        except Exception:
            self.app.conn.rollback()
            raise
        self.app.delete_backup = False
        self._emit_project_table_changes(['source'])
        if multiples > 0:
            Message(self.app, _("Multiple occurrences"), _("Multiples of text in path. Some links not updated.") + f"\n{old_text}").exec()
        self.links = self.app.check_bad_file_links()
        for link in self.links:
            link['filepaths'] = []
        self.fill_table()

    def find_filepaths(self):
        """ Get file paths of this file name. """
        pd = QtWidgets.QProgressDialog(labelText=str(self.home)[-30:], minimum=0, maximum=0, parent=self)
        pd.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        pd.setWindowTitle(_('Search folders'))
        pd.show()
        last_msg_update = time.time()
        for link in self.links:
            link['filepaths'] = []
        try:
            # One pass through the folders for all the links, up to two suggestions each
            for root, dirs, files in Path(self.home).walk():
                QtWidgets.QApplication.processEvents()  # necessary to update the progress dialog
                if pd.wasCanceled() or all(len(link['filepaths']) > 1 for link in self.links):
                    break
                if time.time() - last_msg_update > 0.1:
                    pd.setLabelText(f'...{str(root)[-30:]}')
                    last_msg_update = time.time()
                for link in self.links:
                    if link['name'] in files and len(link['filepaths']) < 2:
                        link['filepaths'].append((root / link['name']).as_posix())
        finally:
            pd.close()
        self.fill_table()

    def closeEvent(self, event):
        """ Save dialog dimensions. """

        self.app.settings['dialogmanagelinks_w'] = self.size().width()
        self.app.settings['dialogmanagelinks_h'] = self.size().height()

    def table_menu(self, position):
        """ Context menu for opening file select dialog. """

        row = self.ui.tableWidget.rowAt(position.y())
        if row < 0:
            return
        menu = QtWidgets.QMenu()
        action_open_file_dialog = menu.addAction(_("Select file"))
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        action = menu.exec(self.ui.tableWidget.mapToGlobal(position))
        if action is None:
            return
        if action == action_open_file_dialog:
            self.file_dialog_selection(row)

    def file_dialog_selection(self, row):
        """ Select a file using  a file dialog to replace the bad link.
        Called by: table_menu, filename cell clicked.
        The path can be different but the file name must match.
        param: row : Integer of selected QTableWidget row
        """

        file_path = select_file_to_open(self.app, _('Select file'))
        if not file_path:
            return
        if len(file_path) < 4:
            return
        new_file_name = file_path.split('/')[-1]
        if self.links[row]['name'] != new_file_name:
            msg = _("Filename does not match.") + f"\n{self.links[row]['name']}\n{new_file_name}"
            Message(self.app, _('Wrong file'), msg, "warning").exec()
            return
        self.update_database(file_path, row)

    def update_database(self, new_file_path: str, row:int):
        """ Update database and links list.
         Called by: file_dialog_selection, cell_selected.
         Args:
             new_file_path: String
             row : Integer
        """

        new_file_name = new_file_path.split('/')[-1]
        # Use split ':',1 as can have ':' as a part of the file path
        self.links[row]['mediapath'] = self.links[row]['mediapath'].split(':', 1)[0] + ':' + new_file_path
        cur = self.app.conn.cursor()
        sql = "update source set mediapath=? where id=?"
        cur.execute(sql, [self.links[row]['mediapath'], self.links[row]['id']])
        self.app.conn.commit()
        self._emit_project_table_changes(['source'])
        self.fill_table()
        # Update file in file list in any opened coding dialog
        contents = self.tab_coding.layout()
        if contents:
            for i in reversed(range(contents.count())):
                c = contents.itemAt(i).widget()
                if isinstance(c, DialogCodeImage):
                    c.get_files()
                if isinstance(c, DialogCodeAV):
                    c.get_files()
                if isinstance(c, DialogCodeText):
                    c.get_files()
        self.parent_textEdit.append(_("Bad link fixed for file: ") + new_file_name + _(" Path: ") + new_file_path)
        self.app.delete_backup = False

    def cell_selected(self):
        """ When the table widget cell is selected open file select dialog.
        Or select suggested file path.
        """

        row = self.ui.tableWidget.currentRow()
        col = self.ui.tableWidget.currentColumn()
        if col < 3:  # type, filename, current filepath
            self.file_dialog_selection(self.ui.tableWidget.currentRow())
            return
        try:
            file_path = self.ui.tableWidget.item(row, col).text()
        except AttributeError:  # NoneType
            return
        if file_path == "":
            return
        self.update_database(file_path, row)

    def fill_table(self):
        """ Fill the table widget with file details.
         Also contains two columns for filepath suggestions. """

        self.ui.tableWidget.blockSignals(True)
        self.ui.tableWidget.setColumnCount(5)
        self.ui.tableWidget.setHorizontalHeaderLabels(
            [_("Type"), _("Filename"), _("Current path"), _("Suggestion 1"), _("Suggestion 2")])
        rows = self.ui.tableWidget.rowCount()
        for r in range(0, rows):
            self.ui.tableWidget.removeRow(0)
        for row, item in enumerate(self.links):
            self.ui.tableWidget.insertRow(row)
            type_and_path = item['mediapath'].split(':', 1)
            type_item = QtWidgets.QTableWidgetItem(type_and_path[0])
            type_item.setFlags(type_item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(row, 0, type_item)
            name_item = QtWidgets.QTableWidgetItem(item['name'])
            name_item.setFlags(name_item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(row, 1, name_item)
            path_item = QtWidgets.QTableWidgetItem(type_and_path[1])
            path_item.setFlags(path_item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            if not Path(type_and_path[1]).exists():
                path_item.setForeground(QtGui.QBrush(QtGui.QColor("Red")))
            self.ui.tableWidget.setItem(row, 2, path_item)
            if 'filepaths' in item:
                if len(item['filepaths']) > 0:
                    suggestion1 = QtWidgets.QTableWidgetItem(item['filepaths'][0])
                    suggestion1.setFlags(suggestion1.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
                    self.ui.tableWidget.setItem(row, 3, suggestion1)
                if len(item['filepaths']) > 1:
                    suggestion2 = QtWidgets.QTableWidgetItem(item['filepaths'][1])
                    suggestion2.setFlags(suggestion2.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
                    self.ui.tableWidget.setItem(row, 4, suggestion2)
        self.ui.tableWidget.hideColumn(0)
        self.ui.tableWidget.resizeColumnsToContents()
        if self.ui.tableWidget.columnWidth(0) > 450:
            self.ui.tableWidget.setColumnWidth(0, 450)
        self.ui.tableWidget.resizeRowsToContents()
        self.ui.tableWidget.verticalHeader().setVisible(False)
        self.ui.tableWidget.blockSignals(False)
