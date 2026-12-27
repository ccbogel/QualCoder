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

from copy import deepcopy
from datetime import datetime
import html
import logging
import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.styles import PatternFill
from PyQt6 import QtCore, QtWidgets, QtGui
import sqlite3
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/

from .code_new import DialogNewCode
from .GUI.ui_dialog_cooccurrence import Ui_Dialog_Coocurrence
from .helpers import ExportDirectoryPathDialog, Message, hide_collapsed_end_panes, set_splitter_sizes
from .report_attributes import DialogSelectAttributeParameters
from .ribbon_bar import RibbonBar
from .select_items import DialogSelectItems

logger = logging.getLogger(__name__)

# --- Imports for static image export
# try:
import networkx as nx
from networkx.algorithms.community import louvain_communities, greedy_modularity_communities
import matplotlib
matplotlib.use('Agg')  # Static engine to generate PNGs without a graphical interface
import matplotlib.pyplot as plt
# import matplotlib.cm as cm  # Not used ?
    
'''    HAS_NETWORK_LIBS = True
except Exception as e:
    HAS_NETWORK_LIBS = False
    print("Error loading graph libraries for PyInstaller:", e)'''


class DialogReportCooccurrence(QtWidgets.QDialog):
    """ Provide a co-occurrence report.
     This shows overlapping and edge-connected codes against codes.
    """

    def __init__(self, app, parent_text_edit):
        self.app = app
        self.parent_textEdit = parent_text_edit
        self.attributes = []
        self.files = []
        self.color_choice = 0 
        self.colours = [
            ["#F8E0E0", "#F6CECE", "#F5A9A9", "#F78181", "#FA5858"],
            ["#e0f7fa", "#80d8ff", "#40c4ff", "#0091ea", "#01579b"],
            ["#D2F2D4", "#7BE382", "#26CC00", "#22B600", "#009C1A"]
        ]
        self.transposed = False
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_Coocurrence()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        
        self.ui.pushButton_export.setIcon(qta.icon('mdi6.export', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_export.pressed.connect(self.export_to_excel)

        self.ui.pushButton_select_files.setIcon(qta.icon('mdi6.file-outline', options=[{'scale_factor': 1.2}]))
        self.ui.pushButton_select_files.pressed.connect(self.select_files)
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_attributes.pressed.connect(self.get_files_from_attributes)

        self.ui.pushButton_select_codes.setIcon(qta.icon('mdi6.text', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_select_codes.pressed.connect(self.select_codes)
        self.ui.pushButton_select_categories.setIcon(qta.icon('mdi6.file-tree', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_select_categories.pressed.connect(self.select_categories)
        self.ui.pushButton_color.setIcon(qta.icon('mdi6.palette', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_color.pressed.connect(self.change_highlight_color)
        self.ui.pushButton_transpose.setIcon(qta.icon('mdi6.rotate-right', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_transpose.pressed.connect(self.transpose_data)
        self.ui.checkBox_hide_blanks.stateChanged.connect(self.show_or_hide_empty_rows_and_cols)
        tablefont = f'font: 10pt "{self.app.settings["font"]}";'
        self.ui.tableWidget.setStyleSheet(tablefont)  # Should be smaller
        self.ui.tableWidget.cellClicked.connect(self.cell_selected)
        
        if hasattr(self.ui, 'pushButton_export_gephi'):
            self.ui.pushButton_export_gephi.setIcon(qta.icon('mdi6.graph-outline', options=[{'scale_factor': 1.4}]))
            self.ui.pushButton_export_gephi.pressed.connect(self.export_to_gephi)
        self.cluster_graph_format = {"size": 10, "color": "nodes"}
        self.coocurence_graph_format = {'size': 10}
        if hasattr(self.ui, 'pushButton_export_coocurrence_graph'):
            self.ui.pushButton_export_coocurrence_graph.setIcon(qta.icon('mdi6.image', options=[{'scale_factor': 1.4}]))
            self.ui.pushButton_export_coocurrence_graph.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
            self.ui.pushButton_export_coocurrence_graph.customContextMenuRequested.connect(self.coocurrence_graph_menu)
            self.ui.pushButton_export_coocurrence_graph.pressed.connect(self.view_graph)
        if hasattr(self.ui, 'pushButton_export_cluster_graph'):
            self.ui.pushButton_export_cluster_graph.setIcon(qta.icon('mdi6.image-multiple', options=[{'scale_factor': 1.4}]))
            self.ui.pushButton_export_cluster_graph.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
            self.ui.pushButton_export_cluster_graph.customContextMenuRequested.connect(self.cluster_graph_menu)
            self.ui.pushButton_export_cluster_graph.pressed.connect(self.view_cluster_graph)
        self.ribbon = RibbonBar(self.ui.groupBox)

        self.ui.tableWidget.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget.customContextMenuRequested.connect(self.table_menu)
        set_splitter_sizes(self.ui.splitter, [500, 0])
        self.ui.splitter.splitterMoved.connect(lambda: hide_collapsed_end_panes(self.ui.splitter))

        self.subtitle_files_selected = ""
        self.subtitle_codes_selected = ""
        self.subtitle_categories_selected = ""
        self.subtitle_attributes_selected = ""

        self.codes, self.categories = self.app.get_codes_categories()
        self.code_selection_mode = "all"
        self.selected_category_ids = []
        self.code_names_list = []
        self.code_names_str = ""
        self.code_ids_str = ""
        for c in self.codes:
            self.code_names_list.append(c['name'])
            self.code_names_str += f"{c['name']}|"
            self.code_ids_str += f",{c['cid']}"
        self.code_ids_str = self.code_ids_str[1:]
        self.selected_codes = deepcopy(self.codes)
        self.selected_categories_string = ""
        self.result_relations = []
        self.max_count = 0
        self.data_counts = []
        self.data_colors = []
        self.data_details = []
        self.file_ids_names = self.app.get_text_filenames()
        self.selected_file_ids = None  # None is all files, else ids that also limit image codings
        self.app.project_events.project_data_changed.connect(self._on_project_data_changed)
        self.process_data()

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def _rebuild_selected_code_strings(self):
        self.code_names_list = []
        self.code_names_str = ""
        self.code_ids_str = ""
        for code_ in self.selected_codes:
            self.code_names_list.append(code_["name"])
            self.code_names_str += f"{code_['name']}|"
            self.code_ids_str += f",{code_['cid']}"
        self.code_ids_str = self.code_ids_str[1:] if self.code_ids_str else ""

    def _refresh_selected_codes_from_project(self):
        fresh_codes, fresh_categories = self.app.get_codes_categories()
        self.codes, self.categories = fresh_codes, fresh_categories
        if self.code_selection_mode == "all":
            self.selected_codes = deepcopy(self.codes)
            if self.transposed:  # Keep the reversed view across external refreshes
                self.selected_codes.reverse()
            self.selected_categories_string = ""
            self._rebuild_selected_code_strings()
            return

        if self.code_selection_mode == "categories" and self.selected_category_ids:
            matched_categories = [cat for cat in self.categories if cat["catid"] in self.selected_category_ids]
            self.selected_categories_string = "; ".join(cat["name"] for cat in matched_categories)
            refreshed_codes = []
            for category in matched_categories:
                for code_ in self.codes_of_category(category):
                    if code_ not in refreshed_codes:
                        refreshed_codes.append(code_)
            self.selected_codes = refreshed_codes
            if self.transposed:  # Keep the reversed view across external refreshes
                self.selected_codes.reverse()
            self._rebuild_selected_code_strings()
            return

        selected_ids = [code["cid"] for code in self.selected_codes if isinstance(code, dict) and code.get("cid") is not None]
        code_map = {code["cid"]: code for code in self.codes}
        self.selected_codes = [code_map[cid] for cid in selected_ids if cid in code_map]
        self.selected_categories_string = ""
        self._rebuild_selected_code_strings()

    def _clear_results(self):
        self.result_relations = []
        self.max_count = 0
        self.data_counts = []
        self.data_colors = []
        self.data_details = []
        self.ui.tableWidget.setRowCount(0)
        self.ui.tableWidget.setColumnCount(0)
        self.ui.textEdit.clear()

    def _on_project_data_changed(self, tables, source):
        """Handle project change events from other dialogs.

        Args:
            tables: Changed database table names.
            source: Event emitter, ignored when it is this dialog.
        """

        if source is self or not isinstance(tables, list):
            return
        tables = set(tables)
        files_changed = False
        if self.attributes and not tables.isdisjoint({"attribute", "attribute_type", "case_text"}):
            files_changed = self._update_files_from_attributes()
        watched_tables = {"code_cat", "code_name", "code_text", "code_image", "source"}
        if watched_tables.isdisjoint(tables) and not files_changed:
            return

        if self.selected_file_ids is None:  # All files, include newly imported files
            self.file_ids_names = self.app.get_text_filenames()
        self._refresh_selected_codes_from_project()
        if not self.selected_codes or not self.code_ids_str:
            self._clear_results()
            return
        self.process_data()

    def select_files(self):
        """ Select files, stored in self.file_ids_names, then re-load data. """

        selection_list = [{'id': -1, 'name': ''}]
        # Text files, and image files for their coded areas
        files = self.app.get_text_filenames() + self.app.get_image_filenames()
        selection_list += sorted(files, key=lambda file_: file_['name'].lower())
        ui = DialogSelectItems(self.app, selection_list, _("Select files"), "multi")
        ok = ui.exec()
        if not ok:
            return
        selected = ui.get_selected()
        if not selected or selected[0]['name'] == '':
            self.subtitle_files_selected = ""
            self.subtitle_attributes_selected = ""
            self.file_ids_names = self.app.get_text_filenames()
            self.selected_file_ids = None
            Message(self.app, _("Files selected"), _("All files selected")).exec()
            self.ui.pushButton_select_files.setToolTip(_("All files selected"))
            self.ui.pushButton_file_attributes.setToolTip(_("Select files by attributes"))
            self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
            self.ui.pushButton_select_files.setIcon(qta.icon('mdi6.file', options=[{'scale_factor': 1.4}]))
            self.attributes = []
        else:
            self.file_ids_names = selected
            self.selected_file_ids = [item['id'] for item in selected]
            self.subtitle_attributes_selected = ""
            msg = ""
            for item in self.file_ids_names:
                msg += f"{item['name']}\n"
            Message(self.app, _("Files selected"), msg).exec()
            self.ui.pushButton_select_files.setToolTip(msg)
            self.ui.pushButton_file_attributes.setToolTip(_("Select files by attributes"))
            self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
            self.ui.pushButton_select_files.setIcon(qta.icon('mdi6.file', options=[{'scale_factor': 1.4}]))
            self.attributes = []
            self.subtitle_files_selected = _("Files selected")
            if len(selected) == 1:
                self.subtitle_files_selected = f"{selected[0]['name']} " + _("File selected")
        self.process_data()

    def get_files_from_attributes(self):
        """ Select text files based on attribute selections.
        Attribute results are a dictionary of:
        first item is a Boolean AND or OR list item
        Followed by each attribute list item
        Set:
            self.file_ids_names
        """

        ui = DialogSelectAttributeParameters(self.app)
        ui.fill_parameters(self.attributes)
        ok = ui.exec()
        if not ok:
            return
        if len(ui.parameters) == 1:  # Boolean parameter, no attributes selected
            if self.attributes:
                self._use_all_files()
                self.process_data()
            return
        if not ui.result_file_ids:
            Message(self.app, _("Nothing found") + " " * 20, _("No matching files found")).exec()
            return
        self._set_files_from_attributes(ui)
        Message(self.app, _("Files selected by attributes"), self.ui.pushButton_file_attributes.toolTip()).exec()
        self.process_data()

    def _set_files_from_attributes(self, ui):
        """ Limit the report to the files that match the attributes.
        Args:
            ui : DialogSelectAttributeParameters
        """

        self.attributes = ui.parameters
        self.selected_file_ids = ui.result_file_ids or [-1]  # No file has id -1
        result_file_ids = set(ui.result_file_ids)
        self.file_ids_names = [f for f in self.app.get_text_filenames() if f['id'] in result_file_ids]
        # Image files are only used for their coded areas
        file_names = [f['name'] for f in self.file_ids_names + self.app.get_image_filenames()
                      if f['id'] in result_file_ids]
        msg = ui.tooltip_msg
        for file_name in file_names[:20]:
            msg += f"\n{file_name}"
        if len(file_names) > 20:
            msg += "\n" + _("and more. Total files:") + f" {len(file_names)}"
        self.subtitle_files_selected = ""
        self.subtitle_attributes_selected = _("Attributes selected")
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable-box', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_attributes.setToolTip(msg)
        self.ui.pushButton_select_files.setToolTip(_("Select files"))
        self.ui.pushButton_select_files.setIcon(qta.icon('mdi6.file-outline', options=[{'scale_factor': 1.4}]))

    def _use_all_files(self):
        """ Without attributes, the report goes back to all files. """

        self.attributes = []
        self.file_ids_names = self.app.get_text_filenames()
        self.selected_file_ids = None
        self.subtitle_attributes_selected = ""
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_attributes.setToolTip(_("Attributes"))
        self.ui.pushButton_select_files.setToolTip(_("All files selected"))

    def _update_files_from_attributes(self):
        """ Match the attributes again, as their values changed.
        Called by: _on_project_data_changed
        Returns:
            True if the files of the report changed
        """

        previous_file_ids = set(self.selected_file_ids)
        ui = DialogSelectAttributeParameters(self.app)
        ui.match_parameters(self.attributes)
        if len(ui.parameters) == 1:  # Boolean parameter, the attributes no longer exist
            self._use_all_files()
            return True
        self._set_files_from_attributes(ui)
        return set(self.selected_file_ids) != previous_file_ids

    def select_codes(self):
        """ Select codes. """

        selection_list = [{'id': -1, 'name': ''}]
        for code_ in self.codes:
            selection_list.append(code_)
        ui = DialogSelectItems(self.app, selection_list, _("Select codes"), "multi")
        ok = ui.exec()
        if not ok:
            return
        self.selected_codes = ui.get_selected()
        self.transposed = False  # New selection is in the normal order
        if not self.selected_codes or self.selected_codes[0]['name'] == '':
            self.selected_codes = deepcopy(self.codes)
            self.code_selection_mode = "all"
            self.selected_category_ids = []
            Message(self.app, _("Codes selected"), _("All codes selected")).exec()
            self.subtitle_codes_selected = ""
            self.subtitle_categories_selected = ""
        else:
            msg = ""
            self.code_selection_mode = "codes"
            self.selected_category_ids = []
            for s in self.selected_codes:
                msg += f"{s['name']}\n"
            Message(self.app, _("Codes selected"), msg).exec()
            self.subtitle_codes_selected = f"{len(self.selected_codes)} " + _("Codes selected")
            self.subtitle_categories_selected = ""

        self.code_ids_str = ""
        self.code_names_str = ""
        self.code_names_list = []
        for code_ in self.selected_codes:
            self.code_names_list.append(code_['name'])
            self.code_names_str += f"{code_['name']}|"
            self.code_ids_str += f",{code_['cid']}"
        self.code_ids_str = self.code_ids_str[1:]
        self.process_data()

    def select_categories(self):
        """ Select categories and their codes for table. """

        self.selected_categories_string = ""
        selection_list = [{'id': -1, 'name': ''}]
        for category in self.categories:
            selection_list.append(category)
        ui = DialogSelectItems(self.app, selection_list, _("Select categories"), "multi")
        ok = ui.exec()
        if not ok:
            return
        selected_categories = ui.get_selected()
        if not selected_categories or selected_categories[0]['name'] == '':
            selected_categories = deepcopy(self.categories)
            msg = _("All categories selected")
            self.selected_category_ids = [category["catid"] for category in selected_categories if category.get("catid") is not None]
            self.subtitle_categories_selected = ""
            self.subtitle_codes_selected = ""
        else:
            msg = ""
            self.selected_category_ids = [category["catid"] for category in selected_categories if category.get("catid") is not None]
            for category in selected_categories:
                msg += f"{category['name']}\n"
                self.selected_categories_string += category['name'] + "; "
            self.subtitle_categories_selected = _("Categories selected")
            if len(selected_categories) == 1:
                self.subtitle_categories_selected = _("Category: ") + selected_categories[0]['name']
            else:
                self.subtitle_categories_selected = f"{len(selected_categories)} " + _("Categories selected ")
            self.subtitle_codes_selected = ""
        self.code_selection_mode = "categories"
        self.transposed = False  # New selection is in the normal order
        self.selected_codes = []
        for category in selected_categories:
            codes = self.codes_of_category(category)
            for code_ in codes:
                if code_ not in self.selected_codes:
                    self.selected_codes.append(code_)

        Message(self.app, _("Categories selected"), msg).exec()

        self.code_names_list = []
        self.code_names_str = ""
        self.code_ids_str = ""
        for code_ in self.selected_codes:
            self.code_names_list.append(code_['name'])
            self.code_names_str += f"{code_['name']}|"
            self.code_ids_str += f",{code_['cid']}"
        self.code_ids_str = self.code_ids_str[1:]
        self.process_data()

    def codes_of_category(self, node):
        """ Get child codes of this category node.
        Only keep the category or code name.

        param: node : Dictionary of category

        return: selected_codes : List of Code Dictionaries
        """

        child_cat_names = []
        codes, categories = self.app.get_codes_categories()
        """ Create a list of this category (node) and all its category children.
        Maximum depth of 200. """
        selected_categories = [node]
        i = 0  # Ensure an exit from loop
        new_model_changed = True
        while categories != [] and new_model_changed and i < 200:
            new_model_changed = False
            append_list = []
            for sel_cat in selected_categories:
                for cat in categories:
                    if cat['supercatid'] == sel_cat['catid']:
                        append_list.append(cat)
                        child_cat_names.append({'name': cat['name'], 'catid': cat['catid']})
            for n in append_list:
                selected_categories.append(n)
                categories.remove(n)
                new_model_changed = True
            i += 1
        categories = selected_categories
        # Ignore codes that are not associated with these selected categories and sub-categories
        selected_codes = []
        for category in categories:
            for code in codes:
                if code['catid'] == category['catid']:
                    selected_codes.append(code)
        # Include descendant sub-codes (supercid) of the selected codes, cascading, so a
        # category selection also analyses the sub-codes nested under its codes. <- L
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

    def change_highlight_color(self):
        """ Button to change the highlight colour. for Reds, blues, greens. """

        self.color_choice += 1
        if self.color_choice > 2:
            self.color_choice = 0
        self.process_data()

    def process_data(self):
        """ Calculate the relations for selected codes for ALL coders.
        TODO only THIS coder.
        Text codings (code_text) and image-area codings (code_image, including
        areas on PDF pages) are both included. """

        self.ui.checkBox_hide_blanks.setChecked(False)
        set_splitter_sizes(self.ui.splitter, [500, 0])
        # Keep names/ids strings aligned with selected_codes order
        self._rebuild_selected_code_strings()
        self.result_relations = []
        self.calculate_relations(self.code_ids_str)
        self.calculate_image_relations(self.code_ids_str)

        # Create data matrices zeroed, codes are ordered alphabetically by name
        self.data_counts = []
        self.data_colors = []
        self.data_details = []
        for row in self.selected_codes:
            self.data_counts.append([0] * len(self.selected_codes))
            self.data_colors.append([""] * len(self.selected_codes))
            self.data_details.append(["."] * len(self.selected_codes))

        self.max_count = 0
        # Map by cid, code order changes after transpose or category selection
        cid_positions = {c['cid']: i for i, c in enumerate(self.selected_codes)}
        for r in self.result_relations:
            row_pos = cid_positions.get(r['cid0'])
            col_pos = cid_positions.get(r['cid1'])
            if row_pos is None or col_pos is None:
                continue
            self.data_counts[row_pos][col_pos] += 1
            if self.data_counts[row_pos][col_pos] > self.max_count:
                self.max_count = self.data_counts[row_pos][col_pos]
            '''print(r['cid0'], r['c0_name'], r['ctid0'], r['cid1'], r['c1_name'], r['ctid1'], r['fid'], r['file_name'],
                  r['owners'], r['c0_pos0'], r['c0_pos1'], r['c1_pos0'], r['c1_pos1'])'''
            res_list = [r['cid0'], r['c0_name'], r['ctid0'], r['cid1'], r['c1_name'], r['ctid1'], r['fid'],
                        r['file_name'], r['owners'], r['c0_pos0'], r['c0_pos1'], r['c1_pos0'], r['c1_pos1'],
                        r['text_before'], r['text_overlap'], r['text_after'], r['relation'],
                        r.get('kind', 'text'), r.get('image_merge')]
            if self.data_details[row_pos][col_pos] == ".":
                self.data_details[row_pos][col_pos] = [res_list]
            else:
                self.data_details[row_pos][col_pos].append(res_list)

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

    def export_to_graphml(self):
        """ Export co-occurrence data to GraphML format for network analysis in Gephi. """

        filename = "Code_cooccurrence.graphml"
        export_dir = ExportDirectoryPathDialog(self.app, filename)
        filepath = export_dir.filepath
        if filepath is None:
            return

        # Verificar qué filas O columnas (códigos) están visibles actualmente en la tabla
        # Check which rows OR columns (codes) are currently visible in the table
        visible_indices = [i for i in range(len(self.selected_codes)) if not self.ui.tableWidget.isRowHidden(i) or
                           not self.ui.tableWidget.isColumnHidden(i)]
        if not visible_indices:
            Message(self.app, _("No data"), _("No visible codes to export.")).exec()
            return

        # Start building the XML for GraphML to avoid dependency issues
        xml_content = '<?xml version="1.0" encoding="UTF-8"?>\n'
        xml_content += '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">\n'
        xml_content += '  <key id="label" for="node" attr.name="label" attr.type="string"/>\n'
        xml_content += '  <key id="weight" for="edge" attr.name="weight" attr.type="int"/>\n'
        xml_content += '  <graph id="G" edgedefault="undirected">\n'

        # 1. Add Nodes (Solo los visibles en filas o columnas)
        for i in visible_indices:
            code = self.selected_codes[i]
            # Escape invalid XML characters in labels
            name = html.escape(code['name'])
            xml_content += f'    <node id="n{code["cid"]}">\n'
            xml_content += f'      <data key="label">{name}</data>\n'
            xml_content += '    </node>\n'

        # 2. Add Edges (Solo entre nodos visibles)
        edge_id = 0
        # Upper triangle, both directions summed (add_edge overwrites weight)
        for i, row in enumerate(visible_indices):
            for col in visible_indices[i + 1:]:
                count = self.data_counts[row][col] + self.data_counts[col][row]
                if count > 0:
                    source_cid = self.selected_codes[row]['cid']
                    target_cid = self.selected_codes[col]['cid']
                    xml_content += f'    <edge id="e{edge_id}" source="n{source_cid}" target="n{target_cid}">\n'
                    xml_content += f'      <data key="weight">{count}</data>\n'
                    xml_content += '    </edge>\n'
                    edge_id += 1

        xml_content += '  </graph>\n'
        xml_content += '</graphml>\n'

        try:
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(xml_content)
            msg = _('Exported GraphML for Gephi: ') + filepath
            Message(self.app, _('Gephi Export'), msg, "information").exec()
            self.parent_textEdit.append(msg)
        except Exception as e:
            logger.error(f"Error exporting GraphML: {e}")
            Message(self.app, _("Error"), str(e), "warning").exec()

    def coocurrence_graph_menu(self, position):
        """ Format options for cluster graph.
            self.coocurrence_graph_format = {"size": 10}
        """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        i_10 = ""
        if self.coocurence_graph_format['size'] == 10:
            i_10 = "*"
        action_font_10 = QtGui.QAction(_("Label font size 10") + i_10)
        menu.addAction(action_font_10)
        i_8 = ""
        if self.coocurence_graph_format['size'] == 8:
            i_8 = "*"
        action_font_8 = QtGui.QAction(_("Label font size 8 ") + i_8)
        menu.addAction(action_font_8)
        action = menu.exec(self.ui.pushButton_export_coocurrence_graph.mapToGlobal(position))
        if action == action_font_8:
            self.coocurence_graph_format['size'] = 8
        if action == action_font_10:
            self.coocurence_graph_format['size'] = 10

    def view_graph(self):
        """ Exports a high-resolution image of the co-occurrence graph. """

        '''if not HAS_NETWORK_LIBS:
            Message(self.app, _("Missing Libraries"),
                    _("'networkx' and 'matplotlib' are required to export graphs.")).exec()
            return'''
        filename = "Cooccurrence_graph.png"
        export_dir = ExportDirectoryPathDialog(self.app, filename)
        filepath = export_dir.filepath
        if filepath is None:
            return
        visible_indices = [i for i in range(len(self.selected_codes)) if not self.ui.tableWidget.isRowHidden(i) or
                           not self.ui.tableWidget.isColumnHidden(i)]
        if not visible_indices:
            Message(self.app, _("No data"), _("There are no visible codes to plot.")).exec()
            return

        graph = nx.Graph()
        for i in visible_indices:
            graph.add_node(self.selected_codes[i]['name'])
        # Upper triangle, both directions summed (add_edge overwrites weight)
        for i, row in enumerate(visible_indices):
            for col in visible_indices[i + 1:]:
                count = self.data_counts[row][col] + self.data_counts[col][row]
                if count > 0:
                    graph.add_edge(self.selected_codes[row]['name'], self.selected_codes[col]['name'], weight=count)

        if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
            Message(self.app, _("No data"), _("There are no co-occurrences to plot.")).exec()
            return

        from .cjk_fonts import apply_cjk_font_fallback_to_texts, matplotlib_cjk_font_context
        with matplotlib_cjk_font_context():
            fig, ax = plt.subplots(figsize=(12, 10))
            title = _("Code Co-occurrence Graph") + "\n"
            title += self.subtitle_attributes_selected + " " + self.subtitle_files_selected + " "
            title += self.subtitle_codes_selected + " " + self.subtitle_categories_selected
            ax.set_title(title, fontsize=16, fontweight='bold')
            pos = nx.spring_layout(graph, k=0.8, iterations=50)
            weights = [graph[u][v]['weight'] for u, v in graph.edges()]
            max_weight = max(weights) if weights else 1
            normalized_weights = [(w / max_weight) * 4 + 1 for w in weights]
            edge_labels = {(u, v): d['weight'] for u, v, d in graph.edges(data=True)}

            nx.draw_networkx_nodes(graph, pos, ax=ax, node_size=800, node_color='#81BEF7', alpha=0.9, edgecolors='gray')
            nx.draw_networkx_edges(graph, pos, ax=ax, width=normalized_weights, edge_color='#A4A4A4', alpha=0.7)
            texts = nx.draw_networkx_labels(graph, pos, ax=ax, font_size=self.coocurence_graph_format['size'], font_family="sans-serif", font_weight='bold')
            apply_cjk_font_fallback_to_texts(texts)
            nx.draw_networkx_edge_labels(graph, pos, ax=ax, edge_labels=edge_labels, font_size=9, font_color='darkred')

            ax.margins(0.15)
            ax.axis('off')
            plt.tight_layout()
        
        try:
            plt.savefig(filepath, dpi=300, bbox_inches='tight')
            plt.close(fig)
            msg = _("Image successfully exported to:") + f"\n{filepath}"
            Message(self.app, _("Export Successful"), msg, "information").exec()
            self.parent_textEdit.append(msg)
        except Exception as e:
            logger.error(f"Error exporting graph: {e}")
            Message(self.app, _("Error"), str(e), "warning").exec()

    def cluster_graph_menu(self, position):
        """ Format options for cluster graph.
            self.cluster_graph_format = {"size": 10, "color": "nodes"}
        """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        i_nodes = ""
        if self.cluster_graph_format['color'] == "nodes":
            i_nodes = "*"
        action_nodes = QtGui.QAction(_("Coloured nodes") + i_nodes)
        menu.addAction(action_nodes)
        i_labels = ""
        if self.cluster_graph_format['color'] == "labels":
            i_labels = "*"
        action_labels = QtGui.QAction(_("Coloured labels") + i_labels)
        menu.addAction(action_labels)
        i_10 = ""
        if self.cluster_graph_format['size'] == 10:
            i_10 = "*"
        action_font_10 = QtGui.QAction(_("Label font size 10") + i_10)
        menu.addAction(action_font_10)
        i_8 = ""
        if self.cluster_graph_format['size'] == 8:
            i_8 = "*"
        action_font_8 = QtGui.QAction(_("Label font size 8 ") + i_8)
        menu.addAction(action_font_8)

        action = menu.exec(self.ui.pushButton_export_cluster_graph.mapToGlobal(position))
        if action == action_nodes:
            self.cluster_graph_format['color'] = "nodes"
        if action == action_labels:
            self.cluster_graph_format['color'] = "labels"
        if action == action_font_8:
            self.cluster_graph_format['size'] = 8
        if action == action_font_10:
            self.cluster_graph_format['size'] = 10

    def view_cluster_graph(self):
        """ Exporta una imagen del mapa de códigos agrupados por comunidades.
        Export an image of the code map grouped by communities.

        self.cluster_grapth-format contains font size and colour type (nodes or labels)

        The Louvain method for community detection is a greedy optimization method intended to extract
        non-overlapping communities from large networks. It groups the codes (nodes) that are more densely connected
        within a group than between other groups. These close connections are considered to be in the same group.
        Each group is given a unique colour.
        """

        '''if not HAS_NETWORK_LIBS:
            Message(self.app, _("Missing Libraries"),
                    _("'networkx' and 'matplotlib' are required for cluster analysis.")).exec()
            return'''
            
        filename = "Community_clusters_graph.png"
        export_dir = ExportDirectoryPathDialog(self.app, filename)
        filepath = export_dir.filepath
        if filepath is None:
            return

        visible_indices = [i for i in range(len(self.selected_codes)) if not self.ui.tableWidget.isRowHidden(i) or
                           not self.ui.tableWidget.isColumnHidden(i)]
        if not visible_indices:
            Message(self.app, _("No data"), _("There are no visible codes to plot.")).exec()
            return

        graph = nx.Graph()
        for i in visible_indices: graph.add_node(self.selected_codes[i]['name'])
        # Upper triangle, both directions summed (add_edge overwrites weight)
        for i, row in enumerate(visible_indices):
            for col in visible_indices[i + 1:]:
                count = self.data_counts[row][col] + self.data_counts[col][row]
                if count > 0:
                    source = self.selected_codes[row]['name']
                    target = self.selected_codes[col]['name']
                    graph.add_edge(source, target, weight=count)
                    graph[source][target]['distance'] = 1.0 / count
                    
        if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
            Message(self.app, _("No data"), _("There are no co-occurrences to plot.")).exec()
            return

        weights_list = [d['weight'] for u, v, d in graph.edges(data=True)]
        mean_w = sum(weights_list) / len(weights_list) if weights_list else 0
        
        graph_strong = nx.Graph()
        graph_strong.add_nodes_from(graph.nodes())
        for u, v, d in graph.edges(data=True):
            if d['weight'] >= mean_w: graph_strong.add_edge(u, v, weight=d['weight'])

        try:
            communities = list(louvain_communities(graph_strong, weight='weight'))
        except Exception as err:
            print(err)
            try:
                communities = list(greedy_modularity_communities(graph_strong, weight='weight'))
            except Exception as err:
                print(err)
                communities = [list(graph.nodes())]
            
        node_community = {}
        for comm_id, comm in enumerate(communities):
            for node in comm: node_community[node] = comm_id
        cmap = plt.get_cmap('tab20')
        node_colors = [cmap(node_community.get(node, 0) % 20) for node in graph.nodes()]
        from .cjk_fonts import apply_cjk_font_fallback_to_texts, matplotlib_cjk_font_context
        with matplotlib_cjk_font_context():
            fig, ax = plt.subplots(figsize=(12, 10))
            title = _("Community Clusters Graph") + "\n"
            title += self.subtitle_attributes_selected + " " + self.subtitle_files_selected + " "
            title += self.subtitle_codes_selected + " " + self.subtitle_categories_selected
            ax.set_title(title, fontsize=16, fontweight='bold')
            try:
                if nx.is_connected(graph): pos = nx.kamada_kawai_layout(graph, weight='distance')
                else: pos = nx.spring_layout(graph, k=1.2, weight='weight', iterations=80)
            except Exception as err:
                print(err)
                pos = nx.spring_layout(graph, k=1.2, weight='weight', iterations=80)
            weights = [graph[u][v]['weight'] for u, v in graph.edges()]
            max_weight = max(weights) if weights else 1
            normalized_weights = [(w / max_weight) * 4 + 1 for w in weights]
            edge_labels = {(u, v): d['weight'] for u, v, d in graph.edges(data=True)}
            if self.cluster_graph_format['color'] == "nodes":
                nx.draw_networkx_nodes(graph, pos, ax=ax, node_size=800, node_color=node_colors, alpha=0.9, edgecolors='gray')
            if self.cluster_graph_format['color'] == "labels":
                nx.draw_networkx_nodes(graph, pos, ax=ax, node_size=800, node_color='#FFFFFFFF', alpha=0.9,
                                       edgecolors=node_colors)
            nx.draw_networkx_edges(graph, pos, ax=ax, width=normalized_weights, edge_color='#A4A4A4', alpha=0.5)
            if self.cluster_graph_format['color'] == "nodes":
                nx.draw_networkx_edge_labels(graph, pos, ax=ax, edge_labels=edge_labels, font_size=9, font_color='darkred')
            # Labels same colour, nodes filled with colour
            texts = nx.draw_networkx_labels(graph, pos, ax=ax, font_size=self.cluster_graph_format['size'],
                                            font_family="sans-serif", font_weight='bold')
            apply_cjk_font_fallback_to_texts(texts)
            # Coloured labels matching their community
            if self.cluster_graph_format['color'] == "labels":
                for i, node in enumerate(graph.nodes()):
                    color = node_colors[i]
                    label = {node: node}
                    node_texts = nx.draw_networkx_labels(graph, pos, labels=label, ax=ax, font_color=color,
                                                         font_size=self.cluster_graph_format['size'],
                                                         font_family="sans-serif", font_weight='bold')
                    apply_cjk_font_fallback_to_texts(node_texts)

            ax.margins(0.15)
            ax.axis('off')
            plt.tight_layout()
        
        try:
            plt.savefig(filepath, dpi=300, bbox_inches='tight')
            plt.close(fig)
            msg = _("Cluster image successfully exported to:") + f"\n{filepath}"
            Message(self.app, _("Export Successful"), msg, "information").exec()
            self.parent_textEdit.append(msg)
        except Exception as e:
            logger.error(f"Error exporting clusters: {e}")
            Message(self.app, _("Error"), str(e), "warning").exec()

    def export_to_gephi(self):
        """ Exporta la red a formato GraphML para abrir nativamente en Gephi usando NetworkX.
        Export the network to GraphML format to open natively in Gephi using NetworkX.
        """

        '''if not HAS_NETWORK_LIBS:
            Message(self.app, _("Missing Library"), _("networkx is required to export to Gephi.")).exec()
            return'''
            
        filename = "Network_Coocurrence.graphml"
        export_dir = ExportDirectoryPathDialog(self.app, filename)
        filepath = export_dir.filepath
        if filepath is None:
            return
        visible_indices = [i for i in range(len(self.selected_codes)) if not self.ui.tableWidget.isRowHidden(i) or
                           not self.ui.tableWidget.isColumnHidden(i)]
        if not visible_indices:
            Message(self.app, _("No data"), _("There are no visible codes to export.")).exec()
            return

        graph = nx.Graph()
        for i in visible_indices:
            graph.add_node(self.selected_codes[i]['name'])
        # Upper triangle, both directions summed (add_edge overwrites weight)
        for i, row in enumerate(visible_indices):
            for col in visible_indices[i + 1:]:
                count = self.data_counts[row][col] + self.data_counts[col][row]
                if count > 0:
                    graph.add_edge(self.selected_codes[row]['name'], self.selected_codes[col]['name'], weight=count)

        if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
            Message(self.app, _("No data"), _("There are no co-occurrences to export.")).exec()
            return

        try:
            nx.write_graphml(graph, filepath)
            msg = _("File successfully exported as GraphML format for Gephi:") + f"\n{filepath}"
            Message(self.app, _("Export Successful"), msg, "information").exec()
            self.parent_textEdit.append(msg)
        except Exception as err:
            logger.error(f"Error exportando a Gephi: {err}")
            Message(self.app, _("Error"), str(err), "warning").exec()

    def export_to_excel(self):
        """ Export to Excel file. """

        filename = "Code_cooccurrence.xlsx"
        export_dir = ExportDirectoryPathDialog(self.app, filename)
        filepath = export_dir.filepath
        if filepath is None:
            return

        # Export matches the current view: same order, hidden rows/columns excluded
        n_codes = len(self.selected_codes)
        visible_rows = [i for i in range(n_codes) if not self.ui.tableWidget.isRowHidden(i)]
        visible_cols = [i for i in range(n_codes) if not self.ui.tableWidget.isColumnHidden(i)]
        if not visible_rows or not visible_cols:
            Message(self.app, _("No data"), _("No visible rows or columns to export.")).exec()
            return

        def wrapped_name(index):
            # Line separators every 50 chars, as in the table headers
            name = self.selected_codes[index]['name']
            return "\n".join(name[y - 50:y] for y in range(50, len(name) + 50, 50))

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Counts"
        wb.create_sheet("Details")
        ws2 = wb["Details"]
        for col in range(len(visible_cols) + 1):  # Header column plus visible columns
            ws.column_dimensions[get_column_letter(col + 1)].width = 20
            ws2.column_dimensions[get_column_letter(col + 1)].width = 20
        for x, col_index in enumerate(visible_cols):
            ws.cell(row=1, column=x + 2).value = wrapped_name(col_index)
            ws2.cell(row=1, column=x + 2).value = wrapped_name(col_index)
        for y, row_index in enumerate(visible_rows):
            ws.cell(row=y + 2, column=1).value = wrapped_name(row_index)
            ws2.cell(row=y + 2, column=1).value = wrapped_name(row_index)
        # Co-occurrence counts
        for y, row_index in enumerate(visible_rows):
            for x, col_index in enumerate(visible_cols):
                cell = ws.cell(row=y + 2, column=x + 2)
                cell.value = self.data_counts[row_index][col_index]
                if self.data_colors[row_index][col_index] != "":
                    cell.fill = PatternFill(start_color=self.data_colors[row_index][col_index][1:],
                                            end_color=self.data_colors[row_index][col_index][1:], fill_type="solid")
                # Details list
                if self.data_details[row_index][col_index] == ".":
                    continue
                details = ""
                for data in self.data_details[row_index][col_index]:
                    '''
                    0 - 5 [r['cid0'], r['c0_name'], r['ctid0'], r['cid1'], r['c1_name'], r['ctid1'], 
                    6 - 8 r['fid'], r['file_name'], r['owners'], 
                    9 - 12 r['c0_pos0'], r['c0_pos1'], r['c1_pos0'], r['c1_pos1'],
                    13 - 16 r['text_before'], r['text_overlap'], r['text_after'], r['relation']]
                    '''
                    details += _("Codes") + f": {data[1]} ({data[9]} - {data[10]})| {data[4]} ({data[11]} - {data[12]})\n"
                    details += _("Coders") + f": {data[8]}. (ctid0: {data[2]} | ctid1: {data[5]})\n"
                    details += _("File") + f": (fid {data[6]}): {data[7]}\n"
                    details += f"{data[13]}[[{data[14]}]]{data[15]}\n========\n"
                ws2.cell(row=y + 2, column=x + 2).value = details

        wb.save(filepath)
        msg = _('Co-occurrence exported: ') + filepath
        Message(self.app, _('Co-occurrence exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def show_or_hide_empty_rows_and_cols(self):
        """ Unchecked - show all rows and columns.
        Checked - hide rows and columns with no code co-occurrences. """

        if self.ui.checkBox_hide_blanks.isChecked():
            for row, row_data in enumerate(self.data_counts):
                if sum(row_data) == 0:
                    self.ui.tableWidget.hideRow(row)

            for col in range(len(self.data_counts)):
                col_sum = 0
                for row, row_data in enumerate(self.data_counts):
                    col_sum += row_data[col]
                if col_sum == 0:
                    self.ui.tableWidget.hideColumn(col)

        if not self.ui.checkBox_hide_blanks.isChecked():
            for row, row_data in enumerate(self.data_counts):
                self.ui.tableWidget.showRow(row)
                self.ui.tableWidget.showColumn(row)

    def cell_selected(self):
        """ When the table widget memo cell is selected display the memo.
        Update memo text, or delete memo by clearing text.
        If a new memo, also show in table widget by displaying MEMO in the memo column.
        """

        row = self.ui.tableWidget.currentRow()
        col = self.ui.tableWidget.currentColumn()
        text = self.ui.tableWidget.item(row, col).text()
        if text == "":
            return
        self.ui.textEdit.clear()
        data_list = self.data_details[row][col]
        '''
        0 - 5 [r['cid0'], r['c0_name'], r['ctid0'], r['cid1'], r['c1_name'], r['ctid1'], 
        6 - 8 r['fid'], r['file_name'], r['owners'], 
        9 - 12 r['c0_pos0'], r['c0_pos1'], r['c1_pos0'], r['c1_pos1'],
        13 - 16 r['text_before'], r['text_overlap'], r['text_after'], r['relation']
        '''
        # Colours for overlapping and non-overlapping text
        color_yellow = "#F4FA58"  # Coder0 - first and usually lowest pos0
        brush_yellow = QtGui.QBrush(QtGui.QColor(color_yellow))
        color_blue = "#81BEF7"  # Coder1 - second and usually highest pos1
        brush_blue = QtGui.QBrush(QtGui.QColor(color_blue))
        color_green = "#81F781"  # Overlap color
        brush_green = QtGui.QBrush(QtGui.QColor(color_green))

        for data in data_list:
            msg = f"Codes: {data[1]} ({data[9]} - {data[10]})| {data[4]} ({data[11]} - {data[12]})\n"
            msg += f"Coders: {data[8]}. (ctid0: {data[2]} | ctid1: {data[5]})\n"
            msg += f"File (fid {data[6]}): {data[7]}\n"
            # msg += f"\nrelation: {data[16]}\n"  # testing
            self.ui.textEdit.append(msg)

            # Coded text highlights - yellow code 0, green overlap, blue code 1
            # +1 skips the newline that append() inserts, so each span is exact
            # and an empty text_before no longer paints the previous line end
            # Qt positions count UTF-16 units, emojis take two
            start_pos_yellow = self.ui.textEdit.document().characterCount()
            end_pos_yellow = start_pos_yellow + self._qt_text_length(data[13])
            start_pos_green = end_pos_yellow
            end_pos_green = start_pos_green + self._qt_text_length(data[14])
            start_pos_blue = end_pos_green
            end_pos_blue = start_pos_blue + self._qt_text_length(data[15])

            msg = f"{data[13]}{data[14]}{data[15]}"
            self.ui.textEdit.append(msg)

            cursor = self.ui.textEdit.textCursor()
            fmt_before = QtGui.QTextCharFormat()
            cursor.setPosition(start_pos_yellow, QtGui.QTextCursor.MoveMode.MoveAnchor)
            cursor.setPosition(end_pos_yellow, QtGui.QTextCursor.MoveMode.KeepAnchor)
            fmt_before.setBackground(brush_yellow)
            cursor.mergeCharFormat(fmt_before)

            fmt_overlap = QtGui.QTextCharFormat()
            cursor.setPosition(start_pos_green, QtGui.QTextCursor.MoveMode.MoveAnchor)
            cursor.setPosition(end_pos_green, QtGui.QTextCursor.MoveMode.KeepAnchor)
            fmt_overlap.setBackground(brush_green)
            cursor.mergeCharFormat(fmt_overlap)

            # may need yellow or blue
            fmt_after = QtGui.QTextCharFormat()
            cursor.setPosition(start_pos_blue, QtGui.QTextCursor.MoveMode.MoveAnchor)
            cursor.setPosition(end_pos_blue, QtGui.QTextCursor.MoveMode.KeepAnchor)
            fmt_after.setBackground(brush_blue)
            if data[16] == "I":  # A code is Included inside another code
                fmt_after.setBackground(brush_yellow)
            cursor.mergeCharFormat(fmt_after)
            msg = "========"
            self.ui.textEdit.append(msg)

        set_splitter_sizes(self.ui.splitter, [300, 200])

    @staticmethod
    def _qt_text_length(text):
        """ Length of text as counted by Qt text cursors (UTF-16 units). """

        return len(text.encode('utf-16-le')) // 2

    def table_menu(self, position):
        """ Context menu for creating a new code by merging existing codes,
        exporting to Gephi, viewing graph, and cluster analysis.
        """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet("QMenu {font-size:" + str(self.app.settings['fontsize']) + "pt} ")
        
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
            
        if action_merge and action == action_merge:
            new_code_name = self.ui.tableWidget.horizontalHeaderItem(col).text() + " | "
            new_code_name += self.ui.tableWidget.verticalHeaderItem(row).text()
            new_code_name = new_code_name.replace("\n", "")
            codes, _categories = self.app.get_codes_categories()
            ui = DialogNewCode(self.app, codes, "#DDE600", block_existing=True, initial_name=new_code_name,
                               initial_memo=_("Merged: ") + new_code_name, parent=self)
            if ui.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
            result = ui.get_result()
            new_code_name = result['name']
            memo = _("Merged: ") + new_code_name  # Memo of each merged coding
            # Insert new code name
            cur = self.app.conn.cursor()
            now_date = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
            cur.execute("insert into code_name (name,memo,owner,date,catid,color) values(?,?,?,?,?,?)",
                        (new_code_name, result['memo'], self.app.settings['codername'], now_date, None,
                         result['color']))
            self.app.conn.commit()
            self.app.delete_backup = False
            cur.execute("select last_insert_rowid()")
            new_code_cid = cur.fetchone()[0]
            self.parent_textEdit.append(_("New code: ") + new_code_name)

            # Create new coded segments
            data_list = self.data_details[row][col]
            ''' data item list object:
            0 - 5 cid0, name, ctid0, cid1, c1_name, ctid1, 
            6 - 8 fid, file_name, owners, 
            9 - 12 c0_pos0, c0_pos1, c1_pos0, c1_pos1,
            13 - 16 text_before, text_overlap, text_after, relation
            '''
            for item in data_list:
                # Image-area relations: the merged coding is the UNION rectangle
                # stored in code_image.
                if len(item) > 17 and item[17] == 'image':
                    fid_, page_, ux, uy, uw, uh = item[18]
                    try:
                        cur.execute("insert into code_image (id,x1,y1,width,height,cid,memo,"
                                    "date,owner,important,pdf_page) values(?,?,?,?,?,?,?,?,?,?,?)",
                                    (fid_, ux, uy, uw, uh, new_code_cid, memo, now_date,
                                     self.app.settings['codername'], None, page_))
                        self.app.conn.commit()
                    except sqlite3.IntegrityError:
                        self.app.conn.rollback()  # Duplicate union area
                    except Exception as e_:
                        logger.debug(e_)
                    continue
                pos0 = min(item[9], item[11])
                pos1 = max(item[10], item[12])
                # Note substr() function started at 1, not 0, so + 1
                cur.execute("select substr(fulltext,?,?) from source where id=?", [pos0 + 1, pos1 - pos0, item[6]])
                seltext = cur.fetchone()[0]

                # Create item details to put into code_text
                try:
                    cur.execute("insert into code_text (cid,fid,seltext,pos0,pos1,owner,\
                                memo,date, important) values(?,?,?,?,?,?,?,?,?)", (new_code_cid, item[6],
                                                                                   seltext, pos0, pos1,
                                                                                   self.app.settings['codername'],
                                                                                   memo, now_date, None))
                    self.app.conn.commit()
                except Exception as e_:
                    print(e_)
                    logger.debug(e_)
            # Refresh this table and notify other dialogs of the new code/codings
            self.app.project_events.emit_table_changes(["code_name", "code_text", "code_image"], source=self)
            self._refresh_selected_codes_from_project()
            self.process_data()

    def transpose_data(self):
        """ Reverse code name order for headings and table """

        self.transposed = not self.transposed
        self.ui.checkBox_hide_blanks.setChecked(False)  # fill_table resets row visibility
        # Reverse, do not re-sort: current order may not be alphabetical
        self.selected_codes.reverse()
        self._rebuild_selected_code_strings()
        for r in self.data_details:
            r.reverse()
        self.data_details.reverse()
        for r in self.data_counts:
            r.reverse()
        self.data_counts.reverse()
        for r in self.data_colors:
            r.reverse()
        self.data_colors.reverse()
        self.fill_table()

    def fill_table(self):
        """ Fill table using code names alphabetically (case insensitive), using self.data """

        # Setup
        rows = self.ui.tableWidget.rowCount()
        for r in range(0, rows):
            self.ui.tableWidget.removeRow(0)
        cols = self.ui.tableWidget.columnCount()
        for c in range(0, cols):
            self.ui.tableWidget.removeColumn(0)
        header_labels = []

        for code_ in self.selected_codes: 
            name_split_50 = [code_['name'][y - 50:y] for y in range(50, len(code_['name']) + 50, 50)]
            header_labels.append("\n".join(name_split_50))
        self.ui.tableWidget.setColumnCount(len(header_labels))
        self.ui.tableWidget.setHorizontalHeaderLabels(header_labels)
        self.ui.tableWidget.setRowCount(len(header_labels))
        self.ui.tableWidget.setVerticalHeaderLabels(header_labels)
        # Tooltip with the full code name on each header using header items
        for i, code_ in enumerate(self.selected_codes):
            h_item = self.ui.tableWidget.horizontalHeaderItem(i)
            if h_item is not None:
                h_item.setToolTip(code_['name'])
            v_item = self.ui.tableWidget.verticalHeaderItem(i)
            if v_item is not None:
                v_item.setToolTip(code_['name'])
        
        for row, row_data in enumerate(self.data_counts):
            for col, cell_data in enumerate(row_data):
                item = QtWidgets.QTableWidgetItem()
                if self.data_colors[row][col] != "":
                    item.setBackground(QtGui.QBrush(QtGui.QColor(self.data_colors[row][col])))
                    item.setForeground(QtGui.QBrush(QtGui.QColor("#000000")))
                if cell_data > 0:
                    item.setData(QtCore.Qt.ItemDataRole.DisplayRole, cell_data)
                    msg = _("Left click: Show coded text.\nRight click: merge codes.")
                    item.setToolTip(msg)
                item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
                self.ui.tableWidget.setItem(row, col, item)
        # self.ui.tableWidget.resizeColumnsToContents()  # Doesnt look great
        self.ui.tableWidget.resizeRowsToContents()

    def calculate_relations(self, code_ids_str:str):
        """ Calculate the relations for selected codes for all coders.
        For codings in code_text only.
        id1, id2, overlapindex, unionindex, distance, whichmin, whichmax, fid
        relation is 1 character: Inclusion, Overlap, Exact, (Proximity - not used)
        owners is a combination of: owner of ctid0 pipe owner of ctid1

        Args:
            code_ids_str (String): comma separated code ids
        """

        selected_relations = ['E', 'I', 'O']
        if self.file_ids_names is None:
            self.file_ids_names = self.app.get_text_filenames()

        # Get codings for each selected text file
        cur = self.app.conn.cursor()
        for fid in self.file_ids_names:
            sql = "select fid, code_text.cid, pos0, pos1, name, ctid,seltext, ifnull(code_text.memo,''), " \
                  "code_text.owner from code_text " \
                  "join code_name on code_name.cid=code_text.cid where fid=? " \
                  "and code_text.cid in (" + code_ids_str + ") order by code_text.cid"
            cur.execute(sql, [fid['id']])
            coded = cur.fetchall()  # SQL already filters by fid

            # Look at each code again other codes, when done remove from list of codes
            cid = 1
            pos0 = 2
            pos1 = 3
            name = 4
            ctid = 5
            seltext = 6
            coded_memo = 7
            owner = 8
            while len(coded) > 0:
                c0 = coded.pop()
                for c1 in coded:
                    if c0[cid] != c1[cid]:
                        relation = self.relation(c0, c1)
                        # Add extra details for output
                        relation['c0_name'] = c0[name]
                        relation['c1_name'] = c1[name]
                        relation['fid'] = fid['id']
                        relation['file_name'] = fid['name']
                        relation['c0_pos0'] = c0[pos0]
                        relation['c0_pos1'] = c0[pos1]
                        relation['c1_pos0'] = c1[pos0]
                        relation['c1_pos1'] = c1[pos1]
                        relation['owners'] = f"{c0[owner]}|{c1[owner]}"
                        relation['ctid0'] = c0[ctid]
                        relation['ctid0_text'] = c0[seltext]
                        relation['ctid1'] = c1[ctid]
                        relation['ctid1_text'] = c1[seltext]
                        relation['coded_memo0'] = c0[coded_memo]
                        relation['coded_memo1'] = c1[coded_memo]
                        # Append relation based on comboBox selection
                        if relation['relation'] in selected_relations:
                            self.result_relations.append(relation)

    def calculate_image_relations(self, code_ids_str: str):
        """
        Image-area co-occurrences: two coded areas of DIFFERENT codes co-occur when
        their rectangles intersect on the same file (and, for PDF sources, on the
        same page). Relation mirrors the text logic by geometry:
        E exact same rectangle, I one rectangle inside the other, O partial overlap.
        Args:
            code_ids_str (String): comma separated code ids
        """

        selected_relations = ['E', 'I', 'O']
        # Apply the file selection to image codings too
        files_sql = ""
        if self.selected_file_ids is not None:
            files_sql = "and code_image.id in (" + ",".join(str(id_) for id_ in self.selected_file_ids) + ") "
        cur = self.app.conn.cursor()
        sql = "select code_image.id, code_image.cid, x1, y1, width, height, imid, " \
              "ifnull(code_image.memo,''), code_image.owner, ifnull(pdf_page,0), " \
              "code_name.name, source.name from code_image " \
              "join code_name on code_name.cid=code_image.cid " \
              "join source on source.id=code_image.id " \
              "where code_image.cid in (" + code_ids_str + ") " + files_sql + \
              "order by code_image.id, pdf_page, code_image.cid"
        cur.execute(sql)
        groups = {}
        for row in cur.fetchall():
            groups.setdefault((row[0], row[9]), []).append(row)
        fid_i, cid_i, x1_i, y1_i, w_i, h_i, imid_i, memo_i, owner_i, page_i, name_i, fname_i = range(12)
        for (fid, page), coded in groups.items():
            file_name = coded[0][fname_i]
            is_pdf = coded[0][fname_i].lower().endswith(".pdf")
            coded = list(coded)
            while len(coded) > 0:
                c0 = coded.pop()
                for c1 in coded:
                    if c0[cid_i] == c1[cid_i]:
                        continue
                    rel = self._image_relation(c0, c1)
                    if rel is None or rel['relation'] not in selected_relations:
                        continue
                    overlap_pct = rel.pop('_overlap_pct')
                    union = rel.pop('_union')
                    desc = _("Image areas overlap") + f": {overlap_pct}% " + _("of the smaller area")
                    if is_pdf:
                        desc += f", {_('page')} {page + 1}"
                    rel['c0_name'] = c0[name_i]
                    rel['c1_name'] = c1[name_i]
                    rel['fid'] = fid
                    rel['file_name'] = file_name
                    rel['c0_pos0'] = f"{int(c0[x1_i])},{int(c0[y1_i])}"
                    rel['c0_pos1'] = f"{int(c0[x1_i] + c0[w_i])},{int(c0[y1_i] + c0[h_i])}"
                    rel['c1_pos0'] = f"{int(c1[x1_i])},{int(c1[y1_i])}"
                    rel['c1_pos1'] = f"{int(c1[x1_i] + c1[w_i])},{int(c1[y1_i] + c1[h_i])}"
                    rel['owners'] = f"{c0[owner_i]}|{c1[owner_i]}"
                    rel['ctid0'] = f"imid {c0[imid_i]}"
                    rel['ctid0_text'] = ""
                    rel['ctid1'] = f"imid {c1[imid_i]}"
                    rel['ctid1_text'] = ""
                    rel['coded_memo0'] = c0[memo_i]
                    rel['coded_memo1'] = c1[memo_i]
                    rel['text_before'] = ""
                    rel['text_overlap'] = f"[{desc}]"
                    rel['text_after'] = ""
                    rel['kind'] = 'image'
                    # Data needed if the user merges these codes: the UNION area.
                    rel['image_merge'] = (fid, page if is_pdf else None,
                                          union[0], union[1], union[2], union[3])
                    self.result_relations.append(rel)

    @staticmethod
    def _image_relation(c0, c1):
        """
        Geometric relation of two coded areas (rows of calculate_image_relations).
        Returns a dict with cid0, cid1, relation E/I/O, _overlap_pct (of the smaller
        area) and _union rect (x, y, width, height), or None when they do not touch.
        """

        ax0, ay0 = float(c0[2]), float(c0[3])
        ax1, ay1 = ax0 + float(c0[4]), ay0 + float(c0[5])
        bx0, by0 = float(c1[2]), float(c1[3])
        bx1, by1 = bx0 + float(c1[4]), by0 + float(c1[5])
        inter_w = min(ax1, bx1) - max(ax0, bx0)
        inter_h = min(ay1, by1) - max(ay0, by0)
        if inter_w <= 0 or inter_h <= 0:
            return None
        tol = 0.5
        same = (abs(ax0 - bx0) < tol and abs(ay0 - by0) < tol and
                abs(ax1 - bx1) < tol and abs(ay1 - by1) < tol)
        a_in_b = ax0 >= bx0 - tol and ay0 >= by0 - tol and ax1 <= bx1 + tol and ay1 <= by1 + tol
        b_in_a = bx0 >= ax0 - tol and by0 >= ay0 - tol and bx1 <= ax1 + tol and by1 <= ay1 + tol
        if same:
            relation = "E"
        elif a_in_b or b_in_a:
            relation = "I"
        else:
            relation = "O"
        inter_area = inter_w * inter_h
        smaller = min((ax1 - ax0) * (ay1 - ay0), (bx1 - bx0) * (by1 - by0))
        pct = int(round(100 * inter_area / smaller)) if smaller > 0 else 0
        union = (min(ax0, bx0), min(ay0, by0),
                 max(ax1, bx1) - min(ax0, bx0), max(ay1, by1) - min(ay0, by0))
        return {"cid0": c0[1], "cid1": c1[1], "relation": relation,
                "_overlap_pct": pct, "_union": union}

    def relation(self, c0:list[int], c1:list[int]):
        """ Relation function as in RQDA

        whichmin is the code with the lowest pos0, or None if equal
        whichmax is the code with the highest pos1 or None if equal
        operlapindex is the combined lowest to the highest positions. Only used for E, O, P
        unionindex is the lowest and highest positions of the union of overlap. Only used for E, O
        Called by:
            calculate_relations_for_coder_and_selected_codes
        Args:
            c0 : List
            c1 : List
        Returns:
        id1, id2, overlapindex, unionindex, distance, whichmin, min, whichmax, max, fid
        relation is 1 character: Inclusion, Overlap, Exact, Proximity
        actual text as before, overlap, after
        """

        # fid = 0
        cid = 1
        pos0 = 2
        pos1 = 3
        result = {"cid0": c0[cid], "cid1": c1[cid], "relation": "", "whichmin": None, "min": 0,
                  "whichmax": None, "max": 0, "overlapindex": None, "unionindex": None, "distance": None,
                  "text_before": "", "text_overlap": "", "text_after": ""}

        cur = self.app.conn.cursor()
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
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c0[pos0] + 1, c0[pos1] - c0[pos0], c0[0]])
            txt = cur.fetchone()
            if txt is not None:
                result['text_overlap'] = txt[0]
                result['text_before'] = ""
                result['text_after'] = ""
                result['distance'] = 0
            return result

        # Check for Proximity
        # <= so touching segments (0 shared chars) are not counted as Overlap
        if c0[pos1] <= c1[pos0]:
            result['relation'] = "P"
            result['distance'] = c1[pos0] - c0[pos1]
            result['text_overlap'] = ""
            result['text_before'] = ""
            result['text_after'] = ""
            return result
        if c0[pos0] >= c1[pos1]:  # >= as above
            result['relation'] = "P"
            result['distance'] = c0[pos0] - c1[pos1]
            result['text_overlap'] = ""
            result['text_before'] = ""
            result['text_after'] = ""
            return result

        # Check for Inclusion
        # Exact has been resolved above
        # c0 inside c1
        if c0[pos0] >= c1[pos0] and c0[pos1] <= c1[pos1]:
            result['relation'] = "I"
            result['overlapindex'] = [c0[pos0], c0[pos1]]
            result['unionindex'] = [c0[pos0], c0[pos1]]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c0[pos0] + 1, c0[pos1] - c0[pos0], c0[0]])
            txt = cur.fetchone()
            if txt is not None:
                result['text_overlap'] = txt[0]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c1[pos0] + 1, c0[pos0] - c1[pos0], c0[0]])
            txt_before = cur.fetchone()
            if txt_before is not None:
                result['text_before'] = txt_before[0]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c0[pos1] + 1, c1[pos1] - c0[pos1], c0[0]])
            txt_after = cur.fetchone()
            if txt_after is not None:
                result['text_after'] = txt_after[0]
            result['distance'] = 0
            return result

        # c1 inside c0
        if c1[pos0] >= c0[pos0] and c1[pos1] <= c0[pos1]:
            result['relation'] = "I"
            result['overlapindex'] = [c1[pos0], c1[pos1]]
            result['unionindex'] = [c1[pos0], c1[pos1]]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c1[pos0] + 1, c1[pos1] - c1[pos0], c0[0]])
            txt = cur.fetchone()
            if txt is not None:
                result['text_overlap'] = txt[0]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c0[pos0] + 1, c1[pos0] - c0[pos0], c0[0]])
            txt_before = cur.fetchone()
            if txt_before is not None:
                result['text_before'] = txt_before[0]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c1[pos1] + 1, c0[pos1] - c1[pos1], c0[0]])
            txt_after = cur.fetchone()
            if txt_after is not None:
                result['text_after'] = txt_after[0]
            result['distance'] = 0
            return result

        # Check for Overlap
        # Should be all that is remaining
        # c0 overlaps on the right side, left side is not overlapping
        if c0[pos0] < c1[pos0] and c0[pos1] < c1[pos1]:
            '''print("c0 overlaps on the right side, left side is not overlapping")
            print("c0", c0)
            print("C1", c1)'''
            result['relation'] = "O"
            # Reorder lowest to highest
            result['overlapindex'] = sorted([c0[pos0], c1[pos1]])
            result['unionindex'] = sorted([c0[pos1], c1[pos0]])
            overlap_length = result['unionindex'][1] - result['unionindex'][0]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c1[pos0] + 1, overlap_length, c0[0]])
            txt = cur.fetchone()
            if txt is not None:
                result['text_overlap'] = txt[0]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c0[pos0] + 1, c1[pos0] - c0[pos0], c0[0]])
            txt_before = cur.fetchone()
            if txt_before is not None:
                result['text_before'] = txt_before[0]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c0[pos1] + 1, c1[pos1] - c0[pos1], c0[0]])
            txt_after = cur.fetchone()
            if txt_after is not None:
                result['text_after'] = txt_after[0]
            result['distance'] = 0
            return result

        # c1 overlaps on the right side, left side is not overlapping
        if c1[pos0] < c0[pos0] and c1[pos1] < c0[pos1]:
            result['relation'] = "O"
            result['overlapindex'] = sorted([c1[pos0], c0[pos1]])
            result['unionindex'] = sorted([c1[pos1], c0[pos0]])
            overlap_length = result['unionindex'][1] - result['unionindex'][0]
            '''print("TODO c1 overlaps on the right, the left side is not overlapping")
            print("C0", c0)
            print("C1", c1)'''
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c0[pos0] + 1, overlap_length, c0[0]])
            txt = cur.fetchone()
            if txt is not None:
                result['text_overlap'] = txt[0]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c1[pos0] + 1, c0[pos0] - c1[pos0], c0[0]])
            txt_before = cur.fetchone()
            if txt_before is not None:
                result['text_before'] = txt_before[0]
            cur.execute("select substr(fulltext,?,?) from source where source.id=?",
                        [c1[pos1] + 1, c0[pos1] - c1[pos1], c0[0]])
            txt_after = cur.fetchone()
            if txt_after is not None:
                result['text_after'] = txt_after[0]
            result['distance'] = 0
            return result
