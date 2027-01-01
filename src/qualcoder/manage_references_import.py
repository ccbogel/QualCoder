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

Author: Colin Curtain (ccbogel)
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder-org.github.io
https://qualcoder.org/
"""

# Dialog to choose the references to import, from .ris and .nbib files or from Zotero: the sources
# and their reference types on the left, the references with their duplicate status on the right.
# It does not insert anything: it only returns the chosen rows and whether to import attachments.

import logging
import re
import unicodedata

from PyQt6 import QtCore, QtGui, QtWidgets
import qtawesome as qta

from .GUI.ui_dialog_manage_references_import import Ui_DialogImportReferences
from .helpers import setup_search_shortcuts

logger = logging.getLogger(__name__)

# RIS tags that make up a signature.
SIGNATURE_TAGS = ('TI', 'T1', 'PY', 'Y1', 'AU', 'A1', 'A2', 'A3', 'A4', 'ED')

# Attachment types QualCoder can import. Single source of truth for the .ris collector, the path
# resolver and the attachment importer.
SNAPSHOT_EXTENSIONS = ('.html', '.htm')
IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png')
ATTACHMENT_EXTENSIONS = ('.pdf', '.epub', '.docx', '.rtf', '.txt', '.md') + SNAPSHOT_EXTENSIONS + IMAGE_EXTENSIONS

# RIS link tags that can carry an attachment. Zotero writes PDFs in L1 and other attachments (EPUB
# for instance) in L4, which in RIS means image and rispy maps to 'figure'; looking only at L1/L2
# therefore dropped EPUBs silently. All four are accepted and _resolve_attachment_path decides,
# since it only returns a path when the file exists and is of a supported type.
ATTACHMENT_TAGS = ('L1', 'L2', 'L3', 'L4')


def is_web_address(value):
    """ True if an attachment value is a web address and not a file path. """

    return bool(re.match(r"\s*https?://", str(value), re.IGNORECASE))


def file_names_for_log(paths, limit=20):
    """ File names of the given paths as indented lines for the log, the first ones when there are many. """

    names = [str(path).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] for path in paths]
    lines = "".join("\n    " + name for name in names[:limit])
    return lines + ("\n    ..." if len(names) > limit else "")


def has_document(paths):
    """ True if any of the attachment paths is a document other than a web page snapshot or an image. """

    return not all(str(path).lower().endswith(SNAPSHOT_EXTENSIONS + IMAGE_EXTENSIONS) for path in paths)


def without_redundant_snapshots(paths):
    """ Drops web page snapshots when the reference also has another document (PDF, EPUB, DOCX
    ...): saved articles usually carry both.
    Args:
        paths: attachment file paths of one reference, List of String
    Returns:
        List of String
    """

    if not has_document(paths):
        return list(paths)
    return [path for path in paths if not str(path).lower().endswith(SNAPSHOT_EXTENSIONS)]


def normalise_for_signature(text):
    """ Lowercase, accent-folded, punctuation stripped, whitespace collapsed. """

    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text)).strip()


def reference_signature(tag_value_pairs):
    """ Builds a normalized signature (title|year|authors) to detect duplicate references, from
    (tag, value) pairs in RIS format. Returns the signature, or None if there is no title (then
    it is not deduplicated, to avoid grouping references with insufficient data). Every person
    counts once, whatever the tag and the order, as exporters place editors in different tags.
    """

    title = ""
    year = ""
    authors = []
    for tag, value in tag_value_pairs:
        if value is None:
            continue
        t = str(tag).upper()
        v = str(value).strip()
        if not v:
            continue
        if t in ("TI", "T1") and not title:
            title = v
        elif t in ("PY", "Y1") and not year:
            m = re.search(r"\d{4}", v)
            year = m.group(0) if m else v
        elif t in ("AU", "A1", "A2", "A3", "A4", "ED"):
            authors.extend(normalise_for_signature(name) for name in v.split(";"))
    if not title:
        return None
    return normalise_for_signature(title) + "|" + year + "|" + " ".join(sorted(set(filter(None, authors))))


def existing_reference_signatures(conn):
    """ Set of signatures of the references already in the project. One query for the whole
    project, instead of one query per tag per reference as the previous detection did.
    """

    cur = conn.cursor()
    placeholders = ",".join("?" * len(SIGNATURE_TAGS))
    cur.execute(f"select risid, tag, value from ris where tag in ({placeholders}) order by risid",
                list(SIGNATURE_TAGS))
    by_risid = {}
    for risid, tag, value in cur.fetchall():
        by_risid.setdefault(risid, []).append((tag, value))
    signatures = set()
    for risid, pairs in by_risid.items():
        sig = reference_signature(pairs)
        if sig:
            signatures.add(sig)
    return signatures

# Colour for the "duplicate" status text (readable on light and dark themes).
DUPLICATE_COLOR = "#d9534f"


def import_progress_dialog(parent, total, first_label=""):
    """ Import progress dialog, with the same settings as manage_files.import_files: window modal,
    Importing title, no minimum duration and no autoReset/autoClose (without them Qt hides it
    on reaching the maximum, and with a single file it closed before the page by page
    extraction started). The caller must close it when finished.
    Args:
        parent: parent widget
        total: number of steps, Integer
        first_label: label shown before the first step, String
    Returns:
        QProgressDialog
    """

    progress = QtWidgets.QProgressDialog(first_label, None, 0, total, parent)
    progress.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
    progress.setWindowTitle(_("Importing"))
    progress.setMinimumDuration(0)  # Show immediately
    progress.setAutoReset(False)
    progress.setAutoClose(False)
    progress.show()
    return progress


class DialogImportReferences(QtWidgets.QDialog):
    """ Pick the references to import: the sources and their groups on the left, the references
    of the selected one on the right. Checked references are kept while browsing. Base of the
    Zotero and the RIS file import dialogs.
    A reference row is a dict with id (unique and hashable), title, creator, year, type,
    attachment and signature; each importer adds the keys it needs to import the reference.
    """

    COL_CHECK = 0
    COL_TITLE = 1
    COL_CREATOR = 2
    COL_YEAR = 3
    COL_TYPE = 4
    COL_ATTACHMENT = 5
    COL_STATUS = 6

    NODE_ROLE = QtCore.Qt.ItemDataRole.UserRole  # Key of a tree node
    TYPE_ROLE = QtCore.Qt.ItemDataRole.UserRole  # Reference type of a row of the types list, None for all
    ROW_ROLE = QtCore.Qt.ItemDataRole.UserRole  # Index into shown_rows
    SEARCH_ROLE = QtCore.Qt.ItemDataRole.UserRole + 1  # Lowercase text the filter looks in

    def __init__(self, app, parent, existing_signatures):
        """
        Args:
            app: App class
            parent: parent widget
            existing_signatures: Set of signatures of the references already in the project
        """

        super().__init__(parent)
        self.app = app
        self.existing_signatures = existing_signatures
        self.chosen = {}  # row id -> row, in the order checked
        self.chosen_signatures = {}  # row id -> signature
        self.shown_node = None
        self.node_rows = []  # References of the shown source, of every type
        self.shown_type = None  # Reference type listed, None for all
        self.shown_rows = []
        self.shown_duplicates = []

        self.ui = Ui_DialogImportReferences()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        self.setStyleSheet(f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";')
        table = self.ui.tableWidget_items
        table.setHorizontalHeaderLabels([_("Import"), _("Title"), _("Creator"), _("Year"), _("Type"),
                                         _("Attachment"), _("Status")])
        table.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
        header = table.horizontalHeader()
        resize = QtWidgets.QHeaderView.ResizeMode
        for column in (self.COL_CHECK, self.COL_YEAR, self.COL_ATTACHMENT, self.COL_STATUS):
            header.setSectionResizeMode(column, resize.ResizeToContents)
        header.setSectionResizeMode(self.COL_TITLE, resize.Stretch)
        header.setSectionResizeMode(self.COL_CREATOR, resize.Interactive)
        header.setSectionResizeMode(self.COL_TYPE, resize.Interactive)
        table.setColumnWidth(self.COL_CREATOR, 140)
        table.setColumnWidth(self.COL_TYPE, 130)
        self.ui.splitter.setSizes([230, 870])
        self.ui.splitter_sources.setSizes([340, 200])
        self.ui.stackedWidget.setCurrentWidget(self.ui.page_browser)
        self.import_button = self.ui.buttonBox.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)

        self.ui.treeWidget_sources.currentItemChanged.connect(self._on_node_selected)
        self.ui.listWidget_types.currentItemChanged.connect(self._on_type_selected)
        self.ui.lineEdit_filter.textChanged.connect(self._apply_filter)
        setup_search_shortcuts(self.ui.lineEdit_filter, parent_widget=self.ui.page_browser)
        self.ui.pushButton_clear_filter.setIcon(qta.icon('mdi6.filter-off-outline', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_clear_filter.clicked.connect(self._clear_filter)
        retain = self.ui.pushButton_clear_filter.sizePolicy()
        retain.setRetainSizeWhenHidden(True)  # The filter box does not jump when the button shows
        self.ui.pushButton_clear_filter.setSizePolicy(retain)
        self.ui.pushButton_clear_filter.setVisible(False)  # Hidden until a filter is active
        self.ui.pushButton_select_all.clicked.connect(lambda: self._check_shown_rows("all"))
        self.ui.pushButton_select_none.clicked.connect(lambda: self._check_shown_rows("none"))
        self.ui.pushButton_select_new.clicked.connect(lambda: self._check_shown_rows("new"))
        table.itemChanged.connect(self._on_table_item_changed)
        table.cellDoubleClicked.connect(self._toggle_row)
        self._update_summary()

    def keyPressEvent(self, event):
        """ Enter only acts on a focused button: typed in the filter it must not start the import. """

        is_enter = event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter)
        if is_enter and not isinstance(self.focusWidget(), QtWidgets.QPushButton):
            return
        super().keyPressEvent(event)

    # --- Sources tree ---

    def _add_tree_node(self, parent_node, text, node, icon, bold=False):
        """ Adds a node to the sources tree, under parent_node or at the top level.
        Args:
            parent_node: QTreeWidgetItem or None
            text: String
            node: hashable key, passed to rows_of_node when the node is selected
            icon: QIcon
            bold: Boolean
        Returns:
            QTreeWidgetItem
        """

        tree_node = QtWidgets.QTreeWidgetItem([text])
        tree_node.setData(0, self.NODE_ROLE, node)
        tree_node.setIcon(0, icon)
        tree_node.setToolTip(0, text)
        if bold:
            font = tree_node.font(0)
            font.setBold(True)
            tree_node.setFont(0, font)
        if parent_node is None:
            self.ui.treeWidget_sources.addTopLevelItem(tree_node)
        else:
            parent_node.addChild(tree_node)
        return tree_node

    def rows_of_node(self, node):
        """ Reference rows of a tree node, or None while they are not available yet. """

        raise NotImplementedError

    def _on_node_selected(self, current, _previous=None):
        """ Shows the references of the selected source. """

        if current is None:
            return
        self.shown_node = current.data(0, self.NODE_ROLE)
        rows = self.rows_of_node(self.shown_node)
        self._show_rows(rows or [])
        if rows is None:
            self.ui.label_list_status.setText(_("Loading..."))

    # --- Reference types ---

    def _show_rows(self, rows):
        """ Lists the references of a source, and its reference types in the list below the sources. """

        self.node_rows = rows
        self.shown_type = None
        types_list = self.ui.listWidget_types
        types_list.blockSignals(True)
        types_list.clear()
        counts = {}
        for row in rows:
            counts[row["type"]] = counts.get(row["type"], 0) + 1
        if rows:
            all_types = QtWidgets.QListWidgetItem(qta.icon('mdi6.tag-multiple-outline'),
                                                  _("All types") + f" ({len(rows)})")
            font = all_types.font()
            font.setBold(True)
            all_types.setFont(font)
            types_list.addItem(all_types)
            type_icon = qta.icon('mdi6.tag-outline')
            for type_name in sorted(counts, key=str.lower):
                type_row = QtWidgets.QListWidgetItem(type_icon, f"{type_name or '-'} ({counts[type_name]})")
                type_row.setData(self.TYPE_ROLE, type_name)
                types_list.addItem(type_row)
            types_list.setCurrentRow(0)
        types_list.blockSignals(False)
        self._fill_table(rows)

    def _on_type_selected(self, current, _previous=None):
        """ Lists the references of the selected type, of the shown source. """

        if current is None:
            return
        self.shown_type = current.data(self.TYPE_ROLE)
        if self.shown_type is None:
            self._fill_table(self.node_rows)
        else:
            self._fill_table([row for row in self.node_rows if row["type"] == self.shown_type])

    # --- References table ---

    def _clear_table(self):
        table = self.ui.tableWidget_items
        table.blockSignals(True)
        table.setSortingEnabled(False)
        table.setRowCount(0)
        table.blockSignals(False)
        self.shown_rows = []
        self.shown_duplicates = []

    def _read_only_cell(self, text):
        cell = QtWidgets.QTableWidgetItem(str(text))
        cell.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable)
        return cell

    def _fill_table(self, rows):
        """ One table row per reference listed. References already in the project, repeated in
        this list, or checked under another id elsewhere, are marked as duplicates.
        """

        self._clear_table()
        table = self.ui.tableWidget_items
        self.shown_rows = rows
        duplicate_brush = QtGui.QBrush(QtGui.QColor(DUPLICATE_COLOR))
        # Repeats are judged on the whole source, so a type shown alone gives the same status
        first_id_by_signature = {}
        for row in list(self.node_rows) + list(rows):
            if row["signature"]:
                first_id_by_signature.setdefault(row["signature"], row["id"])
        chosen_id_by_signature = {}
        for row_id, signature in self.chosen_signatures.items():
            chosen_id_by_signature.setdefault(signature, row_id)
        table.blockSignals(True)
        table.setUpdatesEnabled(False)
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            signature = row["signature"]
            chosen_as = chosen_id_by_signature.get(signature)
            if not signature:
                duplicate = False
            elif chosen_as is not None:
                duplicate = chosen_as != row["id"] or signature in self.existing_signatures
            else:
                duplicate = signature in self.existing_signatures or first_id_by_signature[signature] != row["id"]
            self.shown_duplicates.append(duplicate)

            check = QtWidgets.QTableWidgetItem()
            check.setFlags(QtCore.Qt.ItemFlag.ItemIsUserCheckable | QtCore.Qt.ItemFlag.ItemIsEnabled |
                           QtCore.Qt.ItemFlag.ItemIsSelectable)
            checked = row["id"] in self.chosen
            check.setCheckState(QtCore.Qt.CheckState.Checked if checked else QtCore.Qt.CheckState.Unchecked)
            check.setData(self.ROW_ROLE, index)
            check.setData(self.SEARCH_ROLE, f"{row['title']} {row['creator']} {row['year']}".lower())
            table.setItem(index, self.COL_CHECK, check)
            title_cell = self._read_only_cell(row["title"])
            title_cell.setToolTip(row["title"])
            table.setItem(index, self.COL_TITLE, title_cell)
            table.setItem(index, self.COL_CREATOR, self._read_only_cell(row["creator"]))
            table.setItem(index, self.COL_YEAR, self._read_only_cell(row["year"]))
            table.setItem(index, self.COL_TYPE, self._read_only_cell(row["type"]))
            table.setItem(index, self.COL_ATTACHMENT, self._read_only_cell(row["attachment"]))
            status_cell = self._read_only_cell(_("Duplicate") if duplicate else _("New"))
            if duplicate:
                status_cell.setForeground(duplicate_brush)
            table.setItem(index, self.COL_STATUS, status_cell)
        table.setUpdatesEnabled(True)
        table.blockSignals(False)
        table.horizontalHeader().setSortIndicator(-1, QtCore.Qt.SortOrder.AscendingOrder)
        table.setSortingEnabled(True)
        self._apply_filter()

    def _apply_filter(self, _text=None):
        """ Hides the rows whose title, creator and year do not contain the filter text. """

        table = self.ui.tableWidget_items
        query = self.ui.lineEdit_filter.text().strip().lower()
        shown = 0
        for row in range(table.rowCount()):
            hidden = bool(query) and query not in (table.item(row, self.COL_CHECK).data(self.SEARCH_ROLE) or "")
            table.setRowHidden(row, hidden)
            if not hidden:
                shown += 1
        # Blue clear filter button, shown only while a filter is active, as in Manage files
        filtered = bool(query) or self.shown_type is not None
        self.ui.pushButton_clear_filter.setVisible(filtered)
        self.ui.pushButton_clear_filter.setStyleSheet("background-color: #1e90ff; color: white;" if filtered else "")
        if not self.node_rows:
            self.ui.label_list_status.setText(_("No references were found."))
        else:
            self.ui.label_list_status.setText(_("References: ") + f"{shown} / {len(self.node_rows)}")

    def _clear_filter(self):
        """ Empties the filter box and goes back to all types, so every row of the source shows. """

        self.ui.lineEdit_filter.blockSignals(True)
        self.ui.lineEdit_filter.clear()
        self.ui.lineEdit_filter.blockSignals(False)
        if self.shown_type is not None:
            self.ui.listWidget_types.setCurrentRow(0)  # Lists the source again
        else:
            self._apply_filter()
        self.ui.lineEdit_filter.setFocus()

    def _check_shown_rows(self, mode):
        """ Checks the rows that pass the filter: "all", "none", or "new" (not duplicates). """

        table = self.ui.tableWidget_items
        table.blockSignals(True)
        for row in range(table.rowCount()):
            if table.isRowHidden(row):
                continue
            check = table.item(row, self.COL_CHECK)
            index = check.data(self.ROW_ROLE)
            checked = mode == "all" or (mode == "new" and not self.shown_duplicates[index])
            check.setCheckState(QtCore.Qt.CheckState.Checked if checked else QtCore.Qt.CheckState.Unchecked)
            self._set_chosen(self.shown_rows[index], checked)
        table.blockSignals(False)
        self._update_summary()

    def _toggle_row(self, row, column):
        """ Double-click on a row toggles its checkbox. """

        if column == self.COL_CHECK:
            return  # The click already toggled the checkbox
        check = self.ui.tableWidget_items.item(row, self.COL_CHECK)
        if check is None:
            return
        checked = check.checkState() == QtCore.Qt.CheckState.Checked
        check.setCheckState(QtCore.Qt.CheckState.Unchecked if checked else QtCore.Qt.CheckState.Checked)

    def _on_table_item_changed(self, cell):
        if cell.column() != self.COL_CHECK:
            return
        self._set_chosen(self.shown_rows[cell.data(self.ROW_ROLE)], cell.checkState() == QtCore.Qt.CheckState.Checked)
        self._update_summary()

    def _set_chosen(self, row, checked):
        row_id = row["id"]
        if checked and row_id not in self.chosen:
            self.chosen[row_id] = row
            if row["signature"]:
                self.chosen_signatures[row_id] = row["signature"]
        elif not checked:
            self.chosen.pop(row_id, None)
            self.chosen_signatures.pop(row_id, None)

    def _update_summary(self):
        count = len(self.chosen)
        self.ui.label_summary.setText(_("Selected: ") + str(count))
        self.import_button.setText(_("Import") + (f" ({count})" if count else ""))
        self.import_button.setEnabled(count > 0)

    # --- Results ---

    def chosen_rows(self):
        """ The checked reference rows, from every source visited, in the order checked. """

        return list(self.chosen.values())

    def import_attachments(self):
        """ True if attachments are to be imported. """

        return self.ui.checkBox_import_attachments.isChecked()


class DialogRisImport(DialogImportReferences):
    """ References read from one or more RIS files: each file in the upper list, and the reference
    types of the file shown in the lower list. Nothing starts checked.
    """

    def __init__(self, app, parent, existing_signatures, files):
        """
        Args:
            app: App class
            parent: parent widget
            existing_signatures: Set of signatures of the references already in the project
            files: List of dicts with name (file name) and rows (reference rows, in file order)
        """

        super().__init__(app, parent, existing_signatures)
        self.ui.label_sources.setText(_("Files"))
        self.ui.treeWidget_sources.setRootIsDecorated(False)
        self.rows_by_node = {}  # file index -> rows
        file_icon = qta.icon('mdi6.file-outline')
        first_node = None
        has_attachments = False
        for file_index, file_ in enumerate(files):
            rows = file_["rows"]
            self.rows_by_node[file_index] = rows
            file_node = self._add_tree_node(None, file_["name"], file_index, file_icon, bold=True)
            if first_node is None:
                first_node = file_node
            has_attachments = has_attachments or any(row["attachment"] for row in rows)
        self.ui.checkBox_import_attachments.setEnabled(has_attachments)
        self._update_summary()
        if first_node is not None:
            self.ui.treeWidget_sources.setCurrentItem(first_node)
        self.ui.lineEdit_filter.setFocus()

    def rows_of_node(self, node):
        return self.rows_by_node.get(node, [])
