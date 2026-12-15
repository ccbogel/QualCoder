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

import datetime
import logging
from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from .GUI.ui_dialog_text_positions_check import Ui_Dialog_textPositionsCheck
from .helpers import Message
from .text_positions import (coded_text_moves_report, coded_text_not_at_its_range, move_coded_text_to_its_place,
                             save_backup_before_position_changes, unused_journal_name)

logger = logging.getLogger(__name__)


class DialogTextPositionsCheck(QtWidgets.QDialog):
    """ Lists the coded text segments that are not at their saved coded text, with the place where
    that text is, and moves the checked ones there. Nothing is deleted. """

    FILE_COLUMN = 0
    CODE_COLUMN = 1
    CODER_COLUMN = 2
    SAVED_TEXT_COLUMN = 3
    TEXT_IN_PLACE_COLUMN = 4
    FROM_COLUMN = 5
    TO_COLUMN = 6
    FOUND_COLUMN = 7

    def __init__(self, app, file_ids=None, parent=None):
        """
        Args:
            app : App object
            file_ids : List of source ids to check, or None for all files
        """

        super().__init__(parent)
        self.app = app
        self.file_ids = file_ids
        self.moved_count = 0
        self.ui = Ui_Dialog_textPositionsCheck()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {app.settings["fontsize"]}pt "{app.settings["font"]}";'
        self.setStyleSheet(font)
        self.items = coded_text_not_at_its_range(app.conn.cursor(), file_ids)
        self.ui.label_summary.setText(
            _("Coded text segments that are not at their saved coded text: ") + str(len(self.items)) + "\n"
            + _("The checked segments are moved to the place of that text. A backup is saved first and "
                "nothing is deleted. Annotations and case text have no saved text and are not checked."))
        move_button = self.ui.buttonBox.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        move_button.setText(_("Move checked segments"))
        cancel_button = self.ui.buttonBox.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        cancel_button.setDefault(True)
        self.ui.pushButton_select_sure.clicked.connect(self._check_sure_segments)
        self.ui.pushButton_select_none.clicked.connect(self._uncheck_all_segments)
        self._fill_table()

    def _how_it_was_found(self, item):
        """ Text for the user about the place proposed for an item. """

        if item['taken']:
            return _("Another segment of the code is already there")
        texts = {'qt': _("Coded with an earlier QualCoder"),
                 'auto': _("Auto-coded with an earlier QualCoder"),
                 'only place': _("The only place of that text, please check"),
                 'nearest place': _("Nearest place of that text, please check"),
                 None: _("That text is not in the file")}
        text = texts[item['found_as']]
        if item['found_as'] in ('qt', 'auto') and not item['sure']:
            text += ", " + _("please check")
        return text

    def _fill_table(self):
        cur = self.app.conn.cursor()
        cur.execute("select cid, name from code_name")
        code_names = dict(cur.fetchall())
        headers = [_("File"), _("Code"), _("Coder"), _("Saved coded text"), _("Text at the saved range"),
                   _("From"), _("To"), _("Found")]
        table = self.ui.tableWidget
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            movable = item['new_pos0'] is not None and not item['taken']
            cells = [item['file'], code_names.get(item['cid'], ""), item['owner'] or "",
                     item['seltext'].replace(' ', ' ').replace('\n', ' '),
                     item['text_in_place'].replace('\n', ' '), f"{item['pos0']} - {item['pos1']}",
                     f"{item['new_pos0']} - {item['new_pos1']}" if item['new_pos0'] is not None else "",
                     self._how_it_was_found(item)]
            for column, text in enumerate(cells):
                cell = QtWidgets.QTableWidgetItem(text)
                cell.setToolTip(text)
                flags = QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled
                if column == self.FILE_COLUMN and movable:
                    flags |= QtCore.Qt.ItemFlag.ItemIsUserCheckable
                    cell.setCheckState(QtCore.Qt.CheckState.Checked if item['sure']
                                       else QtCore.Qt.CheckState.Unchecked)
                cell.setFlags(flags)
                table.setItem(row, column, cell)
        table.resizeColumnsToContents()
        for column in (self.SAVED_TEXT_COLUMN, self.TEXT_IN_PLACE_COLUMN):
            table.setColumnWidth(column, min(table.columnWidth(column), 260))

    def _set_check_states(self, checked_for_item):
        for row, item in enumerate(self.items):
            cell = self.ui.tableWidget.item(row, self.FILE_COLUMN)
            if cell.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable:
                cell.setCheckState(QtCore.Qt.CheckState.Checked if checked_for_item(item)
                                   else QtCore.Qt.CheckState.Unchecked)

    def _check_sure_segments(self):
        self._set_check_states(lambda item: item['sure'])

    def _uncheck_all_segments(self):
        self._set_check_states(lambda item: False)

    def _checked_items(self):
        checked = []
        for row, item in enumerate(self.items):
            cell = self.ui.tableWidget.item(row, self.FILE_COLUMN)
            if cell.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable \
                    and cell.checkState() == QtCore.Qt.CheckState.Checked:
                checked.append(item)
        return checked

    def accept(self):
        """ Move the checked segments in one transaction, after a backup, with a journal entry. """

        checked = self._checked_items()
        if not checked:
            super().accept()
            return
        cur = self.app.conn.cursor()
        try:
            # Read again, the codings can have changed in another window
            still_so = {(item['ctid'], item['pos0'], item['pos1'], item['new_pos0'], item['new_pos1'])
                        for item in coded_text_not_at_its_range(cur, self.file_ids) if not item['taken']}
            to_move = [item for item in checked
                       if (item['ctid'], item['pos0'], item['pos1'], item['new_pos0'], item['new_pos1']) in still_so]
            if to_move:
                _msg, backup_path = save_backup_before_position_changes(self.app, "_before_positions_check")
                move_coded_text_to_its_place(cur, to_move)
                now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
                report = coded_text_moves_report(to_move) + "\n\n" + _("Backup saved before the update: ") \
                    + Path(backup_path).name
                cur.execute("insert into journal (name, jentry, owner, date) values (?,?,?,?)",
                            [unused_journal_name(cur, _("Coded text positions check") + f" {now_date}"), report,
                             self.app.settings['codername'], now_date])
                self.app.conn.commit()
        except Exception as err:  # Any failure must roll back, a later commit would save half of the moves
            self.app.conn.rollback()
            logger.exception("Coded text segments were not moved")
            Message(self.app, _("Warning"), _("The segments could not be moved: ") + str(err), "warning").exec()
            return
        self.moved_count = len(to_move)
        if to_move:
            self.app.delete_backup = False
            if getattr(self.app, "project_events", None) is not None:
                self.app.project_events.emit_table_changes(['code_text', 'journal'], source=self)
        super().accept()
