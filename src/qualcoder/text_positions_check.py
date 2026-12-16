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
import html
import logging
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/

from .GUI.ui_dialog_text_positions_check import Ui_Dialog_textPositionsCheck
from .helpers import Message
from .text_positions import (coded_text_moves_report, coded_text_not_at_its_range, move_coded_text_to_its_place,
                             save_backup_before_position_changes, unused_journal_name)

logger = logging.getLogger(__name__)


class DialogTextPositionsCheck(QtWidgets.QDialog):
    """ Lists the coded text segments that are not at their saved coded text, shows each one in its
    text as it is highlighted now and after moving it, and moves the selected ones. Nothing is deleted. """

    MOVE_COLUMN = 0
    STATUS_COLUMN = 1
    FILE_COLUMN = 2
    CODE_COLUMN = 3
    CODER_COLUMN = 4
    CODED_TEXT_COLUMN = 5
    TEXT_NOW_COLUMN = 6
    CONTEXT_CHARACTERS = 45
    LONGEST_SEGMENT_SHOWN = 240
    LONGEST_TOOLTIP = 600
    STATUS_ORDER = ('safe', 'check', 'no')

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
        self.file_texts = {}  # fid: fulltext, read when a segment of the file is shown
        self.ui = Ui_Dialog_textPositionsCheck()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {app.settings["fontsize"]}pt "{app.settings["font"]}";'
        self.setStyleSheet(font)
        self.status_texts = {'safe': _("Safe to move"), 'check': _("Check first"), 'no': _("Cannot be moved")}
        self.status_icons = {'safe': qta.icon('mdi6.check-circle', color='#2e9e4f'),
                             'check': qta.icon('mdi6.alert', color='#e08a00'),
                             'no': qta.icon('mdi6.close-circle', color='#909090')}
        found = coded_text_not_at_its_range(app.conn.cursor(), file_ids)
        self.items = sorted(found, key=lambda item: self.STATUS_ORDER.index(self._status(item)))
        self.rows_of_segments = {item['ctid']: row for row, item in enumerate(self.items)}
        summary = _("Coded segments out of place: ") + f"{len(self.items)}."
        for status in self.STATUS_ORDER:
            count = sum(1 for item in self.items if self._status(item) == status)
            summary += f" {self.status_texts[status]}: {count}."
        self.ui.label_summary.setText(f"<b>{html.escape(summary)}</b>")
        self.ui.pushButton_select_all.clicked.connect(self._select_all_segments)
        self.ui.pushButton_select_safe.clicked.connect(self._select_safe_segments)
        self.ui.pushButton_deselect_all.clicked.connect(self._deselect_all_segments)
        self._fill_table()
        self.ui.tableWidget.itemChanged.connect(self._keep_linked_segments_together)
        self.ui.tableWidget.itemSelectionChanged.connect(self._show_selected_segment_in_its_text)
        self._show_selected_count()
        if self.items:
            self.ui.tableWidget.selectRow(0)

    @staticmethod
    def _status(item):
        """ 'safe' if the segment can be moved and only one place fits, 'check' if it can be moved
        to a place that is not sure, 'no' if it cannot be moved. """

        if item['new_pos0'] is None or item['taken']:
            return 'no'
        return 'safe' if item['sure'] else 'check'

    @staticmethod
    def _reason(item):
        """ Why the item has its status, for the tooltip and the text under the table. """

        if item['taken']:
            return _("Another segment of the same code and coder is already where its coded text is.")
        if item['found_as'] is None:
            return _("Its coded text is not in the file.")
        if item['in_place']:
            reason = _("It looks in place, but an earlier QualCoder saves there what was coded at the other "
                       "place, and another segment in this list belongs where it is now.")
        elif item['found_as'] in ('qt', 'auto') and item['places'] == 1:
            reason = _("Coded with an earlier QualCoder. Its coded text is at one place that fits.")
        elif item['found_as'] in ('qt', 'auto'):
            reason = _("Coded with an earlier QualCoder. Its coded text is at more than one place that fits.")
        elif item['found_as'] == 'only place':
            reason = _("Found by searching the coded text, at its only place in the file. "
                       "The coded text may have been saved again after the text was edited.")
        else:
            reason = _("Found by searching the coded text, at the nearest of several places.")
        if item['moves_after'] is not None:
            reason += " " + _("Another segment in this list is at that place now and has to move with it.")
        return reason

    def _fill_table(self):
        cur = self.app.conn.cursor()
        cur.execute("select cid, name from code_name")
        code_names = dict(cur.fetchall())
        headers = [_("Move"), _("Status"), _("File"), _("Code"), _("Coder"), _("Coded text"),
                   _("Highlighted now")]
        table = self.ui.tableWidget
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            status = self._status(item)
            cells = ["", self.status_texts[status], item['file'], code_names.get(item['cid']), item['owner'],
                     item['seltext'].replace('\u2029', ' ').replace('\n', ' '),
                     item['text_in_place'].replace('\n', ' ')]
            for column, text in enumerate(cells):
                text = "" if text is None else str(text)
                cell = QtWidgets.QTableWidgetItem(text)
                tooltip = self._reason(item) if column <= self.STATUS_COLUMN else text[:self.LONGEST_TOOLTIP]
                cell.setToolTip(f"<p>{html.escape(tooltip)}</p>" if tooltip else "")
                flags = QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled
                if column == self.MOVE_COLUMN and status != 'no':
                    flags |= QtCore.Qt.ItemFlag.ItemIsUserCheckable
                    cell.setCheckState(QtCore.Qt.CheckState.Checked if status == 'safe'
                                       else QtCore.Qt.CheckState.Unchecked)
                if column == self.STATUS_COLUMN:
                    cell.setIcon(self.status_icons[status])
                if status == 'no':
                    cell.setForeground(self.palette().brush(QtGui.QPalette.ColorGroup.Disabled,
                                                            QtGui.QPalette.ColorRole.Text))
                cell.setFlags(flags)
                table.setItem(row, column, cell)
        table.verticalHeader().setVisible(False)
        table.resizeColumnsToContents()
        for column, widest in ((self.FILE_COLUMN, 170), (self.CODE_COLUMN, 130), (self.CODER_COLUMN, 90),
                               (self.CODED_TEXT_COLUMN, 230), (self.TEXT_NOW_COLUMN, 230)):
            table.setColumnWidth(column, min(table.columnWidth(column), widest))
        table.horizontalHeader().setStretchLastSection(True)

    def _text_around(self, fid, pos0, pos1, colour):
        """ Html of the range in its text, highlighted, with some text before and after. """

        if fid not in self.file_texts:
            cur = self.app.conn.cursor()
            cur.execute("select fulltext from source where id=?", [fid])
            source = cur.fetchone()
            self.file_texts[fid] = source[0] if source is not None and isinstance(source[0], str) else ""
        text = self.file_texts[fid]
        start, end = max(0, pos0 - self.CONTEXT_CHARACTERS), min(len(text), pos1 + self.CONTEXT_CHARACTERS)
        segment = text[pos0:pos1]
        if len(segment) > self.LONGEST_SEGMENT_SHOWN:
            half = self.LONGEST_SEGMENT_SHOWN // 2
            segment = segment[:half] + " [...] " + segment[-half:]
        before, inside, after = (html.escape(part).replace('\n', ' ')
                                 for part in (text[start:pos0], segment, text[pos1:end]))
        return (f"{'...' if start > 0 else ''}{before}<span style=\"background-color:{colour}; color:#000000;\">"
                f"{inside}</span>{after}{'...' if end < len(text) else ''}")

    def _show_selected_segment_in_its_text(self):
        """ Show under the table what the selected segment highlights now and after moving it. """

        row = self.ui.tableWidget.currentRow()
        if row < 0 or row >= len(self.items):
            self.ui.textBrowser_context.clear()
            return
        item = self.items[row]
        if isinstance(item['pos0'], int) and isinstance(item['pos1'], int) and 0 <= item['pos0'] <= item['pos1']:
            now = self._text_around(item['fid'], item['pos0'], item['pos1'], '#F4B6B6')
        else:
            now = html.escape(_("It has no range in the text."))
        if self._status(item) == 'no':
            after = html.escape(_("It stays as it is."))
        else:
            after = self._text_around(item['fid'], item['new_pos0'], item['new_pos1'], '#B6F4A2')
        self.ui.textBrowser_context.setHtml(
            f"<p><b>{html.escape(self.status_texts[self._status(item)])}.</b> {html.escape(self._reason(item))}</p>"
            f"<p><b>{html.escape(_('Highlighted now:'))}</b> {now}</p>"
            f"<p><b>{html.escape(_('After moving:'))}</b> {after}</p>")

    def _set_check_states(self, checked_for_item):
        self.ui.tableWidget.blockSignals(True)
        for row, item in enumerate(self.items):
            cell = self.ui.tableWidget.item(row, self.MOVE_COLUMN)
            if cell.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable:
                cell.setCheckState(QtCore.Qt.CheckState.Checked if checked_for_item(item)
                                   else QtCore.Qt.CheckState.Unchecked)
        self.ui.tableWidget.blockSignals(False)
        self._show_selected_count()

    def _keep_linked_segments_together(self, cell):
        """ A segment moves with the one that is at its place now. Checking it checks that one,
        and unchecking that one unchecks it. """

        if cell.column() != self.MOVE_COLUMN:
            return
        checked = cell.checkState() == QtCore.Qt.CheckState.Checked
        linked = set()
        to_follow = [self.items[cell.row()]['ctid']]
        while to_follow:
            ctid = to_follow.pop()
            if checked:
                others = [self.items[self.rows_of_segments[ctid]]['moves_after']]
            else:
                others = [item['ctid'] for item in self.items if item['moves_after'] == ctid]
            for other in others:
                if other is not None and other not in linked:
                    linked.add(other)
                    to_follow.append(other)
        self.ui.tableWidget.blockSignals(True)
        for ctid in linked:
            self.ui.tableWidget.item(self.rows_of_segments[ctid], self.MOVE_COLUMN).setCheckState(cell.checkState())
        self.ui.tableWidget.blockSignals(False)
        self._show_selected_count()

    def _select_all_segments(self):
        self._set_check_states(lambda item: True)

    def _select_safe_segments(self):
        self._set_check_states(lambda item: self._status(item) == 'safe')

    def _deselect_all_segments(self):
        self._set_check_states(lambda item: False)

    def _checked_items(self):
        checked = []
        for row, item in enumerate(self.items):
            cell = self.ui.tableWidget.item(row, self.MOVE_COLUMN)
            if cell.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable \
                    and cell.checkState() == QtCore.Qt.CheckState.Checked:
                checked.append(item)
        return checked

    def _show_selected_count(self):
        """ Show how many segments are selected to move, on the label and on the button that moves them. """

        checked = len(self._checked_items())
        movable = sum(1 for item in self.items if self._status(item) != 'no')
        self.ui.label_selected_count.setText(_("Selected to move: ") + f"{checked} / {movable}")
        self.ui.pushButton_move.setText(_("Move selected segments") + f" ({checked})")
        self.ui.pushButton_move.setEnabled(checked > 0)

    def accept(self):
        """ Move the selected segments in one transaction, after a backup, with a journal entry. """

        checked = self._checked_items()
        if not checked:
            super().accept()
            return
        cur = self.app.conn.cursor()
        try:
            # Read again, the codings can have changed in another window
            def what_is_moved(item):
                return tuple(item[key] for key in ('ctid', 'pos0', 'pos1', 'new_pos0', 'new_pos1', 'moves_after'))

            still_so = {what_is_moved(item) for item in coded_text_not_at_its_range(cur, self.file_ids)
                        if not item['taken']}
            to_move = [item for item in checked if what_is_moved(item) in still_so]
            moving = None
            while moving != len(to_move):  # A segment stays if the one at its place is not moved
                moving = len(to_move)
                ctids = {item['ctid'] for item in to_move}
                to_move = [item for item in to_move if item['moves_after'] is None or item['moves_after'] in ctids]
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
