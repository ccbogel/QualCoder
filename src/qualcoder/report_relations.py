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

from copy import copy
import logging
import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
import pandas as pd
import plotly.express as px
from PyQt6 import QtGui, QtWidgets, QtCore
from PyQt6.QtCore import Qt
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
import statistics
from typing import Any

from .GUI.ui_dialog_code_relations import Ui_Dialog_CodeRelations
from .helpers import DialogCodeInText, ExportDirectoryPathDialog, Message, init_persistent_tree_header, \
    restore_persistent_tree_widths, select_file_to_save, setup_search_shortcuts
from .report_attributes import DialogSelectAttributeParameters
from .ribbon_bar import RibbonBar
from .select_items import DialogSelectItems

logger = logging.getLogger(__name__)


def _xlsx_safe(value):
    """ Remove control characters that openpyxl refuses in cells. """

    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)
    return value


def code_relation_type(pos0_a, pos1_a, pos0_b, pos1_b):
    """ Relation between two coded text segments of the same file, with the rules of
    DialogReportRelations.relation.
    Args:
        pos0_a, pos1_a : Integer start and end character positions of the first segment
        pos0_b, pos1_b : Integer start and end character positions of the second segment
    Returns:
        (relation, distance) : relation is 'E' Exact, 'I' Inclusion, 'O' Overlap or 'P' Proximity.
        distance is the gap in characters for Proximity, 0 otherwise """

    if pos0_a == pos0_b and pos1_a == pos1_b:
        return "E", 0
    if pos1_a <= pos0_b:
        return "P", pos0_b - pos1_a
    if pos0_a >= pos1_b:
        return "P", pos0_a - pos1_b
    if pos0_a >= pos0_b and pos1_a <= pos1_b:
        return "I", 0
    if pos0_b >= pos0_a and pos1_b <= pos1_a:
        return "I", 0
    return "O", 0


class CodeRelationsTableModel(QtCore.QAbstractTableModel):
    """ Read-only model over the relation dictionaries.
    Cells are built on demand, so large results do not create one widget item per cell. """

    FILE_ID = 0
    CODE_0 = 1
    CODE_1 = 2
    RELATION = 3
    MINIMUM = 4
    MAXIMUM = 5
    OVERLAP_0 = 6
    OVERLAP_1 = 7
    UNION_0 = 8
    UNION_1 = 9
    DISTANCE = 10
    TEXT_BEFORE = 11
    TEXT_OVERLAP = 12
    TEXT_AFTER = 13
    OWNER = 14
    CTID_0 = 15
    CTID_1 = 16
    MEMO_0 = 17
    MEMO_1 = 18
    _EMPTY_CELL = object()  # sort marker for cells the old table left without an item

    def __init__(self, parent=None):
        super().__init__(parent)
        self.relations = []
        self.headers = []
        self.sorted_relation_indexes = []
        self.visible_relation_indexes = []
        self.keep_relation = None

    def set_relations(self, relations, headers):
        """ Show a new list of relation dictionaries, unsorted and unfiltered. """

        self.beginResetModel()
        self.relations = relations
        self.headers = headers
        self.sorted_relation_indexes = list(range(len(relations)))
        self.visible_relation_indexes = self.sorted_relation_indexes
        self.keep_relation = None
        self.endResetModel()

    def rowCount(self, parent=QtCore.QModelIndex()):
        if parent.isValid():
            return 0
        return len(self.visible_relation_indexes)

    def columnCount(self, parent=QtCore.QModelIndex()):
        if parent.isValid():
            return 0
        return len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole \
                and 0 <= section < len(self.headers):
            return self.headers[section]
        return super().headerData(section, orientation, role)

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.visible_relation_indexes):
            return None
        relation = self.relations[self.visible_relation_indexes[index.row()]]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._cell_value(relation, index.column())
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._cell_tooltip(relation, index.column())
        if role == Qt.ItemDataRole.UserRole and index.column() == self.FILE_ID:
            return self.visible_relation_indexes[index.row()]
        return None

    def match(self, start, role, value, hits=1, flags=Qt.MatchFlag.MatchStartsWith | Qt.MatchFlag.MatchWrap):
        """ Typing in the table jumps to the next cell of the column starting with those letters.
        Done on the relations here, the generic search is slow on large results. """

        if role != Qt.ItemDataRole.DisplayRole or hits != 1 or not isinstance(value, str) or not start.isValid() \
                or flags != Qt.MatchFlag.MatchStartsWith | Qt.MatchFlag.MatchWrap:
            return super().match(start, role, value, hits, flags)
        typed = value.lower()
        col = start.column()
        row_count = len(self.visible_relation_indexes)
        for offset in range(row_count):
            row = (start.row() + offset) % row_count
            cell = self._cell_value(self.relations[self.visible_relation_indexes[row]], col)
            if cell is not None and str(cell).lower().startswith(typed):
                return [self.index(row, col)]
        return []

    def relation_index(self, row):
        """ Index in the relations list for a visible row, or None. """

        if 0 <= row < len(self.visible_relation_indexes):
            return self.visible_relation_indexes[row]
        return None

    def cell_text(self, row, col):
        """ Cell text of a visible row, empty when the cell has no value. """

        relation_index = self.relation_index(row)
        if relation_index is None:
            return ""
        return self.relation_cell_text(relation_index, col)

    def relation_cell_text(self, relation_index, col):
        """ Cell text for a relation, matching what the table shows. """

        value = self._cell_value(self.relations[relation_index], col)
        if value is None:
            return ""
        return str(value)

    def set_row_filter(self, keep_relation):
        """ Show only relations where keep_relation(relation_index) is True. None shows all. """

        self.layoutAboutToBeChanged.emit()
        old_rows = self.visible_relation_indexes
        self.keep_relation = keep_relation
        self._apply_row_filter()
        self._move_persistent_indexes(old_rows)
        self.layoutChanged.emit()

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        """ Stable sort like QTableWidget: empty cells go last, None sorts below any value. """

        if not 0 <= column < len(self.headers):
            return
        self.layoutAboutToBeChanged.emit()
        old_rows = self.visible_relation_indexes
        with_value = []
        empty = []
        for relation_index in self.sorted_relation_indexes:
            value = self._sort_value(self.relations[relation_index], column)
            if value is self._EMPTY_CELL:
                empty.append(relation_index)
            elif value is None:
                with_value.append(((0, 0), relation_index))
            else:
                with_value.append(((1, value), relation_index))
        with_value.sort(key=lambda pair: pair[0], reverse=order == Qt.SortOrder.DescendingOrder)
        self.sorted_relation_indexes = [relation_index for _key, relation_index in with_value] + empty
        self._apply_row_filter()
        self._move_persistent_indexes(old_rows)
        self.layoutChanged.emit()

    def _move_persistent_indexes(self, old_rows):
        """ Keep the current cell and the selection on their relations after rows move or hide. """

        persistent_indexes = self.persistentIndexList()
        if not persistent_indexes:
            return
        new_row_of_relation = {relation_index: row for row, relation_index in
                               enumerate(self.visible_relation_indexes)}
        new_indexes = []
        for index in persistent_indexes:
            new_row = new_row_of_relation.get(old_rows[index.row()]) if index.row() < len(old_rows) else None
            new_indexes.append(QtCore.QModelIndex() if new_row is None else self.index(new_row, index.column()))
        self.changePersistentIndexList(persistent_indexes, new_indexes)

    def _apply_row_filter(self):
        if self.keep_relation is None:
            self.visible_relation_indexes = self.sorted_relation_indexes
        else:
            self.visible_relation_indexes = [i for i in self.sorted_relation_indexes if self.keep_relation(i)]

    def _cell_value(self, relation, col):
        """ Display value, int for number columns so they show as before. """

        if col == self.FILE_ID:
            return relation['fid']
        if col == self.CODE_0:
            return relation['c0_name']
        if col == self.CODE_1:
            return relation['c1_name']
        if col == self.RELATION:
            return str(relation['relation'])
        if col == self.MINIMUM:
            return relation['whichmin']
        if col == self.MAXIMUM:
            return relation['whichmax']
        if col in (self.OVERLAP_0, self.OVERLAP_1):
            if relation['overlapindex'] is None:
                return None
            return str(relation['overlapindex'][col - self.OVERLAP_0])
        if col in (self.UNION_0, self.UNION_1):
            if relation['unionindex'] is None:
                return None
            return str(relation['unionindex'][col - self.UNION_0])
        if col == self.DISTANCE:
            return relation['distance']
        if col == self.TEXT_BEFORE:
            return relation['text_before']
        if col == self.TEXT_OVERLAP:
            return relation['text_overlap']
        if col == self.TEXT_AFTER:
            return relation['text_after']
        if col == self.OWNER:
            return str(relation['owner'])
        if col == self.CTID_0:
            return relation['ctid0']
        if col == self.CTID_1:
            return relation['ctid1']
        if col == self.MEMO_0:
            return relation['coded_memo0']
        if col == self.MEMO_1:
            return relation['coded_memo1']
        return None

    def _cell_tooltip(self, relation, col):
        if col == self.FILE_ID:
            return relation['file_name']
        if col == self.CODE_0:
            return f"cid:{relation['cid0']}\n{relation['c0_pos0']} - {relation['c0_pos1']}"
        if col == self.CODE_1:
            return f"cid:{relation['cid1']}\n{relation['c1_pos0']} - {relation['c1_pos1']}"
        if col == self.RELATION:
            return {"O": _("Overlap"), "E": _("Exact"), "I": _("Inclusion")}.get(relation['relation'],
                                                                                  _("Proximity"))
        if col in (self.MINIMUM, self.MAXIMUM):
            code_id = relation['whichmin'] if col == self.MINIMUM else relation['whichmax']
            if code_id is None:
                return None
            return relation['c1_name'] if code_id == relation['cid1'] else relation['c0_name']
        if col == self.CTID_0:
            return relation['ctid0_text']
        if col == self.CTID_1:
            return relation['ctid1_text']
        return None

    def _sort_value(self, relation, col):
        """ Overlap and union positions sort as numbers, other columns by their display value. """

        if col in (self.OVERLAP_0, self.OVERLAP_1):
            if relation['overlapindex'] is None:
                return self._EMPTY_CELL
            return relation['overlapindex'][col - self.OVERLAP_0]
        if col in (self.UNION_0, self.UNION_1):
            if relation['unionindex'] is None:
                return self._EMPTY_CELL
            return relation['unionindex'][col - self.UNION_0]
        return self._cell_value(relation, col)


class DialogReportRelations(QtWidgets.QDialog):
    """ Show code relations/crossovers for one coder.
    This is for text only. """

    EXCEL_MAX_DATA_ROWS = 1048575  # Excel sheet limit of 1,048,576 rows, less the header row

    def __init__(self, app, parent_textedit):

        self.app = app
        self.parent_textEdit = parent_textedit
        self.result_relations = []
        self.result_summary = []
        self._source_text_cache = (None, None)  # (fid, fulltext) of the last file read
        self.attributes = []
        self.dataframe = None
        self.coder_names = []
        self.categories = []
        self.codes = []
        self.files = []
        self.get_code_data()
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_CodeRelations()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        try:
            s0 = int(self.app.settings['dialogcodecrossovers_splitter0'])
            s1 = int(self.app.settings['dialogcodecrossovers_splitter1'])
            if s0 > 10 and s1 > 10:
                self.ui.splitter.setSizes([s0, s1])
        except KeyError:
            pass
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        font = f'font: {self.app.settings["treefontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.treeWidget.setStyleSheet(font)
        self.ui.label_codes.setStyleSheet(font)
        self.ui.pushButton_exportcsv.setIcon(qta.icon('mdi6.export'))
        self.ui.pushButton_exportcsv.pressed.connect(self.export_excel_file)  # changed from csv to excel export
        self.ui.pushButton_export_exact.setIcon(qta.icon('mdi6.export'))
        self.ui.pushButton_export_exact.pressed.connect(self.export_exact_excel_file)
        self.ui.pushButton_calculate.setIcon(qta.icon('mdi6.calculator', options=[{'scale_factor': 1.5}]))
        self.ui.pushButton_calculate.pressed.connect(self.calculate_code_relations)
        self.ui.pushButton_select_files.setIcon(qta.icon('mdi6.file-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_select_files.pressed.connect(self.select_files)
        self.ui.pushButton_boxplots.setIcon(qta.icon('mdi6.chart-bar', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_boxplots.pressed.connect(self.create_boxplots)
        self.ui.pushButton_search_next.setIcon(qta.icon('mdi6.arrow-right'))
        self.ui.lineEdit_search_results.setPlaceholderText(_("Search results"))
        self.ui.pushButton_search_next.clicked.connect(self.search_text)
        self.ui.label_search_case_sensitive.setPixmap(qta.icon('mdi6.format-letter-case').pixmap(22, 22))
        setup_search_shortcuts(
            self.ui.lineEdit_search_results,
            next_callback=self.search_text,
            prev_callback=None,
            parent_widget=self
        )
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_attributes.pressed.connect(self.get_files_from_attributes)
        self.ribbon = RibbonBar(self.ui.groupBox)
        self.relations_model = CodeRelationsTableModel(self)
        self.ui.tableWidget.setModel(self.relations_model)
        self.ui.tableWidget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget.customContextMenuRequested.connect(self.table_menu)
        self.ui.tableWidget.setTabKeyNavigation(False)
        self.ui.tableWidget_statistics.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget_statistics.customContextMenuRequested.connect(self.table_statistics_menu)
        self.ui.tableWidget_statistics.setTabKeyNavigation(False)
        self.ui.treeWidget.setSelectionMode(QtWidgets.QTreeWidget.SelectionMode.ExtendedSelection)
        self.ui.treeWidget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.treeWidget.customContextMenuRequested.connect(self.tree_menu)
        init_persistent_tree_header(self.ui.treeWidget, self.app, 'dialogreportrelations_tree_widths')
        self.fill_tree()
        # These signals after the tree is filled the first time
        self.ui.treeWidget.itemCollapsed.connect(self.get_collapsed)
        self.ui.treeWidget.itemExpanded.connect(self.get_collapsed)

        # Default to select all files
        self.all_files_selected = True
        self.files = self._get_coded_text_files()
        self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

    def _get_coded_text_files(self):
        """ Get all text files that have codings. """

        cur = self.app.conn.cursor()
        sql = "select distinct name, id from source where id in (select fid from code_text) order by name"
        cur.execute(sql)
        return [{'name': r[0], 'fid': r[1]} for r in cur.fetchall()]

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def select_files(self):
        """ Select files for analysis. """

        cur = self.app.conn.cursor()
        sql = "select distinct name, id from source where id in (select fid from code_text) order by name"
        cur.execute(sql)
        res = cur.fetchall()
        all_files = [{'name': '', 'fid': -1}]
        for r in res:
            all_files.append({'name': r[0], 'fid': r[1]})
        ui = DialogSelectItems(self.app, all_files, _("Select files"), "multi")
        ok = ui.exec()
        if not ok:
            return
        self.files = []
        selected = ui.get_selected()
        for s in selected:
            if s['fid'] == -1:
                self.files = all_files[1:]
                self.all_files_selected = True
                self.ui.pushButton_select_files.setToolTip(_("All files selected"))
                self.ui.pushButton_file_attributes.setToolTip(_("Select files by attributes"))
                self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
                self.ui.pushButton_select_files.setIcon(qta.icon('mdi6.file', options=[{'scale_factor': 1.4}]))
                self.attributes = []
                return
        self.all_files_selected = False
        tt = _("Files selected: ")
        for s in selected:
            self.files.append(s)
            tt += "\n" + s['name']
        self.ui.pushButton_select_files.setToolTip(tt)
        self.ui.pushButton_file_attributes.setToolTip(_("Select files by attributes"))
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_select_files.setIcon(qta.icon('mdi6.file', options=[{'scale_factor': 1.4}]))
        self.attributes = []

    def get_files_from_attributes(self):
        """ Select text files based on attribute selections.
        Attribute results are a dictionary of:
        first item is a Boolean AND or OR list item
        Followed by each attribute list item
        Set:
            self.file_ids
        """

        ui = DialogSelectAttributeParameters(self.app)
        ui.fill_parameters(self.attributes)
        ok = ui.exec()
        if not ok:
            return
        if len(ui.parameters) == 1:  # Boolean parameter, no attributes selected
            self._use_all_files()
            return
        # Limit to text files
        result_file_ids = set(ui.result_file_ids)
        if not any(f['id'] in result_file_ids for f in self.app.get_text_filenames()):
            Message(self.app, _("Nothing found") + " " * 20, _("No matching files found")).exec()
            return
        self._set_files_from_attributes(ui)
        Message(self.app, _("Files selected by attributes"), self.ui.pushButton_file_attributes.toolTip()).exec()

    def _set_files_from_attributes(self, ui):
        """ Limit the analysis to the text files that match the attributes.
        Args:
            ui : DialogSelectAttributeParameters
        """

        self.attributes = ui.parameters
        self.files = []
        self.all_files_selected = False
        result_file_ids = set(ui.result_file_ids)
        msg = ui.tooltip_msg
        for file_ in self.app.get_text_filenames():
            if file_['id'] not in result_file_ids:
                continue
            file_['fid'] = file_['id']  # Need fid key for calucte_code_relations
            self.files.append(file_)
            if len(self.files) <= 20:
                msg += f"\n{file_['name']}"
        if len(self.files) > 20:
            msg += "\n" + _("and more. Total files:") + f" {len(self.files)}"
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable-box', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_attributes.setToolTip(msg)
        self.ui.pushButton_select_files.setToolTip(_("Select files"))
        self.ui.pushButton_select_files.setIcon(qta.icon('mdi6.file-outline', options=[{'scale_factor': 1.4}]))

    def _use_all_files(self):
        """ Without attributes, the analysis goes back to all coded text files. """

        self.attributes = []
        self.files = self._get_coded_text_files()
        self.all_files_selected = True
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_attributes.setToolTip(_("Attributes"))
        self.ui.pushButton_select_files.setToolTip(_("All files selected"))

    def _update_files_from_attributes(self):
        """ Match the attributes again, as their values changed.
        Called by: _on_project_data_changed """

        ui = DialogSelectAttributeParameters(self.app)
        ui.match_parameters(self.attributes)
        if len(ui.parameters) == 1:  # Boolean parameter, the attributes no longer exist
            self._use_all_files()
            return
        self._set_files_from_attributes(ui)

    def get_code_data(self):
        """ Called from init. gets code_names, categories and owner names.
        """

        self.coder_names:list[str] = self.app.get_coder_names_in_project()
        self.codes, self.categories = self.app.get_codes_categories()

    def _on_project_data_changed(self, tables, source):
        """Handle project change events from other dialogs.

        Args:
            tables: Changed database table names.
            source: Event emitter, ignored when it is this dialog.
        """

        if source is self or not isinstance(tables, list):
            return
        tables = set(tables)
        if self.attributes and not tables.isdisjoint({"attribute", "attribute_type", "case_text"}):
            self._update_files_from_attributes()
        # Keep the default file list current with newly coded, renamed or deleted files
        if self.all_files_selected and not tables.isdisjoint({"source", "code_text"}):
            self.files = self._get_coded_text_files()
        watched_tables = {"code_cat", "code_name", "code_text"}
        if watched_tables.isdisjoint(tables):
            return

        self.get_code_data()
        if "code_cat" in tables or "code_name" in tables:
            self.fill_tree()
        self.result_relations = []
        self.result_summary = []
        self.dataframe = None
        self.fill_table()
        self.ui.tableWidget_statistics.setRowCount(0)

    def calculate_code_relations(self):
        """ Calculate the relations for selected codes for THIS coder or ALL coders.
        For codings in code_text only. """

        sel_codes = []
        codes_str = ""
        code_ids = ""
        items = self.ui.treeWidget.selectedItems()
        for i in items:
            if i.text(1)[:3] == "cid":
                sel_codes.append({"name": i.text(0), "cid": int(i.text(1)[4:])})
                codes_str += i.text(0) + "|"
                code_ids += "," + i.text(1)[4:]
        if len(sel_codes) < 2:
            msg = _("Select 2 or more codes\nUse Ctrl or Shift and mouse click")
            Message(self.app, _('Selection warning'), msg, "warning").exec()
            return
        code_ids = code_ids[1:]
        self.ui.label_codes.setText(_("Codes: ") + codes_str)
        self.ui.label_codes.setToolTip(_("Codes: ") + codes_str)
        self.result_relations = []
        self._source_text_cache = (None, None)
        QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if self.ui.radioButton_this.isChecked():
                self.calculate_relations_for_coder_and_selected_codes(self.app.settings['codername'], code_ids)
            else:
                for coder_name in self.coder_names:
                    self.calculate_relations_for_coder_and_selected_codes(coder_name, code_ids)
            self._source_text_cache = (None, None)
            self.fill_table()
            self.summary_statistics()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def calculate_relations_for_coder_and_selected_codes(self, coder_name:str, code_ids:str):
        """ Calculate the relations for selected codes for selected coder in text data only.
        relation Dictonary of: id1, id2, overlapindex, unionindex, distance, whichmin, whichmax, fid
        'relation' is 1 character: Inclusion, Overlap, Exact, Proximity
        Requires:
            self.files List of Dict
        Args:
            coder_name : String
            code_ids : String of comma separated code_ids
        """

        index = self.ui.comboBox_relation_type.currentIndex()
        selected_relations = ['E', 'I', 'O', 'P']
        if index == 1:  # Overlap
            selected_relations = ['O']
        if index == 2:  # Inclusion
            selected_relations = ['I']
        if index == 3:  # Exact
            selected_relations = ['E']
        if index == 4:  # Proximity
            selected_relations = ['P']
        if index == 5:  # Overlap Inclusion
            selected_relations = ['O', 'I']
        if index == 6:  # Overlap Inclusion Exact
            selected_relations = ['O', 'I', 'E']

        if not self.files:
            return
        selected_fids = ",".join(str(f['fid']) for f in self.files)

        cur = self.app.conn.cursor()
        sql = "select distinct fid, name from code_text join source on source.id=code_text.fid " \
              "where code_text.owner=? and code_text.cid in (" + code_ids + ") and " \
              "fid in (" + selected_fids + ") order by fid"
        cur.execute(sql, [coder_name, ])
        result = cur.fetchall()
        file_ids_names = []
        for r in result:
            file_ids_names.append({'fid': r[0], 'filename': r[1]})
        if not file_ids_names:
            return

        # Get codings for each selected text file separately
        for fid_name in file_ids_names:
            sql = "select fid, code_text.cid, pos0, pos1, name, ctid,seltext, ifnull(code_text.memo,'') from code_text " \
                  "join code_name on code_name.cid=code_text.cid where code_text.owner=? and fid=? " \
                  "and code_text.cid in (" + code_ids + ") order by code_text.cid"
            cur.execute(sql, [coder_name, fid_name['fid']])
            result = cur.fetchall()
            coded = [row for row in result if row[0] == fid_name['fid']]
            # TODO later, find the closest Other code for relation analysis
            # Look at each code again other codes, when done remove from list of codes
            cid = 1
            pos0 = 2
            pos1 = 3
            name = 4
            ctid = 5
            seltext = 6
            coded_memo = 7
            while len(coded) > 0:
                c0 = coded.pop()
                for c1 in coded:
                    if c0[cid] != c1[cid]:
                        relation = self.relation(c0, c1)
                        # Add extra details for output
                        relation['c0_name'] = c0[name]
                        relation['c1_name'] = c1[name]
                        relation['fid'] = fid_name['fid']
                        relation['file_name'] = fid_name['filename']
                        relation['c0_pos0'] = c0[pos0]
                        relation['c0_pos1'] = c0[pos1]
                        relation['c1_pos0'] = c1[pos0]
                        relation['c1_pos1'] = c1[pos1]
                        relation['owner'] = coder_name
                        relation['ctid0'] = c0[ctid]
                        relation['ctid0_text'] = c0[seltext]
                        relation['ctid1'] = c1[ctid]
                        relation['ctid1_text'] = c1[seltext]
                        relation['coded_memo0'] = c0[coded_memo]
                        relation['coded_memo1'] = c1[coded_memo]
                        # Append relation based on comboBox selection
                        if relation['relation'] in selected_relations:
                            self.result_relations.append(relation)

    def relation(self, c0:list[Any], c1:list[Any]) -> dict[str, Any]:
        """ Relation function as in RQDA

        whichmin is the code with the lowest pos0, or None if equal
        whichmax is the code with the highest pos1 or None if equal
        overlapindex is the part shared by both codings. Used for E, I, O
        unionindex goes from the lowest pos0 to the highest pos1. Used for E, I, O

        Called by:
            calculate_relations_for_coder_and_selected_codes
        Args:
            c0:
            c1:
        Returns:
        id1, id2, overlapindex, unionindex, distance, whichmin, min, whichmax, max, fid
        relation is 1 character: Inclusion, Overlap, Exact, Proximity
        actual text as before, overlap, after
        """

        # fid = 0
        cid = 1
        pos0 = 2
        pos1 = 3
        fid = c0[0]
        result = {"cid0": c0[cid], "cid1": c1[cid], "relation": "", "whichmin": None, "min": 0,
                  "whichmax": None, "max": 0, "overlapindex": None, "unionindex": None, "distance": None,
                  "text_before": "", "text_overlap": "", "text_after": ""}

        # Which min
        if c0[pos0] < c1[pos0]:
            result['whichmin'] = c0[cid]
            result['min'] = c0[pos0]
        if c1[pos0] < c0[pos0]:
            result['whichmin'] = c1[cid]
            result['min'] = c1[pos0]

        # Which max
        if c0[pos1] > c1[pos1]:
            result['whichmax'] = c0[cid]
            result['max'] = c0[pos1]
        if c1[pos1] > c0[pos1]:
            result['whichmax'] = c1[cid]
            result['max'] = c1[pos1]

        # Check for Exact
        if c0[pos0] == c1[pos0] and c0[pos1] == c1[pos1]:
            result['relation'] = "E"
            result['overlapindex'] = [c0[pos0], c0[pos1]]
            result['unionindex'] = [c0[pos0], c0[pos1]]
            txt = self._source_text(fid, c0[pos0], c0[pos1])
            if txt is not None:
                result['text_overlap'] = txt
                result['distance'] = 0
            return result

        # Check for Proximity
        # <= so touching segments (0 shared chars) are not counted as Overlap
        if c0[pos1] <= c1[pos0]:
            result['relation'] = "P"
            result['distance'] = c1[pos0] - c0[pos1]
            return result
        if c0[pos0] >= c1[pos1]:  # >= as above
            result['relation'] = "P"
            result['distance'] = c0[pos0] - c1[pos1]
            return result

        # Check for Inclusion, inner coding first. Exact has been resolved above
        if c0[pos0] >= c1[pos0] and c0[pos1] <= c1[pos1]:
            inner, outer = c0, c1
        elif c1[pos0] >= c0[pos0] and c1[pos1] <= c0[pos1]:
            inner, outer = c1, c0
        else:
            inner = outer = None
        if inner is not None:
            result['relation'] = "I"
            result['overlapindex'] = [inner[pos0], inner[pos1]]
            result['unionindex'] = [outer[pos0], outer[pos1]]
            self._add_relation_texts(result, fid, outer[pos0], inner[pos0], inner[pos1], outer[pos1])
            return result

        # Check for Overlap. Should be all that is remaining, left coding first
        if c0[pos0] < c1[pos0] and c0[pos1] < c1[pos1]:
            left, right = c0, c1
        elif c1[pos0] < c0[pos0] and c1[pos1] < c0[pos1]:
            left, right = c1, c0
        else:
            return result  # incomplete result, backup option
        result['relation'] = "O"
        result['overlapindex'] = [right[pos0], left[pos1]]
        result['unionindex'] = [left[pos0], right[pos1]]
        self._add_relation_texts(result, fid, left[pos0], right[pos0], left[pos1], right[pos1])
        return result

    def _add_relation_texts(self, result, fid, start, overlap_start, overlap_end, end):
        """ Set text before, overlap and after for an Inclusion or Overlap, and distance 0. """

        txt = self._source_text(fid, overlap_start, overlap_end)
        if txt is not None:
            result['text_overlap'] = txt
        txt_before = self._source_text(fid, start, overlap_start)
        if txt_before is not None:
            result['text_before'] = txt_before
        txt_after = self._source_text(fid, overlap_end, end)
        if txt_after is not None:
            result['text_after'] = txt_after
        result['distance'] = 0

    def _source_text(self, fid, pos0, pos1):
        """ Text between two positions of a text file, None if the file is not found.
        Keeps the last file text, as relations are calculated one file at a time. """

        if self._source_text_cache[0] != fid:
            cur = self.app.conn.cursor()
            cur.execute("select fulltext from source where id=?", [fid])
            res = cur.fetchone()
            self._source_text_cache = (fid, None if res is None else res[0] or "")
        fulltext = self._source_text_cache[1]
        if fulltext is None:
            return None
        return fulltext[max(pos0, 0):max(pos1, 0)]  # A negative position would count from the end

    def tree_menu(self, position):
        """ Context menu for treewidget code/category items.
        Select all codes. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        #selected = self.ui.treeWidget.currentItem()
        action_clear_selected = menu.addAction(_("Clear all"))
        action_select_all = menu.addAction(_("Select all"))
        action = menu.exec(self.ui.treeWidget.mapToGlobal(position))
        if action == action_clear_selected:
            selected = self.ui.treeWidget.selectedItems()
            for tree_item in selected:
                tree_item.setSelected(False)
            return
        if action == action_select_all:
            self.ui.treeWidget.selectAll()

    def search_text(self):
        """ Search for text in the results. """

        search_text = self.ui.lineEdit_search_results.text()
        if search_text == "":
            return
        row_count = self.relations_model.rowCount()
        col_count = self.relations_model.columnCount()
        if row_count == 0:
            return
        case_sensitive = self.ui.checkBox_search_case.isChecked()
        if not case_sensitive:
            search_text = search_text.lower()
        current = self.ui.tableWidget.currentIndex()
        # Start after the current cell, row by row, and stop at the first match
        start = max(current.row() * col_count + current.column() + 1, 0)
        for cell_pos in range(start, row_count * col_count):
            row, col = divmod(cell_pos, col_count)
            cell_text = self.relations_model.cell_text(row, col)
            if search_text in (cell_text if case_sensitive else cell_text.lower()):
                self.ui.tableWidget.setCurrentIndex(self.relations_model.index(row, col))
                return

    def table_menu(self, position):
        """ Context menu to show row text in original context, row ordering. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        row = self.ui.tableWidget.currentIndex().row()
        col = self.ui.tableWidget.currentIndex().column()
        if row < 0 or col < 0:
            # No table for table menu
            return
        cell_value = self._table_cell_text(row, col)
        action_show_context = menu.addAction(_("View in context"))
        action_sort_ascending = menu.addAction(_("Sort ascending"))
        action_sort_descending = menu.addAction(_("Sort descending"))
        action_filter_equals = menu.addAction(_("Filter equals: ") + cell_value)
        action_filter_greater = menu.addAction(_("Filter greater or equals: ") + cell_value)
        action_filter_lower = menu.addAction(_("Filter lower or equals: ") + cell_value)
        action_clear_filter = menu.addAction(_("Clear filter"))
        action = menu.exec(self.ui.tableWidget.mapToGlobal(position))
        if action == action_show_context:
            self.show_context()
        if action == action_sort_ascending:
            self.relations_model.sort(col, QtCore.Qt.SortOrder.AscendingOrder)
        if action == action_sort_descending:
            self.relations_model.sort(col, QtCore.Qt.SortOrder.DescendingOrder)
        if action == action_clear_filter:
            self.relations_model.set_row_filter(None)
        if action == action_filter_equals:
            self.relations_model.set_row_filter(
                lambda relation_index: self.relations_model.relation_cell_text(relation_index, col) == cell_value)
        if action == action_filter_greater:
            self._filter_table_rows_by_comparison(col, cell_value, keep_greater=True)
        if action == action_filter_lower:
            self._filter_table_rows_by_comparison(col, cell_value, keep_greater=False)

    def _table_cell_text(self, row, col):
        """ Text of a results table cell, empty when the cell has no value. """

        return self.relations_model.cell_text(row, col)

    def _filter_table_rows_by_comparison(self, col, cell_value, keep_greater):
        """ Hide rows below (keep_greater) or above the cell value.
        Number columns compare as integers, rows with an empty cell are hidden. """

        numeric = col in (0, 4, 5, 6, 7, 8, 9, 10, 15, 16)  # Code 0 and Code 1 show names
        if numeric:
            try:
                cell_value = int(cell_value)
            except ValueError:
                return

        def keep_relation(relation_index):
            value = self.relations_model.relation_cell_text(relation_index, col)
            if numeric:
                try:
                    value = int(value)
                except ValueError:
                    return False
            if keep_greater:
                return value >= cell_value
            return value <= cell_value

        self.relations_model.set_row_filter(keep_relation)

    def show_context(self):
        """ Show context of coding in dialog. Called by table_menu. """

        relation_index = self.relations_model.relation_index(self.ui.tableWidget.currentIndex().row())
        if relation_index is None:
            return
        # Sorting moves table rows, the model keeps the result_relations index
        d = self.result_relations[relation_index]
        codename0 = ""
        codename1 = ""
        color0 = ""
        color1 = ""
        for c in self.codes:
            if c['cid'] == d['cid0']:
                codename0 = c['name']
                color0 = c['color']
            if c['cid'] == d['cid1']:
                codename1 = c['name']
                color1 = c['color']
        # data: dictionary: codename, color, file_or_casename, pos0, pos1, text, coder, fid, file_or_case,
        # textedit_start, textedit_end
        data0 = {'codename': codename0, 'color': color0, 'file_or_casename': d['file_name'],
                 'pos0': d['c0_pos0'], 'pos1': d['c0_pos1'],
                 'text': '', 'coder': d['owner'], 'fid': d['fid'], 'file_or_case': 'File'}
        data1 = {'codename': codename1, 'color': color1, 'file_or_casename': d['file_name'],
                 'pos0': d['c1_pos0'], 'pos1': d['c1_pos1'],
                 'text': '', 'coder': d['owner'], 'fid': d['fid'], 'file_or_case': 'File'}
        ui = DialogCodeInText(self.app, data0)
        ui.add_coded_text(data1)
        ui.exec()
        return

    def fill_table(self):
        """ A table of:
        Tooltips with codenames on id1,id2, relation,fid - to minimise screen use
        id1, id2, overlapindex, unionindex, distance, whichmin, whichmax, fid
        relation is: inclusion, overlap, exact, proximity. """

        col_names = ["FID", _("Code") + " 0", _("Code") + " 1", "Rel", "Min", "Max", _("Overlap") + " 0",
                     _("Overlap") + " 1", _("Union") + " 0", _("Union") + " 1",
                     _("Distance"), _("Text before"), _("Overlap"), _("Text after"), _("Owner"), "ctid0", "ctid1",
                     _("Memo") + "0", _("Memo") + "1"]
        self.relations_model.set_relations(self.result_relations, col_names)
        self.ui.tableWidget.resizeColumnsToContents()

    def export_exact_excel_file(self):
        """ Export exact match text codings for all codes as excel file.
        Output ordered by filename and code name ascending. """

        cur = self.app.conn.cursor()
        sql = "select fid, source.name, code_text.cid, code_name.name, seltext,pos0,pos1,code_text.owner from " \
              "code_text join code_name on code_name.cid=code_text.cid join source on source.id=code_text.fid " \
              "order by source.name, code_name.name"
        cur.execute(sql)
        res = cur.fetchall()
        keys = 'fid', 'filename', 'cid', 'codename', 'text', 'pos0', 'pos1', 'owner'
        # Group codings by file and position in one pass, in order of first appearance
        codings_by_position = {}
        for row in res:
            coding = dict(zip(keys, row))
            codings_by_position.setdefault((coding['fid'], coding['pos0'], coding['pos1']), []).append(coding)
        result = []
        for codings in codings_by_position.values():
            if len(codings) > 1:
                result.extend(codings)
                result.append({'fid': "", 'filename': "", 'cid': "", 'codename': "", 'text': "", 'pos0': "", 'pos1': "", 'owner': ""})
        if not result:
            msg = _("No exact matches found.")
            Message(self.app, _('No results'), msg, "information").exec()
            return
        wb = openpyxl.Workbook()
        ws = wb.active
        # Column headings
        col_headings = ["Filename", "Codename", "pos0", "pos1", "Text", "Owner"]
        row = 1
        for col, code in enumerate(col_headings):
            ws.cell(column=col + 1, row=row, value=code)
        for row, data in enumerate(result):
            ws.cell(column=1, row=row + 2, value=_xlsx_safe(data['filename']))
            ws.cell(column=2, row=row + 2, value=_xlsx_safe(data['codename']))
            ws.cell(column=3, row=row + 2, value=data['pos0'])
            ws.cell(column=4, row=row + 2, value=data['pos1'])
            ws.cell(column=5, row=row + 2, value=_xlsx_safe(data['text']))
            ws.cell(column=6, row=row + 2, value=_xlsx_safe(data['owner']))
        filepath = select_file_to_save(self.app, "Exact_matches.xlsx", _("Save Excel File"),
                                       "XLSX Files (*.xlsx)", self)
        if not filepath:
            return
        wb.save(filepath)
        msg = _("Report of exact matches for text codings by file and code") + "\n"
        msg += _("Each row contains filename, codename, pos0, pos1, text, owner.") + "\n"
        msg += _('Report exported to: ') + filepath
        Message(self.app, _('Report exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def export_excel_file(self):
        """ Export data as excel file plus csv stats file,
        The main file is called projectname_relations.xlsx.
        The summary file (if generated) is called projectname_relations_stats.csv
        """

        if not self.result_relations:
            return
        filename = "relations.xlsx"
        export_dir = ExportDirectoryPathDialog(self.app, filename)
        filepath = export_dir.filepath
        if filepath is None:
            return
        col_names = ["Fid", _("Filename"), "Code0", "Code0 " + _("name"), "Code0_pos0", "Code0_pos1",
                     "Code1", "Code1 " + _("name"),
                     "Code1_pos0", "Code1_pos1", _("Relation"), _("Minimum"), _("Maximum"),
                     _("Overlap") + " 0", _("Overlap") + " 1", _("Union") + " 0",
                     _("Union") + " 1", _("Distance"), _("Text before"), _("Text overlap"), _("Text after"), _("Owner"),
                     "ctid0", "ctid1", "text0", "text1", _("Memo") + "0", _("Memo") + "1"]
        QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._write_relations_workbook(filepath, col_names)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        msg = _("Code relations file exported to: ") + filepath
        Message(self.app, _('File export'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def _write_relations_workbook(self, filepath, col_names):
        """ Write the relations and the statistics sheets of the Excel export. """

        # Write-only mode streams rows to disk, keeping memory flat for large results
        wb = openpyxl.Workbook(write_only=True)
        ws = wb.create_sheet("Code Relations")
        ws.append(col_names)
        sheet_number = 1
        rows_in_sheet = 0
        for data in self.result_relations:
            if rows_in_sheet == self.EXCEL_MAX_DATA_ROWS:
                # Sheet is full, the relations continue in a new sheet
                sheet_number += 1
                ws = wb.create_sheet(f"Code Relations {sheet_number}")
                ws.append(col_names)
                rows_in_sheet = 0
            rows_in_sheet += 1
            overlap = data['overlapindex'] or ['', '']
            union = data['unionindex'] or ['', '']
            row = [data['fid'], data['file_name'], data['cid0'], data['c0_name'], data['c0_pos0'],
                   data['c0_pos1'], data['cid1'], data['c1_name'], data['c1_pos0'], data['c1_pos1'],
                   data['relation'], str(data['whichmin']).replace('None', ''),
                   str(data['whichmax']).replace('None', ''), overlap[0], overlap[1], union[0], union[1],
                   str(data['distance']).replace('None', ''), data['text_before'], data['text_overlap'],
                   data['text_after'], data['owner'], data['ctid0'], data['ctid1'], data['ctid0_text'],
                   data['ctid1_text'], data['coded_memo0'], data['coded_memo1']]
            ws.append([_xlsx_safe(value) for value in row])

        # Write statistical summary to statistics sheet
        stats_col_names = ["Code0", "Code0 " + _("name"), "Code1", "Code1 " + _("name"), "Count", _("Minimum"), "Q1",
                           "Median", "Q3", _("Maximum"), "Mean", "std dev"]
        ws2 = wb.create_sheet("Statistics")
        ws2.append(stats_col_names)
        for r in self.result_summary:
            ws2.append([r['cid0'], _xlsx_safe(r['c0_name']), r['cid1'], _xlsx_safe(r['c1_name']), str(r['count']),
                        str(r['min']), str(r['quantiles'][0]), str(r['quantiles'][1]), str(r['quantiles'][2]),
                        str(r['max']), str(r['mean']), str(r['stdev'])])
        wb.save(filepath)

    def closeEvent(self, event):
        """ Save splitter dimensions. """

        sizes = self.ui.splitter.sizes()
        self.app.settings['dialogcodecrossovers_splitter0'] = sizes[0]
        self.app.settings['dialogcodecrossovers_splitter1'] = sizes[1]

    # Statistics
    def summary_statistics(self):
        """ Show summary coding distance statistics.
         Called after the main results are produced. """

        self.result_summary = []
        self.ui.tableWidget_statistics.setRowCount(0)
        # Group relations by code pair in one pass, in order of first appearance
        summary_by_pair = {}
        for res in self.result_relations:
            pair = (res['cid0'], res['cid1'])
            if pair not in summary_by_pair:
                summary_by_pair[pair] = {'cid0': res['cid0'], 'cid1': res['cid1'], 'c0_name': res['c0_name'],
                                         'c1_name': res['c1_name'], 'data': []}
            summary_by_pair[pair]['data'].append(res)
        self.result_summary = list(summary_by_pair.values())
        # Fill each dictionary with statistics
        pandas_data = []
        for r in self.result_summary:
            data = r['data']
            distances = [res['distance'] for res in data]
            pandas_data.extend([r['c0_name'] + ":" + r['c1_name'], distance] for distance in distances)
            # Statistics descriptive summary
            r['count'] = len(data)
            r['max'] = max(distances)
            r['min'] = min(distances)
            r['mean'] = round(statistics.mean(distances), 5)
            try:
                r['stdev'] = round(statistics.stdev(distances), 5)
            except statistics.StatisticsError:
                r['stdev'] = ""
            try:
                r['quantiles'] = statistics.quantiles(distances, method='inclusive')
            except statistics.StatisticsError:
                r['quantiles'] = ["", "", ""]
        columns = [_("Code pair"), _("Distance (characters)")]
        self.dataframe = pd.DataFrame(data=pandas_data, columns=columns)
        self.fill_table_statistics()

    def create_boxplots(self):
        """ Create multiple boxplots. """

        if self.dataframe is None or self.dataframe.empty:
            return
        fig = px.box(self.dataframe, x=_("Code pair"), y=_("Distance (characters)"), title=_("Code relations"))
        fig.update_traces(quartilemethod="inclusive")  # or "inclusive", or "linear" by default
        fig.show()

    def fill_table_statistics(self):
        """ Fill statistics table with statistical summary of results.
         """

        col_stats_names = [_("Code") + " 0", _("Code") + " 1", _("Count"), "Min", "1st Q",
                           "Median", "3rd Q", "Max", "mean", "std dev"]
        self.ui.tableWidget_statistics.setColumnCount(len(col_stats_names))
        self.ui.tableWidget_statistics.setHorizontalHeaderLabels(col_stats_names)

        for row, rel in enumerate(self.result_summary):
            self.ui.tableWidget_statistics.insertRow(row)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['c0_name'])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(f"cid:{rel['cid0']}")
            self.ui.tableWidget_statistics.setItem(row, 0, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['c1_name'])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(f"cid:{rel['cid1']}")
            self.ui.tableWidget_statistics.setItem(row, 1, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['count'])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget_statistics.setItem(row, 2, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['min'])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget_statistics.setItem(row, 3, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['quantiles'][0])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget_statistics.setItem(row, 4, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['quantiles'][1])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget_statistics.setItem(row, 5, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['quantiles'][2])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget_statistics.setItem(row, 6, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['max'])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget_statistics.setItem(row, 7, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['mean'])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget_statistics.setItem(row, 8, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, rel['stdev'])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget_statistics.setItem(row, 9, item)

    def table_statistics_menu(self, position):
        """ Context menu to order rows. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet("QMenu {font-size:" + str(self.app.settings['fontsize']) + "pt} ")
        cell_value = ""
        try:
            row = self.ui.tableWidget_statistics.currentRow()
            col = self.ui.tableWidget_statistics.currentColumn()
            cell_value = self.ui.tableWidget_statistics.item(row, col).text()
        except AttributeError:
            # No table for table menu
            return
        action_sort_ascending = menu.addAction(_("Sort ascending"))
        action_sort_descending = menu.addAction(_("Sort descending"))
        action_filter_equals = menu.addAction(_("Filter equals: ") + cell_value)
        action_clear_filter = menu.addAction(_("Clear filter"))
        action = menu.exec(self.ui.tableWidget_statistics.mapToGlobal(position))
        if action == action_sort_ascending:
            self.ui.tableWidget_statistics.sortItems(col, QtCore.Qt.SortOrder.AscendingOrder)
        if action == action_sort_descending:
            self.ui.tableWidget_statistics.sortItems(col, QtCore.Qt.SortOrder.DescendingOrder)
        if action == action_clear_filter:
            for r in range(0, self.ui.tableWidget_statistics.rowCount()):
                self.ui.tableWidget_statistics.setRowHidden(r, False)
        if action == action_filter_equals:
            for r in range(0, self.ui.tableWidget_statistics.rowCount()):
                self.ui.tableWidget_statistics.setRowHidden(r, False)
                if self.ui.tableWidget_statistics.item(r, col).text() != cell_value:
                    self.ui.tableWidget_statistics.setRowHidden(r, True)

    def get_collapsed(self, item):
        """ On category collapse or expansion signal, find the collapsed parent category items.
        This will fill the self.app.collapsed_categories and is the expanded/collapsed tree is then replicated across
        other areas of the app. """

        if item.text(1)[:3] == "cid":
            return
        if not item.isExpanded() and item.text(1) not in self.app.collapsed_categories:
            self.app.collapsed_categories.append(item.text(1))
        if item.isExpanded() and item.text(1) in self.app.collapsed_categories:
            self.app.collapsed_categories.remove(item.text(1))

    def _nest_subcodes_in_tree(self):
        """ Re-parent code tree items so sub-codes (supercid) nest under their parent
        code. Runs after fill_tree has placed every code. Preserves item flags,
        checkboxes, colour and count because the existing item is moved, not rebuilt.
        No-op for projects without sub-codes. <- L """
        tree = getattr(getattr(self, 'ui', None), 'treeWidget', None) or getattr(self, 'tree', None)
        if tree is None:
            return
        code_list = getattr(self, 'code_names', None)
        if code_list is None:
            code_list = getattr(self, 'codes', [])
        supercid_of = {c['cid']: c.get('supercid') for c in code_list}
        if not any(supercid_of.values()):
            return
        guard = 0
        moved = True
        while moved and guard < 10000:
            moved = False
            guard += 1
            cid_item = {}
            it = QtWidgets.QTreeWidgetItemIterator(tree)
            while it.value():
                node = it.value()
                t = node.text(1)
                if t.startswith('cid:'):
                    try:
                        cid_item[int(t[4:])] = node
                    except ValueError:
                        pass
                it += 1
            for cid_, node in cid_item.items():
                sup = supercid_of.get(cid_)
                if sup is None:
                    continue
                parent_node = cid_item.get(sup)
                if parent_node is None or node.parent() is parent_node:
                    continue
                ancestor = parent_node
                while ancestor is not None and ancestor is not node:
                    ancestor = ancestor.parent()
                if ancestor is node:
                    continue  # Sub-code cycle, moving a code under its own descendant freezes the app
                cur_parent = node.parent()
                if cur_parent is None:
                    idx = tree.indexOfTopLevelItem(node)
                    taken = tree.takeTopLevelItem(idx)
                else:
                    taken = cur_parent.takeChild(cur_parent.indexOfChild(node))
                parent_node.addChild(taken)
                parent_node.setExpanded(True)  # show the nested sub-code from the start <- L
                taken.setExpanded(True)
                moved = True
                break

    def fill_tree(self):
        """ Fill tree widget, top level items are main categories and unlinked codes.
        """

        self.ui.treeWidget.clear()
        cats = copy(self.categories)
        codes = copy(self.codes)
        self.ui.treeWidget.clear()
        header = [_("Code Tree"), _("Id")]
        self.ui.treeWidget.setColumnCount(len(header))
        self.ui.treeWidget.setHeaderLabels(header)
        # Add top level categories
        remove_list = []
        for c in cats:
            if c['supercatid'] is None:
                top_item = QtWidgets.QTreeWidgetItem([c['name'], f"catid:{c['catid']}"])
                top_item.setToolTip(0, c['name'])
                self.ui.treeWidget.addTopLevelItem(top_item)
                if f"catid:{c['catid']}" in self.app.collapsed_categories:
                    top_item.setExpanded(False)
                else:
                    top_item.setExpanded(True)
                remove_list.append(c)
        for item in remove_list:
            cats.remove(item)

        ''' Add child categories. Look at each unmatched category, iterate through tree to
        add as child then remove matched categories from the list. '''
        count = 0
        while len(cats) > 0 and count < 10000:
            remove_list = []
            for c in cats:
                it = QtWidgets.QTreeWidgetItemIterator(self.ui.treeWidget)
                item = it.value()
                while item:  # while there is an item in the list
                    if item.text(1) == 'catid:' + str(c['supercatid']):
                        child = QtWidgets.QTreeWidgetItem([c['name'], f"catid:{c['catid']}"])
                        child.setToolTip(0, c['name'])
                        item.addChild(child)
                        if f"catid:{c['catid']}" in self.app.collapsed_categories:
                            child.setExpanded(False)
                        else:
                            child.setExpanded(True)
                        remove_list.append(c)
                    it += 1
                    item = it.value()
            for item in remove_list:
                cats.remove(item)
            if not remove_list:
                # Parent category missing or in a cycle, show the category at top level
                c = cats.pop(0)
                top_item = QtWidgets.QTreeWidgetItem([c['name'], f"catid:{c['catid']}"])
                top_item.setToolTip(0, c['name'])
                self.ui.treeWidget.addTopLevelItem(top_item)
                top_item.setExpanded(f"catid:{c['catid']}" not in self.app.collapsed_categories)
            count += 1

        # Add unlinked codes as top level items
        remove_items = []
        for c in codes:
            if c['catid'] is None:
                self.ui.treeWidget.addTopLevelItem(self._code_tree_item(c))
                remove_items.append(c)
        for item in remove_items:
            codes.remove(item)

        # Add codes as children
        for c in codes:
            parent_item = None
            it = QtWidgets.QTreeWidgetItemIterator(self.ui.treeWidget)
            item = it.value()
            while item:
                if item.text(1) == f"catid:{c['catid']}":
                    parent_item = item
                    break
                it += 1
                item = it.value()
            if parent_item is None:
                # Category missing, show the code at top level
                self.ui.treeWidget.addTopLevelItem(self._code_tree_item(c))
            else:
                parent_item.addChild(self._code_tree_item(c))
        restore_persistent_tree_widths(self.ui.treeWidget)
        self._nest_subcodes_in_tree()

    @staticmethod
    def _code_tree_item(code):
        """ Selectable code item for the code tree. """

        item = QtWidgets.QTreeWidgetItem([code['name'], f"cid:{code['cid']}"])
        item.setIcon(0, qta.icon('mdi6.square-rounded', color=code['color']))
        item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        item.setToolTip(0, code['name'])
        return item
