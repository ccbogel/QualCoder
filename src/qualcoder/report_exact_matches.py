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

Author: Colin Curtain C, Kai Dröge, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder-org.github.io
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

from copy import copy
import logging
import openpyxl
from PyQt6 import QtGui, QtWidgets, QtCore
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/

from .code_in_all_files import DialogCodeInAllFiles
from .color_selector import TextColor
from .GUI.ui_report_matching_segments import Ui_DialogMatchingTextSegments
from .helpers import DialogCodeInText, Message, init_persistent_tree_header, restore_persistent_tree_widths, \
    select_file_to_save
from .report_attributes import DialogSelectAttributeParameters
from .ribbon_bar import RibbonBar

logger = logging.getLogger(__name__)


class DialogReportExactTextMatches(QtWidgets.QDialog):
    """ Based on code relation.
    Show exact match code overlaps.
    This is for text coding only. """

    def __init__(self, app, parent_textedit):

        self.results_display = []
        self.app = app
        self.parent_textEdit = parent_textedit
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_DialogMatchingTextSegments()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        self.ui.checkBox_any_matches.setChecked(True)
        self.ui.pushButton_run.setIcon(qta.icon('mdi6.play', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_export.setIcon(qta.icon('mdi6.export', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_export.pressed.connect(self.export_excel_file)
        self.ui.pushButton_file_filter.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.label_coder.setPixmap(qta.icon('mdi6.account').pixmap(26, 28))
        self.ui.label_include.setPixmap(qta.icon('mdi6.text-box-minus-outline').pixmap(26, 28))
        self.ribbon = RibbonBar(self.ui.groupBox)

        self.excluded_icon = qta.icon('mdi6.window-close')
        self.coder_names = []
        self.categories = []
        self.codes = []
        self.coders = []
        self.files = []
        self.excluded_codes = []
        self.attributes = []  # File selection by attributes
        self.attribute_file_names = set()  # Files selected by the attributes
        self.get_data()

        try:
            s0 = int(self.app.settings['dialogcodecrossovers_splitter0'])
            s1 = int(self.app.settings['dialogcodecrossovers_splitter1'])
            if s0 > 10 and s1 > 10:
                self.ui.splitter.setSizes([s0, s1])
        except KeyError:
            pass
        info_font = f'font: 10pt "{self.app.settings["font"]}";'
        self.ui.label_instructions.setStyleSheet(info_font)
        msg = _("Only matches where ALL codes are applied to the same text will be shown.")
        self.ui.label_instructions.setToolTip(msg)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        font = f'font: {self.app.settings["treefontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.treeWidget.setStyleSheet(font)
        self.ui.treeWidget.setSelectionMode(QtWidgets.QTreeWidget.SelectionMode.ExtendedSelection)
        self.ui.treeWidget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.treeWidget.customContextMenuRequested.connect(self.tree_menu)
        init_persistent_tree_header(self.ui.treeWidget, self.app, 'dialogreportexactmatches_tree_widths')
        self.fill_tree()
        # These signals after the tree is filled the first time
        self.ui.treeWidget.itemCollapsed.connect(self.get_collapsed)
        self.ui.treeWidget.itemExpanded.connect(self.get_collapsed)
        self.get_files_fill_list_widget()
        self.ui.listWidget_files.setSelectionMode(QtWidgets.QListWidget.SelectionMode.ExtendedSelection)
        self.ui.listWidget_files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.listWidget_files.customContextMenuRequested.connect(self.listwidget_files_menu)
        self.ui.pushButton_file_filter.pressed.connect(self.select_files_from_attributes)
        self.ui.pushButton_run.pressed.connect(self.get_exact_text_matches)
        self.ui.lineEdit_include.returnPressed.connect(self.get_exact_text_matches)
        self.ui.tableWidget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget.customContextMenuRequested.connect(self.table_menu)
        self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def get_data(self):
        """ Called from init. gets code_names, categories and owner names. """

        current_coder = ""
        if hasattr(self, "ui") and hasattr(self.ui, "comboBox_coders"):
            current_coder = self.ui.comboBox_coders.currentText()
        self.coder_names = self.app.get_coder_names_in_project()
        self.codes, self.categories = self.app.get_codes_categories()
        sql = "select owner from  code_image union select owner from code_text union select owner from code_av"
        cur = self.app.conn.cursor()
        cur.execute(sql)
        result = cur.fetchall()
        self.coders = []
        for row in result:
            self.coders.append(row[0])
        if hasattr(self, "ui") and hasattr(self.ui, "comboBox_coders"):
            self.ui.comboBox_coders.blockSignals(True)
            self.ui.comboBox_coders.clear()
            self.ui.comboBox_coders.insertItems(0, self.coders)
            index = self.ui.comboBox_coders.findText(current_coder)
            if index >= 0:
                self.ui.comboBox_coders.setCurrentIndex(index)
            self.ui.comboBox_coders.blockSignals(False)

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
        watched_tables = {"code_cat", "code_name", "code_text"}
        if watched_tables.isdisjoint(tables):
            return

        selected_files = {item.text() for item in self.ui.listWidget_files.selectedItems()}
        self.get_data()
        available_cids = {code["cid"] for code in self.codes}
        self.excluded_codes = [item for item in self.excluded_codes if item[0] in available_cids]
        if "code_cat" in tables or "code_name" in tables:
            self.excluded_codes = []
            self.fill_tree()
        if "code_text" in tables:
            self.get_files_fill_list_widget()
            for i in range(self.ui.listWidget_files.count()):
                item = self.ui.listWidget_files.item(i)
                item.setSelected(item.text() in selected_files)
        self.results_display = []
        self.fill_table()

    def get_files_fill_list_widget(self):
        """ Get source files with additional details and fill list widget.
        Add file type to dictionary for each file.
        """

        self.ui.listWidget_files.clear()
        self.files = self.app.get_text_filenames()
        # Fill additional details about each file in the memo
        cur = self.app.conn.cursor()
        sql = "select length(fulltext), mediapath from source where id=?"
        sql_text_codings = "select count(cid) from code_text where fid=?"
        sql_av_codings = "select count(cid) from code_av where id=?"
        sql_image_codings = "select count(cid) from code_image where id=?"
        for f in self.files:
            cur.execute(sql, [f['id'], ])
            res = cur.fetchone()
            if res is None:  # safety catch
                res = [0]
            tt = ""
            f['mediapath'] = res[1]
            if res[1] is None or res[1][0:5] == "docs:" or res[1][0:5] == "/docs":
                tt += _("Text file\n")
                tt += _("Characters: ") + str(res[0])
                f['type'] = 'text'
            if res[1] is not None and (res[1][0:7] == "images:" or res[1][0:7] == "/images"):
                tt += _("Image")
                f['type'] = 'image'
            if res[1] is not None and (res[1][0:6] == "audio:" or res[1][0:6] == "/audio"):
                tt += _("Audio")
                f['type'] = 'audio'
            if res[1] is not None and (res[1][0:6] == "video:" or res[1][0:6] == "/video"):
                tt += _("Video")
                f['type'] = 'video'
            cur.execute(sql_text_codings, [f['id']])
            txt_res = cur.fetchone()
            tt += _("\nCodings: ")
            if txt_res[0] > 0:
                tt += str(txt_res[0])
            item = QtWidgets.QListWidgetItem(f['name'])
            if f['memo'] != "":
                tt += _("\nMemo: ") + f['memo']
            item.setToolTip(tt)
            self.ui.listWidget_files.addItem(item)

    def listwidget_files_menu(self, position):
        """ Context menu for file selection and sorting. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        action_all_files = menu.addAction(_("Select all files"))
        action_files_like = menu.addAction(_("Select files like"))
        action_files_none = menu.addAction(_("Select none"))
        action = menu.exec(self.ui.listWidget_files.mapToGlobal(position))
        if action == action_all_files:
            self.ui.listWidget_files.selectAll()
            self.ui.listWidget_files.item(0).setSelected(False)
        if action == action_files_none:
            for i in range(self.ui.listWidget_files.count()):
                self.ui.listWidget_files.item(i).setSelected(False)
        if action == action_files_like:
            # Input dialog narrow, so code below
            dialog = QtWidgets.QInputDialog(None)
            dialog.setStyleSheet(f"* {{font-size:{self.app.settings['fontsize']}pt}} ")
            dialog.setWindowTitle(_("Select files matching text"))
            dialog.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
            dialog.setInputMode(QtWidgets.QInputDialog.InputMode.TextInput)
            dialog.setLabelText(_("Show files containing text"))
            dialog.resize(200, 30)
            ok = dialog.exec()
            if not ok:
                return
            dlg_text = str(dialog.textValue())
            for i in range(self.ui.listWidget_files.count()):
                item_name = self.ui.listWidget_files.item(i).text()
                if dlg_text in item_name:
                    self.ui.listWidget_files.item(i).setSelected(True)
                else:
                    self.ui.listWidget_files.item(i).setSelected(False)

    def select_files_from_attributes(self):
        """ Select files based on attribute selections.
        Attribute results are a dictionary of:
        first item is a Boolean AND or OR list item
        Followed by each attribute list item. """

        ui = DialogSelectAttributeParameters(self.app)
        ui.fill_parameters(self.attributes)
        ok = ui.exec()
        if not ok:
            return
        if len(ui.parameters) == 1:  # Boolean parameter, no attributes
            self._remove_attribute_selection()
            self.get_files_fill_list_widget()
            return
        if not ui.result_file_ids:
            Message(self.app, _("Nothing found") + " " * 20, _("No matching files found")).exec()
            return
        self._set_files_from_attributes(ui)

    def _set_files_from_attributes(self, ui):
        """ Select the text files that match the attributes.
        Args:
            ui : DialogSelectAttributeParameters
        Returns:
            List of file names
        """

        self.attributes = ui.parameters
        result_file_ids = set(ui.result_file_ids)
        file_names = [f['name'] for f in self.app.get_text_filenames() if f['id'] in result_file_ids]
        self.attribute_file_names = set(file_names)
        self._select_files_by_name(self.attribute_file_names)
        self.ui.pushButton_file_filter.setIcon(qta.icon('mdi6.variable-box', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_filter.setToolTip(ui.tooltip_msg)
        return file_names

    def _remove_attribute_selection(self):
        """ Without attributes, the files they selected are no longer selected. """

        if self._get_selected_file_names() == self.attribute_file_names:
            self._select_files_by_name(set())
        self.attributes = []
        self.attribute_file_names = set()
        self.ui.pushButton_file_filter.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_filter.setToolTip(_("Attributes"))

    def _update_files_from_attributes(self):
        """ Match the attributes again, as their values changed. A selection adjusted by hand is kept.
        Called by: _on_project_data_changed """

        if self._get_selected_file_names() != self.attribute_file_names:
            return
        ui = DialogSelectAttributeParameters(self.app)
        ui.match_parameters(self.attributes)
        if len(ui.parameters) == 1:  # Boolean parameter, the attributes no longer exist
            self._remove_attribute_selection()
            return
        self._set_files_from_attributes(ui)

    def _get_selected_file_names(self):
        """ Get the set of names of the files selected in the list widget. """

        return {item.text() for item in self.ui.listWidget_files.selectedItems()}

    def _select_files_by_name(self, file_names):
        """ Select only these files in the list widget. """

        for i in range(self.ui.listWidget_files.count()):
            item = self.ui.listWidget_files.item(i)
            item.setSelected(item.text() in file_names)

    def get_exact_text_matches(self):
        """ Use selected, coder, selected files and two or more codes.
        All selected codes mus tbe present for the match.
        Create two sets of results:
            One row per coded segment per code; one row collating all codes at one coded segment.
        """

        selected_coder = self.ui.comboBox_coders.currentText()
        file_ids = []
        for file_item in self.ui.listWidget_files.selectedItems():
            for f in self.files:
                # print(file_item.text(), f['name'])
                if f['name'] == file_item.text():
                    file_ids.append(f['id'])
        if not file_ids:
            msg = _("No file has been selected.")
            Message(self.app, _('No file'), msg, "warning").exec()
            return
        selected_codes = []
        items = self.ui.treeWidget.selectedItems()
        excluded_cids = []
        excluded_cids_string = ""
        for excluded in self.excluded_codes:
            excluded_cids.append(excluded[0])
            excluded_cids_string += f",{excluded[0]}"
        if len(excluded_cids_string) > 0:
            excluded_cids_string = excluded_cids_string[1:]
        for i in items:
            if i.text(1)[0:3] == 'cid':
                cid = int(i.text(1)[4:])
                if cid not in excluded_cids:
                    selected_codes.append(str(cid))
        if len(selected_codes) == 0:
            msg = _("No codes have been selected.")
            Message(self.app, _('No codes'), msg, "warning").exec()
            return
        if len(selected_codes) == 1:
            msg = _("Only one code has been selected.")
            Message(self.app, _('One code selected'), msg, "warning").exec()
            return
        selected_codes_string = ",".join(selected_codes)
        includes_text = self.ui.lineEdit_include.text()
        any_selected_codes = self.ui.checkBox_any_matches.isChecked()
        # if False - ALL selected codes must match
        self.results_display = []
        final_matches_list = []
        one_line_results_list = []
        cur = self.app.conn.cursor()
        for fid in file_ids:
            values = [selected_coder, fid]
            sql = "select code_text.cid, code_name.name, pos0,pos1, substr(source.fulltext,pos0, 1+pos1-pos0), "
            sql += " ifnull(code_text.memo,''), source.id, source.name, code_text.owner "
            sql += " from code_text join code_name on code_name.cid=code_text.cid "
            sql += " join source on source.id=code_text.fid "
            sql += f" where code_text.cid in ({selected_codes_string}) "
            if includes_text != "":
                sql += " and instr(substr(source.fulltext,pos0, 1+pos1-pos0), ?) > 0 "
                values = [includes_text, selected_coder, fid]
            sql += " and code_text.owner=? and code_text.fid=? "
            sql += " order by code_name.name, pos0"
            cur.execute(sql, values)
            coded_results = cur.fetchall()

            sql = f"select code_text.cid, pos0,pos1 from code_text where "
            sql += f" code_text.cid in ({excluded_cids_string}) "
            sql += " and code_text.owner=? and code_text.fid=?"
            cur.execute(sql, [selected_coder, fid])
            excludes_result = cur.fetchall()

            for c in coded_results:
                matching_codes_list = []
                # Get all coded matching text segment data
                for c2 in coded_results:
                    if c[2] == c2[2] and c[3] == c2[3] and c[0] != c2[0]:
                        matching_codes_list.append(c2)
                if matching_codes_list:
                    matching_codes_list.append(c)
                # Remove from result if the matching data is in the excludes list
                for excludes in excludes_result:
                    if c[2] == excludes[2] and c[3] == excludes[3]:
                        matching_codes_list = []
                # Sort lists by cid. Helps to remove duplicated differing order matches.
                matching_codes_list.sort()
                # checkbox NOT checked. So all exact matching codes must be present at coded segment.
                if not any_selected_codes and len(matching_codes_list) != len(selected_codes):
                    matching_codes_list = []
                # Add resulting list to final results. Check if there is a need to include specified text.
                if matching_codes_list and matching_codes_list not in final_matches_list:
                    final_matches_list.append(matching_codes_list)
                    # Create one line result
                    one_line_results = list(matching_codes_list[0])
                    one_line_results[0] = str(one_line_results[0])  # cid
                    # one_line_results[5] = ""  # coded memo
                    for row in range(1, len(matching_codes_list)):
                        one_line_results[0] += f", {str(matching_codes_list[row][0])}"  # cid
                        one_line_results[1] += f"|{matching_codes_list[row][1]}"  # codename
                        one_line_results[5] += f"|{matching_codes_list[row][5]}"  # coded segment memo
                    if one_line_results[5] == "||":
                        one_line_results[5] = ""
                    one_line_results_list.append(one_line_results)

        # Each rows displayed
        for match_list in final_matches_list:
            for match_item in match_list:
                self.results_display.append(match_item)
        if len(final_matches_list) == 0:
            msg = _("No exact matches found.") + "\n"
            if not any_selected_codes:
                msg += _("ALL selected codes need to be exactly overlapping.")
            Message(self.app, _('No results'), msg, "warning").exec()
            rows = self.ui.tableWidget.rowCount()
            for r in range(0, rows):
                self.ui.tableWidget.removeRow(0)
            return

        # Replace self.results_display if one line resulst is chosen
        if self.ui.checkBox_one_line.isChecked():
            self.results_display = one_line_results_list
        self.fill_table()

    #TODO
    '''def search_text(self):
        """ Search for text in the results. """

        search_text = self.ui.lineEdit_search_results.text()
        if search_text == "":
            return
        row_count = self.ui.tableWidget.rowCount()
        col_count = self.ui.tableWidget.columnCount()
        if row_count == 0:
            return
        current_row = 0
        current_col = 0
        try:
            current_row = self.ui.tableWidget.currentRow()
            current_col = self.ui.tableWidget.currentColumn()
        except AttributeError:
            # No table for table menu
            return
        cell_counter_pos = current_row * col_count + current_col
        found_row = -1
        found_col = -1
        for row in range(0, row_count):
            for col in range(0, col_count):
                try:
                    cell = self.ui.tableWidget.item(row, col).text()
                    if cell_counter_pos < row * col_count + col and found_row == -1 and search_text in cell:
                        found_row = row
                        found_col = col
                        break
                except AttributeError:
                    pass
                if found_row != -1:
                    break
        if found_row == -1:
            return
        self.ui.tableWidget.setCurrentCell(found_row, found_col)'''

    def table_menu(self, position):
        """ Context menu to show row text in original context, row ordering. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet("QMenu {font-size:" + str(self.app.settings['fontsize']) + "pt} ")
        cell_value = ""
        try:
            row = self.ui.tableWidget.currentRow()
            col = self.ui.tableWidget.currentColumn()
            cell_value = self.ui.tableWidget.item(row, col).text()
        except AttributeError:
            # No table for table menu
            return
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
            self.ui.tableWidget.sortItems(col, QtCore.Qt.SortOrder.AscendingOrder)
        if action == action_sort_descending:
            self.ui.tableWidget.sortItems(col, QtCore.Qt.SortOrder.DescendingOrder)
        if action == action_clear_filter:
            for r in range(0, self.ui.tableWidget.rowCount()):
                self.ui.tableWidget.setRowHidden(r, False)
        if action == action_filter_equals:
            for r in range(0, self.ui.tableWidget.rowCount()):
                self.ui.tableWidget.setRowHidden(r, False)
                if self.ui.tableWidget.item(r, col).text() != cell_value:
                    self.ui.tableWidget.setRowHidden(r, True)
        if action == action_filter_greater:
            val_type = "str"
            if col in (0, 2, 3):
                val_type = "int"
            for r in range(0, self.ui.tableWidget.rowCount()):
                self.ui.tableWidget.setRowHidden(r, False)
                if val_type == "str" and self.ui.tableWidget.item(r, col).text() < cell_value:
                    self.ui.tableWidget.setRowHidden(r, True)
                if val_type == "int" and int(self.ui.tableWidget.item(r, col).text()) < int(cell_value):
                    self.ui.tableWidget.setRowHidden(r, True)
        if action == action_filter_lower:
            val_type = "str"
            if col in (0, 2, 3):
                val_type = "int"
            for r in range(0, self.ui.tableWidget.rowCount()):
                self.ui.tableWidget.setRowHidden(r, False)
                if val_type == "str" and self.ui.tableWidget.item(r, col).text() > cell_value:
                    self.ui.tableWidget.setRowHidden(r, True)
                if val_type == "int" and int(self.ui.tableWidget.item(r, col).text()) > int(cell_value):
                    self.ui.tableWidget.setRowHidden(r, True)

    def show_context(self):
        """ Show context of coding in dialog.
        Called by table_menu.
        """

        row = self.ui.tableWidget.currentRow()
        code_color = "#888888"
        if self.ui.tableWidget.item(row, 0).text().isdigit():
            for c in self.codes:
                if c['cid'] == int(self.ui.tableWidget.item(row, 0).text()):
                    code_color = c['color']
        # data: dictionary: codename, color, file_or_casename, pos0, pos1, text, coder, fid, file_or_case,
        # textedit_start, textedit_end
        data = {'codename': self.ui.tableWidget.item(row, 1).text(), 'color': code_color, 'text': '',
                'pos0':  int(self.ui.tableWidget.item(row, 2).text()),
                'pos1': int(self.ui.tableWidget.item(row, 3).text()),
                'fid': int(self.ui.tableWidget.item(row, 6).text()),
                'file_or_casename': self.ui.tableWidget.item(row, 7).text(),
                'coder': self.ui.tableWidget.item(row, 8).text(), 'file_or_case': 'File'}
        ui = DialogCodeInText(self.app, data)
        ui.exec()
        return

    def fill_table(self):
        """ A table of matching coded text segments. """

        cid = 0
        code_name = 1
        pos0 = 2
        pos1 = 3
        sel_text = 4
        coded_memo = 5
        fid = 6
        file_name = 7
        coder = 8

        col_names = ["cid", _("code name"), "pos0", "pos1", _("text"), _("Coded memo"), "fid", _("File name"), _("Coder")]
        self.ui.tableWidget.setColumnCount(len(col_names))
        self.ui.tableWidget.setHorizontalHeaderLabels(col_names)
        rows = self.ui.tableWidget.rowCount()
        for r in range(0, rows):
            self.ui.tableWidget.removeRow(0)
        for r, match_item in enumerate(self.results_display):
            self.ui.tableWidget.insertRow(r)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, match_item[cid])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(r, cid, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, match_item[code_name])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(r, code_name, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, match_item[pos0])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(r, pos0, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, match_item[pos1])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(r, pos1, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, match_item[sel_text])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(r, sel_text, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, match_item[coded_memo])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(r, coded_memo, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, match_item[fid])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(r, fid, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, match_item[file_name])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(r, file_name, item)
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, match_item[coder])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(r, coder, item)
        self.ui.tableWidget.hideColumn(fid)
        self.ui.tableWidget.hideColumn(coder)
        self.ui.tableWidget.resizeColumnsToContents()
        self.ui.tableWidget.setColumnWidth(sel_text, 1000)
        self.ui.tableWidget.resizeRowsToContents()

    def export_excel_file(self):
        """ Export exact match text codings for all codes as excel file.
        Output ordered by filename and code name ascending. """

        if len(self.results_display) == 0:
            return
        wb = openpyxl.Workbook()
        ws = wb.active
        # Column headings
        col_headings = ["cid", "Code name", "pos0", "pos1", "Text", "Coded memo", "File name"]
        row = 1
        for col, code in enumerate(col_headings):
            ws.cell(column=col + 1, row=row, value=code)
        for row, data in enumerate(self.results_display):
            ws.cell(column=1, row=row + 2, value=data[0])
            ws.cell(column=2, row=row + 2, value=data[1])
            ws.cell(column=3, row=row + 2, value=data[2])
            ws.cell(column=4, row=row + 2, value=data[3])
            ws.cell(column=5, row=row + 2, value=data[4])
            ws.cell(column=6, row=row + 2, value=data[5])
            ws.cell(column=7, row=row + 2, value=data[7])
        filepath = select_file_to_save(self.app, "Exact_matches.xlsx", _("Save Excel File"),
                                       "XLSX Files (*.xlsx)", self)
        if not filepath:
            return
        wb.save(filepath)
        msg = _("Report of exact matches for text codings for file") + "\n"
        msg += _('Report exported to: ') + filepath
        Message(self.app, _('Report exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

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
        """ Fill tree widget, top level items are main categories and unlinked codes. """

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
                while item:  # While there is an item in the list
                    if item.text(1) == f"catid:{c['supercatid']}":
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
            count += 1

        # Add unlinked codes as top level items
        remove_items = []
        for c in codes:
            if c['catid'] is None:
                top_item = QtWidgets.QTreeWidgetItem([c['name'], f"cid:{c['cid']}"])
                top_item.setIcon(0, qta.icon('mdi6.square-rounded', color=c['color']))
                '''top_item.setBackground(0, QBrush(QtGui.QColor(c['color']), Qt.BrushStyle.SolidPattern))
                color = TextColor(c['color']).recommendation
                top_item.setForeground(0, QBrush(QtGui.QColor(color)))'''
                top_item.setFlags(
                    Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                top_item.setToolTip(0, c['name'])
                self.ui.treeWidget.addTopLevelItem(top_item)
                remove_items.append(c)
        for item in remove_items:
            codes.remove(item)

        # Add codes as children
        for c in codes:
            it = QtWidgets.QTreeWidgetItemIterator(self.ui.treeWidget)
            item = it.value()
            while item:
                if item.text(1) == f'catid:{c["catid"]}':
                    child = QtWidgets.QTreeWidgetItem([c['name'], f'cid:{c["cid"]}'])
                    child.setIcon(0, qta.icon('mdi6.square-rounded', color=c['color']))
                    '''child.setBackground(0, QBrush(QtGui.QColor(c['color']), Qt.BrushStyle.SolidPattern))
                    color = TextColor(c['color']).recommendation
                    child.setForeground(0, QBrush(QtGui.QColor(color)))'''
                    child.setFlags(
                        Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                    child.setToolTip(0, c['name'])
                    item.addChild(child)
                    c['catid'] = -1  # Make unmatchable
                it += 1
                item = it.value()
        # self.ui.treeWidget.expandAll()
        restore_persistent_tree_widths(self.ui.treeWidget)
        self._nest_subcodes_in_tree()  # <- L

    def tree_menu(self, position):
        """ Context menu for treewidget code/category items.
        Add, rename, memo, move or delete code or category. Change code color.
        Assign selected text to current hovered code. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        selected = self.ui.treeWidget.currentItem()
        action_clear_selected = menu.addAction(_("Clear all"))
        action_select_all = menu.addAction(_("Select all"))
        action_exclude_code = None
        if selected is not None and selected.text(1)[0:3] == 'cid':
            action_exclude_code = menu.addAction(_("Exclude code"))
        action_cat_show_coded_files = None
        if selected is not None and selected.text(1)[0:3] == 'cat':
            action_cat_show_coded_files = menu.addAction(_("Show coded files"))
        action_show_coded_media = None
        if selected is not None and selected.text(1)[0:3] == 'cid':
            action_show_coded_media = menu.addAction(_("Show coded files"))

        action = menu.exec(self.ui.treeWidget.mapToGlobal(position))
        if action is None:
            return
        if action == action_clear_selected:
            selected = self.ui.treeWidget.selectedItems()
            for tree_item in selected:
                tree_item.setSelected(False)
            for item in self.excluded_codes:
                item[1].setIcon(0, QtGui.QIcon())
            self.excluded_codes = []
            return
        if action == action_select_all:
            self.ui.treeWidget.selectAll()
            return
        if action == action_exclude_code:
            if selected.text(1)[0:3] != 'cid':
                return
            cid = int(selected.text(1)[4:])
            self.excluded_codes.append([cid, selected])
            selected.setIcon(0, self.excluded_icon)
            return
        if action == action_show_coded_media:
            found_code = None
            tofind = int(selected.text(1)[4:])
            for code in self.codes:
                if code['cid'] == tofind:
                    found_code = code
                    break
            if found_code:
                DialogCodeInAllFiles(self.app, found_code)
            return
        if action == action_cat_show_coded_files:
            branch_codes = self.recursive_get_branch_codes(selected, [])
            DialogCodeInAllFiles(self.app, branch_codes, "File", selected.text(0))
            return
    def recursive_get_branch_codes(self, item, branch_codes):
        """ Set all children of this item to be expanded or collapsed.
        Recurse through all child categories. """

        child_count = item.childCount()
        for i in range(child_count):
            if item.child(i).text(1)[0:3] == "cid":
                cid = int(item.child(i).text(1)[4:])
                for code_ in self.codes:
                    if cid == code_['cid']:
                        branch_codes.append(code_)
                        break
            if item.child(i).text(1)[0:3] == "cat":
                self.recursive_get_branch_codes(item.child(i), branch_codes)
        return branch_codes
