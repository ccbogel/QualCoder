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

import sqlite3
from copy import deepcopy
import csv
import datetime
import logging
import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, Alignment
from openpyxl.utils import get_column_letter
import os
import PIL
from PIL import Image
import pymupdf
from PyQt6.QtWidgets import QTextEdit
from PyQt6 import QtGui, QtWidgets, QtCore
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush
import qtawesome as qta  # See https://pictogrammers.com/library/mdi/
import re
from shutil import copyfile
from typing import Any
from urllib.parse import quote

from .code_in_all_files import DialogCodedIds
from .color_selector import TextColor
from .confirm_delete import DialogConfirmDelete
from .GUI.ui_dialog_report_codings import Ui_Dialog_reportCodings
from .helpers import Message, msecs_to_hours_mins_secs, DialogCodeInImage, DialogCodeInAV, DialogCodeInText, \
    ExportDirectoryPathDialog, init_persistent_tree_header, restore_persistent_tree_widths, \
    doc_end_position, doc_position_from_index, select_file_to_save
from .irastats.corpus import iramuteq_token as _iramuteq_token  # shared with the IRaMuTeQ export of irastats
from .memo import DialogMemo
from .report_attributes import DialogSelectAttributeParameters
from .ris import Ris
from .select_items import DialogSelectItems
from .select_linked_coded import SelectLinkedCodedSegment, delete_segment_links, get_linked_segment_keys, \
    get_links_of_segments, link_direction_symbol, save_segment_link, segment_context_data


# If VLC not installed, it will not crash
vlc = None
try:
    import vlc
except Exception as e:
    print(e)

path = os.path.abspath(os.path.dirname(__file__))
logger = logging.getLogger(__name__)
LINKS_LEFT_MARGIN = 40  # Pixels, indent of the segment links listed below a result


def _escape_like_qt_html(text: str) -> str:
    """ Escape text as Qt writes it in exported HTML. """
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _report_image_file_name(image_name: str) -> str:
    """ File name for an exported report image, e.g. '3-/docs/book.pdf' becomes '3-book.png'. """
    counter, _sep, media_path = image_name.partition("-")
    stem, extension = os.path.splitext(re.split(r"[\\/:]", media_path)[-1])
    writable = {bytes(fmt).decode().lower() for fmt in QtGui.QImageWriter.supportedImageFormats()}
    # Formats browsers show, others such as tif or pdf become png
    if extension[1:].lower() not in writable & {"png", "jpg", "jpeg", "bmp", "webp"}:
        extension = ".png"
    return f"{counter}-{stem}{extension}"


def _html_src_value(relative_path: str) -> str:
    """ Relative path as an html attribute value, so '#', '?', '%' or '&' in names keep the link working. """
    return _escape_like_qt_html(quote(relative_path, safe="/"))


def _xlsx_safe(value):
    """ Remove control characters that openpyxl refuses in cells. """
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)
    return value


class DialogReportCodes(QtWidgets.QDialog):
    """ Get reports on coded text/images/audio/video using a range of variables:
        Files, Cases, Coders, text limiters, Attribute limiters.
        Export reports as plain text, ODT, html, xlsx or csv.
        Text context of a coded text portion is shown in the third splitter panel in a text edit.
        Case matrix is also shown in a qtablewidget in the third splitter pane.
        If a case matrix is displayed, the text-in-context method overrides it and replaces the matrix with the
        text in context.
    """

    def __init__(self, app, parent_textedit, tab_coding):
        super(DialogReportCodes, self).__init__()
        self.app = app
        self.parent_textEdit = parent_textedit
        self.tab_coding = tab_coding
        self.code_names = []
        self.coders = [""]
        self.categories = []
        self.files = []
        self.cases = []
        self.results = []
        # html results need media links {imagename, QImage, char_pos, avname, av0, av1, avtext}
        self.html_links = []
        self.te = []  # Matrix (table) [row][col] of textEditWidget results
        # Text positions in the main textEdit for right-click context menu to View original file
        self.text_links = []
        # Text positions in the matrix textEdits for right-click context menu to View original file
        # list of dictionaries of row, col, textEdit, list of links
        self.matrix_links = []
        # Text positions of the link lines below the results, for the right-click context menu
        self.link_lines = []
        # Variables for search restrictions
        self.file_ids_string = ""
        self.case_ids_string = ""
        self.attributes = []
        self.attribute_file_ids = []
        self.attribute_case_ids = []
        self.attribute_or_file_ids = []  # With 'or', files that meet a file attribute by themselves
        self.attributes_msg = ""
        # Citation style, asked when the references checkbox is ticked
        self.reference_style = 'apa'

        self.get_codes_categories_coders()
        self.ui = Ui_Dialog_reportCodings()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        tree_font = f'font: {self.app.settings["treefontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.treeWidget.setStyleSheet(tree_font)
        doc_font = f'font: {self.app.settings["docfontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.textEdit.setStyleSheet(doc_font)
        self.ui.treeWidget.installEventFilter(self)  # For H key
        self.ui.listWidget_files.setStyleSheet(tree_font)
        self.ui.listWidget_files.installEventFilter(self)  # For H key
        self.ui.listWidget_files.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.ui.listWidget_cases.setStyleSheet(tree_font)
        self.ui.listWidget_cases.installEventFilter(self)  # For H key
        self.ui.listWidget_cases.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.ui.treeWidget.setSelectionMode(QtWidgets.QTreeWidget.SelectionMode.ExtendedSelection)
        init_persistent_tree_header(self.ui.treeWidget, self.app, 'dialogreportcodes_tree_widths')
        self.ui.comboBox_coders.insertItems(0, self.coders)
        self.fill_tree()
        # These signals after the tree is filled the first time
        self.ui.treeWidget.itemCollapsed.connect(self.get_collapsed)
        self.ui.treeWidget.itemExpanded.connect(self.get_collapsed)

        self.ui.pushButton_run_report.clicked.connect(self.search)
        self.ui.pushButton_run_report.setIcon(qta.icon('mdi6.play', options=[{'scale_factor': 2}]))
        self.ui.label_exports.setPixmap(qta.icon('mdi6.export').pixmap(22, 22))
        self.ui.pushButton_attributeselect.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_search_next.setIcon(qta.icon('mdi6.arrow-right'))
        self.ui.pushButton_search_next.pressed.connect(self.search_results_next)
        self.ui.checkBox_show_refs.toggled.connect(self.select_reference_style)
        self.ui.label_coders.setPixmap(qta.icon('mdi6.account-multiple').pixmap(26, 26))
        self.ui.label_text_limiter.setPixmap(qta.icon('mdi6.text-box-minus-outline').pixmap(26, 26))
        self.ui.label_search.setPixmap(qta.icon('mdi6.text-search').pixmap(26, 26))
        self.ui.label_variables.setPixmap(qta.icon('mdi6.variable').pixmap(26, 26))
        self.ui.label_matrix.setPixmap(qta.icon('mdi6.table').pixmap(26, 26))
        self.ui.label_export_matrix.setPixmap(qta.icon('mdi6.export').pixmap(22, 22))
        self.ui.label_sort.setPixmap(qta.icon('mdi6.sort').pixmap(26, 26))
        self.ui.label_text_context.setPixmap(qta.icon('mdi6.text-shadow').pixmap(26, 26))
        self.ui.label_important.setPixmap(qta.icon('mdi6.star-outline').pixmap(26, 26))
        self.ui.label_linked_only.setPixmap(qta.icon('mdi6.link-box-variant-outline').pixmap(26, 26))
        self.ui.label_show_links.setPixmap(qta.icon('mdi6.link-variant').pixmap(26, 26))
        self.ui.label_statistics.setPixmap(qta.icon('mdi6.chart-bar').pixmap(26, 26))
        self.ui.label_references.setPixmap(qta.icon('mdi6.book-open-variant').pixmap(26, 26))
        self.ui.label_image_size.setPixmap(qta.icon('mdi6.image-size-select-large').pixmap(26, 26))

        # Canonical keys in userData, labels translatable
        matrix_options = [("", ""), ("top_cat_case", _("Top categories by case")),
                          ("top_cat_file", _("Top categories by file")),
                          ("cat_case", _("Categories by case")), ("cat_file", _("Categories by file")),
                          ("codes_case", _("Codes by case")), ("codes_file", _("Codes by file"))]
        for key_, label_ in matrix_options:
            self.ui.comboBox_matrix.addItem(label_, key_)
        self.ui.label_memos.setPixmap(qta.icon('mdi6.text-box-outline').pixmap(22, 22))
        # Canonical keys in userData, labels translatable
        memo_options = [("none", _("None")), ("also_code", _("Also code memos")),
                        ("also_coded", _("Also coded memos")), ("also_all", _("Also all memos")),
                        ("only_memos", _("Only memos")), ("only_coded", _("Only coded memos")),
                        ("annotations", _("Annotations")), ("codebook", _("Codebook memos"))]
        for key_, label_ in memo_options:
            self.ui.comboBox_memos.addItem(label_, key_)
        cur = self.app.conn.cursor()
        sql = "select count(name) from attribute_type"
        cur.execute(sql)
        res = cur.fetchone()
        if res[0] == 0:
            self.ui.pushButton_attributeselect.setEnabled(False)
        self.ui.pushButton_attributeselect.clicked.connect(self.select_attributes)
        # Canonical keys for .ui-defined items, labels may be translated
        for i_, key_ in enumerate(["", "html", "txt", "odt", "xlsx", "csv", "iramuteq"]):
            self.ui.comboBox_export.setItemData(i_, key_)
        # Override and replace items in ui.combobox_sort
        self.ui.comboBox_sort.clear()
        sort_items = [_("A - z"), _("Z - a"), _("Category az"), _("Category za"), _("Frequency descending"), _("Frequency ascending"), _("Images vertically"), _("AV timeline")]
        self.ui.comboBox_sort.addItems(sort_items)
        for i_, key_ in enumerate(["az", "za","Category az", "Category za", "Frequency descending", "Frequency ascending", "Images vertically", "AV timeline"]):
            self.ui.comboBox_sort.setItemData(i_, key_)
        self.ui.comboBox_export.currentIndexChanged.connect(self.export_option_selected)
        # Disable Export and results search, until results available
        self.ui.comboBox_export.setEnabled(False)
        self.ui.checkBox_variables.setEnabled(False)
        self.ui.pushButton_export_matrix.setEnabled(False)
        self.ui.lineEdit_search_results.setEnabled(False)
        self.ui.pushButton_search_next.setEnabled(False)

        self.ui.textEdit.installEventFilter(self)
        self.ui.textEdit.setReadOnly(True)
        self.ui.textEdit.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.textEdit.customContextMenuRequested.connect(self.text_edit_menu)
        self.ui.pushButton_export_matrix.clicked.connect(self.export_matrix)
        self.ui.splitter.setSizes([100, 200, 0])
        try:
            s0 = int(self.app.settings['dialogreportcodes_splitter0'])
            s1 = int(self.app.settings['dialogreportcodes_splitter1'])
            if s0 > 10 and s1 > 10:
                self.ui.splitter.setSizes([s0, s1, 0])
            v0 = int(self.app.settings['dialogreportcodes_splitter_v0'])
            if v0 < 10:
                v0 = 10
            v1 = int(self.app.settings['dialogreportcodes_splitter_v1'])
            if v1 < 10:
                v1 = 10
            v2 = int(self.app.settings['dialogreportcodes_splitter_v2'])
            if v2 < 10:
                v2 = 10
            self.ui.splitter_vert.setSizes([v0, v1, v2])
        except KeyError:
            pass
        self.ui.splitter.splitterMoved.connect(self.splitter_sizes)
        self.ui.splitter_vert.splitterMoved.connect(self.splitter_sizes)
        self.get_files_and_cases()
        self.ui.listWidget_files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.listWidget_files.customContextMenuRequested.connect(self.listwidget_files_menu)
        self.ui.listWidget_cases.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.listWidget_cases.customContextMenuRequested.connect(self.listwidget_cases_menu)
        self.ui.treeWidget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.treeWidget.customContextMenuRequested.connect(self.treewidget_menu)
        self.eventFilterTT = ToolTipEventFilter()
        self.ui.textEdit.installEventFilter(self.eventFilterTT)
        self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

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

    def splitter_sizes(self):
        """ Detect size changes in splitter and store in app.settings variable. """

        sizes = self.ui.splitter.sizes()
        self.app.settings['dialogreportcodes_splitter0'] = sizes[0]
        self.app.settings['dialogreportcodes_splitter1'] = sizes[1]
        sizes_vert = self.ui.splitter_vert.sizes()
        self.app.settings['dialogreportcodes_splitter_v0'] = max(sizes_vert[0], 10)
        self.app.settings['dialogreportcodes_splitter_v1'] = max(sizes_vert[1], 10)
        self.app.settings['dialogreportcodes_splitter_v2'] = max(sizes_vert[2], 10)

    def get_files_and_cases(self, file_sort:str="name asc"):
        """ Get source files with additional details and fill files list widget.
        Get cases and fill case list widget
        Called from : init, manage_files.delete manage_files.delete_button_multiple_files
        """

        self.file_sort = file_sort  # remembered, so a bus refresh keeps the chosen order
        self.ui.listWidget_files.clear()
        self.files = self.app.get_filenames()
        # Fill additional details about each file in the memo
        cur = self.app.conn.cursor()
        sql = "select length(fulltext), mediapath from source where id=?"
        sql_text_codings = "select count(cid) from code_text where fid=?"
        sql_av_codings = "select count(cid) from code_av where id=?"
        sql_image_codings = "select count(cid) from code_image where id=?"
        root_item = QtWidgets.QListWidgetItem("")
        root_item.setToolTip(_("No file selection"))
        self.ui.listWidget_files.addItem(root_item)
        for file_ in self.files:
            cur.execute(sql, [file_['id'], ])
            res = cur.fetchone()
            if res is None:  # safety catch
                res = [0, None]
            tt = f"{file_['date']}\n"
            if res[1] is None or res[1][0:5] == "docs:" or res[1][0:6] == "/docs/":
                tt += _("Text file\n")
                tt += _("Characters: ") + str(res[0])
            if res[1] is not None and (res[1][0:7] == "images:" or res[1][0:7] == "/images"):
                tt += _("Image")
            if res[1] is not None and (res[1][0:6] == "audio:" or res[1][0:6] == "/audio"):
                tt += _("Audio")
            if res[1] is not None and (res[1][0:6] == "video:" or res[1][0:6] == "/video"):
                tt += _("Video")
            cur.execute(sql_text_codings, [file_['id']])
            txt_res = cur.fetchone()
            cur.execute(sql_av_codings, [file_['id']])
            av_res = cur.fetchone()
            cur.execute(sql_image_codings, [file_['id']])
            img_res = cur.fetchone()
            tt += _("\nCodings: ") + str(txt_res[0] + av_res[0] + img_res[0])
            if file_['memo'] != "":
                tt += _("\nMEMO: ") + file_['memo']
            file_['tooltip'] = tt
        # Sorting the file list
        if file_sort == "name asc":
            self.files = sorted(self.files, key=lambda x: x['name'])
        if file_sort == "name desc":
            self.files = sorted(self.files, key=lambda x: x['name'], reverse=True)
        if file_sort == "date asc":
            self.files = sorted(self.files, key=lambda x: x['date'])
        if file_sort == "date desc":
            self.files = sorted(self.files, key=lambda x: x['date'], reverse=True)
        for file_ in self.files:
            item = QtWidgets.QListWidgetItem(file_['name'])
            item.setToolTip(file_['tooltip'])
            self.ui.listWidget_files.addItem(item)
        # Cases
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
            view = self.ui.comboBox_matrix.view()
            view.setRowHidden(1, True)
            view.setRowHidden(3, True)
            view.setRowHidden(5, True)

    def get_codes_categories_coders(self):
        """ Called from init, delete category. Load codes, categories, and coders. """

        self.code_names, self.categories = self.app.get_codes_categories()
        cur = self.app.conn.cursor()
        self.coders = []
        # Coders of images and A/V too, the coder filter also applies to them
        cur.execute("select owner from code_text union select owner from code_image "
                    "union select owner from code_av order by owner")
        result = cur.fetchall()
        self.coders = [""]
        for row in result:
            if row[0]:
                self.coders.append(row[0])

    def _on_project_data_changed(self, tables, source):
        """ Handle project change events from other dialogs.

        Args:
            tables: Changed database table names.
            source: Event emitter, ignored when it is this dialog.
        """

        if source is self or not isinstance(tables, list):
            return
        tables = set(tables)
        if "code_cat" in tables or "code_name" in tables:
            self.code_names, self.categories = self.app.get_codes_categories()
            self.fill_tree()
        elif tables & {"code_text", "code_image", "code_av"}:
            self.fill_code_counts_in_tree()  # tree unchanged, only the Count column
        if tables & {"source", "cases", "case_text"}:
            self.refresh_files_and_cases()

    def refresh_files_and_cases(self):
        """
        Refill the file and case lists, keeping the current selection.
        """

        selected_files = [i.text() for i in self.ui.listWidget_files.selectedItems()]
        selected_cases = [i.text() for i in self.ui.listWidget_cases.selectedItems()]
        self.get_files_and_cases(self.file_sort)
        for i in range(self.ui.listWidget_files.count()):
            item = self.ui.listWidget_files.item(i)
            if item.text() in selected_files:
                item.setSelected(True)
        for i in range(self.ui.listWidget_cases.count()):
            item = self.ui.listWidget_cases.item(i)
            if item.text() in selected_cases:
                item.setSelected(True)

    def emit_coding_change(self, result_type):
        """
        Notify the event bus of a change in the coding table for this result type.
        param:
            result_type: String, text, image or av
        """

        table = {'text': 'code_text', 'image': 'code_image', 'av': 'code_av'}.get(result_type)
        if table is None:
            return
        self._emit_project_table_changes([table])

    def get_selected_files_and_cases(self):
        """ Fill file_ids and case_ids Strings used in the search.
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

    def listwidget_files_menu(self, position):
        """ Context menu for file selection. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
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
            dialog.setStyleSheet("* {font-size:" + str(self.app.settings['fontsize']) + "pt} ")
            dialog.setWindowTitle(_("Select some files"))
            dialog.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
            dialog.setInputMode(QtWidgets.QInputDialog.InputMode.TextInput)
            dialog.setLabelText(_("Filenames containing text.\n| pipe for multiple texts."))
            dialog.resize(200, 20)
            ok = dialog.exec()
            if not ok:
                return
            for i in range(self.ui.listWidget_files.count()):
                self.ui.listWidget_files.item(i).setSelected(False)
            dlg_filter_text = str(dialog.textValue())
            # Use pipe for multiples e.g. png, jpg
            filenames_filter = dlg_filter_text.split("|")
            for i in range(self.ui.listWidget_files.count()):
                file_name = self.ui.listWidget_files.item(i).text()
                for file_filter in filenames_filter:
                    if file_filter.lower() in file_name.lower():
                        self.ui.listWidget_files.item(i).setSelected(True)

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
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        action_all_cases = menu.addAction(_("Select all cases"))
        action_cases_like = menu.addAction(_("Select cases like"))
        action_cases_none = menu.addAction(_("Select none"))
        action_cases_name_ascending = menu.addAction(_("Sort by name ascending"))
        action_cases_name_descending = menu.addAction(_("Sort by name descending"))
        action = menu.exec(self.ui.listWidget_cases.mapToGlobal(position))
        if action == action_all_cases:
            self.ui.listWidget_cases.selectAll()
            self.ui.listWidget_cases.item(0).setSelected(False)
        if action == action_cases_none:
            for i in range(self.ui.listWidget_cases.count()):
                self.ui.listWidget_cases.item(i).setSelected(False)
        if action == action_cases_name_ascending:
            self.ui.listWidget_cases.sortItems(Qt.SortOrder.AscendingOrder)
        if action == action_cases_name_descending:
            self.ui.listWidget_cases.sortItems(Qt.SortOrder.DescendingOrder)
        if action == action_cases_like:
            # Input dialog narrow, so code below
            dialog = QtWidgets.QInputDialog(None)
            dialog.setStyleSheet(f"* {{font-size:{self.app.settings['fontsize']}pt}} ")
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
        No-op for projects without sub-codes. """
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
                top_item = QtWidgets.QTreeWidgetItem([c['name'], f'catid:{c["catid"]}', memo])
                top_item.setToolTip(0, '')
                if len(c['name']) > 52:
                    top_item.setText(0, f"{c['name'][:25]}..{c['name'][-25:]}")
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
                while item and count2 < 10000:  # while there is an item in the list
                    if item.text(1) == 'catid:' + str(c['supercatid']):
                        memo = ""
                        if c['memo'] != "":
                            memo = "Memo"
                        child = QtWidgets.QTreeWidgetItem([c['name'], f"catid:{c['catid']}", memo])
                        child.setToolTip(0, '')
                        if len(c['name']) > 52:
                            child.setText(0, f"{c['name'][:25]}..{c['name'][-25:]}")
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
                top_item = QtWidgets.QTreeWidgetItem([c['name'], f"cid:{c['cid']}", memo])
                top_item.setIcon(0, qta.icon('mdi6.square-rounded', color=c['color']))
                '''top_item.setBackground(0, QBrush(QtGui.QColor(c['color']), Qt.BrushStyle.SolidPattern))
                color = TextColor(c['color']).recommendation
                top_item.setForeground(0, QBrush(QtGui.QColor(color)))'''
                top_item.setFlags(
                    Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                top_item.setToolTip(0, '')
                if len(c['name']) > 52:
                    top_item.setText(0, f"{c['name'][:25]}..{c['name'][-25:]}")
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
                if item.text(1) == 'catid:' + str(c['catid']):
                    memo = ""
                    if c['memo'] != "":
                        memo = _("Memo")
                    child = QtWidgets.QTreeWidgetItem([c['name'], f"cid:{c['cid']}", memo])
                    child.setIcon(0, qta.icon('mdi6.square-rounded', color=c['color']))
                    '''child.setBackground(0, QBrush(QtGui.QColor(c['color']), Qt.BrushStyle.SolidPattern))
                    color = TextColor(c['color']).recommendation
                    child.setForeground(0, QBrush(QtGui.QColor(color)))'''
                    child.setFlags(
                        Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                    child.setToolTip(0, '')
                    if len(c['name']) > 52:
                        child.setText(0, f"{c['name'][:25]}..{c['name'][-25:]}")
                        child.setToolTip(0, c['name'])
                    child.setToolTip(2, c['memo'])
                    item.addChild(child)
                    c['catid'] = -1  # make unmatchable
                it += 1
                item = it.value()
                count += 1
        self._nest_subcodes_in_tree()
        self.ui.treeWidget.sortByColumn(0, QtCore.Qt.SortOrder.AscendingOrder)
        self.fill_code_counts_in_tree()
        restore_persistent_tree_widths(
            self.ui.treeWidget,
            default_width_factors={0: 0.70, 2: 0.15, 3: 0.15}
        )

    def fill_code_counts_in_tree(self):
        """ Count instances of each code from all coders and all files. """

        cur = self.app.conn.cursor()
        # union all, plain union drops equal counts from different tables
        sql = "select count(cid) from code_text where cid=? union all "
        sql += "select count(cid) from code_av where cid=? union all "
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

    def treewidget_menu(self, position):
        """ Menu to select all codes or other selection parameters. """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}}")
        action_all = menu.addAction(_("Select all codes"))
        action_unselect = menu.addAction(_("Remove selections"))
        action_like = menu.addAction(_("Select codes like"))
        action = menu.exec(self.ui.treeWidget.mapToGlobal(position))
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
            tree_items = self.ui.treeWidget.findItems(selection_text,
                                                      Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive, 0)
            for tree_item in tree_items:
                if 'cid' in tree_item.text(1):
                    tree_item.setSelected(True)

    def export_option_selected(self):
        """ ComboBox export option selected.
        Exporta main tex tedit results.
        Separate action to export matrix results. """

        key_ = self.ui.comboBox_export.currentData()  # canonical key, translation-safe
        if key_ in (None, ""):
            return
        if key_ == "html":
            self.export_html_file()
        if key_ == "odt":
            self.export_odt_file()
        if key_ == "txt":
            self.export_text_file()
        if key_ == "csv":
            self.export_csv_file()
        if key_ == "xlsx":
            self.export_xlsx_file()
        if key_ == "iramuteq":
            self.export_iramuteq_file()
        self.ui.comboBox_export.setCurrentIndex(0)

    def export_matrix(self):
        """ Export matrix as xlsx spreadsheet. """

        row_count = self.ui.tableWidget.rowCount()
        col_count = self.ui.tableWidget.columnCount()
        if row_count == 0 or col_count == 0:
            Message(self.app, _("No matrix"), _("No matrix results to export")).exec()
            return
        filename = "Report_matrix.xlsx"
        exp_dlg = ExportDirectoryPathDialog(self.app, filename)
        filepath = exp_dlg.filepath
        if filepath is None:
            return
        wb = openpyxl.Workbook()
        ws = wb.active
        # Column header
        for col in range(0, col_count):
            cell = ws.cell(column=col + 2, row=1)
            cell.value = _xlsx_safe(self.ui.tableWidget.horizontalHeaderItem(col).text())
            cell.font = Font(b=True)
            ws.column_dimensions[get_column_letter(col + 2)].width = 30
        # Row header
        for row in range(0, row_count):
            cell = ws.cell(column=1, row=row + 2)
            cell.value = _xlsx_safe(self.ui.tableWidget.verticalHeaderItem(row).text())
            cell.font = Font(b=True)

        # Data
        for c in range(0, col_count):
            for r in range(0, row_count):
                te = self.te[r][c]
                try:
                    data_text = te.toPlainText()
                except AttributeError:  # None type error
                    data_text = ""
                cell = ws.cell(row=r + 2, column=c + 2)
                cell.value = _xlsx_safe(data_text)
                cell.alignment = Alignment(wrap_text=True, vertical='top')

        wb.save(filepath)
        msg = _('Matrix exported: ') + filepath
        Message(self.app, _('Matrix exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def export_text_file(self):
        """ Export report to a plain text file with .txt ending.
        QTextWriter supports plaintext, ODF and HTML.
        BUT QTextWriter does not support utf-8-sig
        """

        if len(self.ui.textEdit.document().toPlainText()) == 0:
            return
        filepath = select_file_to_save(self.app, "Report_codes.txt", _("Save Text File"), "Text Files (*.txt)", self)
        if not filepath:
            return
        ''' https://stackoverflow.com/questions/39422573/python-writing-weird-unicode-to-csv
        Using a byte order mark so that other software recognises UTF-8
        '''
        data = self.ui.textEdit.toPlainText()
        f = open(filepath, 'w', encoding='utf-8-sig')
        f.write(data)
        f.close()
        msg = _('Report exported: ') + filepath
        Message(self.app, _('Report exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def export_iramuteq_file(self):
        """Export report to IRaMuTeQ text format,."""

        if not self.results:
            return
        # Demander à l'utilisateur où sauvegarder le fichier
        filepath = select_file_to_save(self.app, "Report_codes_IRaMuTeQ.txt", _("Save IRaMuTeQ File"),
                                       "Text Files (*.txt)", self)
        if not filepath:
            return

        with open(filepath, 'w', encoding='utf-8') as f:
            for data in self.results:
                if data['result_type'] == "deleted":  # unmarked in this report
                    continue
                # Construire la ligne de métadonnées
                metadata_parts = [
                    f"*{data['file_or_case']}_{_iramuteq_token(data['file_or_casename'])}",
                    f"*coder_{_iramuteq_token(data['coder'])}",
                    f"*codename_{_iramuteq_token(data['codename'])}"
                ]

                # Ajouter les catégories. Add categories.
                categories = self.categories_of_code(data['cid'])
                for category in categories:
                    metadata_parts.append(f"*category_{_iramuteq_token(category)}")

                # Ajouter les variables de fichier et de cas si la case est cochée
                if self.ui.checkBox_variables.isChecked():
                    cur = self.app.conn.cursor()
                    # Variables de fichier
                    cur.execute("select name, value from attribute where attr_type='file' and id=?", [data['fid']])
                    file_vars = cur.fetchall()
                    for name, value in file_vars:
                        metadata_parts.append(f"*filevar_{_iramuteq_token(name)}_{_iramuteq_token(value)}")
                    # Variables de cas (si c'est un cas)
                    if data['file_or_case'] == "Case":
                        cur.execute("select name, value from attribute where attr_type='case' and id=?",
                                    [data['caseid']])
                        case_vars = cur.fetchall()
                        for name, value in case_vars:
                            metadata_parts.append(f"*casevar_{_iramuteq_token(name)}_{_iramuteq_token(value)}")

                # Écrire la ligne de métadonnées
                f.write("**** " + " ".join(metadata_parts) + "\n")

                # Écrire le texte ou la description du média
                if data['result_type'] == 'text':
                    f.write(f"{data['text']}\n\n")
                elif data['result_type'] == 'image':
                    f.write(f"image (id: imid:{data['imid']})\n\n")
                elif data['result_type'] == 'av':
                    f.write(f"audio/video (id: avid:{data['avid']})\n\n")

        msg = _("Report exported in IRaMuTeQ format: ") + filepath
        Message(self.app, _('Report exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def export_odt_file(self):
        """ Export report to open document format with .odt ending.
        QTextWriter supports plaintext, ODF and HTML .
        """

        if len(self.ui.textEdit.document().toPlainText()) == 0:
            return
        filepath = select_file_to_save(self.app, "Report_codes.odt", _("Save Open Document Text File"),
                                       "ODT Files (*.odt)", self)
        if not filepath:
            return
        tw = QtGui.QTextDocumentWriter()
        tw.setFileName(filepath)
        tw.setFormat(b'ODF')  # byte array needed for Windows 10
        tw.write(self.ui.textEdit.document())
        msg = _("Report exported: ") + filepath
        self.parent_textEdit.append(msg)
        Message(self.app, _('Report exported'), msg, "information").exec()

    def export_csv_file(self):
        """ Export report to csv file. Comma delimited and all cells quoted.
        Columns file, coder, coded text/img/av, id, codename, categories .. {file variables .. case variables}
        OR
        Columns case, filename, coder, coded text/img/av, id, codename, categories .. {file variables .. case variables}

        Draw data from self.results, with optional data from attributes table
        Checkbox for optionally exporting file and case variables
        """

        if not self.results:
            return

        # Column headings
        # With 'or' attributes, there can be results by case and results by file
        has_case_results = any(data['file_or_case'] == 'Case' for data in self.results)
        col_headings = ["Case" if has_case_results else "File", "Coder", "Coded", "Id", "Codename", "Coded_Memo"]
        inserted_col = 0
        if has_case_results:
            inserted_col = 1
            col_headings.insert(1, "Filename")

        # Number of categories, for category column headings
        total_categories = 0
        for data in self.results:
            if len(self.categories_of_code(data['cid'])) > total_categories:
                total_categories = len(self.categories_of_code(data['cid']))
        if total_categories > 0:
            col_headings += ["Category"] * total_categories

        cur = self.app.conn.cursor()

        # Number of file and case variables, for variable column headings
        file_variables = []
        case_variables = []
        if self.ui.checkBox_variables.isChecked():
            cur.execute("select name from attribute_type where caseOrFile='file' order by name")
            result = cur.fetchall()
            for var_heading in result:
                col_headings.append("FileVar_" + var_heading[0])
                file_variables.append(var_heading[0])
            # Number of case variables, for variable column headings, only if Case results (not File results) provided
            if has_case_results:
                cur.execute("select name from attribute_type where caseOrFile='case' order by name")
                result = cur.fetchall()
                for var_heading in result:
                    col_headings.append("CaseVar_" + var_heading[0])
                    case_variables.append(var_heading[0])
        # Links column last, when the report lists the segment links
        with_links = any('segment_links' in data for data in self.results)
        if with_links:
            col_headings.append("Links")

        # Create data rows
        csv_data = []
        for row, data in enumerate(self.results):
            if data['result_type'] == "deleted":  # unmarked in this report
                continue
            csv_data_row = [data['file_or_casename']]
            if inserted_col == 1:  # For Case results, insert the Filename data
                if data['file_or_case'] == 'Case':
                    csv_data_row.append(data['filename'])
                else:  # A result by file has no case
                    csv_data_row.insert(0, "")
            csv_data_row.append(data['coder'])
            coding_id = ""
            if data['result_type'] == 'text':
                coding_id = f"ctid:{data['ctid']}"
                csv_data_row.append(data['text'])
            if data['result_type'] == 'image':
                coding_id = f"imid:{data['imid']}"
                csv_data_row.append("image")
            if data['result_type'] == 'av':
                coding_id = f"avid:{data['avid']}"
                csv_data_row.append("a/v")
            csv_data_row.append(coding_id)
            csv_data_row.append(data['codename'])
            csv_data_row.append(data['coded_memo'])
            categories = self.categories_of_code(data['cid'])
            # Pad to the category columns, so variables stay under their headings
            csv_data_row += categories + [""] * (total_categories - len(categories))

            if self.ui.checkBox_variables.isChecked():
                # File variables
                for file_var_pos, file_var_name in enumerate(file_variables):
                    cur.execute("select value from attribute where attr_type='file' and name=? and id=?"
                                , [file_var_name, data['fid']])
                    value = ""
                    file_var_value = cur.fetchone()
                    if file_var_value:  # Could potentially be None
                        value = file_var_value[0]
                    csv_data_row.append(value)
                # Case variables
                for case_var_pos, case_var_name in enumerate(case_variables):
                    cur.execute("select value from attribute where attr_type='case' and name=? and id=?"
                                , [case_var_name, data['caseid']])
                    value = ""
                    case_var_value = cur.fetchone()
                    if case_var_value:  # Could potentially be None
                        value = case_var_value[0]
                    csv_data_row.append(value)
            if with_links:
                csv_data_row.append(self._segment_links_text(data))
            csv_data.append(csv_data_row)

        filepath = select_file_to_save(self.app, "Report_codes.csv", _("Save CSV File"), "CSV Files (*.csv)", self)
        if not filepath:
            return
        with open(filepath, 'w', encoding='utf-8-sig', newline='') as csvfile:
            filewriter = csv.writer(csvfile, delimiter=',', quotechar='"', quoting=csv.QUOTE_ALL)
            filewriter.writerow(col_headings)
            for row in csv_data:
                filewriter.writerow(row)

        msg = _("Each row contains filename, coder, coded, codename and categories.") + "\n"
        if self.ui.checkBox_variables.isChecked():
            msg += _("And file and case variables") + "\n"
        msg += _('Report exported: ') + filepath
        Message(self.app, _('Report exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def export_xlsx_file(self):
        """ Export report to xlsx file.
        Columns file, coder, coded text/img/av, id, codename, categories .. {file variables .. case variables}
        OR
        Columns case, filename, coder, coded text/img/av, id, codename, categories .. {file variables .. case variables}

        Draw data from self.results, with optional data from attributes table
        Checkbox for optionally exporting file and case variables
        """

        if not self.results:
            return
        wb = openpyxl.Workbook()
        ws = wb.active

        # Column headings
        # With 'or' attributes, there can be results by case and results by file
        has_case_results = any(data['file_or_case'] == 'Case' for data in self.results)
        col_headings = ["Case" if has_case_results else "File", "Coder", "Coded", "Id", "Codename", "Coded_Memo"]
        inserted_col = 0
        if has_case_results:
            inserted_col = 1
            col_headings.insert(1, "Filename")
        # Number of categories, for category column headings
        total_categories = 0
        for data in self.results:
            if len(self.categories_of_code(data['cid'])) > total_categories:
                total_categories = len(self.categories_of_code(data['cid']))
        if total_categories > 0:
            col_headings += ["Category"] * total_categories

        cur = self.app.conn.cursor()

        # Number of file variables, for variable column headings
        file_variables = []
        case_variables = []
        if self.ui.checkBox_variables.isChecked():
            cur.execute("select name from attribute_type where caseOrFile='file' order by name")
            result = cur.fetchall()
            for var_heading in result:
                col_headings.append("FileVar_" + var_heading[0])
                file_variables.append(var_heading[0])
            # Number of case variables, for variable column headings, only if Case results (not File results) provided
            if has_case_results:
                cur.execute("select name from attribute_type where caseOrFile='case' order by name")
                result = cur.fetchall()
                for var_heading in result:
                    col_headings.append("CaseVar_" + var_heading[0])
                    case_variables.append(var_heading[0])
        # Links column last, when the report lists the segment links
        with_links = any('segment_links' in data for data in self.results)
        if with_links:
            col_headings.append("Links")

        for col, col_heading in enumerate(col_headings):
            ws.cell(column=col + 1, row=1, value=_xlsx_safe(col_heading))

        # Fill Excel Worksheet
        row = -1
        for data in self.results:
            if data['result_type'] == "deleted":  # unmarked in this report
                continue
            row += 1
            # A result by file has no case, its name goes under Filename
            name_col = 2 if inserted_col == 1 and data['file_or_case'] == 'File' else 1
            ws.cell(column=name_col, row=row + 2, value=_xlsx_safe(data['file_or_casename']))
            if data['file_or_case'] == 'Case':  # For Case results, insert the Filename data
                ws.cell(column=2, row=row + 2, value=_xlsx_safe(data['filename']))
            ws.cell(column=2 + inserted_col, row=row + 2, value=_xlsx_safe(data['coder']))
            ''' TODO 
            align_cell = ws.cell(column=2 + inserted_col, row=row + 2)
            align_cell.value = data['coder']
            align_cell.alignment = Alignment(wrap_text=True, vertical='top')'''
            coding_id = ""
            if data['result_type'] == 'text':
                coding_id = f"ctid:{data['ctid']}"
                ws.cell(column=3 + inserted_col, row=row + 2, value=_xlsx_safe(data['text']))
            if data['result_type'] == 'image':
                coding_id = f"imid:{data['imid']}"
                ws.cell(column=3 + inserted_col, row=row + 2, value="image")
            if data['result_type'] == 'av':
                coding_id = f"avid:{data['avid']}"
                ws.cell(column=3 + inserted_col, row=row + 2, value="a/v")
            ws.cell(column=4 + inserted_col, row=row + 2, value=coding_id)
            ws.cell(column=5 + inserted_col, row=row + 2, value=_xlsx_safe(data['codename']))
            ws.cell(column=6 + inserted_col, row=row + 2, value=_xlsx_safe(data['coded_memo']))
            categories = self.categories_of_code(data['cid'])
            for i, category in enumerate(categories):
                ws.cell(column=7 + inserted_col + i, row=row + 2, value=_xlsx_safe(category))

            if self.ui.checkBox_variables.isChecked():
                # File variables
                file_vars_start_column = 7 + inserted_col + total_categories
                for file_var_pos, file_var_name in enumerate(file_variables):
                    cur.execute("select value from attribute where attr_type='file' and name=? and id=?"
                                , [file_var_name, data['fid']])
                    value = ""
                    file_var_value = cur.fetchone()
                    if file_var_value:  # Could potentially be None
                        value = file_var_value[0]
                    ws.cell(column=file_vars_start_column + file_var_pos, row=row + 2, value=_xlsx_safe(value))
                # Case variables
                case_vars_start_column = 7 + inserted_col + total_categories + len(file_variables)
                for case_var_pos, case_var_name in enumerate(case_variables):
                    cur.execute("select value from attribute where attr_type='case' and name=? and id=?"
                                , [case_var_name, data['caseid']])
                    value = ""
                    case_var_value = cur.fetchone()
                    if case_var_value:  # Could potentially be None
                        value = case_var_value[0]
                    ws.cell(column=case_vars_start_column + case_var_pos, row=row + 2, value=_xlsx_safe(value))
            if with_links:
                ws.cell(column=len(col_headings), row=row + 2, value=_xlsx_safe(self._segment_links_text(data)))

        filepath = select_file_to_save(self.app, "Report_codes.xlsx", _("Save Excel File"), "XLSX Files (*.xlsx)", self)
        if not filepath:
            return
        wb.save(filepath)
        msg = _("Each row contains filename, coder, coded, codename and categories.") + "\n"
        msg += _('Report exported: ') + filepath
        Message(self.app, _('Report exported'), msg, "information").exec()
        self.parent_textEdit.append(msg)

    def categories_of_code(self, cid:int) -> list[str]:
        """ Get parent categories of this code.
        Args:
            cid : Integer of code id
        Return: category_names : List
        """

        code_ = None
        for c in self.code_names:
            if c['cid'] == cid:
                code_ = c
        if not code_:
            return []
        # If this is a sub-code (no category but a parent code), walk up the parent
        # codes collecting their names, until reaching a code that sits in a category.
        path_codes = []
        cursor_code = code_
        guard = 0
        while cursor_code is not None and not cursor_code['catid'] \
                and cursor_code.get('supercid') and guard < 1000:
            guard += 1
            parent = None
            for c in self.code_names:
                if c['cid'] == cursor_code['supercid']:
                    parent = c
                    break
            if parent is None:
                break
            path_codes.append(parent['name'])
            cursor_code = parent
        catid = cursor_code['catid'] if cursor_code else None
        category_names = []
        if catid:
            more = True
            counter = 0
            while more and counter < 1000:
                for category in self.categories:
                    if catid == category['catid']:
                        category_names.append(category['name'])
                        catid = category['supercatid']
                        if not catid:
                            more = False
                counter += 1
        # leaf-to-root: parent codes first, then their category lineage
        return path_codes + category_names

    def get_cooccurring_codes(self, item):
        """ Get co-occurring (overlapping) code names for the given coded segment.
        Searches for other codes in the same file whose span overlaps with the current segment.

        Excludes the current code itself (by ctid/imid/avid).

        Called by: fill_text_edit_with_search_results()

        Args:
            item : Dictionary of a single result row (text, image or av)
        return:
            List of co-occurring code names (strings), sorted alphabetically, no duplicates.
        """

        # Visible coders only, as in the overlapping codes dialog that opens these ids
        cur = self.app.conn.cursor()
        cooccuring_code_names = []
        if item.get('result_type') == 'text':
            ctids = []
            sql = ("select code_name.name, ctid  from code_text_visible "
                   "join code_name on code_name.cid = code_text_visible.cid "
                   "where code_text_visible.fid=? and code_text_visible.ctid<>? "
                   "and code_text_visible.pos0 < ? and code_text_visible.pos1 > ?")
            cur.execute(sql, [item['fid'], item['ctid'], item['pos1'], item['pos0']])
            for row in cur.fetchall():
                cooccuring_code_names.append(row[0])
                ctids.append(row[1])
            if ctids:
                item['overlaps'] = ctids
        elif item.get('result_type') == 'av':
            avids = []
            sql = ("select code_name.name, avid from code_av_visible "
                   "join code_name on code_name.cid = code_av_visible.cid "
                   "where code_av_visible.id=? and code_av_visible.avid<>? "
                   "and code_av_visible.pos0 < ? and code_av_visible.pos1 > ?")
            cur.execute(sql, [item['fid'], item['avid'], item['pos1'], item['pos0']])
            for row in cur.fetchall():
                cooccuring_code_names.append(row[0])
                avids.append(row[1])
            if avids:
                item['overlaps'] = avids
        elif item.get('result_type') == 'image':
            imgids = []
            # Two rectangles overlap if they intersect on both axes.
            sql = ("select code_name.name, x1, y1, width, height, pdf_page, imid from code_image_visible "
                   "join code_name on code_name.cid = code_image_visible.cid "
                   "where code_image_visible.id=? and code_image_visible.imid<>?")
            cur.execute(sql, [item['fid'], item['imid']])
            ax1 = item['x1']
            ay1 = item['y1']
            ax2 = ax1 + item['width']
            ay2 = ay1 + item['height']
            item_page = item['pdf_page'] or 0  # NULL page is page 0
            for row in cur.fetchall():
                name, bx1, by1, bw, bh, pdf_page, iid = row
                bx2 = bx1 + bw
                by2 = by1 + bh
                if item_page == (pdf_page or 0) and ax1 < bx2 and ax2 > bx1 and ay1 < by2 and ay2 > by1:
                    cooccuring_code_names.append(name)
                    imgids.append(iid)
            if imgids:
                item['overlaps'] = imgids
        cooccuring_code_names = sorted(list(set(cooccuring_code_names)))
        return cooccuring_code_names

    def export_html_file(self):
        """ Export report to a html file. Create folder of images and change refs to the
        folder.
        Uses self.html_links
        """

        if len(self.ui.textEdit.document().toPlainText()) == 0:
            return
        filepath = select_file_to_save(self.app, "Report_codes.html", _("Save HTML File"), "HTML Files (*.html)", self)
        if not filepath:
            return

        need_media_folders = False
        for item in self.html_links:
            if item['image'] is not None or item['avname'] is not None:
                need_media_folders = True
        html_folder_path = ""
        html_relative_path = ""
        if need_media_folders:
            # Create folder with sub-folders for images, audio and video, before writing the html
            html_folder_path = filepath[:-5]
            html_relative_path = html_folder_path.split("/")[-1]
            try:
                for sub_folder in ("images", "audio", "video"):
                    os.makedirs(f"{html_folder_path}/{sub_folder}", exist_ok=True)
            except Exception as err:
                logger.warning(_("html folder creation error ") + str(err))
                Message(self.app, _("Folder creation"), f"{html_folder_path} {_('error ')} {err}", "critical").exec()
                return

        tw = QtGui.QTextDocumentWriter()
        tw.setFileName(filepath)
        tw.setFormat(b'HTML')  # byte array needed for Windows 10
        # tw.setCodec(QTextCodec.codecForName('UTF-8'))  # for Windows 10
        tw.write(self.ui.textEdit.document())
        try:
            with open(filepath, 'r', encoding='utf-8') as f:  # QTextDocumentWriter writes UTF-8
                html = f.read()
        except Exception as err:
            logger.warning(_('html file reading error:') + str(err))
            Message(self.app, _("Report"), f"{filepath} {_('error ')} {err}", "critical").exec()
            return

        # Change html links to reference the html folder
        start_pos = 0
        for item in self.html_links:
            if item['imagename'] is not None:
                filename = _report_image_file_name(item['imagename'])
                img_relative_link = f"{html_relative_path}/images/{filename}"
                if not item['image'].save(f"{html_folder_path}/images/{filename}"):
                    logger.warning(f"html report image not saved: {filename}")
                # Whole src attribute, so 1-/images/a.png does not also match 11-/images/a.png
                html = html.replace(f'src="{_escape_like_qt_html(item["imagename"])}"',
                                    f'src="{_html_src_value(img_relative_link)}"')
            if item['avname'] is not None:
                html, start_pos = self._insert_av_player_into_html(html, item, html_folder_path,
                                                                   html_relative_path, start_pos)

        with open(filepath, 'w', encoding='utf-8-sig') as f:
            f.write(html)
        msg = _("Report exported to: ") + filepath
        if need_media_folders:
            msg += f"\n{_('Media folder:')} {html_folder_path}"
        self.parent_textEdit.append(msg)
        Message(self.app, _('Report exported'), msg, "information").exec()

    def _insert_av_player_into_html(self, html:str, item:dict[str, Any], html_folder_path:str,
                                    html_relative_path:str, start_pos:int) -> tuple[str, int]:
        """ Copy the audio/video file to the html folder and insert a player below its heading.
        Args:
            html: exported html text
            item: html_links entry with avname, av0, av1, av_marker
            html_folder_path: media folder path
            html_relative_path: media folder name, relative to the html file
            start_pos: html position to search from, as players follow the display order
        Returns:
            html with the player, position after the player
        """

        mediatype = "video"
        if item['avname'][0:6] in ("/audio", "audio:"):
            mediatype = "audio"
        linked = item['avname'][0:6] in ("video:", "audio:")
        source_path = item['avname'][6:] if linked else self.app.project_path + item['avname']
        filename = re.split(r"[\\/]", source_path)[-1]
        destination = f"{html_folder_path}/{mediatype}/{filename}"
        relative_link = f"{html_relative_path}/{mediatype}/{filename}"
        if not os.path.isfile(destination):
            try:
                copyfile(source_path, destination)
            except OSError as err:
                logger.warning(f"html report media not copied: {source_path} {err}")

        extension = filename[filename.rfind('.') + 1:]
        html_controls = f'<{mediatype} controls><source src="{_html_src_value(relative_link)}'
        html_controls += f'#t={item["av0"]},{item["av1"]}" type="{mediatype}/{extension}"></{mediatype}>\n'
        coded_pos = html.find(item['av_marker'], start_pos)
        if coded_pos > -1:
            insert_pos = html.find("<p ", coded_pos)
            if insert_pos > -1:
                return html[:insert_pos] + html_controls + html[insert_pos:], insert_pos + len(html_controls)
        # Heading not found or in the last paragraph, keep the player inside the body
        body_end = html.rfind("</body>")
        if body_end == -1:
            return html + html_controls, start_pos
        return html[:body_end] + html_controls + html[body_end:], start_pos

    def eventFilter(self, object_, event):
        """ Used to detect key events in the textedit.
        H Hide / Unhide top groupbox
        Ctrl F Search box focus
        """

        if type(event) == QtGui.QKeyEvent:
            key = event.key()
            mod = event.modifiers()
            # Hide unHide top groupbox
            if key == QtCore.Qt.Key.Key_H and (self.ui.textEdit.hasFocus() or self.ui.treeWidget.hasFocus() or
                                               self.ui.listWidget_files.hasFocus() or
                                               self.ui.listWidget_cases.hasFocus()):
                self.ui.groupBox.setHidden(not (self.ui.groupBox.isHidden()))
                return True
            # Ctrl + F jump to search box
            if key == QtCore.Qt.Key.Key_F and mod == QtCore.Qt.KeyboardModifier.ControlModifier:
                self.ui.lineEdit_search_results.setFocus()
                self.ui.groupBox.setHidden(False)
                return True
        return False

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

    def enable_export_and_search_widgets(self):
        self.ui.checkBox_variables.setEnabled(True)
        self.ui.pushButton_export_matrix.setEnabled(True)
        self.ui.comboBox_export.setEnabled(True)
        self.ui.lineEdit_search_results.setEnabled(True)
        self.ui.pushButton_search_next.setEnabled(True)

    def _clear_coding_results(self):
        """ Forget the previous coding report, so exports and the context menu do not use it. """

        self.results = []
        self.html_links = []
        self.text_links = []
        self.matrix_links = []
        self.link_lines = []
        self.eventFilterTT.set_positions([])

    def search_codebook(self):
        """ Codebook display with memos. """

        self._clear_coding_results()
        self.te = []
        self.ui.tableWidget.setColumnCount(0)
        self.ui.tableWidget.setRowCount(0)
        self.ui.checkBox_matrix_transpose.setChecked(False)
        self.ui.comboBox_matrix.setCurrentIndex(0)
        self.ui.splitter.setSizes([200, 400, 0])
        self.ui.listWidget_cases.clearSelection()
        self.ui.listWidget_files.clearSelection()
        self.ui.textEdit.clear()
        self.ui.textEdit.append(_("Codebook with memos\n=================\n"))

        # Select all code items under selected categories
        self.recursive_set_selected(self.ui.treeWidget.invisibleRootItem())
        cur = self.app.conn.cursor()
        results = []
        for i in self.ui.treeWidget.selectedItems():
            if i.text(1)[0:5] == "catid":
                cur.execute("select name, ifnull(memo,'') from code_cat where catid=?", [i.text(1)[6:]])
                res = cur.fetchone()
                if res is not None:
                    results.append([_("Category: "), res[0], res[1]])
            if i.text(1)[0:3] == 'cid':
                cur.execute("select name, ifnull(memo,''), color from code_name where cid=?", [i.text(1)[4:]])
                res = cur.fetchone()
                if res is not None:
                    results.append([_("Code: "), res[0], res[1], res[2]])
        for r in results:
            if len(r) == 3:  # categories have no color
                self.ui.textEdit.append(f"{r[0]}{r[1]}\n{r[2]}\n")
            else:
                cursor = self.ui.textEdit.textCursor()
                fmt = QtGui.QTextCharFormat()
                pos0 = doc_end_position(self.ui.textEdit)
                self.ui.textEdit.append(r[0] + r[1])
                cursor.setPosition(pos0, QtGui.QTextCursor.MoveMode.MoveAnchor)
                pos1 = doc_end_position(self.ui.textEdit)
                cursor.setPosition(pos1, QtGui.QTextCursor.MoveMode.KeepAnchor)
                brush = QBrush(QtGui.QColor(r[3]))
                fmt.setBackground(brush)
                text_brush = QBrush(QtGui.QColor(TextColor(r[3]).recommendation))
                fmt.setForeground(text_brush)
                cursor.setCharFormat(fmt)
                self.ui.textEdit.append(f"{r[2]}\n")
        self.enable_export_and_search_widgets()

    def search_annotations(self):
        """ Find and display annotations from selected text files. """

        self._clear_coding_results()
        self.te = []
        self.ui.tableWidget.setColumnCount(0)
        self.ui.tableWidget.setRowCount(0)
        self.ui.checkBox_matrix_transpose.setChecked(False)
        self.ui.comboBox_matrix.setCurrentIndex(0)
        self.ui.splitter.setSizes([200, 400, 0])

        # Get variables for search: search text, coders, codes, files,cases, attributes
        coder = self.ui.comboBox_coders.currentText()
        self.html_links = []  # For html file output with media
        search_text = self.ui.lineEdit.text()
        self.get_selected_files_and_cases()
        if self.file_ids_string == "":
            Message(self.app, _("Warning"), _("No files selected for annotations")).exec()
            return
        self.ui.treeWidget.clearSelection()
        self.ui.listWidget_cases.clearSelection()

        cur = self.app.conn.cursor()
        sql = "select anid, fid, source.name, pos0, pos1, annotation.memo, annotation.owner, annotation.date, "
        sql += "substr(fulltext, pos0 + 1, pos1 - pos0) as subtext "
        sql += "from annotation join source on source.id=annotation.fid "
        sql += f"where source.fulltext is not null and fid in ({self.file_ids_string}) "
        # Coder limiter
        values = []
        if coder != "":
            sql += " and annotation.owner=? "
            values.append(coder)
        if search_text != "":
            sql += " and instr(subtext, ?) > 0 "  # instr returns 0 when not found
            values.append(search_text)
        sql += " order by source.name, anid asc"
        if not values:
            cur.execute(sql)
        else:
            cur.execute(sql, values)
        res = cur.fetchall()
        annotes = []
        keys = "anid", "fid", "filename", "pos0", "pos1", "annotation", "owner", "date", "text"
        for row in res:
            annotes.append(dict(zip(keys, row)))

        self.ui.textEdit.clear()
        # Display search parameters
        self.ui.textEdit.append(_("Annotation search parameters") + "\n==========")
        if coder == "":
            self.ui.textEdit.append(_("Coder: All coders"))
        else:
            self.ui.textEdit.append(_("Coder: ") + coder)
        if search_text != "":
            self.ui.textEdit.append(_("Search text: ") + search_text)
        self.ui.textEdit.append(_("Files:"))
        cur.execute(
            "select name from source where id in (" + self.file_ids_string + ") and source.fulltext is not null order by name")
        res = cur.fetchall()
        file_txt = ""
        for r in res:
            file_txt += f"{r[0]}, "
        self.ui.textEdit.append(file_txt)
        self.ui.textEdit.append("==========")
        for a in annotes:
            txt = f"\n{_('File')}: {a['filename']} anid: {a['anid']} "
            txt += f"{_('DATE:')} {a['date'][0:10]} {_('Coder:')} {a['owner']}, "
            txt += f"{_('Position')}: {a['pos0']} - {a['pos1']}\n"
            txt += f"{_('TEXT')}: {a['text']}\n"
            txt += f"{_('ANNOTATION')}: {a['annotation']}"
            self.ui.textEdit.append(txt)
        self.enable_export_and_search_widgets()

    def select_attributes(self):
        """ Select files based on attribute selections.
        Attribute results are a dictionary of:
        first item is a Boolean AND or OR list item
        Followed by each attribute list item
        """

        # Clear ui, keeping the previous selection in case of Cancel
        previous_selection = (self.attribute_file_ids, self.attribute_case_ids, self.attribute_or_file_ids,
                              self.attributes_msg, self.ui.pushButton_attributeselect.toolTip())
        self.attribute_file_ids = []
        self.attribute_case_ids = []
        self.attribute_or_file_ids = []
        self.attributes_msg = ""
        self.ui.pushButton_attributeselect.setToolTip(_("Attributes"))
        self.ui.splitter.setSizes([300, 300, 0])
        # Remove any selected case or file ids
        self.file_ids_string = ""
        for i in range(self.ui.listWidget_files.count()):
            self.ui.listWidget_files.item(i).setSelected(False)
        self.case_ids_string = ""
        for i in range(self.ui.listWidget_cases.count()):
            self.ui.listWidget_cases.item(i).setSelected(False)

        attr_ui = DialogSelectAttributeParameters(self.app)
        attr_ui.fill_parameters(self.attributes)
        temp_attributes = deepcopy(self.attributes)
        self.attributes = []
        ok = attr_ui.exec()
        if not ok:
            self.attributes = temp_attributes
            self.ui.pushButton_attributeselect.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
            self.ui.pushButton_attributeselect.setToolTip(_("Attributes"))
            if self.attributes:
                self.ui.pushButton_attributeselect.setIcon(
                    qta.icon('mdi6.variable-box', options=[{'scale_factor': 1.3}]))
                (self.attribute_file_ids, self.attribute_case_ids, self.attribute_or_file_ids,
                 self.attributes_msg, tooltip) = previous_selection
                self.ui.pushButton_attributeselect.setToolTip(tooltip)
            return
        self._set_attribute_results(attr_ui)

    def _set_attribute_results(self, attr_ui):
        """ Keep the attributes, and the matching file and case ids, of the attribute selection dialog.
        Args:
            attr_ui : DialogSelectAttributeParameters
        """

        self.attribute_file_ids = []
        self.attribute_case_ids = []
        self.attribute_or_file_ids = []
        self.attributes_msg = ""
        # As List containing (1) list of attributes, within (2) [List of attributes, boolean type]
        self.attributes = attr_ui.parameters
        if len(self.attributes) == 1:  # The and /or boolean operator only
            self.attributes = []
            self.ui.pushButton_attributeselect.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.3}]))
            self.ui.pushButton_attributeselect.setToolTip(_("Attributes"))
            return
        self.ui.pushButton_attributeselect.setIcon(qta.icon('mdi6.variable-box', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_attributeselect.setToolTip(attr_ui.tooltip_msg)
        self.attributes_msg = attr_ui.tooltip_msg
        # Used ..?
        self.attribute_file_ids = attr_ui.result_file_ids
        self.attribute_case_ids = attr_ui.result_case_ids
        if self.attributes[0][0] == "BOOLEAN_OR":
            self.attribute_or_file_ids = attr_ui.select_attributes_file_ids()

    def _update_attribute_results(self):
        """ Match the selected attributes again, their values may have changed since the selection.
        Called by: search """

        names = [a[0] for a in self.attributes[1:]]
        attr_ui = DialogSelectAttributeParameters(self.app)
        attr_ui.match_parameters(self.attributes)
        self._set_attribute_results(attr_ui)
        current_names = [a[0] for a in self.attributes[1:]]
        missing = [name for name in names if name not in current_names]
        if missing:
            Message(self.app, _("Attribute not found"), _("Not found") + f": {', '.join(missing)}\n", "warning").exec()

    def search(self):
        """ Search for selected codings.
        There are four main search pathways.
        1:  file selection only.
        2: case selection combined with files selection. (No files selected presumes ALL files)
        3: attribute selection, which may include files or cases.
        4. codebook memo selection
        """

        memo_choice = self.ui.comboBox_memos.currentData()  # canonical key, translation-safe
        if memo_choice == "annotations":
            self.search_annotations()
            return
        if memo_choice == "codebook":
            self.search_codebook()
            return

        # Get variables for search: codes, files,cases, attribute file ids
        self.get_selected_files_and_cases()
        if self.attributes:
            self._update_attribute_results()

        # Select all code items under selected categories
        self.recursive_set_selected(self.ui.treeWidget.invisibleRootItem())
        items = self.ui.treeWidget.selectedItems()
        if len(items) == 0:
            msg = _("No codes have been selected.")
            Message(self.app, _('No codes'), msg, "warning").exec()
            return
        if self.file_ids_string == "" and self.case_ids_string == "" and self.attributes == []:
            msg = _("No files, cases found.")
            Message(self.app, _('Nothing selected'), msg, "warning").exec()
            return

        prog_dialog = QtWidgets.QProgressDialog(_("Running"), "", 1, 5, None)
        prog_dialog.setWindowTitle(_("Searching"))
        prog_dialog.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowCloseButtonHint)
        prog_dialog.setAutoClose(True)
        prog_dialog.setValue(1)
        prog_dialog.show()
        QtCore.QCoreApplication.processEvents()

        # Clear results output
        rows = self.ui.tableWidget.rowCount()
        for r in range(0, rows):
            self.ui.tableWidget.removeRow(0)
        self.ui.textEdit.clear()
        self.te = []
        self.html_links = []  # For html file output with media

        self.enable_export_and_search_widgets()

        # Add search terms to textEdit
        if memo_choice == "only_memos":
            self.ui.textEdit.insertPlainText(_("Only memos shown. Coded data not shown.") + "\n")
        if memo_choice == "only_coded":
            self.ui.textEdit.insertPlainText(_("Coded memos shown if available. Coded data not shown.") + "\n")
        self.ui.textEdit.insertPlainText(_("Search parameters") + "\n==========\n")
        coder = self.ui.comboBox_coders.currentText()
        if coder == "":
            self.ui.textEdit.insertPlainText(f"{_('Coding by: All coders')}\n")
        else:
            self.ui.textEdit.insertPlainText(f"{_('Coding by: ')}{coder}\n")
        codes_string = f"{_('Codes: ')}\n"
        codes_count = 0
        for i in items:
            if i.text(1)[0:3] == 'cid':
                codes_count += 1
                codes_string += i.text(0) + ". "
        codes_string += f"{_('Codes: ')}{codes_count} / {len(self.code_names)}"
        self.ui.textEdit.insertPlainText(codes_string)

        cur = self.app.conn.cursor()
        parameters_display = ""
        if self.attributes:
            parameters_display += f"\n{_('Attributes:')}\n {self.attributes_msg}\n"
            if not (self.attribute_file_ids or self.attribute_case_ids):
                parameters_display += _("No cases or files match attribute selection") + "\n"
        if self.attribute_file_ids or self.attribute_case_ids:
            self.file_ids_string = ""
            self.case_ids_string = ""
            for fid in self.attribute_file_ids:
                self.file_ids_string += f",{fid}"
            self.file_ids_string = self.file_ids_string[1:]
            for caseid in self.attribute_case_ids:
                self.case_ids_string += f",{caseid}"
            self.case_ids_string = self.case_ids_string[1:]

            for i in range(self.ui.listWidget_files.count()):
                self.ui.listWidget_files.item(i).setSelected(False)
            for i in range(self.ui.listWidget_cases.count()):
                self.ui.listWidget_cases.item(i).setSelected(False)

        if self.file_ids_string != "":
            parameters_display += _("\nFiles:\n")
            cur.execute(f"select name from source where id in ({self.file_ids_string}) order by name")
            res = cur.fetchall()
            for r in res:
                parameters_display += f"{r[0]}, "
            parameters_display += f"{_(' Files: ')} {len(res)} / {len(self.files)}"
        if self.case_ids_string != "":
            parameters_display += _("\nCases:\n")
            cur.execute(f"select name from cases where caseid in ({self.case_ids_string}) order by name")
            res = cur.fetchall()
            for r in res:
                parameters_display += f"{r[0]}, "
        self.ui.textEdit.insertPlainText(f"{parameters_display}\n")
        if self.ui.lineEdit.text() != "":
            self.ui.textEdit.insertPlainText(f"\n{_('Search text: ')} {self.ui.lineEdit.text()}\n")
        if self.ui.checkBox_linked_only.isChecked():
            self.ui.textEdit.insertPlainText(f"\n{_('Only coded segments that have links')}\n")
        self.ui.textEdit.insertPlainText("\n==========\n")

        # Get selected codes as comma separated String of cids
        code_ids_string = ""
        for i in items:
            if i.text(1)[0:3] == 'cid':
                code_ids_string += f",{i.text(1)[4:]}"
        code_ids_string = code_ids_string[1:]
        self.html_links = []
        self.results = []

        # FILES SEARCH, ALSO ATTRIBUTES FILE IDS SEARCH
        if self.file_ids_string != "" and self.case_ids_string == "":
            self.search_by_files(code_ids_string)
        # CASES AND FILES SEARCH
        # Default to all files if none are selected, otherwise limit to the selected files
        if self.case_ids_string != "":
            self.search_by_cases(code_ids_string)
            if self.attribute_or_file_ids:
                self._add_results_of_or_files(code_ids_string)

        QtCore.QCoreApplication.processEvents()
        prog_dialog.setValue(2)
        # Trim results for option: Only linked segments
        if self.ui.checkBox_linked_only.isChecked():
            linked_keys = get_linked_segment_keys(self.app)
            self.results = [r for r in self.results if self._segment_link_key(r) in linked_keys]
        # Trim results for option: Only coded memos
        if self.ui.comboBox_memos.currentData() in ("only_memos", "only_coded"):  # canonical key
            tmp = []
            for r in self.results:
                if r['coded_memo'] != "":
                    tmp.append(r)
            self.results = tmp
        # Organise results
        self.sort_search_results()
        self.fill_text_edit_with_search_results()
        # Clean up for next search. The attribute selection stays active, with its file and case ids.
        self.file_ids_string = ""
        self.case_ids_string = ""
        del prog_dialog

    def _add_results_of_or_files(self, code_ids:str):
        """ Add the codings of the files that meet a file attribute with 'or', unless already listed in a case.
        Called by search() after search_by_cases
        Args:
            code_ids : String comma separated ids
        """

        case_results = self.results
        listed_segments = {self._segment_link_key(r) for r in case_results}
        all_file_ids_string = self.file_ids_string
        self.file_ids_string = ",".join(str(fid) for fid in self.attribute_or_file_ids)
        self.results = []
        self.search_by_files(code_ids)
        self.results = case_results + [r for r in self.results if self._segment_link_key(r) not in listed_segments]
        self.file_ids_string = all_file_ids_string

    def search_by_files(self, code_ids:str):
        """ Search by files and if attributes file ids are selected.
        Called by search() if self.file_ids_string is not empty and self.case_ids_string is empty
        Args:
        code_ids : String comma separated ids
        """

        coder = self.ui.comboBox_coders.currentText()
        search_text = self.ui.lineEdit.text()
        important = self.ui.checkBox_important.isChecked()
        parameters = []
        cur = self.app.conn.cursor()
        # Coded text
        sql = "select code_name.name, color, source.name, pos0, pos1, seltext, "
        sql += "code_text.owner, fid, ifnull(code_text.memo,''), ifnull(code_name.memo,''), " \
               "ifnull(source.memo,''), ctid, code_name.cid "
        sql += " from code_text join code_name "
        sql += "on code_name.cid = code_text.cid join source on fid = source.id "
        sql += f"where code_name.cid in ({code_ids}) "
        sql += f"and source.id in ({self.file_ids_string}) "
        if coder != "":
            sql += " and code_text.owner=? "
            parameters.append(coder)
        if search_text != "":
            sql += " and seltext like ? "
            parameters.append("%" + str(search_text) + "%")
        if important:
            sql += " and code_text.important=1 "
        sql += " order by code_name.name, source.name, pos0"
        if not parameters:
            cur.execute(sql)
        else:
            cur.execute(sql, parameters)
        result = cur.fetchall()
        keys = 'codename', 'color', 'file_or_casename', 'pos0', 'pos1', 'text', 'coder', 'fid', 'coded_memo', \
            'codename_memo', 'source_memo', 'ctid', 'cid'
        for row in result:
            tmp = dict(zip(keys, row))
            tmp['result_type'] = 'text'
            tmp['file_or_case'] = "File"
            tmp['pretext'] = ""
            tmp['posttext'] = ""
            tmp['caseid'] = -1  # Need a placeholder if export vars is checked
            self.results.append(tmp)
        if self.ui.checkBox_text_context.isChecked():
            self.get_pretext_and_posttext()

        # Coded images
        parameters = []
        sql = "select code_name.name, color, source.name, x1, y1, width, height,"
        sql += "code_image.owner, source.mediapath, source.id, ifnull(code_image.memo,''), "
        sql += "code_name.memo, ifnull(source.memo,''), imid, code_name.cid, pdf_page "
        sql += " from code_image join code_name "
        sql += "on code_name.cid = code_image.cid join source on code_image.id = source.id "
        sql += f"where code_name.cid in ({code_ids}) "
        sql += f"and source.id in ({self.file_ids_string}) "
        if coder != "":
            sql += " and code_image.owner=? "
            parameters.append(coder)
        if search_text != "":
            sql += " and code_image.memo like ? "
            parameters.append("%" + str(search_text) + "%")
        if important:
            sql += " and code_image.important=1 "
        sql += " order by code_name.name, source.name, x1"
        if not parameters:
            cur.execute(sql)
        else:
            cur.execute(sql, parameters)
        result = cur.fetchall()
        keys = 'codename', 'color', 'file_or_casename', 'x1', 'y1', 'width', 'height', 'coder', 'mediapath', \
            'fid', 'coded_memo', 'codename_memo', 'source_memo', 'imid', 'cid', 'pdf_page'
        for row in result:
            tmp = dict(zip(keys, row))
            tmp['result_type'] = 'image'
            tmp['file_or_case'] = "File"
            tmp['caseid'] = -1  # Need a placeholder if export vars is checked
            self.results.append(tmp)

        # Coded audio and video, also looks for search_text in coded segment memo
        parameters = []
        sql = "select code_name.name, color, source.name, pos0, pos1, ifnull(code_av.memo,''), "
        sql += " code_av.owner, source.mediapath, source.id, ifnull(code_name.memo,''), ifnull(source.memo,''), " \
               "avid, code_name.cid"
        sql += " from code_av join code_name "
        sql += "on code_name.cid = code_av.cid join source on code_av.id = source.id "
        sql += f"where code_name.cid in ({code_ids}) "
        sql += f"and source.id in ({self.file_ids_string}) "
        if coder != "":
            sql += " and code_av.owner=? "
            parameters.append(coder)
        if search_text != "":
            sql += " and code_av.memo like ? "
            parameters.append("%" + str(search_text) + "%")
        if important:
            sql += " and code_av.important=1 "
        sql += " order by code_name.name, source.name, pos0"
        if not parameters:
            cur.execute(sql)
        else:
            cur.execute(sql, parameters)
        result = cur.fetchall()
        keys = 'codename', 'color', 'file_or_casename', 'pos0', 'pos1', 'coded_memo', 'coder', 'mediapath', 'fid', \
            'codename_memo', 'source_memo', 'avid', 'cid'
        for row in result:
            tmp = dict(zip(keys, row))
            tmp['result_type'] = 'av'
            tmp['file_or_case'] = "File"
            text_ = str(tmp['file_or_casename']) + " "
            if len(tmp['coded_memo']) > 0:
                text_ += "\nMEMO: " + tmp['coded_memo']
            text_ += " " + msecs_to_hours_mins_secs(tmp['pos0']) + " - " + msecs_to_hours_mins_secs(tmp['pos1'])
            tmp['text'] = text_
            tmp['caseid'] = -1  # Need a placeholder if export vars is checked
            self.results.append(tmp)

    def search_by_cases(self, code_ids:str):
        """ Search by cases and if attributes file ids are selected.
        Called by search() if self.case_ids_string is not empty.
        Also uses self.file_ids_string to limit results.
        Unlike search_by_files, the results by case also include a 'filename' key value.
        This is used when exporting Excel (XLSX) and CSV spreadsheet data, so that case name and file name are displayed.
        Args:
            code_ids : String comma separated ids
        """

        coder = self.ui.comboBox_coders.currentText()
        search_text = self.ui.lineEdit.text()
        important = self.ui.checkBox_important.isChecked()
        cur = self.app.conn.cursor()
        parameters = []

        # Coded text
        sql = "select code_name.name, color, cases.name, cases.caseid, "
        sql += "code_text.pos0, code_text.pos1, seltext, code_text.owner, code_text.fid, "
        sql += "ifnull(cases.memo,''), ifnull(code_text.memo,''), ifnull(code_name.memo,''), "
        sql += "ifnull(source.memo,''), ctid, code_name.cid, source.name "
        sql += "from code_text join code_name on code_name.cid = code_text.cid "
        sql += "join (case_text join cases on cases.caseid = case_text.caseid) on "
        sql += "code_text.fid = case_text.fid "
        sql += "join source on source.id=code_text.fid "
        sql += f"where code_name.cid in ({code_ids}) "
        sql += f"and case_text.caseid in ({self.case_ids_string}) "
        if self.file_ids_string != "":
            sql += f" and code_text.fid in ({self.file_ids_string})"
        sql += "and (code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1)"
        if coder != "":
            sql += " and code_text.owner=? "
            parameters.append(coder)
        if search_text != "":
            sql += " and seltext like ? "
            parameters.append("%" + str(search_text) + "%")
        if important:
            sql += " and code_text.important=1 "
        sql += " order by code_name.name, cases.name"
        if not parameters:
            cur.execute(sql)
        else:
            cur.execute(sql, parameters)
        results = cur.fetchall()
        keys = 'codename', 'color', 'file_or_casename', 'caseid', 'pos0', 'pos1', 'text', 'coder', 'fid', \
            'case_memo', 'coded_memo', 'codename_memo', 'source_memo', 'ctid', 'cid', 'filename'
        for row in results:
            tmp = dict(zip(keys, row))
            tmp['result_type'] = 'text'
            tmp['file_or_case'] = "Case"
            tmp['pretext'] = ""
            tmp['posttext'] = ""
            self.results.append(tmp)
        if self.ui.checkBox_text_context.isChecked():
            self.get_pretext_and_posttext()

        # Coded images
        parameters = []
        sql = "select code_name.name, color, cases.name, cases.caseid, "
        sql += "x1, y1, width, height, code_image.owner,source.mediapath, source.id, "
        sql += "ifnull(code_image.memo,''), ifnull(cases.memo,''), ifnull(code_name.memo,''), "
        sql += "ifnull(source.memo,''), imid, code_name.cid, source.name, pdf_page "
        sql += "from code_image join code_name on code_name.cid = code_image.cid "
        sql += "join (case_text join cases on cases.caseid = case_text.caseid) on "
        sql += "code_image.id = case_text.fid "
        sql += " join source on case_text.fid = source.id "
        sql += f"where code_name.cid in ({code_ids}) "
        sql += f"and case_text.caseid in ({self.case_ids_string}) "
        if self.file_ids_string != "":
            sql += f" and source.id in ({self.file_ids_string})"
        if coder != "":
            sql += " and code_image.owner=? "
            parameters.append(coder)
        if search_text != "":
            sql += " and code_image.memo like ? "
            parameters.append("%" + str(search_text) + "%")
        if important:
            sql += " and code_image.important=1 "
        sql += " order by code_name.name, cases.name"
        if not parameters:
            cur.execute(sql)
        else:
            cur.execute(sql, parameters)
        image_results = cur.fetchall()
        keys = ('codename', 'color', 'file_or_casename', 'caseid', 'x1', 'y1', 'width', 'height', 'coder',
                'mediapath', 'fid', 'coded_memo', 'case_memo', 'codename_memo', 'source_memo', 'imid', 'cid',
                'filename', 'pdf_page')
        listed_areas = set()  # A case with several text portions of a pdf returns each coded area once per portion
        for row in image_results:
            tmp = dict(zip(keys, row))
            if (tmp['imid'], tmp['caseid']) in listed_areas:
                continue
            listed_areas.add((tmp['imid'], tmp['caseid']))
            tmp['result_type'] = 'image'
            tmp['file_or_case'] = "Case"
            self.results.append(tmp)

        # Coded audio and video
        parameters = []
        av_sql = "select distinct code_name.name, color, cases.name as case_name, cases.caseid, "
        av_sql += "code_av.pos0, code_av.pos1, code_av.owner,source.mediapath, source.id, "
        av_sql += "ifnull(code_av.memo,'') as coded_memo, ifnull(cases.memo,'') as case_memo, "
        av_sql += "ifnull(code_name.memo,''), ifnull(source.memo,''), avid, "
        av_sql += "code_name.cid, source.name "
        av_sql += "from code_av join code_name on code_name.cid = code_av.cid "
        av_sql += "join (case_text join cases on cases.caseid = case_text.caseid) on "
        av_sql += "code_av.id = case_text.fid "
        av_sql += " join source on case_text.fid = source.id "
        av_sql += f"where code_name.cid in ({code_ids}) "
        av_sql += f"and case_text.caseid in ({self.case_ids_string}) "
        if self.file_ids_string != "":
            av_sql += f" and source.id in ({self.file_ids_string})"
        if coder != "":
            av_sql += " and code_av.owner=? "
            parameters.append(coder)
        if search_text != "":
            av_sql += " and code_av.memo like ? "
            parameters.append("%" + str(search_text) + "%")
        if important:
            av_sql += " and code_av.important=1 "  # was sql, should target av_sql
        av_sql += " order by code_name.name, cases.name"  # was sql, should target av_sql
        if not parameters:
            cur.execute(av_sql)
        else:
            cur.execute(av_sql, parameters)
        av_results = cur.fetchall()
        keys = 'codename', 'color', 'file_or_casename', 'caseid', 'pos0', 'pos1', 'coder', 'mediapath', \
            'fid', 'coded_memo', 'case_memo', 'codename_memo', 'source_memo', 'avid', 'cid', 'filename'
        for row in av_results:
            tmp = dict(zip(keys, row))
            tmp['result_type'] = 'av'
            tmp['file_or_case'] = "Case"
            tmp_text = f"{tmp['file_or_casename']} "
            if len(tmp['coded_memo']) > 0:
                tmp_text += f"\nMEMO: {tmp['coded_memo']}"
            tmp_text += f" {msecs_to_hours_mins_secs(tmp['pos0'])} - {msecs_to_hours_mins_secs(tmp['pos1'])}"
            tmp['text'] = tmp_text
            self.results.append(tmp)

    def sort_search_results(self):
        """ Sort results by alphabet or by code count, ascending or descending. """

        sort_by = self.ui.comboBox_sort.currentData()  # canonical key, translation-safe
        if sort_by == "az":
            self.results = sorted(self.results, key=lambda i_: i_['codename'])
            return
        if sort_by == "za":
            self.results = sorted(self.results, key=lambda i_: i_['codename'], reverse=True)
            return

        # Sort alphabetically by category hierarchy (root>...>nearest), fallback to codename
        if sort_by in ("Category az", "Category za"):  # items not yet in the .ui
            def category_sort_key(item):
                hierarchy = self.categories_of_code(item['cid'])
                # categories_of_code returns nearest-first, reverse for root-first ordering
                hierarchy_str = " > ".join(reversed(hierarchy)) if hierarchy else ""
                # Items without category get an empty hierarchy_str -> grouped together,
                # then sorted by codename within that group.
                return (hierarchy_str.lower(), item['codename'].lower())
            reverse_order = (sort_by == "Category za")  # descending when Z - a
            self.results = sorted(self.results, key=category_sort_key, reverse=reverse_order)
            return

        if sort_by == "Images vertically":
            """ Sort images by image results first then other results types (text, A/V) later. 
            Images are sorted vertically by filename, pdf page number (None ofr other image types), then y axis. """
            tmp_results = [item for item in self.results if item['result_type'] == "image"]
            other_results = [item for item in self.results if item['result_type'] != "image"]
            self.results = sorted(tmp_results, key=lambda x: (x['file_or_casename'], x['pdf_page'] if x['pdf_page'] is not None else 0, x['y1'])) 
            self.results += other_results
            return

        if sort_by == "AV timeline":
            """ Sort A/V by A/V results first then other results types (images, text) later. 
            A/V segments are sorted by filename, then msecs ascending. """
            tmp_results = [item for item in self.results if item['result_type'] == "av"]
            other_results = [item for item in self.results if item['result_type'] != "av"]
            self.results = sorted(tmp_results, key=lambda x: (x['file_or_casename'], x['pos0'])) + other_results 
            return
        
        # Order code names by frequency
        # Get unique code names
        tmp_names = [r['codename'] for r in self.results]
        codenames = list(set(tmp_names))
        # Create list dictionary of code name and code count
        name_and_count = []
        for codename in codenames:
            count = 0
            for r in self.results:
                if r['codename'] == codename:
                    count += 1
            name_and_count.append({'codename': codename, 'count': count})
        tmp_results = []
        if sort_by == "Frequency ascending":
            small_to_large = sorted(name_and_count, key=lambda d: d['count'])
            for s in small_to_large:
                for r in self.results:
                    if s['codename'] == r['codename']:
                        tmp_results.append(r)
            self.results = tmp_results
            return
        if sort_by == "Frequency descending":
            large_to_small = sorted(name_and_count, key=lambda d: d['count'], reverse=True)
            for s in large_to_small:
                for r in self.results:
                    if s['codename'] == r['codename']:
                        tmp_results.append(r)
            self.results = tmp_results
            return

    def get_pretext_and_posttext(self):
        """ Get surrounding text 100 - 300 characters. See Settings for options.
        When context checkbox is checked """

        cur = self.app.conn.cursor()
        sql = "select fulltext from source where id=?"
        for r in self.results:
            cur.execute(sql, [r['fid']])
            fulltext = cur.fetchone()
            if fulltext is None:
                continue
            # This is the easiest way to work with emojis in text
            text_edit = QtWidgets.QPlainTextEdit(fulltext[0])
            # Pre text
            if r['pos0'] > self.app.settings['report_text_context_characters']:
                pre_text_start = r['pos0'] - self.app.settings['report_text_context_characters']
            else:
                pre_text_start = 0
                pre_text_length = r['pos0']
            if pre_text_start < 0:
                pre_text_start = 0
            cursor = text_edit.textCursor()
            cursor.setPosition(pre_text_start)
            cursor.setPosition(r['pos0'], QtGui.QTextCursor.MoveMode.KeepAnchor)
            r['pretext'] = cursor.selectedText()
            # Post text
            cursor = text_edit.textCursor()
            cursor.setPosition(r['pos1'])
            # Clamp to the document end, an out of range position does not move the cursor
            post_text_end = min(r['pos1'] + self.app.settings['report_text_context_characters'],
                                doc_end_position(text_edit))
            r['posttext'] = ""
            if r['pos1'] < post_text_end:
                cursor.setPosition(post_text_end, QtGui.QTextCursor.MoveMode.KeepAnchor)
                r['posttext'] = cursor.selectedText()

        # OLD - ERROR WITH EMOJIs
        '''for r in self.results:
            # Pre text
            pre_text_length = self.app.settings['report_text_context_characters']
            if r['pos0'] > pre_text_length - 1:
                pre_text_start = r['pos0'] - pre_text_length + 1  # sqlite strings start at 1 not 0
            else:
                pre_text_start = 1  # sqlite strings start at 1 not 0
                pre_text_length = r['pos0']  # sqlite strings start at 1 not 0, so this length is OK
            if pre_text_start < 1:
                pre_text_start = 1
            sql = "select substr(fulltext,?,?) from source where id=?"
            cur.execute(sql, [pre_text_start, pre_text_length, r['fid']])
            res_pre = cur.fetchone()
            if res_pre is not None:
                r['pretext'] = res_pre[0]
            # Post text
            post_text_start = r['pos1'] + 1  # sqlite strings start at 1 not 0
            post_text_length = self.app.settings['report_text_context_characters']
            sql = "select substr(fulltext,?,?) from source where id=?"
            cur.execute(sql, [post_text_start, post_text_length, r['fid']])
            res_post = cur.fetchone()
            if res_post is not None:
                r['posttext'] = res_post[0]'''

    def text_code_count_and_percent(self):
        """ First part of results, fill code counts and text percentages.
        Text percentages is total of coded text divided by total of text source characters. """

        # Get file text lengths for the text files from the files in the results
        file_ids = []
        code_names = []
        for r in self.results:
            if r['result_type'] == 'text':
                file_ids.append(r['fid'])
                code_names.append(r['codename'])
        file_ids = list(set(file_ids))
        code_names = list(set(code_names))
        code_names.sort()
        cur = self.app.conn.cursor()
        sql = "select id, length(fulltext), name from source where fulltext is not null and id=? order by name"
        file_lengths = []
        for id_ in file_ids:
            cur.execute(sql, [id_])
            res = cur.fetchone()
            res_dict = {"fid": res[0], "length": res[1], "filename": res[2]}
            file_lengths.append(res_dict)
        # Stats results dictionary preparation
        stats = []
        for c in code_names:
            for f in file_lengths:
                stats.append({'codename': c, 'fid': f['fid'], 'filetextlength': f['length'],
                              'filename': f['filename'], 'codecount': 0,
                              'codetextlength': 0, 'percent': 0})
        # Stats results calculated
        """
        {codename , color , file_or_casename , pos0 , pos1 , text , coder, fid, 
        coded_memo codename_memo, source_memo, result_type, file_or_case': 'File'}
        """
        for st in stats:
            for r in self.results:
                if r['result_type'] == 'text' and st['codename'] == r['codename'] and st['fid'] == r['fid']:
                    st['codecount'] += 1
                    st['codetextlength'] += len(r['text'])
                    # 2 decimal places
                    st['percent'] = round((st['codetextlength'] / st['filetextlength']) * 100, 2)
        final_stats = []
        for st in stats:
            if st['codecount'] > 0:
                final_stats.append(st)
        msg = _("Text code statistics:")
        for st in final_stats:
            msg += f"\n{st['codename']} | {st['filename']} | {_('Count:')} {st['codecount']} | "
            msg += f"{_('Percent of file:')} {st['percent']}%"
        msg += "\n========"
        if len(final_stats) == 0:
            msg = ""
        return stats, msg

    def image_code_count_and_percent(self):
        """ First part of results, fill code counts and image percentages.
        Image percentages is total of coded area divided by total of Image source area. """

        # Get file area for each image
        file_ids = []
        code_names = []
        for r in self.results:
            if r['result_type'] == 'image':
                file_ids.append(r['fid'])
                code_names.append(r['codename'])
        file_ids = list(set(file_ids))
        code_names = list(set(code_names))
        code_names.sort()
        cur = self.app.conn.cursor()
        sql = "select id, name, mediapath from source where id=? order by name"
        file_areas = []
        for id_ in file_ids:
            cur.execute(sql, [id_])
            res = cur.fetchone()
            abs_path = ""
            w, h = 1, 1
            area_total = None
            if 'images:' == res[2][0:7]:
                abs_path = res[2][7:]
            elif 'docs:' == res[2][0:5]:
                abs_path = res[2][5:]
            else:
                abs_path = self.app.project_path + res[2]
                if res[2][0:6] == '/docs/':
                    abs_path = self.app.project_path + "/documents/" + res[2][6:]
            if res[2].lower().endswith(".pdf"):
                # Area of a PDF: sum of its pages' areas in points, the same unit the
                # coded areas are stored in (pdf_page). PIL cannot open PDFs
                # (uncaught UnidentifiedImageError: report crash).
                try:
                    pymu_pdf = pymupdf.open(abs_path)
                    try:
                        area_total = sum(p.rect.width * p.rect.height for p in pymu_pdf)
                    finally:
                        pymu_pdf.close()
                except Exception as err:
                    logger.warning(str(err))
            else:
                try:
                    image = Image.open(abs_path)
                    w, h = image.size
                except (FileNotFoundError, PIL.UnidentifiedImageError, Image.DecompressionBombError) as err:
                    logger.warning(str(err))
            if area_total is None or area_total <= 0:
                area_total = w * h
            res_dict = {"fid": res[0], "area": area_total, "filename": res[1]}
            file_areas.append(res_dict)

        # Stats results dictionary preparation
        stats = []
        for c in code_names:
            for f in file_areas:
                stats.append({'codename': c, 'fid': f['fid'], 'filearea': f['area'],
                              'filename': f['filename'], 'codecount': 0,
                              'codedarea': 0, 'percent': 0})
        # Stats results calculated
        for st in stats:
            for r in self.results:
                if r['result_type'] == 'image' and st['codename'] == r['codename'] and st['fid'] == r['fid']:
                    st['codecount'] += 1
                    st['codedarea'] += r['width'] * r['height']
                    # 2 decimal places
                    st['percent'] = round((st['codedarea'] / st['filearea']) * 100, 2)
        final_stats = []
        for st in stats:
            if st['codecount'] > 0:
                final_stats.append(st)
        msg = _("Image code statistics:")
        for st in final_stats:
            msg += f"\n{st['codename']} | {st['filename']} | {_('Count:')} {st['codecount']} | "
            msg += f"{_('Percent of file:')} {st['percent']}%"
        msg += "\n========"
        if len(final_stats) == 0:
            msg = ""
        return stats, msg

    def av_code_count_and_percent(self):
        """ First part of results, fill code counts and AV percentages.
        AV percentages is total of coded text divided by total of AV source duration. """

        # Get file lengths
        file_ids = []
        code_names = []
        for r in self.results:
            if r['result_type'] == 'av':
                file_ids.append(r['fid'])
                code_names.append(r['codename'])
        file_ids = list(set(file_ids))
        code_names = list(set(code_names))
        code_names.sort()
        cur = self.app.conn.cursor()
        sql = "select id, name, mediapath from source where id=? order by name"
        file_lengths = []
        erroneous_msecs = False
        for id_ in file_ids:
            cur.execute(sql, [id_])
            res = cur.fetchone()
            abs_path = ""
            if 'audio:' == res[2][0:6]:
                abs_path = res[2][6:]
            elif 'video:' == res[2][0:6]:
                abs_path = res[2][6:]
            else:
                abs_path = self.app.project_path + res[2]
            msecs = 1  # Default erroneous value for media duration
            if vlc:
                try:
                    instance = vlc.Instance()
                except NameError as name_err:
                    logger.error(f"vlc.Instance: {name_err}")
                    instance = None
                    erroneous_msecs = True
                if instance:
                    try:
                        media = instance.media_new(abs_path)
                        media.parse()
                        msecs = media.get_duration()
                    except FileNotFoundError:
                        erroneous_msecs = True
                    # VLC does not raise for a missing file, it gives -1 or 0
                    if not os.path.isfile(abs_path) or msecs <= 0:
                        erroneous_msecs = True
                        msecs = 1
            else:
                erroneous_msecs = True
            res_dict = {"fid": res[0], "file_duration": msecs, "filename": res[1]}
            file_lengths.append(res_dict)
        # Stats results dictionary preparation
        stats = []
        for c in code_names:
            for f in file_lengths:
                stats.append({'codename': c, 'fid': f['fid'], 'file_duration': f['file_duration'],
                              'filename': f['filename'], 'codecount': 0,
                              'coded_duration': 0, 'percent': 0})
        # Stats results calculated
        for st in stats:
            for r in self.results:
                if r['result_type'] == 'av' and st['codename'] == r['codename'] and st['fid'] == r['fid']:
                    st['codecount'] += 1
                    st['coded_duration'] += r['pos1'] - r['pos0']
                    # 2 decimal places
                    st['percent'] = round((st['coded_duration'] / st['file_duration']) * 100, 2)
        final_stats = []
        for st in stats:
            if st['codecount'] > 0:
                final_stats.append(st)
        msg = _("A/V code statistics:")
        for st in final_stats:
            msg += f"\n{st['codename']} | {st['filename']} | {_('Count:')} {st['codecount']} | "
            if not erroneous_msecs:
                msg += f"{_('Percent of file:')} {st['percent']}%"
            else:
                msg += _("Percent of file: Unknown. Either VLC not installer or file not found.")
        msg += "\n========"
        if len(final_stats) == 0:
            msg = ""
        return stats, msg

    def fill_text_edit_stats_results(self):
        """ Fill text edit with statistics for codes.
         As total counts and count and percent per file. """

        text_stats, text_msg = self.text_code_count_and_percent()
        img_stats, img_msg = self.image_code_count_and_percent()
        av_stats, av_msg = self.av_code_count_and_percent()
        counts = []
        for s in text_stats:
            counts.append(s['codename'])
        for s in img_stats:
            counts.append(s['codename'])
        for s in av_stats:
            counts.append(s['codename'])
        counts = list(set(counts))
        counts.sort()
        # Display code count totals
        msg = ""
        total_count = 0
        for c in counts:
            count = 0
            for s in text_stats:
                if s['codename'] == c:
                    count += s['codecount']
            for s in img_stats:
                if s['codename'] == c:
                    count += s['codecount']
            for s in av_stats:
                if s['codename'] == c:
                    count += s['codecount']
            msg += "\n" + c + " : " + str(count)
            total_count += count
        msg = f"{_('Code count totals')}: {total_count}\n============{msg}"
        msg += "\n============"
        self.ui.textEdit.append(msg)
        if text_msg != "":
            self.ui.textEdit.append(text_msg)
        if img_msg != "":
            self.ui.textEdit.append(img_msg)
        if av_msg != "":
            self.ui.textEdit.append(av_msg)

    def search_results_next(self):
        """ Search textedit results for text """

        search_text = self.ui.lineEdit_search_results.text()
        if search_text == "":
            return
        if self.ui.textEdit.toPlainText() == "":
            return
        if self.ui.textEdit.textCursor().position() >= doc_end_position(self.ui.textEdit):
            cursor = self.ui.textEdit.textCursor()
            cursor.setPosition(0, QtGui.QTextCursor.MoveMode.MoveAnchor)
            self.ui.textEdit.setTextCursor(cursor)
        te_text = self.ui.textEdit.toPlainText()
        pattern = None
        flags = 0
        try:
            pattern = re.compile(search_text, flags)
        except re.error as err:
            logger.warning('re error Bad escape ' + str(err))
        if pattern is None:
            return
        for match in pattern.finditer(te_text):
            # Python indexes by code point, Qt by UTF-16 unit
            start = doc_position_from_index(te_text, match.start())
            end = doc_position_from_index(te_text, match.end())
            if start > self.ui.textEdit.textCursor().position():
                cursor = self.ui.textEdit.textCursor()
                cursor.setPosition(start, QtGui.QTextCursor.MoveMode.MoveAnchor)
                cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
                self.ui.textEdit.setTextCursor(cursor)
                break

    def fill_text_edit_with_search_results(self):
        """ The textEdit.document is filled with the search results.
        Results are drawn from the textEdit.document to fill reports in .txt and .odt formats.
        Results are drawn from the textEdit.document and html_links variable to fill reports in html format.
        Results are drawn from self.text_results, self.image_results and self.av_results to prepare a csv file.
        The results are converted from tuples to dictionaries.
        As results are added to the textEdit, positions for the headings (code, file, codername) are recorded for
        right-click context menu to display contextualised coding in another dialog.
        """

        self.text_links = []
        self.matrix_links = []
        self.link_lines = []
        # Links are read once for all results, and kept on each result for the csv and xlsx exports
        show_links = self.ui.checkBox_show_links.isChecked()
        links_by_segment = {}
        if show_links:
            links_by_segment = get_links_of_segments(self.app, [self._segment_link_key(r) for r in self.results])
        if self.ui.checkBox_show_stats.isChecked():
            self.fill_text_edit_stats_results()

        # Add textedit positioning for context on clicking appropriate heading in results
        # Fill text edit with heading, text, image or
        fmt_normal = QtGui.QTextCharFormat()
        fmt_normal.setFontWeight(QtGui.QFont.Weight.Normal)
        fmt_bold = QtGui.QTextCharFormat()
        fmt_bold.setFontWeight(QtGui.QFont.Weight.Bold)
        fmt_italic = QtGui.QTextCharFormat()
        fmt_italic.setFontItalic(True)
        fmt_larger = QtGui.QTextCharFormat()
        fmt_larger.setFontPointSize(self.app.settings['docfontsize'] + 2)
        memo_key = self.ui.comboBox_memos.currentData()  # canonical key, translation-safe

        for i, row in enumerate(self.results):
            self.heading(row)
            # Add code memo
            if row['coded_memo'] != "" and memo_key in ("only_memos", "only_coded"):
                self.ui.textEdit.insertPlainText("\n")
                self.ui.textEdit.insertPlainText(row['coded_memo'] + "\n")

            # Add Overlaps notice, if present and non-empty
            if row.get('overlaps'):  # skip when 'overlaps' is missing OR empty string
                self.ui.textEdit.insertPlainText(row['overlaps'] + "\n")

            if row['result_type'] == 'text' and memo_key not in ("only_memos", "only_coded"):
                cursor = self.ui.textEdit.textCursor()
                pos0 = doc_end_position(self.ui.textEdit)
                self.ui.textEdit.insertPlainText("\n")
                self.ui.textEdit.insertPlainText(row['pretext'])
                pos1 = doc_end_position(self.ui.textEdit)
                cursor.setPosition(pos0, QtGui.QTextCursor.MoveMode.MoveAnchor)
                cursor.setPosition(pos1, QtGui.QTextCursor.MoveMode.KeepAnchor)
                cursor.setCharFormat(fmt_normal)
                self.ui.textEdit.insertPlainText("\n")  # separator before coded segment
                pos0 = doc_end_position(self.ui.textEdit)
                self.ui.textEdit.insertPlainText(row['text'])
                pos1 = doc_end_position(self.ui.textEdit)
                cursor.setPosition(pos0, QtGui.QTextCursor.MoveMode.MoveAnchor)
                cursor.setPosition(pos1, QtGui.QTextCursor.MoveMode.KeepAnchor)
                if self.ui.checkBox_text_context.isChecked() and self.app.settings[
                    'report_text_context_style'] == 'Bold':
                    cursor.setCharFormat(fmt_bold)
                if self.ui.checkBox_text_context.isChecked() and self.app.settings[
                    'report_text_context_style'] == 'Italic':
                    cursor.setCharFormat(fmt_italic)
                if self.ui.checkBox_text_context.isChecked() and self.app.settings[
                    'report_text_context_style'] == 'Bigger':
                    cursor.setCharFormat(fmt_larger)
                self.ui.textEdit.insertPlainText("\n")  # separator after coded segment
                pos0 = doc_end_position(self.ui.textEdit)
                self.ui.textEdit.insertPlainText(row['posttext'])
                pos1 = doc_end_position(self.ui.textEdit)
                cursor.setPosition(pos0, QtGui.QTextCursor.MoveMode.MoveAnchor)
                cursor.setPosition(pos1, QtGui.QTextCursor.MoveMode.KeepAnchor)
                if self.ui.checkBox_text_context.isChecked():
                    cursor.setCharFormat(fmt_normal)
                if memo_key != "only_coded":
                    self.ui.textEdit.insertPlainText("\n")
                if row['coded_memo'] != "" and memo_key in ("also_code", "also_coded", "also_all"):  # also_all shows coded_memo
                    self.ui.textEdit.insertPlainText(f"{_('MEMO:')} {row['coded_memo']}\n")
            if row['result_type'] == 'image' and memo_key not in ("only_memos", "only_coded"):
                self.put_image_into_textedit(row, i, self.ui.textEdit)
            if row['result_type'] == 'av' and memo_key not in ("only_memos", "only_coded"):
                self.ui.textEdit.insertPlainText(f"\n{row['text']}\n")
                # Added in display order, so the html export puts each player under its own heading
                self.html_links.append(self._av_html_link(row))

            # File reference, below the coded memo
            self.insert_reference(row)

            # Show co-ocurrences after coded memo (skip on memo-only modes for consistency)
            if memo_key not in ("only_memos", "only_coded"):  # hide co-occurrences in memo-only modes
                overlaps = self.get_cooccurring_codes(row)  # Adds ctids, imids, avids of the overlaps as Dict{[list]}
                if overlaps:
                    self.ui.textEdit.insertPlainText(f"{_('Overlapping codes:')} [{', '.join(overlaps)}]\n")

            # Links to other coded segments, at the end of the result
            if show_links:
                row['segment_links'] = links_by_segment.get(self._segment_link_key(row), [])
                self._insert_segment_links(row)
            else:
                row.pop('segment_links', None)

            self.text_links.append(row)
        self.eventFilterTT.set_positions(self.text_links + self.link_lines)

        # Fill matrix or clear third splitter pane.
        self.ui.tableWidget.setColumnCount(0)
        self.ui.tableWidget.setRowCount(0)
        matrix_key = self.ui.comboBox_matrix.currentData()  # canonical key, translation-safe

        if matrix_key in (None, ""):
            self.ui.splitter.setSizes([200, 400, 0])
            return
        # Categories by case, Top categories by case, Codes by case
        case_results = [r for r in self.results if r['file_or_case'] == 'Case']
        if self.case_ids_string == "" and matrix_key in ("top_cat_case", "cat_case", "codes_case"):
            Message(self.app, _("No case matrix"), _("Cases not selected")).exec()
            self.ui.splitter.setSizes([200, 400, 0])
            return
        if self.case_ids_string != "" and matrix_key == "top_cat_case":
            self.matrix_by_top_categories(case_results, self.case_ids_string, "case")
        if self.case_ids_string == "" and matrix_key == "top_cat_file":
            self.matrix_by_top_categories(self.results, self.file_ids_string)
        # Top categories BY FILE for SELECTED CASES
        if self.case_ids_string != "" and matrix_key == "top_cat_file":
            file_results, file_ids = self._case_results_as_file_results()
            self.matrix_by_top_categories(file_results, file_ids)
        if self.case_ids_string != "" and matrix_key == "cat_case":
            self.matrix_by_categories(case_results, self.case_ids_string, "case")
        if self.case_ids_string == "" and matrix_key == "cat_file":
            self.matrix_by_categories(self.results, self.file_ids_string)
        # Categories BY FILE for SELECTED CASES
        if self.case_ids_string != "" and matrix_key == "cat_file":
            file_results, file_ids = self._case_results_as_file_results()
            self.matrix_by_categories(file_results, file_ids)

        if self.case_ids_string != "" and matrix_key == "codes_case":
            self.matrix_by_codes(case_results, self.case_ids_string, "case")
        if self.case_ids_string == "" and matrix_key == "codes_file":
            self.matrix_by_codes(self.results, self.file_ids_string)
        # Codes BY FILE for SELECTED CASES
        if self.case_ids_string != "" and matrix_key == "codes_file":
            file_results, file_ids = self._case_results_as_file_results()
            self.matrix_by_codes(file_results, file_ids)
        self.ui.splitter.setSizes([100, 100, 500])

    def _case_results_as_file_results(self) -> tuple[list[dict[str, Any]], str]:
        """ Copy of case results labelled by file, for the file matrices of selected cases.
        A copy, so the report results and their exports keep the cases.
        Returns:
            results copy, comma separated file ids
        """

        files_id_name = self.app.get_filenames()
        file_results = deepcopy(self.results)
        file_ids = []
        for r in file_results:
            file_ids.append(r['fid'])
            r['file_or_case'] = 'File'
            for f in files_id_name:
                if f['id'] == r['fid']:
                    r['file_or_casename'] = f['name']
        return file_results, str(list(set(file_ids)))[1:-1]  # Remove '[' ']'

    def put_image_into_textedit(self, img:dict[str, Any], counter:int, text_edit):
        """ Scale image, add resource to document, insert image.
        Extra work for pdf images.
        Args:
            img:
            counter: Integer
            text_edit:QtWidget
        """

        text_edit.append("\n")
        path_ = self.app.project_path + img['mediapath']
        if img['mediapath'][0:7] == "images:":
            path_ = img['mediapath'][7:]
        image = None
        # Detect the PDF by mediapath (areas from older imports may have pdf_page
        # NULL; they belong to page 0, same normalization as the image coding view).
        if img['mediapath'].lower().endswith(".pdf"):
            pdf_page_ = img['pdf_page'] if img['pdf_page'] is not None else 0
            pdf_path = ""
            if img['mediapath'][:6] == "/docs/":
                pdf_path = f"{self.app.project_path}/documents/{img['mediapath'][6:]}"
            if img['mediapath'][:5] == "docs:":
                pdf_path = img['mediapath'][5:]
            # In-memory render, identity matrix (1 point = 1 pixel, the stored
            # scale), only the needed page and the document closed.
            try:
                pymu_pdf = pymupdf.open(pdf_path)
                try:
                    if 0 <= pdf_page_ < len(pymu_pdf):
                        page = pymu_pdf.load_page(pdf_page_)
                        pix = page.get_pixmap(alpha=False, annots=False)  # PDF highlights/notes not painted
                        image = QtGui.QImage(pix.samples, pix.width, pix.height, pix.stride,
                                             QtGui.QImage.Format.Format_RGB888).copy()
                finally:
                    pymu_pdf.close()
            except Exception as err:
                logger.warning(f"put_image_into_textedit pdf: {pdf_path} {err}")
            if image is None:
                return
        document = text_edit.document()
        if image is None:
            image = QtGui.QImageReader(path_).read()
        image = image.copy(int(img['x1']), int(img['y1']), int(img['width']), int(img['height']))
        # Scale to max 400 wide or high. perhaps add option to change maximum limit?
        scaler_w = 1.0
        scaler_h = 1.0
        if image.width() > 400:
            scaler_w = 400 / image.width()
        if image.height() > 400:
            scaler_h = 400 / image.height()
        if scaler_w < scaler_h:
            scaler = scaler_w
        else:
            scaler = scaler_h
        # If max size checked. Scale to A4 with 25 mm margins and 96dpi
        if self.ui.checkBox_image_size.isChecked():
            if image.width() > 600:
                scaler_w = 600 / image.width()
            if image.height() > 900:
                scaler_h = 900 / image.height()
            if scaler_w < scaler_h:
                scaler = scaler_w
            else:
                scaler = scaler_h

        # Need unique image names or the same image from the same path is reproduced
        # Default for an image  stored in the project folder.
        imagename = f'{counter}-{img["mediapath"]}'
        # Check and change path for a linked image file
        if img['mediapath'][0:7] == "images:":
            imagename = f"{counter}-/images/{img['mediapath'].split('/')[-1]}"
        # imagename is now: 0-/images/filename.jpg  # where 0- is the counter 1-, 2- etc
        url = QtCore.QUrl(imagename)
        document.addResource(QtGui.QTextDocument.ResourceType.ImageResource.value, url, image)
        cursor = text_edit.textCursor()
        char_pos = cursor.position()
        image_format = QtGui.QTextImageFormat()
        image_format.setWidth(image.width() * scaler)
        image_format.setHeight(image.height() * scaler)
        image_format.setName(url.toString())
        cursor.insertImage(image_format)
        text_edit.insertHtml("<br />")
        # Matrix cells have their own documents and are not exported to html
        if text_edit is self.ui.textEdit:
            self.html_links.append({'imagename': url.toString(), 'image': image, 'image_char_pos': char_pos,
                                    'avname': None, 'av0': None, 'av1': None, 'avtext': None})
        if img['coded_memo'] != "":
            text_edit.insertPlainText(_("MEMO: ") + img['coded_memo'] + "\n")

    def _av_html_link(self, row:dict[str, Any]) -> dict[str, Any]:
        """ html_links entry for an audio/video result.
        av_marker is the heading text 'File: name,' as written in the exported html.
        """

        cur = self.app.conn.cursor()
        cur.execute("select name from source where id=?", [row['fid']])
        res = cur.fetchone()
        filename = res[0] if res is not None else ""
        return {'imagename': None, 'image': None, 'avname': row['mediapath'],
                'av0': str(int(row['pos0'] / 1000)), 'av1': str(int(row['pos1'] / 1000)), 'avtext': row['text'],
                'av_marker': _escape_like_qt_html(f"{_('File: ')}{filename},")}

    def heading(self, item:dict[str,Any]):
        """ Takes a dictionary item and creates a html heading for the coded text portion.
        Inserts the heading into the main textEdit.
        Fills the textedit_start and textedit_end link positions
        Args:
            item: dictionary of: codename, color, file_or_casename,  coder, mediapath, fid,
            coded_memo, codename_memo, source_memo, cid, pdf_page, result_type, file_or_case, caseid
            OPTIONAL: imid, x1, y1, width, height
            OR: ctid, pos0,pos1, text, prettext, posttext
            OR: avid, pos0, pos1, text

        """

        cur = self.app.conn.cursor()
        cur.execute("select name, risid from source where id=?", [item['fid']])
        filename = ""
        risid = None
        reference = None
        res = cur.fetchone()
        if res is not None:
            filename = res[0]
            risid = res[1]
        if risid:
            ris = Ris(self.app)
            ris.get_references(risid)
            if ris.refs:
                reference = ris.refs[0].get(self.reference_style) or ris.refs[0].get('apa', '')
                reference = reference.replace("\n", " ") + "\n"
        head = "\n"
        if item['result_type'] == 'text':
            head += f"[{item['pos0']}-{item['pos1']}] "
        # prepend category hierarchy (root > ... > nearest) before code name
        category_hierarchy = self.categories_of_code(item['cid'])
        if category_hierarchy:
            # categories_of_code returns nearest-first, reverse for root-first display
            head += " > ".join(reversed(category_hierarchy)) + " > "
        head += item['codename'] + ", "
        memo_choice = self.ui.comboBox_memos.currentData()  # canonical key, translation-safe
        if memo_choice in ("also_code", "also_all", "only_memos") and item['codename_memo'] != "":
            # A real newline, not <br />: head starts with "\n", so mightBeRichText stops there,
            # append treats it as plain text and the tag would show literally
            head += _("CODE MEMO: ") + item['codename_memo'] + "\n"
        head += _("File: ") + filename + ", "
        # If a PDF source add the page number, for images.
        if 'pdf_page' in item and item['mediapath'].lower().endswith(".pdf"):
            pdf_page = item['pdf_page'] + 1 if item['pdf_page'] is not None else 1
            head += " " + _("Page") + f": {pdf_page}. "

        if memo_choice in ("also_all", "only_memos") and item['source_memo'] != "":
            head += _(" FILE MEMO: ") + item['source_memo']
        if item['file_or_case'] == 'Case':
            head += " " + _("Case: ") + item['file_or_casename']
            if memo_choice in ("also_all", "only_memos"):
                cur = self.app.conn.cursor()
                cur.execute("select memo from cases where name=?", [item['file_or_casename']])
                res = cur.fetchone()
                if res is not None and res[0] != "" and res[0] is not None:
                    head += ", " + _("CASE MEMO: ") + res[0]
        head += " " + _("Coder: ") + item['coder']
        if self.app.settings['showids']:
            try:
                head += f", ctid: {item['ctid']}"
            except KeyError:
                pass
            try:
                head += f", imid: {item['imid']}"
            except KeyError:
                pass
            try:
                head += f", avid: {item['avid']}"
            except KeyError:
                pass

        cursor = self.ui.textEdit.textCursor()
        fmt = QtGui.QTextCharFormat()
        pos0 = doc_end_position(self.ui.textEdit)
        item['textedit_start'] = pos0
        self.ui.textEdit.append(head)
        cursor.setPosition(pos0, QtGui.QTextCursor.MoveMode.MoveAnchor)
        pos1 = doc_end_position(self.ui.textEdit)
        cursor.setPosition(pos1, QtGui.QTextCursor.MoveMode.KeepAnchor)
        brush = QBrush(QtGui.QColor(item['color']))
        fmt.setBackground(brush)
        text_brush = QBrush(QtGui.QColor(TextColor(item['color']).recommendation))
        fmt.setForeground(text_brush)
        cursor.setCharFormat(fmt)
        # Kept on the item; insert_reference prints it below the coded memo
        item['reference'] = reference
        item['textedit_end'] = doc_end_position(self.ui.textEdit)

    def select_reference_style(self, checked):
        """
        When the references checkbox is ticked, ask for the citation style: APA or Vancouver.
        Both are prepared by ris.format_vancouver_and_apa, so this only chooses which one is used.
        Args:
            checked: Boolean, the new state of the checkbox
        """

        if not checked:
            return
        msg_box = QtWidgets.QMessageBox(self)
        msg_box.setStyleSheet(f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";')
        msg_box.setWindowTitle(_("References"))
        msg_box.setText(_("Citation style for the references:"))
        msg_box.setIcon(QtWidgets.QMessageBox.Icon.Question)
        button_apa = msg_box.addButton(_("APA"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        button_vancouver = msg_box.addButton(_("Vancouver"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        msg_box.setDefaultButton(button_apa if self.reference_style == 'apa' else button_vancouver)
        msg_box.exec()
        self.reference_style = 'vancouver' if msg_box.clickedButton() == button_vancouver else 'apa'

    def insert_reference(self, item):
        """
        Inserts the file reference below the coded memo, if the file has a reference assigned
        and the show references checkbox is ticked. Prepared by heading().
        Args:
            item: dictionary of the result row
        """

        if not self.ui.checkBox_show_refs.isChecked():
            return
        reference = item.get('reference')
        if reference:
            # Upper case label, as the report's memo labels
            self.ui.textEdit.insertPlainText(_("REFERENCE: ") + reference)

    @staticmethod
    def _segment_link_key(row):
        """ Key of a result as used in the coded_links table, e.g. ('ctid', 12), ('imid', 3) or ('avid', 5).
        Args:
            row: dictionary of the result row
        """

        for id_name in ('ctid', 'imid', 'avid'):
            if row.get(id_name) is not None:
                return id_name, row[id_name]
        return None

    @staticmethod
    def _segment_link_text_parts(link):
        """ Text of one link in three parts: relation with its direction, name of the linked code, and where it is.
        Used for the report text and for the csv and xlsx exports.
        Args:
            link: dictionary from get_links_of_segments
        """

        # Arrow by direction: away from this segment when it is the source, double when the link goes both ways
        symbol = link_direction_symbol(link['direction'], link['outgoing'])
        relation = f"{symbol} {link['reltype']} "
        if link['relstrength']:
            relation += f"({link['relstrength']:.1f}) "
        relation += f"{symbol} "
        other = link['other']
        if other is None:
            return relation, _("Deleted segment"), ""
        detail = ", " + _("File: ") + other['file_name']
        if other['kind'] == 'text':
            excerpt = " ".join(other['text'].split())
            if len(excerpt) > 150:
                excerpt = excerpt[:150] + "..."
            detail += f" [{other['pos0']}-{other['pos1']}] {excerpt}"
        elif other['kind'] == 'image':
            if other['mediapath'].lower().endswith(".pdf"):
                detail += ", " + _("Page") + f": {(other['pdf_page'] or 0) + 1}"
            detail += ", " + _("Area") + " x{:.0f} y{:.0f} w{:.0f} h{:.0f}".format(
                other['x1'], other['y1'], other['width'], other['height'])
        else:
            detail += f" [{msecs_to_hours_mins_secs(other['pos0'])} - {msecs_to_hours_mins_secs(other['pos1'])}]"
        if link['memo']:
            detail += f". {_('MEMO:')} " + " ".join(link['memo'].split())
        return relation, other['codename'], detail

    def _segment_links_text(self, item):
        """ Links of a result as plain text, one line per link, for the csv and xlsx exports.
        Args:
            item: dictionary of the result row
        """

        return "\n".join("".join(self._segment_link_text_parts(link)) for link in item.get('segment_links', []))

    def _insert_segment_links(self, item):
        """ Lists the links of a coded segment below it, one line per link: relation, linked code and where it is.
        Records the text position of each line for the right-click context menu.
        Args:
            item: dictionary of the result row, with segment_links
        """

        if not item['segment_links']:
            return
        fmt_normal = QtGui.QTextCharFormat()
        fmt_bold = QtGui.QTextCharFormat()
        fmt_bold.setFontWeight(QtGui.QFont.Weight.Bold)
        cursor = self.ui.textEdit.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        # One edit block, so the document is laid out once per result and not after every insert
        cursor.beginEditBlock()
        try:
            # Indented paragraphs, so the links stand apart from the coded text and wrapped lines stay aligned
            block_normal = cursor.blockFormat()
            block_indented = QtGui.QTextBlockFormat(block_normal)
            block_indented.setLeftMargin(LINKS_LEFT_MARGIN)
            if cursor.atBlockStart():
                cursor.setBlockFormat(block_indented)
            else:  # After an image without memo
                cursor.insertBlock(block_indented, fmt_normal)
            cursor.insertText(_("Links:"), fmt_normal)
            for link in item['segment_links']:
                relation, codename, detail = self._segment_link_text_parts(link)
                cursor.insertBlock(block_indented, fmt_normal)
                start = cursor.position()
                cursor.insertText(relation, fmt_bold)
                fmt_code = QtGui.QTextCharFormat()
                if link['other'] is not None:  # Code color, as in the result headings
                    fmt_code.setBackground(QBrush(QtGui.QColor(link['other']['color'])))
                    fmt_code.setForeground(QBrush(QtGui.QColor(TextColor(link['other']['color']).recommendation)))
                cursor.insertText(codename, fmt_code)
                cursor.insertText(detail, fmt_normal)
                self.link_lines.append({'textedit_start': start, 'textedit_end': cursor.position(), 'link': link,
                                        'result': item})
            cursor.insertBlock(block_normal, fmt_normal)  # The next result starts without the indent
        finally:
            cursor.endEditBlock()

    def _link_still_exists(self, link):
        """ True when the link is still in the project. The report keeps the links it found when it was run.
        Args:
            link: dictionary from get_links_of_segments
        """

        cur = self.app.conn.cursor()
        cur.execute("select 1 from coded_links where fromtype=? and fromid=? and totype=? and toid=?", link['key'])
        if cur.fetchone() is not None:
            return True
        Message(self.app, _("Segment links"), _("This link no longer exists. Run the report again."), "warning").exec()
        return False

    def _view_linked_segment(self, link):
        """ Show the coded segment at the other end of a link in its file.
        Args:
            link: dictionary from get_links_of_segments
        """

        if link['other'] is None or not self._link_still_exists(link):
            return
        self.show_context_from_text_edit(segment_context_data(link['other']))

    def _edit_segment_link(self, link):
        """ Edit the relation, strength and memo of a link, or delete it.
        Args:
            link: dictionary from get_links_of_segments
        """

        if not self._link_still_exists(link):
            return
        fromtype, fromid, totype, toid = link['key']
        SelectLinkedCodedSegment(self.app, {"fromtype": fromtype, "fromid": fromid, "totype": totype, "toid": toid})

    def _show_in_segment_links(self, links):
        """ Open the Segment links window with these links selected.
        Args:
            links: list of dictionaries from get_links_of_segments
        """

        main_window = self.window()
        if not hasattr(main_window, 'segment_links'):
            return
        main_window.segment_links()
        segment_links_window = getattr(main_window, 'segment_links_window', None)
        if segment_links_window is not None:
            segment_links_window.show_links([link['key'] for link in links])

    def _link_line_menu(self, link_line, global_position):
        """ Context menu for a link line below a result.
        Args:
            link_line: dictionary of textedit_start, textedit_end, link, result
            global_position: QPoint
        """

        link = link_line['link']
        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}}")
        action_view = menu.addAction(_("View linked segment in context"))
        action_view.setEnabled(link['other'] is not None)
        action_edit = menu.addAction(_("Edit link"))
        # The link editor covers coded text and image areas
        action_edit.setEnabled('avid' not in (link['key'][0], link['key'][2]))
        action_segment_links = None
        if hasattr(self.window(), 'segment_links'):
            action_segment_links = menu.addAction(_("Show in Segment links"))
        action = menu.exec(global_position)
        if action is None:
            return
        if action == action_view:
            self._view_linked_segment(link)
        if action == action_edit:
            self._edit_segment_link(link)
        if action == action_segment_links:
            self._show_in_segment_links([link])

    def text_edit_menu(self, position):
        """ Context menu for textEdit.
        To view coded in context. """

        if self.ui.textEdit.toPlainText() == "":
            return
        cursor_context_pos = self.ui.textEdit.cursorForPosition(position)
        # This bit to get image details for  rotation
        # https://stackoverflow.com/questions/18700945/qtextbrowser-how-to-identify-image-from-mouse-click-position
        fmt = cursor_context_pos.charFormat()
        img_fmt = None
        html_link:dict[str,Any]|None= None
        if fmt.isImageFormat():
            img_fmt = fmt.toImageFormat()  # QtGui.QTextImageFormat
            # print("name", img_fmt.name(), img_fmt.height(), img_fmt.width())
            for h in self.html_links:
                if h['imagename'] == img_fmt.name():
                    html_link = h
                    break

        pos = cursor_context_pos.position()
        for link_line in self.link_lines:
            if link_line['textedit_start'] <= pos < link_line['textedit_end'] \
                    and link_line['result']['result_type'] != "deleted":
                self._link_line_menu(link_line, self.ui.textEdit.mapToGlobal(position))
                return
        selected_text = self.ui.textEdit.textCursor().selectedText()
        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}}")

        # Check that there is a link to view at this location before showing menu option
        action_view = None
        action_unmark = None
        action_important = None
        action_edit_memo = None
        action_change_code_to = None
        action_apply_additional_code = None
        action_show_overlaps = None
        action_link_coded = None
        action_segment_links = None
        linked_segment_actions = {}
        links_here = []
        code_here:dict[str,Any]|None = None
        for row in self.results:
            if row['textedit_start'] <= pos < row['textedit_end']:
                code_here = row
                break
        if code_here and code_here['result_type'] != "deleted":
            action_view = menu.addAction(_("View in context"))
            action_unmark = menu.addAction(_("Unmark"))
            action_important = menu.addAction(_("Add important mark"))
            action_change_code_to = menu.addAction(_("Change code to"))
            action_edit_memo = menu.addAction(_("Edit memo"))
            action_apply_additional_code = menu.addAction(_("Apply additional code"))
            if 'overlaps' in code_here:
                action_show_overlaps = menu.addAction(_("Show overlapping codes"))
            menu.addSeparator()
            if self.app.link_coded['fromtype'] is not None:  # Add at end of menu
                action_link_coded = menu.addAction(_("End link. Coded item"))
            else:
                action_link_coded = menu.addAction(_("Start link. Coded item"))
            # Current links of this segment, also when the report does not list them
            segment_key = self._segment_link_key(code_here)
            links_here = get_links_of_segments(self.app, [segment_key]).get(segment_key, [])
            if links_here:
                linked_menu = menu.addMenu(_("View linked segment"))
                for link in links_here:
                    relation, codename, detail = self._segment_link_text_parts(link)
                    label = relation + codename + detail
                    if len(label) > 90:
                        label = label[:90] + "..."
                    action_linked = linked_menu.addAction(label.replace("&", "&&"))
                    action_linked.setEnabled(link['other'] is not None)
                    linked_segment_actions[action_linked] = link
                if hasattr(self.window(), 'segment_links'):
                    action_segment_links = menu.addAction(_("Show in Segment links"))
            menu.addSeparator()
        action_copy = None
        if selected_text != "":
            action_copy = menu.addAction(_("Copy to clipboard"))
        action_copy_all = menu.addAction(_("Copy all to clipboard"))
        action_rotate_180 = None
        if img_fmt:
            action_rotate_180 = menu.addAction(_("Rotate image 90 degrees"))
        action_hide_top_groupbox = None
        action_show_top_groupbox = None
        if self.ui.groupBox.isHidden():
            action_show_top_groupbox = menu.addAction(_("Show control panel"))
        if not self.ui.groupBox.isHidden():
            action_hide_top_groupbox = menu.addAction(_("Hide control panel"))
        action = menu.exec(self.ui.textEdit.mapToGlobal(position))
        if action is None:
            return
        if action == action_view:
            self.show_context_from_text_edit(code_here)
            return
        if action == action_unmark:
            self.unmark(code_here)
            return
        if action == action_important:
            self.mark_important(code_here)
            return
        if action == action_edit_memo:
            self.edit_memo(code_here)
            return
        if action == action_change_code_to:
            self.change_code_to_another_code(code_here)
            return
        if action == action_apply_additional_code:
            self.apply_additional_code(code_here)
            return
        if action == action_link_coded:
            self.link_coded_segment(code_here)
            return
        if action in linked_segment_actions:
            self._view_linked_segment(linked_segment_actions[action])
            return
        if action == action_segment_links:
            self._show_in_segment_links(links_here)
            return
        if action == action_copy:
            cb = QtWidgets.QApplication.clipboard()
            cb.setText(selected_text)
            return
        if action == action_copy_all:
            cb = QtWidgets.QApplication.clipboard()
            te_text = self.ui.textEdit.toPlainText()
            cb.setText(te_text)
            return
        if action == action_show_top_groupbox:
            self.ui.groupBox.setVisible(True)
            return
        if action == action_hide_top_groupbox:
            self.ui.groupBox.setVisible(False)
            return
        if action == action_rotate_180:
            self.rotate_image(cursor_context_pos, img_fmt, html_link, 90)
            return
        if action == action_show_overlaps:
            DialogCodedIds(self.app, code_here)  # removed redundant .exec(); DialogCodedIds.__init__ already calls self.exec()
            return

    def link_coded_segment(self, code_here):
        """ Start a link on this coded segment, or end the pending link on it. """

        if code_here['result_type'] == 'av':
            Message(self.app, _("Cannot link to here"), _("Currently, linking segments is limited to text and images.")).exec()
            return
        totype, toid = self._segment_link_key(code_here)
        link = self.app.link_coded
        if link['fromtype'] is None:
            link['fromtype'], link['fromid'] = totype, toid
            return
        fromtype, fromid = link['fromtype'], link['fromid']
        if (fromtype, fromid) == (totype, toid):
            link['fromtype'], link['fromid'] = None, None
            Message(self.app, _("Linking Error"), _("Cannot link to same coded segment. Clearing the link.")).exec()
            return
        save_segment_link(self.app, fromtype, fromid, totype, toid)
        cur = self.app.conn.cursor()
        cur.execute("select 1 from coded_links where fromtype=? and fromid=? and totype=? and toid=?",
                    [fromtype, fromid, totype, toid])
        if cur.fetchone() is not None:  # Saved or already linked; a cancelled dialog keeps the start
            link['fromtype'], link['fromid'] = None, None

    def mark_important(self, code:dict[str, Any]):
        """ Add important mark to coding.
        No effect if already marked important.
        Args:
            code : Dictionary of codenmae, color, file_or_casename, pos0, pos1, text, coder, fid, ctid, cid, result_type
        """

        cur = self.app.conn.cursor()
        if code['result_type'] == 'text':
            cur.execute("update code_text set important=1 where ctid=?", [code['ctid']])
        if code['result_type'] == 'image':
            cur.execute("update code_image set important=1 where imid=?", [code['imid']])
        if code['result_type'] == 'av':
            cur.execute("update code_av set important=1 where avid=?", [code['avid']])
        self.app.conn.commit()
        self.emit_coding_change(code['result_type'])
        self.app.delete_backup = False
        # Remove widgets from coding layout, reload to update
        contents = self.tab_coding.layout()
        if contents:
            for i in reversed(range(contents.count())):
                contents.itemAt(i).widget().close()
                contents.itemAt(i).widget().setParent(None)

    def edit_memo(self, code:dict[str,Any]):
        """ Edit the coded memo """

        cur = self.app.conn.cursor()
        if code['result_type'] == 'text':
            cur.execute("select memo from code_text where ctid=?", [code['ctid']])
        if code['result_type'] == 'image':
            cur.execute("select memo from  code_image where imid=?", [code['imid']])
        if code['result_type'] == 'av':
            cur.execute("select memo from  code_av where avid=?", [code['avid']])
        memo = cur.fetchone()[0]
        ui = DialogMemo(self.app, _("Memo for coded"), memo)
        ui.exec()
        new_memo = ui.memo
        if memo == new_memo:
            return
        if code['result_type'] == 'text':
            cur.execute("update code_text set memo=? where ctid=?", [new_memo, code['ctid']])
            self.parent_textEdit.append(_("Text memo updated for ctid: ") + str(code['ctid']))
        if code['result_type'] == 'image':
            cur.execute("update  code_image set memo=? where imid=?", [new_memo, code['imid']])
            self.parent_textEdit.append(_("Image memo updated for imid: ") + str(code['imid']))
        if code['result_type'] == 'av':
            cur.execute("update code_av set memo=? where avid=?", [new_memo, code['avid']])
            self.parent_textEdit.append(_("AV memo updated for avid: ") + str(code['avid']))
        self.app.conn.commit()
        self.emit_coding_change(code['result_type'])
        self.app.delete_backup = False
        # Remove widgets from coding layout, reload to update
        contents = self.tab_coding.layout()
        if contents:
            for i in reversed(range(contents.count())):
                contents.itemAt(i).widget().close()
                contents.itemAt(i).widget().setParent(None)

    def change_code_to_another_code(self, existing_code:dict[str, Any]):
        """ Change the selected code to another from a list. """

        # Get replacement code
        codes_list = deepcopy(self.code_names)
        to_hide = None
        for code_ in codes_list:
            if code_['cid'] == existing_code['cid']:
                to_hide = code_
        if to_hide:
            codes_list.remove(to_hide)
        ui = DialogSelectItems(self.app, codes_list, _("Select replacement code"), "single")
        ok = ui.exec()
        if not ok:
            return
        replacement_code = ui.get_selected()
        if not replacement_code:
            return
        cur = self.app.conn.cursor()
        try:
            if existing_code['result_type'] == 'text':
                cur.execute("update code_text set cid=? where ctid=?", [replacement_code['cid'], existing_code['ctid']])
            if existing_code['result_type'] == 'image':
                cur.execute("update code_image set cid=? where imid=?",
                            [replacement_code['cid'], existing_code['imid']])
            if existing_code['result_type'] == 'av':
                cur.execute("update code_av set cid=? where avid=?", [replacement_code['cid'], existing_code['avid']])
            self.app.conn.commit()
        except sqlite3.IntegrityError:
            Message(self.app, _("Cannot change code"), _("This is already marked with the selected code")).exec()
            return
        self.emit_coding_change(existing_code['result_type'])
        Message(self.app, _("Changed code"), _("Run report again to update display")).exec()
        self.app.delete_backup = False
        # Remove widgets from coding layout
        contents = self.tab_coding.layout()
        if contents:
            for i in reversed(range(contents.count())):
                contents.itemAt(i).widget().close()
                contents.itemAt(i).widget().setParent(None)

    def apply_additional_code(self, existing_code:dict[str,Any]):
        """ Apply another code to this exact segment. """

        # Get additional code
        codes_list = deepcopy(self.code_names)
        to_hide = None
        for code_ in codes_list:
            if code_['cid'] == existing_code['cid']:
                to_hide = code_
        if to_hide:
            codes_list.remove(to_hide)
        ui = DialogSelectItems(self.app, codes_list, _("Select additional code"), "single")  # corrected dialog label, was "replacement code" but this method ADDS a code
        ok = ui.exec()
        if not ok:
            return
        new_code = ui.get_selected()
        if not new_code:
            return
        cur = self.app.conn.cursor()
        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        owner = self.app.settings['codername']
        try:
            if existing_code['result_type'] == 'text':
                cur.execute("insert into code_text (cid,fid,seltext,pos0,pos1,owner,\
                            memo,date, important) values(?,?,?,?,?,?,'',?,null)", (new_code['cid'],
                                                                                   existing_code['fid'],
                                                                                   existing_code['text'],
                                                                                   existing_code['pos0'],
                                                                                   existing_code['pos1'],
                                                                                   owner,
                                                                                   now_date))
            if existing_code['result_type'] == 'image':
                cur.execute(
                    "insert into code_image (id,x1,y1,width,height,cid,memo,date,owner, important, pdf_page) "
                    "values(?,?,?,?,?,?,'',?,?,null,?)",
                    (existing_code['fid'], existing_code['x1'], existing_code['y1'],
                     existing_code['width'], existing_code['height'],
                     new_code['cid'], now_date, owner, existing_code['pdf_page']))
            if existing_code['result_type'] == 'av':
                cur.execute("insert into code_av (id, pos0, pos1, cid, memo, date, owner, important) "
                            "values(?,?,?,?,'',?,?, null)",
                            (existing_code['fid'], existing_code['pos0'], existing_code['pos1'], new_code['cid'],
                             now_date, owner))

            self.app.conn.commit()
        except sqlite3.IntegrityError:
            Message(self.app, _("Cannot change code"), _("This is already marked with the selected code")).exec()
            return
        self.emit_coding_change(existing_code['result_type'])
        Message(self.app, _("Changed code"), _("Run report again to update display")).exec()
        self.app.delete_backup = False
        # Remove widgets from coding layout
        contents = self.tab_coding.layout()
        if contents:
            for i in reversed(range(contents.count())):
                contents.itemAt(i).widget().close()
                contents.itemAt(i).widget().setParent(None)

    def unmark(self, code:dict[str,Any]):
        """ Unmark this coding.
        Args:
            code : Dictionary of codenmae, color, file_or_casename, pos0, pos1, text, coder, fid, ctid, cid, result_type"""

        coded = f"{_('Delete coded section.')} {code['codename']}. {code['coder']}"
        ui = DialogConfirmDelete(self.app, coded, _("Delete coded section"))
        ok = ui.exec()
        if not ok:
            return
        cur = self.app.conn.cursor()
        result_type = code['result_type']
        id_key = {'text': 'ctid', 'image': 'imid', 'av': 'avid'}[result_type]
        # Links go with the coding, or a later coding that gets the same id would inherit them
        deleted_links = delete_segment_links(self.app, id_key, [code[id_key]])
        if code['result_type'] == 'text':
            cur.execute("delete from code_text where ctid=?", [code['ctid']])
        if code['result_type'] == 'image':
            cur.execute("delete from code_image where imid=?", [code['imid']])
        if code['result_type'] == 'av':
            cur.execute("delete from code_av where avid=?", [code['avid']])
        self.app.conn.commit()
        self.emit_coding_change(code['result_type'])  # before result_type is overwritten
        if deleted_links:
            self._emit_project_table_changes(["coded_links"])
        self.app.delete_backup = False
        code['result_type'] = "deleted"

        # Compare ids only within the same type, text rows have no imid or avid
        for m in self.matrix_links:
            if m['result_type'] == result_type and m[id_key] == code[id_key]:
                m['result_type'] = 'deleted'

        # Format strike through
        cursor = self.ui.textEdit.textCursor()
        cursor.setPosition(code['textedit_start'], QtGui.QTextCursor.MoveMode.MoveAnchor)
        cursor.setPosition(code['textedit_end'], QtGui.QTextCursor.MoveMode.KeepAnchor)
        fmt = QtGui.QTextCharFormat()
        fmt.setFontStrikeOut(True)
        cursor.mergeCharFormat(fmt)
        # Also its link lines, and the lines of other results that point to it
        removed_key = (id_key, code[id_key])
        for link_line in self.link_lines:
            link_key = link_line['link']['key']
            if link_line['result'] is code or removed_key in (link_key[:2], link_key[2:]):
                cursor.setPosition(link_line['textedit_start'], QtGui.QTextCursor.MoveMode.MoveAnchor)
                cursor.setPosition(link_line['textedit_end'], QtGui.QTextCursor.MoveMode.KeepAnchor)
                cursor.mergeCharFormat(fmt)

        # Remove widgets from coding layout
        contents = self.tab_coding.layout()
        if contents:
            for i in reversed(range(contents.count())):
                contents.itemAt(i).widget().close()
                contents.itemAt(i).widget().setParent(None)

    def show_context_from_text_edit(self, code:dict[str,Any]):
        """ Heading (code, file, owner) in textEdit clicked so show context of coding in dialog.
        Called by: textEdit.cursorPositionChanged, after results are filled.
        Called by context menu.
        Args:
            code : Dictionary of codename, color, file_or_casename, pos0, pos1, text, coder, fid, ctid, cid, result_type
        """

        if code['result_type'] == 'text':
            ui = DialogCodeInText(self.app, code)
            ui.exec()
        if code['result_type'] == 'image':
            ui = DialogCodeInImage(self.app, code)
            ui.exec()
        if code['result_type'] == 'av':
            ui = DialogCodeInAV(self.app, code)
            ui.exec()

    def rotate_image(self, cursor_context_pos:QtGui.QTextCursor, img_fmt, html_link:dict[str,Any], degrees:int):
        """  Rotate image 180 degrees.
        Tried to do 90 and 270 degree rotations but could not update the image format width and height.
        Args:
            cursor_context_pos : QTextCursor
            img_fmt : TextImage Format img_fmt
            html_link : Dictionary{imagename, image:QImage, avname, av0, av1, avtext}
            degrees : Integer 0 90 180 270
        """
        document = self.ui.textEdit.document()
        url = QtCore.QUrl(img_fmt.name())  # Location in document
        image = html_link['image']
        transform = QtGui.QTransform().rotate(degrees)
        image = image.transformed(transform)
        html_link['image'] = image
        document.addResource(QtGui.QTextDocument.ResourceType.ImageResource.value, url, image)
        scaler_w = 1.0
        scaler_h = 1.0
        if image.width() > 400:
            scaler_w = 400 / image.width()
        if image.height() > 400:
            scaler_h = 400 / image.height()
        if scaler_w < scaler_h:
            scaler = scaler_w
        else:
            scaler = scaler_h
        img_fmt.setWidth(image.width() * scaler)
        img_fmt.setHeight(image.height() * scaler)
        # Image is locate at a one character position, remove and replace with the new image
        cursor = self.ui.textEdit.textCursor()
        cursor.setPosition(html_link['image_char_pos'], QtGui.QTextCursor.MoveMode.MoveAnchor)
        cursor.setPosition(html_link['image_char_pos'] + 1, QtGui.QTextCursor.MoveMode.KeepAnchor)
        self.ui.textEdit.setTextCursor(cursor)
        cursor.removeSelectedText()
        cursor_context_pos.insertImage(img_fmt)

    def matrix_heading(self, item:dict[str,Any], text_edit:QTextEdit):
        """ Takes a dictionary item and creates a heading for the coded text portion.
        Also adds the textEdit start and end character positions for this text in this text edit
        Args:
            item: dictionary of code, file_or_casename, positions, text, coder
            text_edit : QTextEdit
        """

        cur = self.app.conn.cursor()
        cur.execute("select name from source where id=?", [item['fid']])
        filename = ""
        res = cur.fetchone()
        if res is not None:
            filename = res[0]
        memo_choice = self.ui.comboBox_memos.currentData()  # canonical key, translation-safe
        head = f"\n{item['codename']}, "
        if memo_choice in ("also_all", "also_code", "only_memos") and item['codename_memo'] != "":
            # A real newline, not <br />: inserted with append as plain text
            head += _("CODE MEMO: ") + f"{item['codename_memo']}\n"
        head += f"{_('File:')} {filename}, "
        if memo_choice in ("also_all", "only_memos") and item['source_memo'] != "":  # typo 'alll' -> 'all'
            head += f" {_('FILE MEMO:')} {item['source_memo']}"
        if item['file_or_case'] == 'Case':  # removed stray colon in 'Case:'
            head += f" {item['file_or_case']}: {item['file_or_casename']}, "
            if memo_choice in ("also_all", "only_memos"):
                cur = self.app.conn.cursor()
                cur.execute("select ifnull(memo,'') from cases where name=?", [item['file_or_casename']])
                res = cur.fetchone()
                if res is not None and res[0] != "":  # was res != "", should be res[0]
                    head += f", {_('CASE MEMO:')} {res[0]}"
        head += item['coder']
        cursor = text_edit.textCursor()
        fmt = QtGui.QTextCharFormat()
        pos0 = doc_end_position(text_edit)
        item['textedit_start'] = pos0
        text_edit.append(head)
        cursor.setPosition(pos0, QtGui.QTextCursor.MoveMode.MoveAnchor)
        pos1 = doc_end_position(text_edit)
        cursor.setPosition(pos1, QtGui.QTextCursor.MoveMode.KeepAnchor)
        brush = QBrush(QtGui.QColor(item['color']))
        fmt.setBackground(brush)
        text_brush = QBrush(QtGui.QColor(TextColor(item['color']).recommendation))
        fmt.setForeground(text_brush)
        cursor.setCharFormat(fmt)
        item['textedit_end'] = doc_end_position(text_edit)

    def matrix_by_codes(self, results_:list[dict[str, Any]], ids:str, type_:str="file"):
        """ Fill a tableWidget with rows of cases and columns of codes.
        First identify all codes.
        Fill tableWidget with columns of codes and rows of cases.
        Called by: fill_text_edit_with_search_results
        Args:
            results_ : list of dictionary text, image, av result items
            ids : list of case ids OR file ids - as a string of integers, comma separated
            type_ : 'file' or 'case'
        """

        # Do not overwrite positions in original text_links object
        results = deepcopy(results_)
        # Need a top key
        for r in results:
            r['top'] = r['codename']
            # Add 'shortened' name key value to code, for matrix
            if len(r['top']) > 52:
                r['top'] = f"{r['codename'][:25]}..{r['codename'][-25:]}"
        # Get selected codes (Matrix columns)
        items = self.ui.treeWidget.selectedItems()
        horizontal_labels = [item.text(0) for item in items if item.text(1)[:3] == "cid"]

        # Get file or cases (rows)
        cur = self.app.conn.cursor()
        sql = f"select distinct id, name from source where id in ({ids}) order by name"
        if type_ == "case":
            sql = f"select caseid, name from cases where caseid in ({ids})"
        cur.execute(sql)
        id_and_name = cur.fetchall()
        vertical_labels = [c[1] for c in id_and_name]

        transpose = self.ui.checkBox_matrix_transpose.isChecked()
        if transpose:
            vertical_labels, horizontal_labels = horizontal_labels, vertical_labels
        self.fill_matrix_table(results, vertical_labels, horizontal_labels)

    def matrix_by_categories(self, results_:list[dict[str, Any]], ids:str, type_:str="file"):
        """ Fill a tableWidget with rows of case or file name and columns of categories.
        First identify the categories. Then map all codes which are directly assigned to the categories.
        Called by: fill_text_edit_with_search_results
        Args:
            results_ : list of dictionary of text, image, av result items
            ids : list of case ids OR file ids, as string of comma separated integers
            type_ : file or case ids
        """

        # Do not overwrite positions in original text_links object
        results = deepcopy(results_)
        # All categories within selection
        items = self.ui.treeWidget.selectedItems()
        top_categories = []  # Categories at any level
        horizontal_labels = []
        sub_codes = []
        for item in items:
            if item.text(1)[0:3] == "cat":
                top_categories.append({'name': item.text(0), 'cat': item.text(1)})
                horizontal_labels.append(item.text(0))
            # Find sub-code and traverse upwards to map to category
            if item.text(1)[0:3] == 'cid':
                sub_code = {'codename': item.text(0), 'cid': int(item.text(1)[4:])}
                # Maybe None of a top level code - as this will have no parent
                if item.parent() is not None:
                    # Top Can be shortened e.g. longtext .. longtext
                    sub_code['top'] = item.parent().text(0)
                    sub_codes.append(sub_code)
                    add_cat = True
                    for top_level in top_categories:
                        if top_level['name'] == item.parent().text(0):
                            add_cat = False
                    if add_cat:
                        top_categories.append({'name': item.parent().text(0), 'cat': item.parent().text(1)})
                        horizontal_labels.append(item.parent().text(0))

        # Add category name - which will match the tableWidget column category name
        res_categories = []
        for res in results:
            # Replaces the top-level name by mapping to the correct top-level category name (column)
            # Codes will not have 'top' key
            for code_ in sub_codes:
                if res['cid'] == code_['cid']:
                    res['top'] = code_['top']
            if "top" in res:
                res_categories.append(res)
        # Only show categories in the results
        results = res_categories
        cur = self.app.conn.cursor()
        sql = f"select distinct id, name from source where id in ({ids}) order by name"
        if type_ == "case":
            sql = f"select caseid, name from cases where caseid in ({ids})"
        cur.execute(sql)
        id_and_name = cur.fetchall()
        vertical_labels = []
        for file_or_case in id_and_name:
            vertical_labels.append(file_or_case[1])
        transpose = self.ui.checkBox_matrix_transpose.isChecked()
        if transpose:
            vertical_labels, horizontal_labels = horizontal_labels, vertical_labels
        self.fill_matrix_table(results, vertical_labels, horizontal_labels)

    def matrix_by_top_categories(self, results_:list[dict[str, Any]], ids:str, type_:str="file"):
        """ Fill a tableWidget with rows of case or file name and columns of top level categories.
        First identify top-level categories. Then map all other codes to the
        top-level categories.
        Called by: fill_text_edit_with_search_results
        Args:
            results_ : list of dictionary of text, image, av result items
            ids : string list of case ids or file ids, comma separated
            type_ : file or case
        """

        # Do not overwrite positions in original text_links object
        results = deepcopy(results_)
        # Get top level categories
        items = self.ui.treeWidget.selectedItems()
        top_categories = []
        horizontal_labels = []
        sub_codes = []
        for item in items:
            root = self.ui.treeWidget.indexOfTopLevelItem(item)
            if root > -1 and item.text(1)[0:3] == "cat":
                top_categories.append({'name': item.text(0), 'cat': item.text(1)})
                horizontal_labels.append(item.text(0))
            # Find sub-code and traverse upwards to map to top-level category
            if root == -1 and item.text(1)[0:3] == 'cid':
                not_top = True
                sub_code = {'codename': item.text(0), 'cid': int(item.text(1)[4:])}
                top_id = None
                while not_top:
                    item = item.parent()
                    if self.ui.treeWidget.indexOfTopLevelItem(item) > -1:
                        not_top = False
                        sub_code['top'] = item.text(0)
                        top_id = item.text(1)
                        sub_codes.append(sub_code)
                add_cat = True
                for top_category in top_categories:
                    if top_category['name'] == sub_code['top']:
                        add_cat = False
                if add_cat and top_id is not None:
                    top_categories.append({'name': sub_code['top'], 'cat': top_id})
                    horizontal_labels.append(sub_code['top'])

        # Add the top-level name - which will match the tableWidget column category name
        res_categories = []
        for res in results:
            # Replaces the top-level code name by mapping to the correct top-level category name (column)
            # Codes will not have 'top' key, so add it in.
            for code_ in sub_codes:
                if res['cid'] == code_['cid']:
                    res['top'] = code_['top']
            if "top" in res:
                res_categories.append(res)

        # Ony show top level categories
        results = res_categories
        cur = self.app.conn.cursor()
        sql = f"select distinct id, name from source where id in ({ids}) order by name"
        if type_ == "case":
            sql = f"select caseid, name from cases where caseid in ({ids})"
        cur.execute(sql)
        id_and_name = cur.fetchall()
        vertical_labels = []
        for file_or_case in id_and_name:
            vertical_labels.append(file_or_case[1])

        transpose = self.ui.checkBox_matrix_transpose.isChecked()
        if transpose:
            vertical_labels, horizontal_labels = horizontal_labels, vertical_labels
        self.fill_matrix_table(results, vertical_labels, horizontal_labels)

    def fill_matrix_table(self, results:list[dict[str, Any]], vertical_labels: list[str], horizontal_labels:list[str]):
        """ Clear then fill the table.
        Called by matrix_by_codes, matrix_by_categories, matrix_by_top_categories.
        Args:
            results : List of dictionary results
            vertical_labels : List
            horizontal_labels : List
        """

        # Clear and fill tableWidget
        doc_font = f'font: {self.app.settings["docfontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.tableWidget.setStyleSheet(doc_font)
        self.ui.tableWidget.setColumnCount(len(horizontal_labels))
        # Keep horizontal labels to 80 chars per line
        horizontal_label_wrap = []
        for hl in horizontal_labels:
            segs = re.findall('.{1,80}', hl)
            horizontal_label_wrap.append("\n".join(segs))
        self.ui.tableWidget.setHorizontalHeaderLabels(horizontal_label_wrap)
        self.ui.tableWidget.setRowCount(len(vertical_labels))
        # Keep vertical labels to 30 chars per line
        vertical_labels_wrap = []
        for vl in vertical_labels:
            segs = re.findall('.{1,30}', vl)
            vertical_labels_wrap.append("\n".join(segs))
        self.ui.tableWidget.setVerticalHeaderLabels(vertical_labels_wrap)
        for i, vl in enumerate(vertical_labels):
            self.ui.tableWidget.verticalHeaderItem(i).setToolTip(vl)
        # Need to create a table of separate textEdits for reference for cursorPositionChanged event.
        self.te = []
        for vl in vertical_labels:
            column_list = []
            for hl in horizontal_labels:
                tedit = QtWidgets.QTextEdit("")
                tedit.setReadOnly(True)
                tedit.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                tedit.customContextMenuRequested.connect(self.table_text_edit_menu)
                column_list.append(tedit)
            self.te.append(column_list)
        self.matrix_links = []
        memo_choice = self.ui.comboBox_memos.currentData()  # canonical key, translation-safe
        if self.ui.checkBox_matrix_transpose.isChecked():
            for row in range(len(vertical_labels)):
                for col in range(len(horizontal_labels)):
                    for counter, r in enumerate(results):
                        if r['file_or_casename'] == horizontal_labels[col] and r['top'] == vertical_labels[row]:
                            r['row'] = row
                            r['col'] = col
                            self.te[row][col].insertHtml(self.matrix_heading(r, self.te[row][col]))
                            if r['result_type'] == 'text' and memo_choice in ("only_memos", "only_coded"):
                                self.te[row][col].append(r['coded_memo'])
                            if r['result_type'] == 'text' and memo_choice not in ("only_memos", "only_coded"):
                                self.te[row][col].append(r['text'])
                                if memo_choice in ("also_all", "also_coded") and r[
                                    'coded_memo'] != "":
                                    self.te[row][col].append(f"{_('MEMO:')} {r['coded_memo']}")
                                self.te[row][col].insertPlainText("\n")
                            if r['result_type'] == 'image' and memo_choice in ("only_memos", "only_coded"):
                                self.te[row][col].append(r['coded_memo'])
                            if r['result_type'] == 'image' and memo_choice not in ("only_memos", "only_coded"):
                                self.put_image_into_textedit(r, counter, self.te[row][col])
                            if r['result_type'] == 'av' and memo_choice not in ("only_memos", "only_coded"):
                                self.te[row][col].insertPlainText(f"{r['text']}\n")
                            self.matrix_links.append(r)
                    self.ui.tableWidget.setCellWidget(row, col, self.te[row][col])
        else:  # Not transposed
            for row in range(len(vertical_labels)):
                for col in range(len(horizontal_labels)):
                    for counter, r in enumerate(results):
                        if r['file_or_casename'] == vertical_labels[row] and r['top'] == horizontal_labels[col]:
                            r['row'] = row
                            r['col'] = col
                            self.te[row][col].insertHtml(self.matrix_heading(r, self.te[row][col]))
                            if r['result_type'] == 'text' and memo_choice in ("only_memos", "only_coded"):
                                self.te[row][col].append(r['coded_memo'])
                            if r['result_type'] == 'text' and memo_choice not in ("only_memos", "only_coded"):
                                self.te[row][col].append(r['text'])
                                try:
                                    if memo_choice in ("also_all", "also_coded") and r[
                                        'coded_memo'] != "":
                                        self.te[row][col].append(_("MEMO: ") + r['coded_memo'])
                                except TypeError as err:
                                    msg = str(err)
                                    msg += f"\nMatrix Coded Memo Error:\nchoice: {memo_choice}\n"
                                    msg += f"Result dictionary:\n{r}\n"
                                    logger.error(msg)
                                self.te[row][col].insertPlainText("\n")
                            if r['result_type'] == 'image' and memo_choice in ("only_memos", "only_coded"):
                                self.te[row][col].append(r['coded_memo'])
                            if r['result_type'] == 'image' and memo_choice not in ("only_memos", "only_coded"):
                                self.put_image_into_textedit(r, counter, self.te[row][col])
                            if r['result_type'] == 'av' and memo_choice not in ("only_memos", "only_coded"):
                                self.te[row][col].insertPlainText(r['text'] + "\n")
                            self.matrix_links.append(r)
                    self.ui.tableWidget.setCellWidget(row, col, self.te[row][col])
        self.ui.tableWidget.resizeRowsToContents()
        self.ui.tableWidget.resizeColumnsToContents()
        # Maximise the space from one column or one row
        if self.ui.tableWidget.columnCount() == 1:
            self.ui.tableWidget.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        if self.ui.tableWidget.rowCount() == 1:
            self.ui.tableWidget.verticalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.ui.tableWidget.verticalHeader().setMaximumWidth(260)

    def table_text_edit_menu(self, position):
        """ Context menu for textEdit.
        To view coded in context.
        """

        # The clicked cell, the table current cell does not follow clicks inside cell widgets
        te = self.sender()
        cell = next(((r, c) for r, row_tes in enumerate(self.te) for c, cell_te in enumerate(row_tes)
                     if cell_te is te), None)
        if cell is None:
            return
        x, y = cell
        te_text = te.toPlainText()
        if te_text == "":
            return
        cursor_context_pos = te.cursorForPosition(position)
        pos = cursor_context_pos.position()
        selected_text = te.textCursor().selectedText()
        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}}")

        # Check that there is a link to view at this location before showing menu option
        action_view = None
        for m in self.matrix_links:
            if m['row'] == x and m['col'] == y and m['textedit_start'] <= pos < m['textedit_end'] \
                    and m['result_type'] != 'deleted':
                action_view = menu.addAction(_("View in context"))
        action_copy = None
        if selected_text != "":
            action_copy = menu.addAction(_("Copy to clipboard"))
        action_copy_all = menu.addAction(_("Copy all to clipboard"))
        action = menu.exec(te.mapToGlobal(position))
        if action is None:
            return
        if action == action_copy:
            cb = QtWidgets.QApplication.clipboard()
            cb.setText(selected_text)
        if action == action_copy_all:
            cb = QtWidgets.QApplication.clipboard()
            te_text = te.toPlainText()
            cb.setText(te_text)
        if action == action_view:
            for m in self.matrix_links:
                if m['row'] == x and m['col'] == y and m['textedit_start'] <= pos < m['textedit_end']:
                    # By result type, PDF image areas have a /docs/ or docs: path
                    if m['result_type'] == 'text':
                        ui = DialogCodeInText(self.app, m)
                        ui.exec()
                        return
                    if m['result_type'] == 'image':
                        ui = DialogCodeInImage(self.app, m)
                        ui.exec()
                        return
                    if m['result_type'] == 'av':
                        ui = DialogCodeInAV(self.app, m)
                        ui.exec()
                        return


class ToolTipEventFilter(QtCore.QObject):
    """ Used to add a dynamic tooltip for the textBrowser.
    The tool top text is presented according to its position in the text.
    """

    media_data = None

    def set_positions(self, media_data:list[dict[str,Any]]):
        """ Code_text contains the positions for the tooltip to be displayed.
        Args:
            media_data: List of dictionaries of the text contains: pos0, pos1
        """

        self.media_data = media_data

    def eventFilter(self, receiver, event):
        if event.type() == QtCore.QEvent.Type.ToolTip:
            cursor = receiver.cursorForPosition(event.pos())
            pos = cursor.position()
            receiver.setToolTip("")
            if self.media_data is None:
                return super(ToolTipEventFilter, self).eventFilter(receiver, event)
            for item in self.media_data:
                if item['textedit_start'] <= pos <= item['textedit_end']:
                    receiver.setToolTip(_("Right click to view"))
        # Call Base Class Method to Continue Normal Event Processing
        return super(ToolTipEventFilter, self).eventFilter(receiver, event)
