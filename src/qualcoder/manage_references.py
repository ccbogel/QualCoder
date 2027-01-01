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
import filecmp
import os
from pathlib import Path
from rispy import TAG_KEY_MAPPING
import logging
from operator import itemgetter
from PyQt6 import QtWidgets, QtCore, QtGui
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
import re
from shutil import copyfile
import webbrowser

from .GUI.ui_reference_editor import Ui_DialogReferenceEditor
from .GUI.ui_manage_references import Ui_Dialog_manage_references
from .confirm_delete import DialogConfirmDelete
from .information import DialogInformation
from .helpers import Message, extract_epub_fulltext, ExportDirectoryPathDialog, TableRowFilter
from .pdf_preview import DialogPdfPreview
from .ribbon_bar import RibbonBar
from .table_filter import TableFilter
from .manage_references_import import ATTACHMENT_EXTENSIONS, IMAGE_EXTENSIONS, existing_reference_signatures, \
    file_names_for_log, is_web_address
from .ris import create_reference_file_attributes, reference_authors, reference_editors, reference_year, Ris, \
    RisImport, ref_types
from .select_items import DialogSelectItems
from .view_av import DialogViewAV
from .view_image import DialogViewImage

# If VLC not installed, it will not crash
vlc = None
try:
    import vlc
except Exception as e:
    print(e)

logger = logging.getLogger(__name__)

REF_ID = 0
REF_DETAIL = 1
REF_TYPE = 2
REF_YEAR = 3
REF_AUTHORS = 4
REF_JOURNAL = 5
REF_VOLUME = 6
REF_ISSUE = 7
REF_KEYWORDS = 8


def natural_sort_key(text):
    """ Sort key that ignores case and orders the numbers in a text by value: 2, 10, 100. """

    parts = re.split(r"(\d+)", str(text))  # The numbers are at the odd positions
    return [int(part) if index % 2 else part.casefold() for index, part in enumerate(parts)]


class DialogReferenceManager(QtWidgets.QDialog):
    """ Dialog to create, import and edit references.
    Link references to project files.
    """

    _table_focused_on_open = False  # The table takes the focus only the first time the window is shown

    def __init__(self, app_, parent_text_edit):

        self.app = app_
        self.parent_text_edit = parent_text_edit
        # Per import session tri-state: code the highlights of attached PDFs.
        self.pdf_import_code_highlights = None
        # Attachments imported in the current batch, to update the search index once.
        self.attachments_imported = 0
        # Names of the PDF attachments imported in the current batch that have no text.
        self.attachments_without_text = []
        self.files = []
        self.av_dialog_open = None
        self.refs = []
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_manage_references()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        font2 = f'font: {self.app.settings["treefontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.tableWidget_files.setStyleSheet(font2)
        self.ui.lineEdit_search_refs.setPlaceholderText(_("Search references"))
        self.ui.lineEdit_search_files.setPlaceholderText(_("Search files"))
        for label in (self.ui.label_search_case_sensitive_refs, self.ui.label_search_case_sensitive_files):
            label.setPixmap(qta.icon('mdi6.format-letter-case').pixmap(22, 22))
        for button in (self.ui.pushButton_clear_filter_refs, self.ui.pushButton_clear_filter_files):
            button.setIcon(qta.icon('mdi6.filter-off-outline', options=[{'scale_factor': 1.3}]))
            retain = button.sizePolicy()
            retain.setRetainSizeWhenHidden(True)  # The search box does not jump when the button shows
            button.setSizePolicy(retain)
        # One filter per table. Ctrl+F goes to the search box of the panel that has the focus
        self.refs_filter = TableFilter(
            self.ui.tableWidget_refs, self.ui.lineEdit_search_refs, self.ui.checkBox_search_case_refs,
            self.ui.pushButton_clear_filter_refs, search_columns=(REF_DETAIL,), shortcut_parent=self.ui.widget_refs,
            extra_hidden=self._ref_row_hidden, on_applied=self._update_refs_count_label)
        self.files_filter = TableFilter(
            self.ui.tableWidget_files, self.ui.lineEdit_search_files, self.ui.checkBox_search_case_files,
            self.ui.pushButton_clear_filter_files, search_columns=(1,), shortcut_parent=self.ui.widget_files,
            extra_hidden=self._file_row_hidden, on_applied=self._update_files_count_label)
        self.ui.tableWidget_files.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.ui.tableWidget_files.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget_files.customContextMenuRequested.connect(self.table_files_menu)
        self.ui.tableWidget_files.horizontalHeader().setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget_files.horizontalHeader().customContextMenuRequested.connect(self.table_files_header_menu)
        self.ui.tableWidget_files.setShowGrid(False)
        self.ui.tableWidget_files.setAlternatingRowColors(True)
        self.ui.tableWidget_files.verticalHeader().hide()
        self.ui.tableWidget_refs.setStyleSheet(font2)
        self.ui.tableWidget_refs.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.ui.tableWidget_refs.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.ui.tableWidget_refs.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget_refs.customContextMenuRequested.connect(self.table_refs_menu)
        self.ui.tableWidget_refs.horizontalHeader().setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget_refs.horizontalHeader().customContextMenuRequested.connect(self.table_refs_header_menu)
        self.ui.tableWidget_refs.setShowGrid(False)
        self.ui.tableWidget_refs.setAlternatingRowColors(True)
        self.ui.tableWidget_refs.verticalHeader().hide()
        self.ui.pushButton_import.setIcon(qta.icon('mdi.file-import-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_import.pressed.connect(self.import_references)
        self.ui.pushButton_link.setIcon(QtGui.QIcon(qta.icon('mdi6.link', options=[{'scale_factor': 1.4}])))
        self.ui.pushButton_link.pressed.connect(self.link_reference_to_files)
        self.ui.pushButton_unlink_files.setIcon(qta.icon('mdi6.undo', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_unlink_files.pressed.connect(self.unlink_files)
        self.ui.pushButton_edit_ref.setIcon(qta.icon('mdi6.pencil-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_edit_ref.pressed.connect(self.edit_reference)
        self.ui.pushButton_delete_ref.setIcon(qta.icon('mdi6.delete-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_delete_ref.pressed.connect(self.delete_reference)
        self.ui.pushButton_auto_link.setIcon(qta.icon('mdi6.magic-staff', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_auto_link.pressed.connect(self.auto_link_files_to_references)
        self.ui.pushButton_export.setIcon(qta.icon('mdi6.export', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_export.pressed.connect(self.export_references)
        self.ui.pushButton_create.setIcon(qta.icon('mdi6.note-plus-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_create.pressed.connect(self.create_reference)
        self.files_row_filter = TableRowFilter(self.ui.tableWidget_files)
        self.refs_row_filter = TableRowFilter(self.ui.tableWidget_refs)

        self.get_data()
        self.ui.tableWidget_refs.setTabKeyNavigation(False)
        self.ui.tableWidget_refs.installEventFilter(self)
        self.ui.tableWidget_files.setTabKeyNavigation(False)
        self.ui.tableWidget_files.installEventFilter(self)
        self.ui.checkBox_hide_files.toggled.connect(self.fill_table_files)
        self.ui.checkBox_hide_refs.toggled.connect(self.fill_table_refs)
        self.ribbon = RibbonBar(self.ui.groupBox)
        self.ui.splitter.setSizes([500, 200])

    def _emit_project_table_changes(self, tables):
        """Notify other open dialogs about changed project tables."""

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def get_data(self):
        """ Get data for files and references. """

        cur = self.app.conn.cursor()
        cur.execute(
            "select id, name, risid, memo, date, mediapath, av_text_id, fulltext from source order by lower(name)")
        result = cur.fetchall()
        self.files = []
        keys = 'id', 'name', 'risid', 'memo', 'date', 'mediapath', 'av_text_id', 'fulltext'
        for row in result:
            self.files.append(dict(zip(keys, row)))
        # This is used for auto-linking files to references
        for file_ in self.files:
            temp_name = file_['name'].lower()
            if len(temp_name) > 4 and temp_name[-4:].lower() in (".txt", ".png", ".jpg", ".pdf", ".mp3", ".mp4",
                                                                 ".odt", ".htm", ".wav", ".m4a", ".mov", ".ogg",
                                                                 ".wmv"):
                temp_name = temp_name[:-4]
            elif len(temp_name) > 5 and temp_name[-5:].lower() in (".html", ".docx", ".jpeg"):
                temp_name = temp_name[:-5]
            split_name = re.split(';|,| |:|_|-', temp_name)
            split_name = list(filter(''.__ne__, split_name))
            file_['split_name'] = split_name
        r = Ris(self.app)
        r.get_references()
        self.refs = sorted(r.refs, key=lambda x: x['risid'])
        # This is used for auto-linking files to references
        for ref in self.refs:
            temp_title = ref['TI'].lower()
            split_title = re.split(';|,| |:|_|-', temp_title)
            split_title = list(filter(''.__ne__, split_title))
            ref['split_title'] = split_title
        self.fill_table_refs()
        self.fill_table_files()  # Do after refs filled, as uses ref title in files tooltips, if linked

    def fill_table_files(self):
        """ Fill widget with file details. """

        rows = self.ui.tableWidget_files.rowCount()
        for c in range(0, rows):
            self.ui.tableWidget_files.removeRow(0)
        header_labels = ["id", "File name", "Ref Id"]
        self.ui.tableWidget_files.setColumnCount(len(header_labels))
        self.ui.tableWidget_files.setHorizontalHeaderLabels(header_labels)
        for row, file_ in enumerate(self.files):
            self.ui.tableWidget_files.insertRow(row)
            item = QtWidgets.QTableWidgetItem(str(file_['id']))
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_files.setItem(row, 0, item)
            item = QtWidgets.QTableWidgetItem(file_['name'])
            memo = file_['memo']
            if not memo:
                memo = ""
            item.setToolTip(memo)
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_files.setItem(row, 1, item)
            risid = ""
            tooltip = ""
            if file_['risid'] is not None:
                risid = file_['risid']
                linked_ref = next((ref_item for ref_item in self.refs if ref_item['risid'] == risid), None)
                if linked_ref:
                    tooltip = f"{linked_ref['TI']}\n{linked_ref['PY']} {linked_ref['TY']}"
            item = QtWidgets.QTableWidgetItem(str(risid))
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            item.setToolTip(tooltip)
            self.ui.tableWidget_files.setItem(row, 2, item)
        self.ui.tableWidget_files.hideColumn(0)
        if self.app.settings['showids']:
            self.ui.tableWidget_files.showColumn(0)
        self.ui.tableWidget_files.resizeColumnsToContents()
        if self.ui.tableWidget_files.columnWidth(1) > 600:
            self.ui.tableWidget_files.setColumnWidth(1, 600)
        self.ui.tableWidget_files.resizeRowsToContents()
        self.files_filter.apply()

    def _file_row_hidden(self, row):
        """ True when the Hide linked files option or a context menu filter hides the file. """

        if self.ui.checkBox_hide_files.isChecked() and row < len(self.files) and \
                self.files[row]['risid'] is not None:
            return True
        return self.files_row_filter.hides_row(row)

    def _ref_row_hidden(self, row):
        """ True when the Hide linked references option or a context menu filter hides the reference. """

        if self.ui.checkBox_hide_refs.isChecked() and row < len(self.refs) and \
                any(file_['risid'] == self.refs[row]['risid'] for file_ in self.files):
            return True
        return self.refs_row_filter.hides_row(row)

    @staticmethod
    def _count_text(table, total):
        """ Rows shown of the total, or the total when none is hidden. """

        hidden = sum(table.isRowHidden(row) for row in range(table.rowCount()))
        return f"{total - hidden}/{total}" if hidden else f"{total}"

    def _update_files_count_label(self):
        self.ui.label_count_files.setText(_("Files: ") + self._count_text(self.ui.tableWidget_files, len(self.files)))

    def _update_refs_count_label(self):
        self.ui.label_count_refs.setText(
            _("References: ") + self._count_text(self.ui.tableWidget_refs, len(self.refs)))

    def table_files_header_menu(self, position):
        """ Sort ascending or descending. Open file to view. """

        if not self.files:
            return
        # index_at = self.ui.tableWidget_refs.indexAt(position)
        # col = int(index_at.column())
        menu = QtWidgets.QMenu(self)
        action_files_asc = menu.addAction(_("Ascending"))
        action_files_desc = menu.addAction(_("Descending"))
        action = menu.exec(self.ui.tableWidget_files.mapToGlobal(position))
        if action == action_files_asc:
            sorted_list = sorted(self.files, key=lambda x: x['name'])
            self.files = sorted_list
            self.fill_table_files()
            return
        if action == action_files_desc:
            sorted_list = sorted(self.files, key=lambda x: x['name'], reverse=True)
            self.files = sorted_list
            self.fill_table_files()
            return

    def table_files_menu(self, position):
        """ Context menu for showing specific rows. """

        menu = QtWidgets.QMenu()
        action_show_value_like = menu.addAction(_("Show value like"))
        action_file_view = menu.addAction(_("View file"))
        action_files_asc = menu.addAction(_("Ascending"))
        action_files_desc = menu.addAction(_("Descending"))
        action_url = None
        row = self.ui.tableWidget_files.currentRow()
        ref_item = self.ui.tableWidget_files.item(row, 0)  # None without a current row.
        ref_text = ref_item.text() if ref_item is not None else ""
        # Regex HTTP HTTPS protocol
        regex_http = QtCore.QRegularExpression(
            r"https?:\/\/(?:www\.)?[-a-zA-Z0-9@:%._\+~#=]{1,256}\.[a-zA-Z0-9()]{1,63}\b(?:[-a-zA-Z0-9()@:%_\+.~#?&\/=]*)")
        # Regex Protocol optional
        regex_no_protocol = QtCore.QRegularExpression(r"www\.[a-zA-Z0-9()]{1,63}\b(?:[-a-zA-Z0-9()@:%_\+.~#?&\/=]*)")
        if regex_no_protocol.match(ref_text).hasMatch() or regex_http.match(ref_text).hasMatch():
            action_url = menu.addAction(_("Open URL"))
        action_show_all_rows = None
        if self.files_row_filter.criteria:
            action_show_all_rows = menu.addAction(_("Show all rows"))
        action = menu.exec(self.ui.tableWidget_files.mapToGlobal(position))
        if action is None:  # Dismissed menu: None matches unbuilt actions
            return
        if action == action_url:
            print("URL To Do")
        if action == action_show_all_rows:
            self.files_row_filter.clear()
            self.fill_table_files()
            return
        if action == action_show_value_like:
            text_value, ok = QtWidgets.QInputDialog.getText(self, _("Text filter"), _("Show value like:"),
                                                            QtWidgets.QLineEdit.EchoMode.Normal)
            if not ok or text_value == '':
                return
            self.files_row_filter.add(1, "like", text_value)
            self.files_filter.apply()
            return
        if action == action_files_desc:
            sorted_list = sorted(self.files, key=lambda x: x['name'], reverse=True)
            self.files = sorted_list
            self.fill_table_files()
            return
        if action == action_files_asc:
            sorted_list = sorted(self.files, key=lambda x: x['name'])
            self.files = sorted_list
            self.fill_table_files()
            return
        if action == action_file_view:
            self.view()

    def view(self):
        """ View a text, image, audio or video media. """

        if self.av_dialog_open is not None:
            self.av_dialog_open.mediaplayer.stop()
            self.av_dialog_open = None
        row = self.ui.tableWidget_files.currentRow()
        if row < 0 or row >= len(self.files):
            return
        if self.files[row]['mediapath'] is not None and 'docs:' != self.files[row]['mediapath'][0:5]:
            if len(self.files[row]['mediapath']) > 6 and self.files[row]['mediapath'][:7] in ("/images", "images:"):
                self.view_image(row)
                return
            if len(self.files[row]['mediapath']) > 5 and self.files[row]['mediapath'][:6] in ("/video", "video:"):
                self.view_av(row)
                return
            if len(self.files[row]['mediapath']) > 5 and self.files[row]['mediapath'][:6] in ("/audio", "audio:"):
                self.view_av(row)
                return
        # PDF attachments open in the page viewer (as in Manage files), without the
        # txt copy button: converted copies are created from Manage files.
        mediapath_ = self.files[row]['mediapath']
        if mediapath_ is not None and mediapath_.lower().endswith(".pdf") and \
                (mediapath_[0:6] == '/docs/' or mediapath_[0:5] == 'docs:'):
            if mediapath_[0:6] == '/docs/':
                pdf_filepath = Path(self.app.project_path) / "documents" / mediapath_[6:]
            else:
                pdf_filepath = Path(mediapath_[5:])
            if not pdf_filepath.exists():
                self.parent_text_edit.append(_("Bad link or non-existent file ") + str(pdf_filepath))
                return
            preview = DialogPdfPreview(self.app, pdf_filepath, self.files[row]['name'], self,
                                       show_convert_txt=False)
            preview.exec()
            return
        ui = DialogInformation(self.app, self.files[row]['name'], self.files[row]['fulltext'])
        ui.ui.textEdit.setReadOnly(True)
        ui.exec()

    def view_av(self, row:int):
        """ View an audio or video file. Edit the memo. Edit the transcript file.
        Added try block in case VLC bindings do not work.
        Uses a non-modal dialog.
        Args:
            row  :  row number Integer
        """

        # Check media exists
        abs_path = ""
        if self.files[row]['mediapath'][0:6] in ('/audio', '/video'):
            abs_path = self.app.project_path + self.files[row]['mediapath']
        if self.files[row]['mediapath'][0:6] in ('audio:', 'video:'):
            abs_path = self.files[row]['mediapath'][6:]
        if not Path(abs_path).exists():
            self.parent_text_edit.append(_("Bad link or non-existent file ") + str(abs_path))
            return
        try:
            ui = DialogViewAV(self.app, self.files[row])
            ui.ui.textEdit.setReadOnly(True)
            # ui.exec()  # this dialog does not display well on Windows 10 so trying .show()
            # The vlc window becomes unmovable and not resizable
            self.av_dialog_open = ui
            ui.show()
        except Exception as err:
            logger.warning(str(err))
            Message(self.app, _('view AV error'), str(err), "warning").exec()
            self.av_dialog_open = None
            return

    def view_image(self, row:int):
        """ View an image file and edit the image memo.
        Args:
            row  :  row number Integer
        """

        # Check image exists
        abs_path = ""
        if self.files[row]['mediapath'][:7] == "images:":
            abs_path = self.files[row]['mediapath'][7:]
        else:
            abs_path = self.app.project_path + self.files[row]['mediapath']
        if not Path(abs_path).exists():
            self.parent_text_edit.append(_("Bad link or non-existent file ") + str(abs_path))
            return
        ui = DialogViewImage(self.app, self.files[row])
        ui.ui.textEdit.setReadOnly(True)
        ui.exec()

    def auto_link_files_to_references(self):
        """ Auto link references to file names.
         Uses words (as lowercase) from reference title and words (as lowercase) from file name.
         Looks at each unlinked file. Then matches the words in the title to the words in the file name.
         Highest match links the risid to the file. Minimum numer of words match threshold of 0.7
         """

        files_linked_count = 0
        files_unlinked = []
        for file_ in self.files:
            if not file_['risid']:
                files_unlinked.append(file_)
        for file_ in files_unlinked:
            # print(file_['split_name'])
            match_stats = []
            for ref in self.refs:
                ref_words_set = set(ref['split_title'])
                if not ref_words_set:
                    continue  # Reference without a title.
                proportion_matching = len(ref_words_set.intersection(file_['split_name'])) / len(ref_words_set)
                if proportion_matching > 0.7:
                    match_stats.append([ref['risid'], proportion_matching, ref['split_title']])
                if int(proportion_matching) == 1:
                    break
            match_stats = sorted(match_stats, key=itemgetter(1), reverse=True)
            if not match_stats:
                continue
            best_match = match_stats[0]
            # print(best_match)
            ris_id = best_match[0]
            fid = file_['id']
            # Silenced per call: one event covers the whole auto-link run
            self.link_reference_to_files(ris_id, fid, notify=False)
            files_linked_count += 1
        if files_linked_count > 0:
            self._emit_project_table_changes(['source', 'attribute'])
        msg = _("Matches: ") + f"          {files_linked_count} / {len(files_unlinked)}          "
        Message(self.app, _("Files linked to references"), msg).exec()

    def fill_table_refs(self):
        """ Fill widget with ref details. """

        rows = self.ui.tableWidget_refs.rowCount()
        for c in range(0, rows):
            self.ui.tableWidget_refs.removeRow(0)
        header_labels = ["Ref id", _("Reference"), _("Type"), _("Year"), _("Authors"),
                         _("Journal or Publication Title"),
                         _("Volume"), _("Issue"), _("Keywords")]
        self.ui.tableWidget_refs.setColumnCount(len(header_labels))
        self.ui.tableWidget_refs.setHorizontalHeaderLabels(header_labels)
        for row, ref in enumerate(self.refs):
            self.ui.tableWidget_refs.insertRow(row)
            item = QtWidgets.QTableWidgetItem(str(ref['risid']))
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_refs.setItem(row, REF_ID, item)
            item = QtWidgets.QTableWidgetItem(ref['vancouver'])
            item.setToolTip(ref['details'])
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_refs.setItem(row, REF_DETAIL, item)
            type_of_ref = ""
            if 'TY' in ref:
                type_of_ref = ref['TY']
            item = QtWidgets.QTableWidgetItem(type_of_ref)
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            try:
                detail = ref_types[type_of_ref]
                item.setToolTip(detail)
            except KeyError:
                pass
            self.ui.tableWidget_refs.setItem(row, REF_TYPE, item)
            year_of_ref = ""
            if 'PY' in ref:
                year_of_ref = reference_year(ref['PY'])
            item = QtWidgets.QTableWidgetItem(year_of_ref)
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_refs.setItem(row, REF_YEAR, item)
            authors = ""
            if 'authors' in ref:
                authors = ref['authors']
            item = QtWidgets.QTableWidgetItem(authors)
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_refs.setItem(row, REF_AUTHORS, item)
            journal_or_secondary = ""
            if 'journal_or_secondary' in ref:
                journal_or_secondary = ref['journal_or_secondary']
            item = QtWidgets.QTableWidgetItem(journal_or_secondary)
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_refs.setItem(row, REF_JOURNAL, item)
            volume = ""
            if 'volume' in ref:
                volume = ref['volume']
            item = QtWidgets.QTableWidgetItem(volume)
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_refs.setItem(row, REF_VOLUME, item)
            issue = ""
            if 'issue' in ref:
                issue = ref['issue']
            item = QtWidgets.QTableWidgetItem(issue)
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_refs.setItem(row, REF_ISSUE, item)
            keywords = ""
            if 'KW' in ref:
                keywords = ref['KW']
            item = QtWidgets.QTableWidgetItem(keywords)
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable | QtCore.Qt.ItemFlag.ItemIsEnabled)
            self.ui.tableWidget_refs.setItem(row, REF_KEYWORDS, item)
        if self.app.settings['showids']:
            self.ui.tableWidget_refs.showColumn(REF_ID)
        self.ui.tableWidget_refs.resizeColumnsToContents()
        if self.ui.tableWidget_refs.columnWidth(REF_DETAIL) > 500:
            self.ui.tableWidget_refs.setColumnWidth(REF_DETAIL, 500)
        if self.ui.tableWidget_refs.columnWidth(REF_AUTHORS) > 400:
            self.ui.tableWidget_refs.setColumnWidth(REF_AUTHORS, 400)
        if self.ui.tableWidget_refs.columnWidth(REF_JOURNAL) > 350:
            self.ui.tableWidget_refs.setColumnWidth(REF_JOURNAL, 350)
        self.ui.tableWidget_refs.resizeRowsToContents()
        self.refs_filter.apply()

    def table_refs_header_menu(self, position):
        """ Sort ascending or descending. """

        if not self.refs:
            return
        index_at = self.ui.tableWidget_refs.indexAt(position)
        col = int(index_at.column())
        menu = QtWidgets.QMenu(self)
        action_id_asc = None
        action_id_desc = None
        if col == REF_ID:
            action_id_asc = menu.addAction(_("Ascending"))
            action_id_desc = menu.addAction(_("Descending"))
        action_detail_asc = None
        action_detail_desc = None
        if col == REF_DETAIL:
            action_detail_asc = menu.addAction(_("Ascending"))
            action_detail_desc = menu.addAction(_("Descending"))
        action_type_ascending = None
        action_type_descending = None
        if col == REF_TYPE:
            action_type_ascending = menu.addAction(_("Ascending"))
            action_type_descending = menu.addAction(_("Descending"))
        action_year_ascending = None
        action_year_descending = None
        if col == REF_YEAR:
            action_year_ascending = menu.addAction(_("Ascending"))
            action_year_descending = menu.addAction(_("Descending"))
        action_authors_ascending = None
        action_authors_descending = None
        if col == REF_AUTHORS:
            action_authors_ascending = menu.addAction(_("Ascending"))
            action_authors_descending = menu.addAction(_("Descending"))
        action_journal_ascending = None
        action_journal_descending = None
        if col == REF_JOURNAL:
            action_journal_ascending = menu.addAction(_("Ascending"))
            action_journal_descending = menu.addAction(_("Descending"))
        action_volume_ascending = None
        action_volume_descending = None
        if col == REF_VOLUME:
            action_volume_ascending = menu.addAction(_("Ascending"))
            action_volume_descending = menu.addAction(_("Descending"))
        action_keywords_ascending = None
        action_keywords_descending = None
        if col == REF_KEYWORDS:
            action_keywords_ascending = menu.addAction(_("Ascending"))
            action_keywords_descending = menu.addAction(_("Descending"))

        action = menu.exec(self.ui.tableWidget_refs.mapToGlobal(position))
        if action is None:  # Dismissed menu: None matches unbuilt actions
            return
        if action == action_id_asc:
            sorted_list = sorted(self.refs, key=lambda x: x['risid'])
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_id_desc:
            sorted_list = sorted(self.refs, key=lambda x: x['risid'], reverse=True)
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_detail_asc:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['vancouver']))
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_detail_desc:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['vancouver']), reverse=True)
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_type_ascending:
            sorted_list = sorted(self.refs, key=lambda x: x.get('TY', ''))
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_type_descending:
            sorted_list = sorted(self.refs, key=lambda x: x.get('TY', ''), reverse=True)
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_year_ascending:
            sorted_list = sorted(self.refs, key=lambda x: reference_year(x['PY']))
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_year_descending:
            sorted_list = sorted(self.refs, key=lambda x: reference_year(x['PY']), reverse=True)
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_authors_ascending:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['authors']))
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_authors_descending:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['authors']), reverse=True)
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_journal_ascending:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['journal_or_secondary']))
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_journal_descending:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['journal_or_secondary']), reverse=True)
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_volume_ascending:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['volume']))
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_volume_descending:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['volume']), reverse=True)
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_keywords_ascending:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['keywords']))
            self.refs = sorted_list
            self.fill_table_refs()
            return
        if action == action_keywords_descending:
            sorted_list = sorted(self.refs, key=lambda x: natural_sort_key(x['keywords']), reverse=True)
            self.refs = sorted_list
            self.fill_table_refs()
            return

    def table_refs_menu(self, position):
        """ Context menu for displaying table rows in differing order,
        copying a reference style to clipboard, edit reference.
        Show specific rows.
        """

        row = self.ui.tableWidget_refs.currentRow()
        col = self.ui.tableWidget_refs.currentColumn()
        if row == -1:  # Catch None type error
            if self.refs_row_filter.criteria:  # All the rows may be hidden
                menu = QtWidgets.QMenu()
                menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
                menu.addAction(_("Show all rows"))
                if menu.exec(self.ui.tableWidget_refs.mapToGlobal(position)) is not None:
                    self.refs_row_filter.clear()
                    self.fill_table_refs()
            return
        item = self.ui.tableWidget_refs.item(row, col)
        item_text = ""
        if item is not None:
            item_text = item.text()
        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        action_show_this_value = menu.addAction(_("Show this value"))
        action_show_value_like = menu.addAction(_("Show value like"))
        action_show_all_rows = None
        if self.refs_row_filter.criteria:
            action_show_all_rows = menu.addAction(_("Show all rows"))
        action_copy_to_clipboard = menu.addAction(_("Copy to clipboard"))
        action_copy_apa_to_clipboard = menu.addAction(_("Copy to clipboard.  APA style"))
        action_edit_reference = menu.addAction(_("Edit reference"))
        action_add_field = menu.addAction(_("Add fields"))
        action_delete_reference = menu.addAction(_("Delete"))
        action_url = None
        url = None
        for ref in self.refs:
            ref_id = self.ui.tableWidget_refs.item(row, REF_ID).text()
            if int(ref_id) == ref['risid']:
                url = ref.get("UR")
                # Regex HTTP HTTPS protocol
                regex_http = QtCore.QRegularExpression(
                    r"^https?:\/\/(?:www\.)?[-a-zA-Z0-9@:%._\+~#=]{1,256}\.[a-zA-Z0-9()]{1,63}\b(?:[-a-zA-Z0-9()@:%_\+.~#?&\/=]*)$")
                # Regex Protocol optional
                regex_no_protocol = QtCore.QRegularExpression(
                    r"^www\.[a-zA-Z0-9()]{1,63}\b(?:[-a-zA-Z0-9()@:%_\+.~#?&\/=]*)$")
                if url and (regex_no_protocol.match(url).hasMatch() or regex_http.match(url).hasMatch()):
                    action_url = menu.addAction(_("Open URL"))

        action = menu.exec(self.ui.tableWidget_refs.mapToGlobal(position))
        if action is None:  # Dismissed menu: None matches unbuilt actions
            return
        if action == action_show_all_rows:
            self.refs_row_filter.clear()
            self.fill_table_refs()
            return
        if action == action_show_this_value:
            self.refs_row_filter.add(col, "=", item_text)
            self.refs_filter.apply()
            return
        if action == action_show_value_like:
            text_value, ok = QtWidgets.QInputDialog.getText(self, _("Text filter"), _("Show value like:"),
                                                            QtWidgets.QLineEdit.EchoMode.Normal)
            if not ok or text_value == '':
                return
            self.refs_row_filter.add(col, "like", text_value)
            self.refs_filter.apply()
            return
        if action == action_copy_to_clipboard:
            reference_text = self.ui.tableWidget_refs.item(row, 1).text()
            cb = QtWidgets.QApplication.clipboard()
            cb.setText(reference_text.replace("\n", " "))
            return
        if action == action_copy_apa_to_clipboard:
            ref_id = self.ui.tableWidget_refs.item(row, REF_ID).text()
            for ref in self.refs:
                if int(ref_id) == ref['risid']:
                    cb = QtWidgets.QApplication.clipboard()
                    cb.setText(ref['apa'].replace("\n", " "))
                    return
        if action == action_edit_reference:
            self.edit_reference()
            return
        if action == action_delete_reference:
            self.delete_reference()
            return
        if action == action_url:
            webbrowser.open(url)
            return
        if action == action_add_field:
            self.add_fields()

    def add_fields(self):
        """ Add extra fields to RIS data. """

        ris_id = self.ui.tableWidget_refs.item(self.ui.tableWidget_refs.currentRow(), REF_ID).text()
        reference = None
        for r in self.refs:
            if r['risid'] == int(ris_id):
                reference = r
        if reference is None:  # Same guard.
            return
        unused_fields = []
        selection_options =[]
        for tagkey in TAG_KEY_MAPPING:
            if tagkey not in reference and tagkey not in ["A4","C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "ER", "ID", "JA","JF", "L1", "L2","L4", "UK"]:
                unused_fields.append({tagkey:TAG_KEY_MAPPING[tagkey]})
                selection_options.append({"name": f"{tagkey}: {TAG_KEY_MAPPING[tagkey]}"})

        ui = DialogSelectItems(self.app, selection_options, _("Add fields to reference"), "multi")
        ok = ui.exec()
        if not ok:
            return
        selection = ui.get_selected()
        if not selection:
            return
        cur = self.app.conn.cursor()
        for s in selection:
            short_tag, long_tag = s['name'].split(": ")
            cur.execute("insert into ris (risid,tag,longtag, value) values(?,?,?,'')", [int(ris_id), short_tag, long_tag])
        self.app.conn.commit()
        self.get_data()
        self.app.delete_backup = False
        self._emit_project_table_changes(['ris'])

    def export_references(self):
        """ Export references to .ris file. """

        exp_directory = ExportDirectoryPathDialog(self.app, "QualCoder_references.ris")
        filepath = exp_directory.filepath
        if filepath is None:
            return
        lines = []
        cur = self.app.conn.cursor()
        cur.execute("select distinct risid from ris order by risid asc")
        ris_ids = cur.fetchall()
        for ris_id in ris_ids:
            # First RIS key value is TY
            cur.execute("SELECT value from ris where tag='TY' and risid=?", [ris_id[0]])
            ty = cur.fetchone()
            if ty:
                lines.append(f"TY  - {ty[0]}")
            else:
                lines.append("TY  - JOUR")  # JOUR a default value
            cur.execute("SELECT tag,value from ris where tag != 'TY' and risid=?", [ris_id[0]])
            res = cur.fetchall()
            for r in res:
                if r[0] == 'AU':
                    authors = r[1].split(';')
                    for author in authors:
                        lines.append(f"AU  - {author.strip()}")
                elif r[0] == 'KW':
                    keywords = r[1].split(';')
                    for keyword in keywords:
                        lines.append(f"KW  - {keyword.strip()}")
                else:
                    lines.append(f"{r[0]}  - {r[1]}")
            lines.append("ER  - ")  # End record
        with open(filepath, 'w', encoding='utf-8') as f:
            for line in lines:
                print(line, file=f)
        self.parent_text_edit.append(_("References exported: ") + filepath)
        Message(self.app, _("References exported"), filepath).exec()

    def import_references(self):
        """
        Asks for the source (file or Zotero) and launches the matching importer. File imports
        RIS formatted references from .ris, .txt or PubMed .nbib files. Reference selection,
        duplicate detection (reference and file) and attachment linking happen in the preview
        dialog.
        """

        msg_box = QtWidgets.QMessageBox(self)
        msg_box.setStyleSheet(f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";')
        msg_box.setWindowTitle(_("Import references"))
        msg_box.setText(_("Import references from:"))
        msg_box.setIcon(QtWidgets.QMessageBox.Icon.Question)
        button_file = msg_box.addButton(_("File"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        button_file.setToolTip(_("RIS, TXT or PubMed NBIB file"))
        button_zotero = msg_box.addButton(_("Zotero"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        button_zotero.setToolTip(_("Local Zotero install (experimental)"))
        msg_box.addButton(_("Cancel"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
        msg_box.setDefaultButton(button_file)
        msg_box.exec()
        clicked = msg_box.clickedButton()
        if clicked == button_file:
            self.import_from_file()
        elif clicked == button_zotero:
            self.import_from_zotero()

    def _update_vectorstore(self):
        """
        A single pass over the search index when the batch is done, instead of one per attachment.
        update_vectorstore() reindexes everything missing in the project in one worker, so it
        covers every imported attachment and queues one job instead of one per file.
        """

        if not self.attachments_imported:
            return
        try:
            self.app.vectorstore_update()
        except Exception as err:
            logger.warning(f"Attachment vectorstore update failed: {err}")

    def import_from_file(self):
        """
        Imports RIS references from a .ris, .txt or .nbib file.
        """

        self.pdf_import_code_highlights = None  # Asked once.
        self.attachments_imported = 0
        self.attachments_without_text = []
        RisImport(self.app, self.parent_text_edit, self)  # self: For dialog and db.
        self._warn_about_pdfs_without_text()
        self._update_vectorstore()
        self.get_data()

    def import_from_zotero(self):
        """
        Launches the experimental import from the local Zotero install (local API).
        """

        self.pdf_import_code_highlights = None  # Asked once.
        self.attachments_imported = 0
        self.attachments_without_text = []
        from .manage_references_import_zotero import ZoteroImport
        ZoteroImport(self.app, self.parent_text_edit, self).run()
        self._warn_about_pdfs_without_text()
        self._update_vectorstore()

    def _warn_about_pdfs_without_text(self):
        """ Tells which PDF attachments of the import have no text, e.g. scanned pages. """

        if not self.attachments_without_text:
            return
        msg = _("No text was found in these PDF files (scanned pages?). They were imported without text to code:")
        msg += file_names_for_log(self.attachments_without_text)
        self.parent_text_edit.append(msg + "\n========")
        Message(self.app, _("PDF without text"), msg, "warning").exec()

    def _existing_reference_signatures(self):
        """
        Set of signatures of the references already in the project.
        """

        return existing_reference_signatures(self.app.conn)

    def _attachment_value_readings(self, value):
        """
        Possible readings of a raw attachment value from a .ris, the most literal first.
        Exporters differ: quotes, trailing spaces or carriage returns, ; separated description
        suffixes, file:// and internal-pdf:// schemes, and percent escapes in paths. A file name
        may itself contain ; or %, so no reading is discarded before looking at the disk.
        Args:
            value: raw tag value, String
        Returns:
            List of String paths (possibly relative), empty when there is nothing usable
        """

        from urllib.parse import urlsplit, unquote
        raw = str(value or "").strip().strip('"').strip("'").strip()
        if not raw:
            return []
        if raw.lower().startswith("file:"):
            # A file URL is always escaped; a stray ? or # is still part of the file name
            parts = urlsplit(raw)
            path = parts.path + ("?" + parts.query if parts.query else "") + \
                ("#" + parts.fragment if parts.fragment else "")
            path = unquote(path)
            # On Windows file:///C:/x gives /C:/x, strip the leading slash
            if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
                path = path[1:]
            if parts.netloc and parts.netloc.lower() != "localhost":
                path = f"//{parts.netloc}{path}"  # Network share written as file://server/share
            return [path.strip()] if path.strip() else []
        if raw.lower().startswith("internal-pdf:"):  # EndNote and friends
            raw = re.sub(r"^internal-pdf:/*\d*/?", "", raw, flags=re.IGNORECASE)
        readings = [raw]
        # Description suffix written by some exporters: path;description:Full Text PDF
        head = raw.partition(";")[0].strip()
        if head and head != raw:
            readings.append(head)
        for reading in list(readings):  # URL escapes in plain paths
            unquoted = unquote(reading)
            if unquoted not in readings:
                readings.append(unquoted)
        return [reading.strip() for reading in readings if reading.strip()]

    def _resolve_attachment_path(self, value, ris_dir=""):
        """
        Resolves an attachment path: file:// URL, absolute path, or relative tried against the
        .ris folder (most common in Zotero exports, e.g. files/N/file.pdf) and the project
        folder. Returns the path if it exists and is a supported type, else None.
        """

        for raw in self._attachment_value_readings(value):
            if is_web_address(raw):
                return None  # A web address: its last segment is not a local file
            norm = raw.replace("\\", "/")  # Normalised separators, for basename
            basename = os.path.basename(norm)
            candidates = [raw] if os.path.isabs(raw) else []  # A relative path never from the working folder
            if ris_dir:
                candidates.append(os.path.join(ris_dir, raw))  # Relative to the .ris
                candidates.append(os.path.join(ris_dir, norm))
                candidates.append(os.path.join(ris_dir, basename))  # At its root
            for base in (self.app.project_path, os.path.dirname(self.app.project_path)):
                if base:
                    candidates.append(os.path.join(base, raw))
            for c in candidates:
                if c and c.lower().endswith(ATTACHMENT_EXTENSIONS) and os.path.isfile(c):
                    return c
        logger.debug(f"Attachment not found at its path: {value!r}")
        return None

    def _find_attachment_by_name(self, value, paths_by_name, claimed_paths):
        """
        Last resort for an attachment whose path does not exist (files moved, or an exporter
        that writes no folders): the only file with that name under the .ris folder, unless
        another reference cites that file by its own path.
        Args:
            value: raw tag value, String
            paths_by_name: Dictionary of lowercase file name and the list of paths with that name
            claimed_paths: Set of paths already resolved for other attachment values
        Returns:
            String path, or None
        """

        for raw in self._attachment_value_readings(value):
            name = os.path.basename(raw.replace("\\", "/")).lower()
            if not name.endswith(ATTACHMENT_EXTENSIONS):
                continue
            free = [path_ for path_ in paths_by_name.get(name, []) if path_ not in claimed_paths]
            if len(free) == 1:
                return free[0]
        return None

    def _import_attachment_file(self, file_path, progress=None, notify:bool=True, database_annotations=None):
        """
        Imports an attachment into the project: a document (PDF, EPUB, DOCX, RTF, TXT, MD, HTML)
        is copied to documents/ and its text extracted; an image (JPG, PNG) is copied to images/.
        Creates the source row with attribute placeholders. Returns the file id (fid) or None.
        Mirrors manage_files.load_file_text (same converters, PyMuPDF with join_lines=True for
        PDF, so coding positions map onto the PDF viewer). progress: optional QProgressDialog.
        database_annotations: optional annotations of a PDF kept outside the file (Zotero), a dict
        with markups and notes.
        """

        filename = os.path.basename(file_path)
        ext = os.path.splitext(filename)[1].lower()
        is_image = ext in IMAGE_EXTENSIONS
        folder, mediapath_prefix = ("images", "/images/") if is_image else ("documents", "/docs/")
        cur = self.app.conn.cursor()
        # Name collision: different references may carry attachments with the same file name
        # (e.g. shared libraries). Reuse if unlinked and the same file; otherwise make the name
        # unique, so we break neither source.name UNIQUE nor the existing link.
        cur.execute("select id, risid, mediapath from source where name=? collate nocase", [filename])
        existing = cur.fetchone()
        if existing is not None and existing[1] is None and self._stored_file_matches(existing[2], file_path):
            return existing[0]
        filename = self._free_attachment_name(filename, folder, file_path)
        # Extract text per type.
        text_ = None if is_image else ""
        try:
            if is_image:
                if QtGui.QImageReader(file_path).read().isNull():  # Decoded: the header alone is not enough
                    logger.warning(f"Unreadable image, not imported: {file_path}")
                    return None
            elif ext == ".pdf":
                from .pdf_utils import extract_pdf_fulltext

                def _pdf_progress(page_no, total_pages):  # avance por paginas. Per-page progress.
                    if progress is not None:
                        progress.setLabelText(f"{filename} p:{page_no}/{total_pages}")
                        QtCore.QCoreApplication.processEvents()

                # join_lines=True: Same extraction as manage_files, otherwise coding positions do
                # not map onto the pages.
                text_ = extract_pdf_fulltext(file_path, progress_callback=_pdf_progress, join_lines=True) or ""
            elif ext == ".epub":
                # Extraction shared with manage_files: same text through either route
                text_ = extract_epub_fulltext(file_path)
            elif ext == ".docx":
                from .docx import opendocx, getdocumenttext
                text_ = "\n\n".join(getdocumenttext(opendocx(file_path)))
            elif ext == ".rtf":
                from striprtf.striprtf import rtf_to_text
                with open(file_path, "r", encoding="latin-1") as rtf_file:
                    text_ = rtf_to_text(rtf_file.read())
            elif ext in (".txt", ".md"):
                from .text_decoding import decode_text_with_best_encoding
                text_ = decode_text_with_best_encoding(file_path)[0]
            elif ext in (".html", ".htm"):
                from .html_parser import html_to_text
                from .text_decoding import decode_text_with_best_encoding
                text_ = html_to_text(decode_text_with_best_encoding(file_path)[0])
            else:
                logger.warning(f"Unsupported attachment type, not imported: {file_path}")
                return None
        except Exception as err:
            logger.warning(f"Attachment text extraction failed: {file_path} : {err}")
            return None
        if not is_image and ext != ".pdf":
            # As manage_files: Qt reads \r\n as \n, so other line endings shift coding positions
            text_ = text_.replace("\r\n", "\n").replace("\r", "\n")
            if text_[:1] == "\ufeff":
                text_ = text_[1:]
            if text_ == "":
                logger.warning(f"Attachment without text, not imported: {file_path}")
                return None
        copied_path = self.app.project_path + f"/{folder}/{filename}"
        copy_needed = not os.path.exists(copied_path)  # Else the same file is already there
        try:
            if copy_needed:
                copyfile(file_path, copied_path)
        except Exception as err:
            logger.warning(f"Attachment copy failed: {file_path} : {err}")
            return None
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            cur.execute("insert into source(name,fulltext,mediapath,memo,owner,date) values(?,?,?,?,?,?)",
                        (filename, text_, mediapath_prefix + filename, "", self.app.settings['codername'], now))
            cur.execute("select last_insert_rowid()")
            fid = cur.fetchone()[0]
            # File attribute placeholders.
            cur.execute('select name from attribute_type where caseOrFile ="file"')
            for a in cur.fetchall():
                cur.execute("insert into attribute (name, attr_type, value, id, date, owner) "
                            "values(?,'file','',?,?,?)", [a[0], fid, now, self.app.settings['codername']])
            self.app.conn.commit()
        except Exception as err:
            # Source row and placeholders are saved together or not at all; no stray copy is left
            self.app.conn.rollback()
            logger.warning(f"Attachment not saved to the project: {file_path} : {err}")
            if copy_needed:
                try:
                    os.remove(copied_path)
                except OSError:
                    pass
            return None
        # The search index is not touched per file: import_document queues a worker that rebuilds the
        # whole FAISS index, and a batch would queue one rebuild per attachment. Counted here only;
        # _update_vectorstore does the single pass when the batch ends.
        self.attachments_imported += 1
        if notify:
            self._emit_project_table_changes(['source', 'attribute'])
        self.parent_text_edit.append(filename + _(" imported"))
        if ext == ".pdf":
            if text_.strip() == "":
                self.attachments_without_text.append(filename)
            self._import_pdf_annotations(fid, file_path, text_, progress, database_annotations)
        return fid

    def _free_attachment_name(self, filename, folder, file_path):
        """
        The file name, or a numbered variant of it, that no source uses and that does not
        overwrite another file of the project folder (a copy of the same file may stay).
        Args:
            filename: wanted file name, String
            folder: project folder the file goes to, "documents" or "images"
            file_path: path of the file about to be imported, String
        Returns:
            String
        """

        cur = self.app.conn.cursor()
        base_, keep_ext = os.path.splitext(filename)
        candidate = filename
        n = 2
        while True:
            cur.execute("select 1 from source where name=? collate nocase", [candidate])
            taken = cur.fetchone() is not None
            if not taken:
                target = os.path.join(self.app.project_path, folder, candidate)
                taken = os.path.exists(target) and not self._same_file_content(target, file_path)
            if not taken:
                return candidate
            candidate = f"{base_} ({n}){keep_ext}"
            n += 1

    @staticmethod
    def _same_file_content(path_a, path_b):
        """ True if both paths are readable files with the same content. """

        try:
            return filecmp.cmp(path_a, path_b, shallow=False)
        except OSError:
            return False

    def _stored_file_matches(self, mediapath, file_path):
        """
        True if the project file behind a source mediapath has the same content as file_path.
        Args:
            mediapath: source.mediapath, internal (/docs/, /images/) or linked (docs:, images:), or None
            file_path: path of the file about to be imported, String
        """

        if not mediapath:
            return False
        if mediapath.startswith("/docs/"):
            stored = os.path.join(self.app.project_path, "documents", mediapath[6:])
        elif mediapath.startswith("/images/"):
            stored = os.path.join(self.app.project_path, "images", mediapath[8:])
        elif mediapath.startswith(("docs:", "images:")):
            stored = mediapath.split(":", 1)[1]
        else:
            return False
        return self._same_file_content(stored, file_path)

    def _import_pdf_annotations(self, fid, file_path, fulltext, progress=None, database_annotations=None):
        """
        Annotations and markups of an attached PDF, as in Manage files: text
        annotations to the file memo; highlights and underlines coded under the
        PDF Highlights / PDF Underlines categories if the user agrees (asked once
        per session). Shared pdf_utils helpers: same result through either route.
        """

        from .pdf_utils import extract_pdf_highlights, pdf_annotations_to_file_memo, \
            code_pdf_highlights, pdf_coordinate_markups_to_highlights, pdf_markups_question_text
        outside = database_annotations or {}
        pdf_annotations_to_file_memo(self.app, self.parent_text_edit, fid, file_path,
                                     outside_notes=outside.get('notes'))
        try:
            highlights = extract_pdf_highlights(file_path)
            highlights += pdf_coordinate_markups_to_highlights(file_path, outside.get('markups'))
        except Exception as err:
            logger.warning(f"Markup detection: {file_path} {err}")
            return
        if not highlights:
            return
        if self.pdf_import_code_highlights is None:
            reply = QtWidgets.QMessageBox.question(
                self, _("PDF highlights"), pdf_markups_question_text(highlights),
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.Yes)
            self.pdf_import_code_highlights = reply == QtWidgets.QMessageBox.StandardButton.Yes
        if self.pdf_import_code_highlights:
            code_pdf_highlights(self.app, self.parent_text_edit, fid, file_path, fulltext,
                                highlights, progress, self)

    def showEvent(self, event):
        """ The table takes the keyboard focus when the window opens, so Ctrl+F works without a click first. """

        super().showEvent(event)
        if not self._table_focused_on_open:
            self._table_focused_on_open = True
            self.ui.tableWidget_refs.setFocus()

    def keyPressEvent(self, event):
        """ Used to activate buttons.
        Ctrl 2 to 5
        """
        key = event.key()
        mods = QtWidgets.QApplication.keyboardModifiers()
        # Ctrl 2 to 5
        if mods & QtCore.Qt.KeyboardModifier.ControlModifier:
            if key == QtCore.Qt.Key.Key_2:
                self.unlink_files()
                return
            if key == QtCore.Qt.Key.Key_3:
                self.edit_reference()
                return
            if key == QtCore.Qt.Key.Key_4:
                self.import_references()
                return
            if key == QtCore.Qt.Key.Key_5:
                self.delete_reference()
                return

    def eventFilter(self, object_, event):
        """ L Link files to reference.
        U to unlink selected files
        """

        if event.type() == QtCore.QEvent.Type.KeyPress:  # Not the shortcut check and release of the same key
            key = event.key()
            mod = event.modifiers()
            # Plain keys only: Ctrl+L / Ctrl+U must not link or unlink.
            if key == QtCore.Qt.Key.Key_L and mod == QtCore.Qt.KeyboardModifier.NoModifier and (
                    self.ui.tableWidget_refs.hasFocus() or self.ui.tableWidget_files.hasFocus()):
                self.link_reference_to_files()
                return True
            if key == QtCore.Qt.Key.Key_U and mod == QtCore.Qt.KeyboardModifier.NoModifier and (
                    self.ui.tableWidget_refs.hasFocus() or self.ui.tableWidget_files.hasFocus()):
                self.unlink_files()
                return True
        return False

    def unlink_files(self, fid:int|None=None, notify:bool=True):
        """ Remove linked reference from selected files.
        Called by:
            pushButton_unlink: Uses selected rows in files table. Does not use parameters.
            Method: edit_reference. Uses parameter.
        Args:
            fid Integer source table id, or None
        """

        # Get selected file id from parameter or selected table_files rows
        fid_list = []
        if fid:
            fid_list.append(fid)
        else:
            # Use selected table_file rows
            file_row_model_index = self.ui.tableWidget_files.selectionModel().selectedRows()
            if not file_row_model_index:
                return
            for i in file_row_model_index:
                if not self.ui.tableWidget_files.isRowHidden(i.row()):
                    fid_list.append(i.data())
        if not fid_list:
            return

        cur = self.app.conn.cursor()
        for fid in fid_list:
            cur.execute("update source set risid=null where id=?", [fid])
            self.app.conn.commit()
            # Clear Ref attributes
            attributes = ["Ref_Authors", "Ref_Title", "Ref_Type", "Ref_Year", "Ref_Journal"]
            sql = "update attribute set value='' where id=? and name=?"
            for attribute in attributes:
                cur.execute(sql, [fid, attribute])
                self.app.conn.commit()
        if notify:
            self._emit_project_table_changes(['source', 'attribute'])
        self.get_data()

    def link_reference_to_files(self, ris_id:int|None=None, fid:int|None=None, notify:bool=True,
                                refresh:bool=True):
        """ Link the selected files to the selected reference.

        Called by:
            pushButton_link: Uses selected rows in references and files tables. Does not use parameters.
            Method: auto_link_files_to_references. Uses parameters.
        Args:
            ris_id Integer reference id , or None
            fid Integer source table id, or None
            refresh Boolean, False skips the table reload (batch imports reload once at the end)
        """

        # Get reference id from first selected row, or via parameter ris_id
        if not ris_id:
            ref_row_model_index = self.ui.tableWidget_refs.selectionModel().selectedRows()
            if not ref_row_model_index:
                return
            # Only get the first reference selected index. Column 0 data.
            ris_id = int(ref_row_model_index[0].data())
        ref = None
        for r in self.refs:
            if r['risid'] == ris_id:
                ref = r
                break
        if ref is None:
            # risid without a loaded reference (desync): avoid TypeError below.
            logger.warning(f"link_reference_to_files: risid {ris_id} not found in refs")
            return
        # Get selected file id from parameter or selected table_files rows
        fid_list = []
        if fid:
            fid_list.append(fid)
        else:
            # Use selected table_file rows
            file_row_model_index = self.ui.tableWidget_files.selectionModel().selectedRows()
            if not file_row_model_index:
                return
            for i in file_row_model_index:
                if not self.ui.tableWidget_files.isRowHidden(i.row()):
                    fid_list.append(i.data())

        attr_values = {"Ref_Authors": "", "Ref_Title": "", "Ref_Type": "", "Ref_Year": "", "Ref_Journal": ""}
        # Authors, as in the citation; the editors of an edited work without authors
        attr_values['Ref_Authors'] = reference_authors(ref) or reference_editors(ref)
        # Get reference type, e.g. Journal, book
        if 'TY' in ref:
            attr_values['Ref_Type'] = ref['TY']
        # Get the first title based on this order from several tags
        for tag in ("TI", "T1", "ST", "TT"):
            try:
                attr_values['Ref_Title'] = ref[tag]
                break
            except KeyError:
                pass
        # Get reference year from examining several tags
        if 'PY' in ref:
            attr_values['Ref_Year'] = reference_year(ref['PY'])
        if attr_values['Ref_Year'] == "" and 'Y1' in ref:
            attr_values['Ref_Year'] = reference_year(ref['Y1'])
        attr_values['Ref_Journal'] = ref['journal_vol_issue']

        cur = self.app.conn.cursor()
        sql = "update attribute set value=? where id=? and name=?"
        values_missing = False
        for fid in fid_list:  # file_row_model_index:
            cur.execute("update source set risid=? where id=?", [ris_id, fid])
            self.app.conn.commit()
            for attribute in attr_values:
                cur.execute(sql, [attr_values[attribute], fid, attribute])
                values_missing = values_missing or cur.rowcount == 0
                self.app.conn.commit()
        if values_missing:
            # No Ref_ attributes in the project yet, or none for these files: create, then store.
            changed_tables = create_reference_file_attributes(self.app)
            for fid in fid_list:
                for attribute in attr_values:
                    cur.execute(sql, [attr_values[attribute], fid, attribute])
            self.app.conn.commit()
            if 'attribute_type' in changed_tables:
                self._emit_project_table_changes(['attribute_type'])
        if notify:
            self._emit_project_table_changes(['source', 'attribute'])
        if refresh:
            self.get_data()

    def edit_reference(self, ris_id=None):
        """ Edit selected reference.
         Also, update source attributes for this reference.
         Args:
             risid : None or an integer id for a new manually inserted reference
        """

        if ris_id is None:
            ref_row_obj = self.ui.tableWidget_refs.selectionModel().selectedRows()
            if not ref_row_obj:
                return
            ris_id = int(ref_row_obj[0].data())  # Only One index returned. Column 0 data
        ref_data = None
        for r in self.refs:
            if r['risid'] == ris_id:
                ref_data = r
        if ref_data is None:  # Same guard.
            return
        short_dict = {}
        for k in ref_data:
            if len(k) == 2:
                short_dict[k] = ref_data[k]
        reference_editor = QtWidgets.QDialog()
        ui_re = Ui_DialogReferenceEditor()
        ui_re.setupUi(reference_editor)
        ui_re.tableWidget.setStyleSheet(f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";')
        ui_re.buttonBox.setStyleSheet(f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";')
        ui_re.tableWidget.setColumnCount(3)
        ui_re.tableWidget.setHorizontalHeaderLabels([_("Field"), "Code", _("Data")])
        ui_re.tableWidget.hideColumn(1)
        for row, key in enumerate(short_dict):
            ui_re.tableWidget.insertRow(row)
            item_code = QtWidgets.QTableWidgetItem(key)
            item_code.setFlags(item_code.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            longtag = ""
            for tagkey in TAG_KEY_MAPPING:
                if key == tagkey:
                    longtag = TAG_KEY_MAPPING[tagkey]
            item_tag = QtWidgets.QTableWidgetItem(longtag or key)  # Tags the RIS library has no name for, by code
            item_tag.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
            ui_re.tableWidget.setItem(row, 0, item_tag)
            ui_re.tableWidget.setItem(row, 1, item_code)
            if key in ("AB", "N1"):
                text_edit= QtWidgets.QTextEdit()
                text_edit.setText(short_dict[key])
                ui_re.tableWidget.setCellWidget(row, 2, text_edit)
            elif key == "TY":  # Chosen from the list, as when creating a reference
                type_combo = QtWidgets.QComboBox()
                for type_code, type_name in ref_types.items():
                    type_combo.addItem(f"{type_name} - {type_code}", type_code)
                if type_combo.findData(short_dict[key]) == -1:  # A type outside the list is kept as it is
                    type_combo.addItem(short_dict[key], short_dict[key])
                type_combo.setCurrentIndex(type_combo.findData(short_dict[key]))
                ui_re.tableWidget.setCellWidget(row, 2, type_combo)
            else:
                item_value = QtWidgets.QTableWidgetItem(short_dict[key])
                ui_re.tableWidget.setItem(row, 2, item_value)
        ui_re.tableWidget.resizeColumnsToContents()
        ui_re.tableWidget.horizontalHeader().setStretchLastSection(True)
        ui_re.tableWidget.resizeRowsToContents()
        ok = reference_editor.exec()
        if not ok:
            return
        cur = self.app.conn.cursor()
        ref_edited = False
        for row, key in enumerate(short_dict):
            # Check if key is present in ris table, if not, insert it
            cur.execute("select tag from ris where risid=? and tag=?", [ris_id, key])
            key_exists = cur.fetchone()
            if not key_exists:
                cur.execute("insert into ris (risid,tag,longtag,value) values(?,?,?,'')",
                            [ris_id, key, TAG_KEY_MAPPING.get(key, "")])
                self.app.conn.commit()
            if key in ("AB", "N1"):
                value = ui_re.tableWidget.cellWidget(row, 2).toPlainText()
                cur.execute("update ris set value=? where risid=? and tag=?", [value, ris_id, key])
                self.app.conn.commit()
                ref_edited = True
            if key == "TY":
                value = ui_re.tableWidget.cellWidget(row, 2).currentData()
                if value != short_dict[key]:
                    cur.execute("update ris set value=? where risid=? and tag=?", [value, ris_id, key])
                    self.app.conn.commit()
                    ref_edited = True
            elif key not in ("AB", "N1") and ui_re.tableWidget.item(row, 2).text() != short_dict[key]:
                value = ui_re.tableWidget.item(row, 2).text()
                cur.execute("update ris set value=? where risid=? and tag=?", [value, ris_id, key])
                self.app.conn.commit()
                ref_edited = True
        # Update Reference attributes. unlink_files and link_reference_to_files emit
        # per call, so they are silenced here and one event covers the whole edit.
        relinked = False
        for file_ in self.files:
            if file_['risid'] == ris_id:
                self.unlink_files(file_['id'], notify=False)
                self.link_reference_to_files(ris_id, file_['id'], notify=False)
                relinked = True
        if ref_edited or relinked:
            tables = ['ris'] if ref_edited else []
            if relinked:
                tables += ['source', 'attribute']
            self._emit_project_table_changes(tables)
        if ref_edited:
            self.parent_text_edit.append(_("Reference edited."))
        self.get_data()
        self.fill_table_refs()

    def delete_reference(self):
        """ Delete the selected reference.
        Remove reference risid from source table and remove source attribute values.
        """

        ref_row_obj = self.ui.tableWidget_refs.selectionModel().selectedRows()
        if not ref_row_obj:
            return
        # Only use first reference index row. Column 0 data
        ris_id = int(ref_row_obj[0].data())
        note = _("Delete this reference.") + f" Ref id: {ris_id}\n"
        for r in self.refs:
            if r['risid'] == ris_id:
                note += r['vancouver']
        ui = DialogConfirmDelete(self.app, note)
        ok = ui.exec()
        if not ok:
            return
        cur = self.app.conn.cursor()
        cur.execute("select id from source where risid=?", [ris_id])
        source_ids = cur.fetchall()
        cur.execute("update source set risid=null where risid=?", [ris_id])
        cur.execute("delete from ris where risid=?", [ris_id])
        self.app.conn.commit()
        # Clear Reference attributes
        attributes = ["Ref_Authors", "Ref_Title", "Ref_Type", "Ref_Year", "Ref_Journal"]
        sql = "update attribute set value='' where id=? and name=?"
        for source in source_ids:
            for attribute in attributes:
                cur.execute(sql, [source[0], attribute])
                self.app.conn.commit()
        self._emit_project_table_changes(['ris', 'source', 'attribute'])
        self.get_data()
        self.fill_table_refs()
        self.fill_table_files()
        self.parent_text_edit.append(_("Reference deleted."))

    def create_reference(self):
        """ Create a reference manually. Need these core items: TY TI A1 PY. """

        newref = DialogNewReference(self.app)
        ok = newref.exec()
        if not ok:
            return
        ref_data = []
        ref_data.append(["TY", 'type_of_reference', newref.combo.currentText().split(' - ')[1]])
        rows = newref.ui.tableWidget.rowCount()
        for r in range (1, rows):
            tag = newref.ui.tableWidget.item(r, 1).text()
            if tag == "AB":
                value = newref.ab_text_edit.toPlainText()
            elif tag == "N1":
                value = newref.n1_text_edit.toPlainText()
            else:
                try:
                    value = newref.ui.tableWidget.item(r, 2).text()
                except AttributeError:
                    value = ''
            for keytag in TAG_KEY_MAPPING:
                if tag == keytag:
                    longtag = TAG_KEY_MAPPING[tag]
            ref_data.append([tag, longtag, value])

        cur = self.app.conn.cursor()
        cur.execute("select max(risid) from ris")
        res = cur.fetchone()
        max_risid = 0
        if res is not None and res[0] is not None:
            max_risid = res[0]
        max_risid += 1

        for item in ref_data:
            cur.execute("insert into ris (risid,tag,longtag,value) values (?,?,?,?)",
                        [max_risid, item[0], item[1], item[2]])
        self.app.conn.commit()

        self._emit_project_table_changes(['ris'])
        self.get_data()
        self.fill_table_refs()


class DialogNewReference(QtWidgets.QDialog):
    """ Dialog to enter a reference. """

    def __init__(self, app):

        self.app = app
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_DialogReferenceEditor()
        self.ui.setupUi(self)
        self.setWindowTitle(_("New Reference"))
        self.ui.tableWidget.setStyleSheet(f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";')
        self.ui.buttonBox.setStyleSheet(f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";')
        self.ui.tableWidget.setColumnCount(3)
        self.ui.tableWidget.hideColumn(1)
        self.ui.tableWidget.setHorizontalHeaderLabels([_("Field"), "Code", _("Data")])
        label = QtWidgets.QLabel("Separate authors using ; Separate keywords and phrases with ;")
        self.ui.gridLayout.addWidget(label, 2, 0, 1, 1)
        self.combo = QtWidgets.QComboBox()
        display = []
        for item in ref_types.keys():
            display.append(f"{ref_types[item]} - {item}")
        self.combo.addItems(display)
        self.ui.tableWidget.insertRow(0)
        self.ui.tableWidget.setCellWidget(0, 2, self.combo)
        item_tag = QtWidgets.QTableWidgetItem(_("Reference type"))
        item_tag.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
        self.ui.tableWidget.setItem(0, 0, item_tag)
        item_code = QtWidgets.QTableWidgetItem("TY")
        self.ui.tableWidget.setItem(0, 1, item_code)
        self.ab_text_edit = QtWidgets.QTextEdit()
        self.n1_text_edit = QtWidgets.QTextEdit()
        self.field_map = {}
        for tagkey in TAG_KEY_MAPPING:
            if tagkey not in ["A4", "C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "ER",
                              "ID", "JA", "JF", "L1", "L2", "L4", "UK"]:
                self.field_map[tagkey] = TAG_KEY_MAPPING[tagkey]
        # Initial setup for JOUR
        self.create_rows()
        self.combo.currentTextChanged.connect(self.create_rows)

    def create_rows(self):
        data_persist = {}  # If the combobox changes, preserve entered data
        for row in range(self.ui.tableWidget.rowCount()):
            code =self.ui.tableWidget.item(row, 1).text()
            data = self.ui.tableWidget.item(row, 2)
            if data is not None and code not in ("AB", "N1"):
                data_persist[code] = data.text()
            if code == "AB":
                data_persist[code] = self.ab_text_edit.toPlainText()
            if code == "N1":
                data_persist[code] = self.n1_text_edit.toPlainText()

        self.ui.tableWidget.setRowCount(1)
        self.ab_text_edit = QtWidgets.QTextEdit()  # Need to redefine, avoids free memory release for variable issue
        self.n1_text_edit = QtWidgets.QTextEdit()  # Need to redefine
        ref_type = self.combo.currentText().split(" - ")[1]
        if ref_type in ref_type_fields:
            fields = ref_type_fields[ref_type].split()
        else:
            fields = ref_type_fields['GEN'].split()
        for row, key in enumerate(fields):
            self.ui.tableWidget.insertRow(row + 1)
            item_tag = QtWidgets.QTableWidgetItem(self.field_map[key].replace('_', ' '))
            item_tag.setFlags(QtCore.Qt.ItemFlag.NoItemFlags) 
            if key == "AU":
                item_tag.setToolTip(_("Separate authors using ;"))
            if key == "M1":
                item_tag.setToolTip(_("Miscellaneous"))
            self.ui.tableWidget.setItem(row + 1, 0, item_tag)

            item_code = QtWidgets.QTableWidgetItem(key)
            item_code.setFlags(item_code.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(row + 1, 1, item_code)

            if key == "AB":
                self.ab_text_edit.setText(data_persist.get("AB", ""))
                self.ui.tableWidget.setCellWidget(row + 1, 2, self.ab_text_edit)
            elif key == "N1":
                self.n1_text_edit.setText(data_persist.get("N1", ""))
                self.ui.tableWidget.setCellWidget(row + 1, 2, self.n1_text_edit)
            else:
                value = data_persist.get(key, "")
                item = QtWidgets.QTableWidgetItem(value)
                self.ui.tableWidget.setItem(row + 1, 2, item)
        self.ui.tableWidget.horizontalHeader().setStretchLastSection(True)
        self.ui.tableWidget.resizeRowsToContents()


ref_type_fields = {
    'ABST': 'TI AB AU PY CY SP EP DO UR Y2 KW N1',
    'ANCIENT': 'TI T2 TT TA AU PY LA SN CY PB SP EP OP RP KW N1',
    'ADVS': 'TI T2 AU PY M3 CY PB OP RP DO KW N1',
    'ART': 'TI T2 AU PY M3 CY PB OP RP DO KW N1',
    'BLOG': 'TI AU PY CY AB SP EP UR Y2 KW N1',
    'BILL': 'TI AU PY DA PB IS M1 SE UR KW N1',
    'BOOK': 'TI T2 AU PY VL NV IS SN CY PB SP EP OP RP KW N1',
    'CHAP': 'TI T2 AU PY VL NV IS SN CY PB SE SP EP OP RP KW N1',
    'CPAPER': 'TI T2 AU PY VL NV IS SN CY PB SE SP EP DO UR KW N1',
    'EBOOK': 'TI T2 AU PY VL NV IS SN CY PB SP EP OP RP DO KW N1',
    'ECHAP': 'TI T2 AU PY VL NV IS SE SN CY PB SP EP OP RP DO KW N1',
    'EJOUR': 'TI AU PY JO VL IS SP EP DO UR AB KW N1',
    'ENCYC': 'TI T2 AU PY VL NV IS SN CY PB SP EP OP RP KW N1',
    'GEN': 'TI T2 AU PY VL NV IS SN CY PB SP EP OP RP DO KW N1',
    'INPR': 'TI AU PY JO DO UR AB KW N1',
    'JOUR': 'TI AU PY JO VL IS SP EP DO UR AB KW N1',
    'MULTI': 'TI T2 AU PY M3 CY PB OP RP DO UR KW N1',
    'NEWS': 'TI AU PY CY ET IS VL NV AB SE SP DO EP SN UR KW N1',
    'RPRT': 'TI AU PY CY ET IS VL NV AB SP DO EP SN UR KW N1',
    'SER': 'TI AU PY CY ET IS VL NV AB SP DO EP SN UR KW N1',
    'SOUND': 'TI T2 AU PY M3 CY PB OP RP DO KW N1',
    'THES': 'TI AU PY CY AB SP EP DO UR KW N1',
    'UNBILL': 'TI AU PY DA PB IS M1 SE UR KW N1',
    'VIDEO': 'TI T2 AU PY M3 CY PB OP RP DO KW N1',
    'WEB': 'TI AU PY CY AB SP EP DO UR Y2 KW N1'
}




