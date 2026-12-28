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

from copy import deepcopy
import logging
import openpyxl
from PyQt6 import QtGui, QtWidgets, QtCore
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/

from .code_in_all_files import DialogCodeInAllFiles
from .color_selector import TextColor
from .GUI.ui_report_codes_by_segments import Ui_DialogSegmentCodings
from .helpers import Message, init_persistent_tree_header, restore_persistent_tree_widths, select_file_to_save
from .report_attributes import DialogSelectAttributeParameters
from .ribbon_bar import RibbonBar

logger = logging.getLogger(__name__)


class DialogCodesBySegments(QtWidgets.QDialog):
    """ Get reports on coded text/images/audio/video using a range of variables:
        Files, Cases, Coders, text limiters, Attribute limiters.
        Export reports as plain text, ODT, html, xlsx or csv.

        Text context of a coded text portion is shown in the third splitter panel in a text edit.
        Case matrix is also shown in a qtablewidget in the third splitter pane.
        If a case matrix is displayed, the text-in-context method overrides it and replaces the matrix with the
        text in context.
    """

    def __init__(self, app, parent_textedit):
        super(DialogCodesBySegments, self).__init__()
        self.app = app
        self.parent_textEdit = parent_textedit
        self.code_names, self.categories = [], []
        self.coders = [""]
        self.get_codes_categories_coders()
        self.ui = Ui_DialogSegmentCodings()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        self.ui.splitter.setSizes([200, 500])
        font = f"font: {self.app.settings['fontsize']}pt "
        font += f'"{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        treefont = f'font: {self.app.settings["treefontsize"]}pt '
        treefont += f'"{self.app.settings["font"]}";'
        self.ui.treeWidget.setStyleSheet(treefont)
        self.ui.listWidget_files.setStyleSheet(treefont)
        self.ui.listWidget_files.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.ui.listWidget_cases.setStyleSheet(treefont)
        self.ui.listWidget_cases.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.ui.treeWidget.setSelectionMode(QtWidgets.QTreeWidget.SelectionMode.ExtendedSelection)
        self.ui.comboBox_coders.insertItems(0, self.coders)
        self.ui.pushButton_run_report.clicked.connect(self.search)
        self.ui.lineEdit.returnPressed.connect(self.search)
        self.ui.pushButton_run_report.setIcon(qta.icon('mdi6.play', options=[{'scale_factor': 2}]))
        self.ui.pushButton_export_xlsx.setIcon(qta.icon('mdi6.export', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_export_xlsx.clicked.connect(self.export_xlsx_file)
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_attributes.pressed.connect(self.get_files_from_attributes)
        self.ui.label_coder.setPixmap(qta.icon('mdi6.account').pixmap(26, 28))
        self.ui.label_text_limiter.setPixmap(qta.icon('mdi6.text-box-minus-outline').pixmap(26, 28))
        self.ribbon = RibbonBar(self.ui.groupBox)
        self.files, self.cases = [], []
        self.get_files_and_cases()
        self.ui.listWidget_files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.listWidget_files.customContextMenuRequested.connect(self.listwidget_files_menu)
        self.ui.listWidget_cases.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.listWidget_cases.customContextMenuRequested.connect(self.listwidget_cases_menu)
        self.ui.treeWidget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.treeWidget.customContextMenuRequested.connect(self.tree_menu)
        init_persistent_tree_header(self.ui.treeWidget, self.app, 'dialogreportcodesbysegments_tree_widths')
        # Tree variables
        self.contains_long_names = False
        self.truncated_code_names = True
        self.fill_tree()
        # These signals after the tree is filled the first time
        self.ui.treeWidget.itemCollapsed.connect(self.get_collapsed)
        self.ui.treeWidget.itemExpanded.connect(self.get_collapsed)

        # Variables for search restrictions
        self.file_ids_string = ""
        self.case_ids_string = ""
        self.code_ids_string = ""

        self.code_columns = []
        self.results = []
        self.attributes = []
        self.attribute_file_names = set()  # Files selected by the attributes
        self.segment_rows = []
        self.horizontal_labels = []
        self.xlsx_results = []  # For export
        self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def get_files_and_cases(self, file_sort="name asc"):
        """ Get text files with additional details and fill files list widget.
        Get cases and fill case list widget
        Called from : init, manage_files.delete manage_files.delete_button_multiple_files
        """

        self.ui.listWidget_files.clear()
        self.files = self.app.get_text_filenames()
        # Sorting the file list
        if file_sort == "name asc":
            self.files = sorted(self.files, key=lambda x: x['name'])
        if file_sort == "name desc":
            self.files = sorted(self.files, key=lambda x: x['name'], reverse=True)
        if file_sort == "date asc":
            self.files = sorted(self.files, key=lambda x: x['date'])
        if file_sort == "date desc":
            self.files = sorted(self.files, key=lambda x: x['date'], reverse=True)
        item = QtWidgets.QListWidgetItem("")
        item.setToolTip(_("No file selection"))
        self.ui.listWidget_files.addItem(item)

        for file_ in self.files:
            item = QtWidgets.QListWidgetItem(file_['name'])
            tt = f"{file_['date'].split()[0]}\n"
            if file_['memo'] != "":
                tt = _("\nMEMO: ") + file_['memo']
            item.setToolTip(tt)
            self.ui.listWidget_files.addItem(item)

        self.ui.listWidget_cases.clear()
        self.cases = self.app.get_casenames()
        item = QtWidgets.QListWidgetItem("")
        item.setToolTip(_("No case selection"))
        self.ui.listWidget_cases.addItem(item)
        for c in self.cases:
            tt = ""
            item = QtWidgets.QListWidgetItem(c['name'])
            if c['memo'] != "":
                tt = _("MEMO: ") + c['memo']
            item.setToolTip(tt)
            self.ui.listWidget_cases.addItem(item)
        if not self.cases:
            self.ui.listWidget_cases.setHidden(True)

    def get_codes_categories_coders(self):
        """ Called from init, delete category. Load codes, categories, and coders. """

        self.code_names, self.categories = self.app.get_codes_categories()
        cur = self.app.conn.cursor()
        self.coders = []
        cur.execute("select distinct owner from code_text")
        result = cur.fetchall()
        self.coders = [""]
        for row in result:
            self.coders.append(row[0])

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
        watched_tables = {"code_cat", "code_name", "code_text", "code_av", "code_image"}
        if watched_tables.isdisjoint(tables):
            return

        current_coder = self.ui.comboBox_coders.currentText()
        self.get_codes_categories_coders()
        self.ui.comboBox_coders.blockSignals(True)
        self.ui.comboBox_coders.clear()
        self.ui.comboBox_coders.insertItems(0, self.coders)
        index = self.ui.comboBox_coders.findText(current_coder)
        if index >= 0:
            self.ui.comboBox_coders.setCurrentIndex(index)
        self.ui.comboBox_coders.blockSignals(False)
        self.fill_tree()

    def get_selected_files_and_cases(self):
        """ Fill file_ids and case_ids Strings used in the search.
        Clear attribute selection.
         Called by: search """

        selected_files = []
        self.file_ids_string = ""
        for item in self.ui.listWidget_files.selectedItems():
            selected_files.append(item.text())
            for f in self.files:
                if f['name'] == item.text():
                    self.file_ids_string += f",{f['id']}"
        if len(self.file_ids_string) > 0:
            self.file_ids_string = self.file_ids_string[1:]
        selected_cases = []
        self.case_ids_string = ""
        for item in self.ui.listWidget_cases.selectedItems():
            selected_cases.append(item.text())
            for c in self.cases:
                if c['name'] == item.text():
                    self.case_ids_string += f",{c['id']}"
        if len(self.case_ids_string) > 0:
            self.case_ids_string = self.case_ids_string[1:]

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
            if self.attributes:
                self._remove_attribute_selection()
            return
        if not ui.result_file_ids:
            Message(self.app, _("Nothing found") + " " * 20, _("No matching files found")).exec()
            return
        # Limit to text files
        file_names = self._set_files_from_attributes(ui)
        msg = ui.tooltip_msg
        for file_name in file_names[:20]:
            msg += f"\n{file_name}"
        if len(file_names) > 20:
            msg += "\n" + _("and more. Total files:") + f" {len(file_names)}"
        Message(self.app, _("Files selected by attributes"), msg).exec()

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
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable-box', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_attributes.setToolTip(ui.tooltip_msg)
        return file_names

    def _remove_attribute_selection(self):
        """ Without attributes, the files they selected are no longer selected. """

        if self._get_selected_file_names() == self.attribute_file_names:
            self._select_files_by_name(set())
        self.attributes = []
        self.attribute_file_names = set()
        self.ui.pushButton_file_attributes.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_file_attributes.setToolTip(_("Attributes"))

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

    def listwidget_files_menu(self, position):
        """ Context menu for file selection and sorting. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}}")
        action_all_files = menu.addAction(_("Select all files"))
        action_files_like = menu.addAction(_("Select files like"))
        action_files_none = menu.addAction(_("Select none"))
        action_sort_name_asc = menu.addAction(_("Sort by name ascending"))
        action_sort_name_desc = menu.addAction(_("Sort by name descending"))
        action_sort_date_asc = menu.addAction(_("Sort by date ascending"))
        action_sort_date_desc = menu.addAction(_("Sort by date descending"))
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
            dialog.setStyleSheet(f"* {{font-size:{self.app.settings['fontsize']}pt}}")
            dialog.setWindowTitle(_("Select some files"))
            dialog.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
            dialog.setInputMode(QtWidgets.QInputDialog.InputMode.TextInput)
            dialog.setLabelText(_("Show files containing text"))
            dialog.resize(200, 20)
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
        if action == action_sort_name_asc:
            self.get_files_and_cases("name asc")
        if action == action_sort_name_desc:
            self.get_files_and_cases("name desc")
        if action == action_sort_date_asc:
            self.get_files_and_cases("date asc")
        if action == action_sort_date_desc:
            self.get_files_and_cases("date desc")

    def listwidget_cases_menu(self, position):
        """ Context menu for case selection. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}}")
        action_all_cases = menu.addAction(_("Select all cases"))
        action_cases_like = menu.addAction(_("Select cases like"))
        action_cases_none = menu.addAction(_("Select none"))
        action = menu.exec(self.ui.listWidget_cases.mapToGlobal(position))
        if action == action_all_cases:
            self.ui.listWidget_cases.selectAll()
            self.ui.listWidget_cases.item(0).setSelected(False)
        if action == action_cases_none:
            for i in range(self.ui.listWidget_cases.count()):
                self.ui.listWidget_cases.item(i).setSelected(False)
        if action == action_cases_like:
            # Input dialog narrow, so code below
            dialog = QtWidgets.QInputDialog(None)
            dialog.setStyleSheet(f"* {{font-size:{self.app.settings['fontsize']}pt}}")
            dialog.setWindowTitle(_("Select some cases"))
            dialog.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
            dialog.setInputMode(QtWidgets.QInputDialog.InputMode.TextInput)
            dialog.setLabelText(_("Select cases containing text"))
            dialog.resize(200, 20)
            ok = dialog.exec()
            if not ok:
                return
            text_ = str(dialog.textValue())
            for i in range(self.ui.listWidget_cases.count()):
                item_name = self.ui.listWidget_cases.item(i).text()
                if text_ in item_name:
                    self.ui.listWidget_cases.item(i).setSelected(True)
                else:
                    self.ui.listWidget_cases.item(i).setSelected(False)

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

        cats = deepcopy(self.categories)
        codes = deepcopy(self.code_names)
        self.ui.treeWidget.clear()
        self.ui.treeWidget.setColumnCount(4)
        self.ui.treeWidget.setHeaderLabels([_("Name"), "Id", _("Memo"), _("Count")])
        self.ui.treeWidget.header().setToolTip(_("Codes and categories"))
        if not self.app.settings['showids']:
            self.ui.treeWidget.setColumnHidden(1, True)
        else:
            self.ui.treeWidget.setColumnHidden(1, False)
        # Add top level categories
        remove_list = []
        for c in cats:
            if c['supercatid'] is None:
                memo = ""
                if c['memo'] != "":
                    memo = _("Memo")
                cat_name = c['name']
                if self.truncated_code_names:
                    if len(c['name']) > 62:  # Keep category name short
                        cat_name = f"{c['name'][:30]}..{c['name'][-30:]}"
                        self.contains_long_names = True
                top_item = QtWidgets.QTreeWidgetItem([cat_name, f'catid:{c["catid"]}', memo])
                top_item.setToolTip(0, c['name'])
                top_item.setToolTip(2, c['memo'])
                self.ui.treeWidget.addTopLevelItem(top_item)
                if f"catid:{c['catid']}" in self.app.collapsed_categories:
                    top_item.setExpanded(False)
                else:
                    top_item.setExpanded(True)
                remove_list.append(c)
        for item in remove_list:
            cats.remove(item)

        ''' Add child categories. Look at each unmatched category, iterate through tree
        to add as child then remove matched categories from the list. '''
        count = 0
        while len(cats) > 0 and count < 10000:
            remove_list = []
            for c in cats:
                it = QtWidgets.QTreeWidgetItemIterator(self.ui.treeWidget)
                item = it.value()
                count2 = 0
                while item and count2 < 10000:  # While there is an item in the list
                    if item.text(1) == f"catid:{c['supercatid']}":
                        memo = ""
                        if c['memo'] != "":
                            memo = "Memo"
                        cat_name = c['name']
                        if self.truncated_code_names:
                            if len(c['name']) > 62:  # Keep category name short
                                cat_name = f"{c['name'][:30]}..{c['name'][-30:]}"
                                self.contains_long_names = True
                        child = QtWidgets.QTreeWidgetItem([cat_name, f'catid:{c["catid"]}', memo])
                        child.setToolTip(0, c['name'])
                        child.setToolTip(2, c['memo'])
                        item.addChild(child)
                        if f"catid:{c['catid']}" in self.app.collapsed_categories:
                            child.setExpanded(False)
                        else:
                            child.setExpanded(True)
                        remove_list.append(c)
                    it += 1
                    item = it.value()
                    count2 += 1
            for item in remove_list:
                cats.remove(item)
            count += 1

        # Add unlinked codes as top level items
        remove_items = []
        for c in codes:
            if c['catid'] is None:
                memo = ""
                if c['memo'] != "":
                    memo = "Memo"
                code_name = c['name']
                if self.truncated_code_names:
                    if len(c['name']) > 62:  # Keep category name short
                        code_name = f"{c['name'][:30]}..{c['name'][-30:]}"
                        self.contains_long_names = True
                top_item = QtWidgets.QTreeWidgetItem([code_name, f'cid:{c["cid"]}', memo])
                top_item.setToolTip(0, c['name'])
                top_item.setIcon(0, qta.icon('mdi6.square-rounded', color=c['color']))
                '''top_item.setBackground(0, QBrush(QtGui.QColor(c['color']), Qt.BrushStyle.SolidPattern))
                color = TextColor(c['color']).recommendation
                top_item.setForeground(0, QBrush(QtGui.QColor(color)))'''
                top_item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                top_item.setToolTip(0, c['name'])
                top_item.setToolTip(2, c['memo'])
                self.ui.treeWidget.addTopLevelItem(top_item)
                remove_items.append(c)
        for item in remove_items:
            codes.remove(item)

        # Add codes as children
        for c in codes:
            it = QtWidgets.QTreeWidgetItemIterator(self.ui.treeWidget)
            item = it.value()
            count = 0
            while item and count < 10000:
                if item.text(1) == f"catid:{c['catid']}":
                    memo = ""
                    if c['memo'] != "":
                        memo = _("Memo")
                    code_name = c['name']
                    if self.truncated_code_names:
                        if len(c['name']) > 62:  # Keep category name short
                            code_name = f"{c['name'][:30]}..{c['name'][-30:]}"
                            self.contains_long_names = True
                    child = QtWidgets.QTreeWidgetItem([code_name, f"cid:{c['cid']}", memo])
                    child.setIcon(0, qta.icon('mdi6.square-rounded', color=c['color']))
                    '''child.setBackground(0, QBrush(QtGui.QColor(c['color']), Qt.BrushStyle.SolidPattern))
                    color = TextColor(c['color']).recommendation
                    child.setForeground(0, QBrush(QtGui.QColor(color)))'''
                    child.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                    child.setToolTip(2, c['memo'])
                    item.addChild(child)
                    c['catid'] = -1  # make unmatchable
                it += 1
                item = it.value()
                count += 1
        self.ui.treeWidget.sortByColumn(0, QtCore.Qt.SortOrder.AscendingOrder)
        self.fill_code_counts_in_tree()
        restore_persistent_tree_widths(
            self.ui.treeWidget,
            default_width_factors={0: 0.70, 2: 0.15, 3: 0.15}
        )
        self._nest_subcodes_in_tree()  # <- L

    def fill_code_counts_in_tree(self):
        """ Count instances of each code from all coders and all files. """

        cur = self.app.conn.cursor()
        sql = "select count(cid) from code_text where cid=? union "
        sql += "select count(cid) from code_av where cid=? union "
        sql += "select count(cid) from code_image where cid=?"
        it = QtWidgets.QTreeWidgetItemIterator(self.ui.treeWidget)
        item = it.value()
        count = 0
        while item and count < 10000:
            if item.text(1)[0:4] == "cid:":
                cid = str(item.text(1)[4:])
                cur.execute(sql, [cid, cid, cid])  # , self.app.settings['codername']])
                result = cur.fetchall()
                total = 0
                for row in result:
                    total = total + row[0]
                if total > 0:
                    item.setText(3, str(total))
                else:
                    item.setText(3, "")
            it += 1
            item = it.value()
            count += 1

    def tree_menu(self, position):
        """ Menu to select all codes or other selection parameters. """

        selected = self.ui.treeWidget.currentItem()
        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        action_all = menu.addAction(_("Select all codes"))
        action_unselect = menu.addAction(_("Remove selections"))
        action_like = menu.addAction(_("Select codes like"))
        action_cat_show_coded_files = None
        if selected is not None and selected.text(1)[0:3] == 'cat':
            action_cat_show_coded_files = menu.addAction(_("Show coded files"))
        action_show_coded_media = None
        if selected is not None and selected.text(1)[0:3] == 'cid':
            action_show_coded_media = menu.addAction(_("Show coded files"))
        action_expand_names = None
        if self.contains_long_names and self.truncated_code_names:
            action_expand_names = menu.addAction(_("Expand names"))
        action_truncate_names = None
        if self.contains_long_names and not self.truncated_code_names:
            action_truncate_names = menu.addAction(_("Truncate names"))
        action = menu.exec(self.ui.treeWidget.mapToGlobal(position))
        if action is None:
            return
        if action == action_all:
            self.ui.treeWidget.selectAll()
        if action == action_unselect:
            selected = self.ui.treeWidget.selectedItems()
            for tree_item in selected:
                tree_item.setSelected(False)
        if action == action_like:
            # Need to unselect where mouse click occurred
            if self.ui.treeWidget.selectedItems():
                clicked_selected = self.ui.treeWidget.selectedItems()[0]
                clicked_selected.setSelected(False)
            # Input dialog narrow, so code below
            dialog = QtWidgets.QInputDialog(None)
            dialog.setStyleSheet(f"* {{font-size:{self.app.settings['fontsize']}pt}} ")
            dialog.setWindowTitle(_("Select some codes"))
            dialog.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
            dialog.setInputMode(QtWidgets.QInputDialog.InputMode.TextInput)
            dialog.setLabelText(_("Select codes containing text"))
            dialog.resize(200, 20)
            ok = dialog.exec()
            if not ok:
                return
            selection_text = str(dialog.textValue())
            tree_items = self.ui.treeWidget.findItems(selection_text, Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive, 0)
            for tree_item in tree_items:
                if 'cid' in tree_item.text(1):
                    tree_item.setSelected(True)
            return
        if action == action_show_coded_media:
            found_code = None
            tofind = int(selected.text(1)[4:])
            for code in self.code_names:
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
        if action == action_expand_names:
            self.truncated_code_names = False
            self.fill_tree()
        if action == action_truncate_names:
            self.truncated_code_names = True
            self.fill_tree()

    def recursive_get_branch_codes(self, item, branch_codes):
        """ Set all children of this item to be expanded or collapsed.
        Recurse through all child categories. """

        child_count = item.childCount()
        for i in range(child_count):
            if item.child(i).text(1)[0:3] == "cid":
                cid = int(item.child(i).text(1)[4:])
                for code_ in self.code_names:
                    if cid == code_['cid']:
                        branch_codes.append(code_)
                        break
            if item.child(i).text(1)[0:3] == "cat":
                self.recursive_get_branch_codes(item.child(i), branch_codes)
        return branch_codes

    def export_xlsx_file(self):
        """ Export report to xlsx file.
        """

        if not self.xlsx_results:
            return
        wb = openpyxl.Workbook()
        ws = wb.active
        row = 1
        for col, code in enumerate(self.horizontal_labels):
            ws.cell(column=col + 1, row=row, value=code)

        for row, xlsx_row in enumerate(self.xlsx_results):
            for col, data in enumerate(xlsx_row):
                ws.cell(column=1 + col, row=2 + row, value=data)

        filepath = select_file_to_save(self.app, "Codes_by_segments.xlsx", _("Save Excel File"),
                                       "XLSX Files (*.xlsx)", self)
        if not filepath:
            return
        wb.save(filepath)
        msg = _('Report exported: ') + filepath
        Message(self.app, _('Report exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def recursive_set_selected(self, item):
        """ Set all children of this item to be selected if the item is selected.
        Recurse through any child categories.
        Called by: search
        """

        child_count = item.childCount()
        for i in range(child_count):
            if item.isSelected():
                item.child(i).setSelected(True)
            self.recursive_set_selected(item.child(i))

    def search(self):
        """ Make table data
        self.file_ids_string
        self.case_ids_string """

        self.get_selected_files_and_cases()
        if self.attributes and not self.attribute_file_names and self.file_ids_string == "":
            self.file_ids_string = "-1"  # No file matches the attributes any more, do not search all files
        self.results = []
        # Select all code items under selected categories
        self.recursive_set_selected(self.ui.treeWidget.invisibleRootItem())
        items = self.ui.treeWidget.selectedItems()
        self.code_ids_string = ""
        for i in items:
            if i.text(1)[0:3] == 'cid':
                self.code_ids_string += f",{i.text(1)[4:]}"
        self.code_ids_string = self.code_ids_string[1:]

        if self.case_ids_string == "":
            self.search_by_files()
        else:
            self.search_by_case()

        # Collate results
        # Collate Codes - columns and segments - rows
        self.code_columns = []
        self.segment_rows = []
        for r in self.results:
            short_segment = {'caseid': r['caseid'], 'casename': r['casename'], 'fid': r['fid'], 'filename': r['filename'], 'pos0': r['pos0'], 'pos1': r['pos1'], 'text': r['text']}
            if short_segment not in self.segment_rows:
                self.segment_rows.append(short_segment)
            codename = r['codename']
            if codename not in self.code_columns:
                self.code_columns.append(codename)

        for row in self.segment_rows:
            row['codes'] = [0] * len(self.code_columns)
        for row in self.segment_rows:
            for res in self.results:
                if res['fid'] == row['fid'] and res['pos0'] == row['pos0'] and res['pos1'] == row['pos1']:
                    for i, codename in enumerate(self.code_columns):
                        if codename == res['codename']:
                            row['codes'][i] = 1
        self.fill_table()

    def search_by_files(self):

        coder = self.ui.comboBox_coders.currentText()
        search_text = self.ui.lineEdit.text()
        parameters = []
        cur = self.app.conn.cursor()
        # Coded text
        sql = "select code_name.name, color, source.name, pos0, pos1, seltext, "
        sql += "code_text.owner, fid, ifnull(code_text.memo,''), ifnull(code_name.memo,''), " \
               "ifnull(source.memo,''), ctid, code_name.cid, -1 as caseid, '' as casename "
        sql += " from code_text join code_name "
        sql += "on code_name.cid = code_text.cid join source on fid = source.id "
        sql += f"where code_name.cid in ({self.code_ids_string}) "
        sql += f"and source.id in ({self.file_ids_string}) "
        if coder != "":
            sql += " and code_text.owner=? "
            parameters.append(coder)
        if search_text != "":
            sql += " and seltext like ? "
            parameters.append(f"%{search_text}%")
        sql += " order by seltext"  # code_name.name, source.name, pos0"
        if not parameters:
            cur.execute(sql)
        else:
            cur.execute(sql, parameters)
        result = cur.fetchall()
        keys = 'codename', 'color', 'filename', 'pos0', 'pos1', 'text', 'coder', 'fid', 'coded_memo', \
            'codename_memo', 'source_memo', 'ctid', 'cid', 'caseid', 'casename'
        for row in result:
            tmp = dict(zip(keys, row))
            self.results.append(tmp)

    def search_by_case(self):

        coder = self.ui.comboBox_coders.currentText()
        search_text = self.ui.lineEdit.text()
        cur = self.app.conn.cursor()
        parameters = []

        # Coded text
        sql = "select code_name.name, color, cases.name, "
        sql += "code_text.pos0, code_text.pos1, seltext, code_text.owner, code_text.fid, "
        sql += "ifnull(cases.memo,''), ifnull(code_text.memo,''), ifnull(code_name.memo,''), "
        sql += "ifnull(source.memo,''), ctid, code_name.cid, "
        sql += "case_text.caseid, source.name as filename "
        sql += "from code_text join code_name on code_name.cid = code_text.cid "
        sql += "join (case_text join cases on cases.caseid = case_text.caseid) on "
        sql += "code_text.fid = case_text.fid "
        sql += "join source on source.id=code_text.fid "
        sql += f"where code_name.cid in ({self.code_ids_string}) "
        sql += f"and case_text.caseid in ({self.case_ids_string}) "
        if self.file_ids_string != "":
            sql += f" and code_text.fid in ({self.file_ids_string})"
        sql += "and (code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1)"
        if coder != "":
            sql += " and code_text.owner=? "
            parameters.append(coder)
        if search_text != "":
            sql += " and seltext like ? "
            parameters.append(f"%{search_text}%")
        sql += " order by seltext"  # code_name.name, cases.name"
        if not parameters:
            cur.execute(sql)
        else:
            cur.execute(sql, parameters)
        results = cur.fetchall()
        keys = 'codename', 'color', 'casename', 'pos0', 'pos1', 'text', 'coder', 'fid', \
            'cases_memo', 'coded_memo', 'codename_memo', 'source_memo', 'ctid', 'cid', 'caseid', 'filename'
        for row in results:
            tmp = dict(zip(keys, row))
            self.results.append(tmp)

    def fill_table(self):
        """ Fill table and prepare xlsx result set. """

        num_rows = self.ui.tableWidget.rowCount()
        for row in range(0, num_rows):
            self.ui.tableWidget.removeRow(0)
        self.horizontal_labels = ["caseid", _("case name"), "fileid", _("file name"), "pos0", "pos1", _("text")] + self.code_columns
        self.ui.tableWidget.setColumnCount(len(self.horizontal_labels))
        self.ui.tableWidget.setHorizontalHeaderLabels(self.horizontal_labels)
        self.ui.tableWidget.setRowCount(len(self.segment_rows))

        self.xlsx_results = []

        for row, segment in enumerate(self.segment_rows):
            xlsx_row = []
            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, segment['caseid'])
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget.setItem(row, 0, item)
            xlsx_row.append(segment['caseid'])

            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, segment['casename'])
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget.setItem(row, 1, item)
            xlsx_row.append(segment['casename'])

            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, segment['fid'])
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget.setItem(row, 2, item)
            xlsx_row.append(segment['fid'])

            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, segment['filename'])
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget.setItem(row, 3, item)
            xlsx_row.append(segment['filename'])

            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, segment['pos0'])
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget.setItem(row, 4, item)
            xlsx_row.append(segment['pos0'])

            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, segment['pos1'])
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget.setItem(row, 5, item)
            xlsx_row.append(segment['pos1'])

            item = QtWidgets.QTableWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.DisplayRole, segment['text'])
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget.setItem(row, 6, item)
            xlsx_row.append(segment['text'])

            for col_pos, coding in enumerate(segment['codes']):
                item = QtWidgets.QTableWidgetItem()
                item.setData(QtCore.Qt.ItemDataRole.DisplayRole, coding)
                item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
                self.ui.tableWidget.setItem(row, 7 + col_pos, item)
                xlsx_row.append(coding)
            self.xlsx_results.append(xlsx_row)

        self.ui.tableWidget.resizeColumnsToContents()
        self.ui.tableWidget.setColumnWidth(6, 250)
        self.ui.tableWidget.resizeRowsToContents()

