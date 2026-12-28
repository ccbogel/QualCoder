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

from datetime import datetime
import logging
from math import isclose
import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment, PatternFill
from PyQt6 import QtCore, QtWidgets, QtGui
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
from sqlite3 import IntegrityError

from .code_new import DialogNewCode
from .GUI.ui_comparison_table import Ui_Dialog_Comparisons
from .helpers import ExportDirectoryPathDialog, Message, DialogCodeInText, DialogCodeInImage, DialogCodeInAV, msecs_to_hours_mins_secs, \
    hide_collapsed_last_pane, set_splitter_sizes
from .ribbon_bar import RibbonBar
from .select_items import DialogSelectItems


logger = logging.getLogger(__name__)


class DialogReportComparisonTable(QtWidgets.QDialog):
    """ Provides a table with codes as rows and files/cases as columns.
    Code counts are displayed for each column, with a heat map colour applied. """

    def __init__(self, app, parent_text_edit):
        self.app = app
        self.parent_textEdit = parent_text_edit
        self.color_choice = 0
        self.colours = [
            ["#F8E0E0", "#F6CECE", "#F5A9A9", "#F78181", "#FA5858"],
            ["#e0f7fa", "#80d8ff", "#40c4ff", "#0091ea", "#01579b"],
            ["#D2F2D4", "#7BE382", "#26CC00", "#22B600", "#009C1A"]
        ]
        self.transposed = False
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_Comparisons()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.ui.pushButton_export.setIcon(qta.icon('mdi6.export', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_export.pressed.connect(self.export_to_excel)
        self.ui.pushButton_select_files.setIcon(qta.icon('mdi6.file-outline', options=[{'scale_factor': 1.2}]))
        self.ui.pushButton_select_files.pressed.connect(self.select_files)
        self.ui.pushButton_select_cases.setIcon(qta.icon('mdi6.briefcase-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_select_cases.pressed.connect(self.select_cases)
        self.ui.pushButton_select_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_select_attributes.pressed.connect(self.select_attribute)
        self.ui.label_arrow.setPixmap(qta.icon('mdi6.arrow-right').pixmap(24, 24))
        self.ui.pushButton_select_codes.setIcon(qta.icon('mdi6.text', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_select_codes.pressed.connect(self.select_codes)
        self.ui.pushButton_select_categories.setIcon(qta.icon('mdi6.file-tree', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_select_categories.pressed.connect(self.select_categories)
        self.ui.pushButton_color.setIcon(qta.icon('mdi6.palette', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_color.pressed.connect(self.change_highlight_color)
        self.ui.pushButton_transpose.setIcon(qta.icon('mdi6.rotate-right', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_transpose.pressed.connect(self.transpose_data)
        self.ui.checkBox_hide_blanks.stateChanged.connect(self.show_or_hide_empty_rows_and_cols)
        self.ui.checkBox_group_selection.setEnabled(False)
        self.ui.checkBox_group_selection.stateChanged.connect(self.group_selection_changed)
        self.ui.checkBox_subcodes.stateChanged.connect(self.group_selection_changed)
        self.ribbon = RibbonBar(self.ui.groupBox)
        self.ui.listWidget.itemPressed.connect(self.show_list_item)
        self.ui.tableWidget.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget.customContextMenuRequested.connect(self.table_menu)
        tablefont = f'font: 10pt "{self.app.settings["font"]}";'
        self.ui.tableWidget.setStyleSheet(tablefont)  # should be smaller
        self.ui.tableWidget.cellClicked.connect(self.cell_selected)
        set_splitter_sizes(self.ui.splitter, [500, 0])
        self.ui.splitter.splitterMoved.connect(lambda: hide_collapsed_last_pane(self.ui.splitter))

        self.codes, self.categories = self.app.get_codes_categories()
        self.code_selection_mode = "all"
        self.selected_category_ids = []
        self.files = self.app.get_text_filenames()
        self.columns = []  # Table columns: one per file, or one per group when summing
        self.attributes = []
        self._load_attributes()

        self.data = []
        self.max_count = 0
        self.data_counts = []
        self.sub_code_counts = []
        self.data_colors = []
        self.data_list_widget = []   # Used to transfer data from list widget item to DialogCodeIn...
        self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def clear_table_and_data(self):
        self.data = []
        self.max_count = 0
        self.data_counts = []
        self.data_colors = []
        self.data_list_widget = []   # Used to transfer data from list widget item to DialogCodeIn...
        self.columns = []
        self.ui.tableWidget.setRowCount(0)
        self.ui.tableWidget.setColumnCount(0)
        self.ui.listWidget.clear()

    def _selected_code_ids(self):
        return [code["cid"] for code in self.codes if isinstance(code, dict) and code.get("cid") is not None]

    def _refresh_selected_codes_from_project(self):
        fresh_codes, fresh_categories = self.app.get_codes_categories()
        self.categories = fresh_categories
        previous_selected_ids = self._selected_code_ids()

        if self.code_selection_mode == "all":
            self.codes = fresh_codes
            return

        if self.code_selection_mode == "categories" and self.selected_category_ids:
            matched_categories = [cat for cat in fresh_categories if cat["catid"] in self.selected_category_ids]
            refreshed_codes = []
            for category in matched_categories:
                for code_ in self.get_children_of_category(category):
                    code_copy = dict(code_)
                    code_copy["name"] = f"{category['name']}:\n{code_copy['name']}"
                    refreshed_codes.append(code_copy)
            self.codes = refreshed_codes
            return

        fresh_code_map = {code["cid"]: code for code in fresh_codes}
        self.codes = [fresh_code_map[cid] for cid in previous_selected_ids if cid in fresh_code_map]

    def _load_attributes(self):
        """ Load the cached attribute metadata used for selection."""

        sql = "select name, valuetype, caseOrFile,0,0 from attribute_type where caseOrFile!='journal'"
        cur = self.app.conn.cursor()
        cur.execute(sql)
        attributes = []
        keys = 'true_name', 'valuetype', 'caseOrFile', 'min', 'max'
        for row in cur.fetchall():
            attributes.append(dict(zip(keys, row)))
        for attribute in attributes:
            attribute['name'] = f"{attribute['true_name']} [{attribute['caseOrFile']}]"
            if attribute['valuetype'] == 'numeric':
                sql = "select cast(value as real) from attribute where name=? and attr_type=? and value glob '*[0-9]*' order by cast(value as real) asc"
                cur.execute(sql, [attribute['true_name'], attribute['caseOrFile']])
                result = cur.fetchall()
                value_range = [r[0] for r in result]
                if value_range:
                    attribute['min'] = value_range[0]
                    attribute['max'] = value_range[-1]
        self.attributes = attributes

    def _on_project_data_changed(self, tables, source):
        """ Handle project change events from other dialogs.

        Args:
            tables: Changed database table names.
            source: Event emitter, ignored when it is this dialog.
        """

        if source is self or not isinstance(tables, list):
            return
        tables = set(tables)
        if "attribute" in tables or "attribute_type" in tables:
            self._load_attributes()
        watched_tables = {"code_cat", "code_name", "code_text", "code_av", "code_image"}
        if watched_tables.isdisjoint(tables):
            return

        self._refresh_selected_codes_from_project()
        if not self.codes:
            self.clear_table_and_data()
            return

        has_visible_results = bool(self.data_counts) or self.ui.tableWidget.rowCount() > 0 or self.ui.tableWidget.columnCount() > 0
        if not has_visible_results:
            return

        self.ui.listWidget.clear()
        self.data_list_widget = []
        self.process_files_data()

    def select_attribute(self):
        """ Select an attribute.
        {'name': 'Age', 'valuetype': 'numeric', 'memo': '', 'caseOrFile': 'case'}
        {'name': 'gender', 'valuetype': 'character', 'memo': '', 'caseOrFile': 'case'}
        """

        ui = DialogSelectItems(self.app, self.attributes, _("Select Attribute"), "single")
        ok = ui.exec()
        if not ok:
            return
        attribute = ui.get_selected()
        if not attribute:
            return
        split_value = None
        if attribute['valuetype'] == 'numeric':
            title = f"{attribute['name']}[{attribute['caseOrFile']}]"
            msg = f"Enter split number (Min: {attribute['min']} - Max: {attribute['max']}):"
            split_value, ok = QtWidgets.QInputDialog.getDouble(self, title, msg)
            if not ok:
                self.clear_table_and_data()
                return

        self.files = []
        cur = self.app.conn.cursor()
        if attribute['caseOrFile'] == 'case' and attribute['valuetype'] == 'character':
            sql = "select distinct fid, source.name, cases.name, value from attribute join cases on cases.caseid=attribute.id " \
                  "join case_text on cases.caseid=case_text.caseid " \
                  "join source on source.id=case_text.fid " \
                  "where attr_type='case' and attribute.name=? " \
                  "order by value, cases.name, source.name asc"
            cur.execute(sql, [attribute['true_name']])
            res = cur.fetchall()
            for r in res:
                group = f"{attribute['true_name']}: {r[3]}"
                self.files.append({'id': r[0], 'name': f"{group}\nCase: {r[2]}\n{r[1]}", 'memo': "", 'group': group})

        if attribute['caseOrFile'] == 'case' and attribute['valuetype'] == 'numeric':
            sql = "select distinct fid, source.name, cases.name, " \
                  "case when value glob '*[0-9]*' then cast(value as real) end as number from attribute " \
                  "join cases on cases.caseid=attribute.id " \
                  "join case_text on cases.caseid=case_text.caseid " \
                  "join source on source.id=case_text.fid " \
                  "where attr_type='case' and attribute.name=? " \
                  "order by number, cases.name, source.name asc"
            cur.execute(sql, [attribute['true_name']])
            res = cur.fetchall()
            for r in res:
                attr_split_msg = attribute['true_name'] + " "
                if r[3] is None:  # Blank or not a number, own group as in character attributes
                    attr_split_msg = f"{attribute['true_name']}: "
                elif r[3] < split_value:
                    attr_split_msg += f"< {split_value}"
                elif isclose(r[3], split_value):
                    attr_split_msg += f"= {split_value}"
                else:
                    attr_split_msg += f"> {split_value}"
                self.files.append({'id': r[0], 'name': f"{attr_split_msg}\nCase: {r[2]}\n{r[1]}", 'memo': "",
                                   'group': attr_split_msg})

        if attribute['caseOrFile'] == 'file' and attribute['valuetype'] == 'character':
            sql = "select source.id, source.name, value from attribute " \
                  "join source on source.id=attribute.id " \
                  "where attr_type='file' and attribute.name=? " \
                  "order by value, source.name asc"
            cur.execute(sql, [attribute['true_name']])
            res = cur.fetchall()
            for r in res:
                group = f"{attribute['true_name']}: {r[2]}"
                self.files.append({'id': r[0], 'name': f"{group}\n{r[1]}", 'memo': "", 'group': group})

        if attribute['caseOrFile'] == 'file' and attribute['valuetype'] == 'numeric':
            sql = "select source.id, source.name, " \
                  "case when value glob '*[0-9]*' then cast(value as real) end as number from attribute " \
                  "join source on source.id=attribute.id " \
                  "where attr_type='file' and attribute.name=? " \
                  "order by number, source.name asc"
            cur.execute(sql, [attribute['true_name']])
            res = cur.fetchall()
            for r in res:
                attr_split_msg = attribute['true_name'] + " "
                if r[2] is None:  # Blank or not a number, own group as in character attributes
                    attr_split_msg = f"{attribute['true_name']}: "
                elif r[2] < split_value:
                    attr_split_msg += f"< {split_value}"
                elif isclose(r[2], split_value):
                    attr_split_msg += f"= {split_value}"
                else:
                    attr_split_msg += f"> {split_value}"
                self.files.append({'id': r[0], 'name': f"{attr_split_msg}\n{r[1]}", 'memo': "", 'group': attr_split_msg})

        if not self.files:
            self.clear_table_and_data()
            return
        self.process_files_data()

    def select_files(self):
        """ Select files, stored in self.file_ids_names, then load data and fill table. """

        selection_list = [{'id': -1, 'name': ''}]
        for file_name in self.app.get_filenames():
            selection_list.append(file_name)
        ui = DialogSelectItems(self.app, selection_list, _("Select files"), "multi")
        ok = ui.exec()
        if not ok:
            return
        selected = ui.get_selected()
        if not selected or selected[0]['name'] == '':
            self.files = self.app.get_filenames()
            Message(self.app, _("Files selected"), _("All files selected")).exec()
        else:
            self.files = selected
            msg = ""
            for item in self.files:
                msg += f"{item['name']}\n"
            Message(self.app, _("Files selected"), msg).exec()
        self.process_files_data()

    def change_highlight_color(self):
        """ Button to change the highlight colour. for Reds, blues, greens. """

        self.color_choice += 1
        if self.color_choice > 2:
            self.color_choice = 0
        self.process_files_data()

    def transpose_data(self):

        if not self.data_counts:
            return
        self.transposed = not(self.transposed)
        self.data_counts = [[row[i] for row in self.data_counts] for i in range(len(self.data_counts[0]))]
        self.sub_code_counts = [[row[i] for row in self.sub_code_counts] for i in range(len(self.sub_code_counts[0]))]
        self.data_colors = [[row[i] for row in self.data_colors] for i in range(len(self.data_colors[0]))]
        self.data = [[row[i] for row in self.data] for i in range(len(self.data[0]))]
        self.fill_table()

    def process_files_data(self):
        """ Calculate the relations for selected codes for ALL coders (or only THIS coder - TODO).
        Rows as codes, columns as files.

        Data items:
        For DialogCodeInText
                dictionary {codename, color, file_or_casename, pos0, pos1, text, coder, fid, file_or_case,
                            textedit_start, textedit_end}
        For DialogCodeInImage
                dictionary {codename, color, file_or_casename, x1, y1, width, height, coder,
                 mediapath, fid, memo, file_or_case}
        """

        self.ui.checkBox_hide_blanks.setChecked(False)
        set_splitter_sizes(self.ui.splitter, [500, 0])
        self.transposed = False
        self.build_columns()

        # Create data matrices zeroed, codes are ordered alphabetically by name
        self.data_counts = []
        self.max_count = 0
        self.data_colors = []
        self.data = []
        for row in self.codes:
            self.data_counts.append([0] * len(self.columns))
            self.data_colors.append([""] * len(self.columns))
            self.data.append(["."] * len(self.columns))

        for row, code_ in enumerate(self.codes):
            for col, column in enumerate(self.columns):
                cell_data = []
                for fid in column['ids']:
                    cell_data += self.get_codings(fid, code_['cid'])
                result_length = len(cell_data)
                if result_length > self.max_count:
                    self.max_count = result_length
                self.data_counts[row][col] = result_length
                self.data[row][col] = cell_data

        self.calculate_sub_code_counts()

        # Color heat map for spread across 5 colours
        colors = self.colours[self.color_choice]
        for row, row_data in enumerate(self.data_counts):
            for col, item_data in enumerate(row_data):
                if self.data_counts[row][col] > 0:
                    color_range_index = int(self.data_counts[row][col] / self.max_count * 5) - 1
                    if color_range_index < 0:
                        color_range_index = 0
                    self.data_colors[row][col] = colors[color_range_index]
        self.fill_table()

    def calculate_sub_code_counts(self):

        self.sub_code_counts = []
        for row in self.codes:
            self.sub_code_counts.append([0] * len(self.columns))
        codes, categories = self.app.get_codes_categories()
        for row, row_data in enumerate(self.data_counts):
            # Include descendant sub-codes of this code.
            selected_cids = [self.codes[row]['cid']]
            selected_codes = [self.codes[row]['name']]
            changed = True
            sub_code_counter = 0
            while changed:
                changed = False
                for code in codes:
                    if code['cid'] not in selected_cids and code.get('supercid') in selected_cids:
                        selected_codes.append(code['name'])
            selected_codes.remove(self.codes[row]['name'])
            for subcode_name in selected_codes:
                for inner_row, inner_row_data in enumerate(self.data_counts):
                    if self.codes[inner_row]['name'] == subcode_name:
                        for col, i in enumerate(self.sub_code_counts[row]):
                            self.sub_code_counts[row][col] += inner_row_data[col]

    def build_columns(self):
        """ Set self.columns from self.files.
        One column per file, or one column per group (case or attribute value)
        when the group selection checkbox is checked. """

        groupable = bool(self.files) and all('group' in f for f in self.files)
        self.ui.checkBox_group_selection.setEnabled(groupable)
        if not groupable:
            self.ui.checkBox_group_selection.blockSignals(True)
            self.ui.checkBox_group_selection.setChecked(False)
            self.ui.checkBox_group_selection.blockSignals(False)
        if not groupable or not self.ui.checkBox_group_selection.isChecked():
            self.columns = [{'name': f['name'], 'ids': [f['id']]} for f in self.files]
            return
        groups = {}
        for f in self.files:
            ids = groups.setdefault(f['group'], [])
            if f['id'] not in ids:  # A file may be linked to a group more than once
                ids.append(f['id'])
        self.columns = []
        for group_name, ids in groups.items():
            self.columns.append({'name': f"{group_name}\n{_('Files')}: {len(ids)}", 'ids': ids})

    def group_selection_changed(self):
        """ Checkbox toggled: recalculate the table if there is something to show.
        Also activated by sub-codes count toggle. """

        if not self.files or not self.codes:
            return
        if not self.data_counts and self.ui.tableWidget.rowCount() == 0:
            return
        self.process_files_data()

    def get_codings(self, fid, cid):
        """ Get text, image and A/V codings of one code in one file.

        Args:
            fid: Source id
            cid: Code id

        Returns:
            list of dictionaries, one per coded segment
        """

        cur = self.app.conn.cursor()
        sql = "select source.id,source.name, code_text.cid, code_name.name, code_name.color, pos0, pos1," \
              "ctid,seltext, ifnull(code_text.memo,''), " \
              "code_text.owner, 'file', 'text' from code_text " \
              "join code_name on code_name.cid=code_text.cid " \
              "join source on code_text.fid=source.id " \
              "where code_text.fid=? and code_text.cid=? order by code_text.ctid"
        cur.execute(sql, [fid, cid])
        keys_text = 'fid', 'file_or_casename', 'cid', 'codename', 'color', 'pos0', 'pos1', 'ctid', 'text', \
            'memo', 'owner', 'file_or_case', 'result_type'
        text_data = [dict(zip(keys_text, res)) for res in cur.fetchall()]

        sql = "select source.id,source.name, code_image.cid, code_name.name, code_name.color, x1,y1," \
              "width,height, ifnull(code_image.memo,''), " \
              "code_image.owner, mediapath, 'file', 'image', pdf_page from code_image " \
              "join code_name on code_name.cid=code_image.cid " \
              "join source on code_image.id=source.id " \
              "where code_image.id=? and code_image.cid=? order by code_image.imid"
        cur.execute(sql, [fid, cid])
        keys_image = 'fid', 'file_or_casename', 'cid', 'codename', 'color', 'x1', 'y1', 'width', 'height', \
            'memo', 'owner', 'mediapath', 'file_or_case', 'result_type', 'pdf_page'
        image_data = [dict(zip(keys_image, res)) for res in cur.fetchall()]

        sql = "select source.id,source.name, code_av.cid, code_name.name, code_name.color, pos0,pos1, " \
              "ifnull(code_av.memo,''), " \
              "code_av.owner, mediapath, 'file', 'av' from code_av " \
              "join code_name on code_name.cid=code_av.cid " \
              "join source on code_av.id=source.id " \
              "where code_av.id=? and code_av.cid=? order by code_av.avid"
        cur.execute(sql, [fid, cid])
        keys_av = 'fid', 'file_or_casename', 'cid', 'codename', 'color', 'pos0', 'pos1', \
            'memo', 'owner', 'mediapath', 'file_or_case', 'result_type'
        av_data = [dict(zip(keys_av, res)) for res in cur.fetchall()]
        return text_data + image_data + av_data

    def select_cases(self):
        """ Select cases to display relevant files. """

        cases = self.app.get_casenames()
        selection_list = [{'id': -1, 'name': ''}]
        for case in cases:
            selection_list.append(case)
        ui = DialogSelectItems(self.app, selection_list, _("Select cases"), "multi")
        ok = ui.exec()
        if not ok:
            return
        selected = ui.get_selected()
        if selected and selected[0]['name'] != '':
            cases = []
            for item in selected:
                cases.append(item)
        self.files = []
        cur = self.app.conn.cursor()
        sql = "select distinct case_text.fid, source.name, source.memo from case_text " \
              "join source on source.id=case_text.fid where case_text.caseid=?"
        for case in cases:
            cur.execute(sql, [case['id']])
            res = cur.fetchall()
            for r in res:
                self.files.append({'id': r[0], 'name': f"{case['name']}\n{r[1]}", 'memo': r[2], 'group': case['name']})
        msg = f"Selection\nCases: {len(cases)}. Files: {len(self.files)}"
        Message(self.app, _("Selection"), msg).exec()
        if not self.files:
            self.clear_table_and_data()
            return
        self.process_files_data()

    def select_codes(self):
        """ Select codes. """

        selection_list = [{'id': -1, 'name': ''}]
        codes, categories = self.app.get_codes_categories()
        for code_ in codes:
            selection_list.append(code_)
        ui = DialogSelectItems(self.app, selection_list, _("Select codes"), "multi")
        ok = ui.exec()
        if not ok:
            return
        selected = ui.get_selected()
        if not selected or selected[0]['name'] == '':
            #selected = deepcopy(self.codes)
            self.codes = codes
            self.code_selection_mode = "all"
            self.selected_category_ids = []
            Message(self.app, _("Codes selected"), _("All codes selected")).exec()
        else:
            msg = ""
            self.codes = []
            self.code_selection_mode = "codes"
            self.selected_category_ids = []
            for selected_code in selected:
                self.codes.append(selected_code)
                msg += f"{selected_code['name']}\n"
            Message(self.app, _("Codes selected"), msg).exec()
        self.clear_table_and_data()

    def select_categories(self):
        """ Select all codes in selected categories.
        Called by:
            button
        """

        selection_list = [{'id': -1, 'name': ''}]
        codes, categories = self.app.get_codes_categories()
        for category in categories:
            selection_list.append(category)
        ui = DialogSelectItems(self.app, selection_list, _("Select one category"), "single")
        ok = ui.exec()
        if not ok:
            return
        category = ui.get_selected()
        if not category or category.get('id') == -1:  # <- L (categories carry 'catid', not 'id')
            self.codes, categories = self.app.get_codes_categories()
            Message(self.app, _("Everything selected"), _("All codes selected")).exec()
            return
        self.codes = self.get_children_of_category(category)
        self.code_selection_mode = "categories"
        self.selected_category_ids = [category["catid"]] if category.get("catid") is not None else []
        for code_ in self.codes:
            code_['name'] = f"{category['name']}:\n{code_['name']}"
        self.clear_table_and_data()

    def get_children_of_category(self, node):
        """ Get child categories and codes of this category node.
        Only keep the category or code name. Used to reposition TextGraphicsItems on moving a category.
        Called by: 
            select_categories()
        Args:
             node : Dictionary of category

        Returns:
             child_codes : List of Dictionaries
        """

        child_names = []
        codes, categories = self.app.get_codes_categories()

        """ Create a list of this category (node) and all its category children.
        Maximum depth of 200. """
        selected_categories = [node]
        i = 0  # Ensure an exit from loop
        new_model_changed = True
        while categories != [] and new_model_changed and i < 200:
            new_model_changed = False
            append_list = []
            for n in selected_categories:
                for m in categories:
                    if m['supercatid'] == n['catid']:
                        append_list.append(m)
                        child_names.append(m['name'])
            for n in append_list:
                selected_categories.append(n)
                categories.remove(n)
                new_model_changed = True
            i += 1
        categories = selected_categories
        # Remove codes that are not associated with these categories
        selected_codes = []
        for cat in categories:
            for code in codes:
                if code['catid'] == cat['catid']:
                    selected_codes.append(code)
        # Include descendant sub-codes (supercid) of the selected codes, cascading. <- L
        selected_cids = {c['cid'] for c in selected_codes}
        changed = True
        while changed:
            changed = False
            for code in codes:
                if code['cid'] not in selected_cids and code.get('supercid') in selected_cids:
                    selected_codes.append(code)
                    selected_cids.add(code['cid'])
                    changed = True
        return selected_codes

    def export_to_excel(self):
        """ Export to Excel file. """

        filename = "Code_comparisons.xlsx"
        export_dir = ExportDirectoryPathDialog(self.app, filename)
        filepath = export_dir.filepath
        if filepath is None:
            return

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Counts"
        wb.create_sheet("Details")
        ws2 = wb["Details"]
        row_header = []
        if not self.transposed:
            # Row header
            for code_ in self.codes:
                name_split_50 = [code_['name'][y - 50:y] for y in range(50, len(code_['name']) + 50, 50)]
                row_header.append("\n".join(name_split_50))
            for row, row_name in enumerate(row_header):
                v_cell = ws.cell(row=row + 2, column=1)
                v_cell.value = row_name
                v_cell2 = ws2.cell(row=row + 2, column=1)
                v_cell2.value = row_name
            # Column header
            for col, file_ in enumerate(self.columns):
                h_cell = ws.cell(row=1, column=col + 2)
                h_cell.value = file_['name']
                h_cell2 = ws2.cell(row=1, column=col + 2)
                h_cell2.value = file_['name']
                ws.column_dimensions[get_column_letter(col + 1)].width = 20
                ws2.column_dimensions[get_column_letter(col + 1)].width = 20
        else: # Transposed
            # Row header
            for row, file_ in enumerate(self.columns):
                h_cell = ws.cell(row=row + 2, column=1)
                h_cell.value = file_['name']
                h_cell2 = ws2.cell(row=row + 2, column=1)
                h_cell2.value = file_['name']
            # Column header
            column_header = []
            for code_ in self.codes:
                name_split_50 = [code_['name'][y - 50:y] for y in range(50, len(code_['name']) + 50, 50)]
                column_header.append("\n".join(name_split_50))
            for col, col_name in enumerate(column_header):
                v_cell = ws.cell(row=1, column=col+2)
                v_cell.value = col_name
                v_cell2 = ws2.cell(row=1, column=col+2)
                v_cell2.value = col_name
                ws.column_dimensions[get_column_letter(col + 1)].width = 20
                ws2.column_dimensions[get_column_letter(col + 1)].width = 20

        # Co-occurrence counts
        for row, row_data in enumerate(self.data_counts):
            for col, col_data in enumerate(row_data):
                cell = ws.cell(row=row + 2, column=col + 2)
                cell.value = col_data
                if self.data_colors[row][col] != "":
                    cell.fill = PatternFill(start_color=self.data_colors[row][col][1:], end_color=self.data_colors[row][col][1:], fill_type="solid")
                # Details list
                if self.data[row][col] == ".":
                    continue
                details = ""
                for data in self.data[row][col]:
                    details += f"Code:{data['codename']} File/Case: {data['file_or_casename']}\n"
                    if data['result_type'] == "text":
                        details += f"Pos0: {data['pos0']} - Pos1: {data['pos1']}\n"
                        details += f"{data['text']}"
                    if data['result_type'] == "av":
                        details += f"Pos0: {data['pos0']} - Pos1: {data['pos1']} msecs\n"
                        details += f"Memo: {data['memo']}"
                    if data['result_type'] == "image":
                        details += f"X, Y: {data['x1']}, {data['y1']}. Width: {data['width']}. Height: {data['height']}\n"
                        details += f"Memo: {data['memo']}"
                    details += f"\n========\n"
                d_cell = ws2.cell(row=row + 2, column=col + 2)
                d_cell.value = details
                d_cell.alignment = Alignment(wrap_text=True, vertical='top')

        wb.save(filepath)
        msg = _('Co-occurrence exported: ') + filepath
        Message(self.app, _('Co-occurrence exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def table_menu(self, position):
        """ Context menu for creating a new code by merging existing codes,
        exporting to Gephi, viewing graph, and cluster analysis.
        """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        row = self.ui.tableWidget.currentRow()
        col = self.ui.tableWidget.currentColumn()
        action_merge = None

        # Merge option is only available when a cell with data is clicked
        if row >= 0 and col >= 0:
            item = self.ui.tableWidget.item(row, col)
            if item is not None and item.text() != "":
                action_merge = menu.addAction(_("Merge into new code"))
        action = menu.exec(self.ui.tableWidget.mapToGlobal(position))
        if action is None:
            return
        if action == action_merge:
            new_code_name = self.ui.tableWidget.horizontalHeaderItem(col).text() + " | "
            new_code_name += self.ui.tableWidget.verticalHeaderItem(row).text()
            new_code_name = new_code_name.replace("\n", "")
            codes, _categories = self.app.get_codes_categories()
            ui = DialogNewCode(self.app, codes, "#DDE600", block_existing=True, initial_name=new_code_name,
                               initial_memo=_("Merged: ") + new_code_name, parent=self)
            if ui.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
            result = ui.get_result()
            new_code_name, memo = result['name'], result['memo']
            # Insert new code name
            cur = self.app.conn.cursor()
            now_date = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
            cur.execute("insert into code_name (name,memo,owner,date,catid,color) values(?,?,?,?,?,?)",
                        (new_code_name, memo, self.app.settings['codername'], now_date, None, result['color']))
            self.app.conn.commit()
            self.app.delete_backup = False
            cur.execute("select last_insert_rowid()")
            new_code_cid = cur.fetchone()[0]
            self.parent_textEdit.append(_("New code: ") + new_code_name)

            # Create new coded segments
            for i in self.data[row][col]:
                if i['result_type'] == 'image':
                    try:
                        cur.execute("insert into code_image (id,x1,y1,width,height,cid,memo,"
                                    "date,owner,important,pdf_page) values(?,?,?,?,?,?,?,?,?,?,?)",
                                    (i['fid'], i['x1'], i['y1'], i['width'], i['height'], new_code_cid, i['memo'], now_date,
                                     self.app.settings['codername'], None, i['pdf_page']))
                        self.app.conn.commit()
                    except IntegrityError:
                        self.app.conn.rollback()  # Duplicate union area
                    except Exception as e_:
                        logger.debug(e_)
                    continue
                if i['result_type'] == 'text':
                    try:
                        cur.execute("insert into code_text (cid,fid,seltext,pos0,pos1,owner,\
                                    memo,date, important) values(?,?,?,?,?,?,?,?,?)", (new_code_cid, i['fid'], i['text'],
                                    i['pos0'], i['pos1'], self.app.settings['codername'], i['memo'], now_date, None))
                        self.app.conn.commit()
                    except Exception as e_:
                        print(e_)
                        logger.debug(e_)
                    continue
                if i['result_type'] == 'av':
                    try:
                        cur.execute("insert into code_av (cid,id,pos0,pos1,owner,memo,date, important) values(?,?,?,?,?,?,?,?)",
                                    (new_code_cid, i['fid'], i['pos0'], i['pos1'], self.app.settings['codername'], i['memo'], now_date, None))
                        self.app.conn.commit()
                    except Exception as e_:
                        print(e_)
                        logger.debug(e_)
                    continue

    def fill_table(self):
        """ Fill table using code names alphabetically (case insensitive) as rows
        header columns can be files
        using self.files and self.codes for headers
            self.data, self.data_counts, self.data_colors for cells
        """

        rows = self.ui.tableWidget.rowCount()
        for r in range(0, rows):
            self.ui.tableWidget.removeRow(0)
        column_header = []
        row_header = []

        if not self.transposed:
            for item in self.columns:
                column_header.append(item['name'])
            self.ui.tableWidget.setColumnCount(len(column_header))
            self.ui.tableWidget.setHorizontalHeaderLabels(column_header)
            for code_ in self.codes:
                name_split_50 = [code_['name'][y - 50:y] for y in range(50, len(code_['name']) + 50, 50)]
                row_header.append("\n".join(name_split_50))
            self.ui.tableWidget.setRowCount(len(row_header))
            self.ui.tableWidget.setVerticalHeaderLabels(row_header)
        else:
            for item in self.columns:
                row_header.append(item['name'])
            self.ui.tableWidget.setRowCount(len(row_header))
            self.ui.tableWidget.setVerticalHeaderLabels(row_header)
            for code_ in self.codes:
                name_split_50 = [code_['name'][y - 50:y] for y in range(50, len(code_['name']) + 50, 50)]
                column_header.append("\n".join(name_split_50))
            self.ui.tableWidget.setColumnCount(len(column_header))
            self.ui.tableWidget.setHorizontalHeaderLabels(column_header)

        for row, row_data in enumerate(self.data_counts):
            for col, cell_data in enumerate(row_data):
                item = QtWidgets.QTableWidgetItem()
                if self.data_colors[row][col] != "":
                    item.setBackground(QtGui.QBrush(QtGui.QColor(self.data_colors[row][col])))
                    item.setForeground(QtGui.QBrush(QtGui.QColor("#000000")))
                if cell_data > 0:
                    item.setData(QtCore.Qt.ItemDataRole.DisplayRole, cell_data)
                    item.setToolTip(_("Left-click for details.\nRight-click to create merged code"))
                if self.ui.checkBox_subcodes.isChecked() and self.sub_code_counts[row][col] > 0:
                    text = f"{cell_data} ({self.sub_code_counts[row][col]})"
                    item.setData(QtCore.Qt.ItemDataRole.DisplayRole, text)

                item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
                self.ui.tableWidget.setItem(row, col, item)
        self.ui.tableWidget.resizeColumnsToContents()  # Doesnt look great
        self.ui.tableWidget.resizeRowsToContents()
        self.show_or_hide_empty_rows_and_cols()  # Keep hidden state in sync after transposing

    def show_or_hide_empty_rows_and_cols(self):
        """ Unchecked - show all rows and columns.
        Checked - hide rows and columns with no code counts. """

        if not self.data_counts:
            return
        rows = len(self.data_counts)
        cols = len(self.data_counts[0])
        for row in range(rows):
            self.ui.tableWidget.showRow(row)
        for col in range(cols):
            self.ui.tableWidget.showColumn(col)
        if not self.ui.checkBox_hide_blanks.isChecked():
            return
        for row, row_data in enumerate(self.data_counts):
            if sum(row_data) == 0:
                self.ui.tableWidget.hideRow(row)
        for col in range(cols):
            if sum(row_data[col] for row_data in self.data_counts) == 0:
                self.ui.tableWidget.hideColumn(col)

    def cell_selected(self):
        """ When the table widget memo cell is selected display the memo.
        Update memo text, or delete memo by clearing text.
        If a new memo, also show in table widget by displaying MEMO in the memo column.

        Text data keys = 'fid', 'file_or_casename', 'cid', 'codename', 'color', 'pos0', 'pos1', 'ctid', 'text',
                    'memo', 'owner', 'file_or_case', 'result_type'

        """

        row = self.ui.tableWidget.currentRow()
        col = self.ui.tableWidget.currentColumn()
        item = self.ui.tableWidget.item(row, col)
        if item is None or item.text() == "":
            self.ui.listWidget.clear()
            self.data_list_widget = []
            return
        self.data_list_widget = self.data[row][col]
        self.ui.listWidget.clear()
        for row, data in enumerate(self.data_list_widget):
            display = f"{data['file_or_casename']} | {data['codename']}\n"
            if data['result_type'] == "text":
                display += f"{data['pos0']} - {data['pos1']}. Coder: {data['owner']}\n"
                display += f"{data['text']}"
            if data['result_type'] == "image":
                display += f"Image X: {data['x1']}, Y: {data['y1']}. Width: {data['width']}, Height: {data['height']}. "
                display += f"Coder: {data['owner']}\nMemo: {data['memo']}"
            if data['result_type'] == "av":
                display += f"A/V: {msecs_to_hours_mins_secs(data['pos0'])} - {msecs_to_hours_mins_secs(data['pos1'])}. Coder: {data['owner']}\n"
                display += f"{data['memo']}"
            list_item = QtWidgets.QListWidgetItem()
            list_item.setText(display)
            self.ui.listWidget.insertItem(row, display)
            self.ui.listWidget.setToolTip(_("Click item for context"))
        set_splitter_sizes(self.ui.splitter, [300, 200])

    def show_list_item(self):
        """  """

        row = self.ui.listWidget.currentIndex().row()
        data = self.data_list_widget[row]
        if data['result_type'] == "text":
            ui = DialogCodeInText(self.app, data)
            ui.exec()
        if data['result_type'] == "image":
            ui = DialogCodeInImage(self.app, data)
            ui.exec()
        if data['result_type'] == "av":
            ui = DialogCodeInAV(self.app, data)
            ui.exec()




