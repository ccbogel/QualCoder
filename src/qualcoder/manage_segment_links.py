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
import sqlite3
import textwrap

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
import pymupdf
import qtawesome as qta
from PyQt6 import QtCore, QtGui, QtWidgets

from .confirm_delete import DialogConfirmDelete
from .GUI.ui_dialog_manage_segment_links import Ui_Dialog_manage_segment_links
from .manage_files import FilterHeaderView, HeaderFilterPopup
from .helpers import DialogCodeInAV, DialogCodeInImage, DialogCodeInText, ExportDirectoryPathDialog, Message, \
    msecs_to_mins_and_secs
from .memo import DialogMemo
from .select_linked_coded import fill_relation_combobox

logger = logging.getLogger(__name__)

LINK_KEY_ROLE = QtCore.Qt.ItemDataRole.UserRole
SEGMENT_KINDS = {'ctid': 'text', 'imid': 'image', 'avid': 'av'}
SEGMENT_ICONS = {'text': 'mdi6.text-box-outline', 'image': 'mdi6.image-outline', 'av': 'mdi6.filmstrip'}
CODE_ICON = 'mdi6.square-rounded'  # Same code icon as the code trees
LINKED_MEDIA_PREFIXES = ("images:", "audio:", "video:", "docs:")
PREVIEW_IMAGE_MAX = 300
THUMBNAIL_SIZE = QtCore.QSize(64, 48)
SMALL_ICON = 16
NO_VALUE_KEY = "\x00none"  # Header filter key for empty values
SQL_CHUNK = 500
IMAGE_CACHE_SIZE = 8
IMAGE_CACHE_BYTES = 200 * 1024 * 1024  # Rendered PDF pages kept in memory
SETTINGS_PREFIX = "dialogmanagesegmentlinks_"
TOOLTIP_MEMO_CHARS = 600  # Long memos are cut in tooltips; the full text is in the details pane

# Segment query per link type: sql with id placeholders and result keys
SEGMENT_SQL = {
    'ctid': ("select code_text.ctid, code_text.cid, code_text.fid, ifnull(code_text.seltext,''), ifnull(code_text.pos0,0), "
             "ifnull(code_text.pos1,0), ifnull(code_text.memo,''), ifnull(code_text.owner,''), ifnull(code_text.date,''), "
             "code_text.important, ifnull(code_name.name,''), ifnull(code_name.color,'#AAAAAA'), "
             "ifnull(source.name,''), ifnull(source.mediapath,'') "
             "from code_text left join code_name on code_name.cid=code_text.cid "
             "left join source on source.id=code_text.fid where code_text.ctid in ({})",
             ('id', 'cid', 'fid', 'text', 'pos0', 'pos1', 'memo', 'owner', 'date', 'important',
              'codename', 'color', 'file_name', 'mediapath')),
    'imid': ("select code_image.imid, code_image.cid, code_image.id, ifnull(code_image.x1,0), ifnull(code_image.y1,0), "
             "ifnull(code_image.width,0), ifnull(code_image.height,0), code_image.pdf_page, ifnull(code_image.memo,''), "
             "ifnull(code_image.owner,''), ifnull(code_image.date,''), code_image.important, "
             "ifnull(code_name.name,''), ifnull(code_name.color,'#AAAAAA'), ifnull(source.name,''), "
             "ifnull(source.mediapath,'') "
             "from code_image left join code_name on code_name.cid=code_image.cid "
             "left join source on source.id=code_image.id where code_image.imid in ({})",
             ('id', 'cid', 'fid', 'x1', 'y1', 'width', 'height', 'pdf_page', 'memo', 'owner', 'date',
              'important', 'codename', 'color', 'file_name', 'mediapath')),
    'avid': ("select code_av.avid, code_av.cid, code_av.id, ifnull(code_av.pos0,0), ifnull(code_av.pos1,0), ifnull(code_av.memo,''), "
             "ifnull(code_av.owner,''), ifnull(code_av.date,''), code_av.important, ifnull(code_name.name,''), "
             "ifnull(code_name.color,'#AAAAAA'), ifnull(source.name,''), ifnull(source.mediapath,'') "
             "from code_av left join code_name on code_name.cid=code_av.cid "
             "left join source on source.id=code_av.id where code_av.avid in ({})",
             ('id', 'cid', 'fid', 'pos0', 'pos1', 'memo', 'owner', 'date', 'important',
              'codename', 'color', 'file_name', 'mediapath')),
}


class NumericTableItem(QtWidgets.QTableWidgetItem):
    """ Table item sorted by its numeric value. """

    def __init__(self, value, text):
        super().__init__(text)
        self.value = value

    def __lt__(self, other):
        if isinstance(other, NumericTableItem):
            return self.value < other.value
        return super().__lt__(other)


class DialogManageSegmentLinks(QtWidgets.QDialog):
    """ View and edit the links between coded text, image and A/V segments (coded_links table).
    Links are created in the coding dialogs with Start link / End link.
    Opens as its own window, with a taskbar entry, so it stays open while going to segments. """

    COL_SOURCE = 0
    COL_SOURCE_CODE = 1
    COL_RELATION = 2
    COL_TARGET = 3
    COL_TARGET_CODE = 4
    COL_STRENGTH = 5
    COL_MEMO = 6
    COL_OWNER = 7
    COL_DATE = 8
    COL_SOURCE_FILE = 9
    COL_TARGET_FILE = 10
    DEFAULT_HIDDEN_COLUMNS = (COL_SOURCE_FILE, COL_TARGET_FILE)
    SOURCE_COLUMNS = (COL_SOURCE, COL_SOURCE_CODE, COL_SOURCE_FILE)
    TARGET_COLUMNS = (COL_TARGET, COL_TARGET_CODE, COL_TARGET_FILE)
    WATCHED_TABLES = {"coded_links", "code_text", "code_image", "code_av", "code_name", "source"}

    def __init__(self, app, parent_text_edit, main_window=None):
        """ Args:
            app : App class, with the database connection and settings
            parent_text_edit : the action log text edit
            main_window : MainWindow, used to open the coding dialogs at a segment
        """

        QtWidgets.QDialog.__init__(self)  # No parent: an owned window has no taskbar entry when minimized
        self.app = app
        self.parent_text_edit = parent_text_edit
        self.main_window = main_window
        self.links = []
        self.links_by_key = {}
        self.relation_filter = None  # None shows all relations
        self.image_cache = {}
        self.thumbnails = {}
        self._icons = {}
        self._memo_key = None
        self._memo_dirty = False
        self._strength_keys = []
        self._filling_details = False
        self._pending_relation = None
        self._shown_once = False
        self._reload_when_shown = False
        self.ui = Ui_Dialog_manage_segment_links()
        self.ui.setupUi(self)
        self.setWindowFlags(QtCore.Qt.WindowType.Window | QtCore.Qt.WindowType.WindowMinMaxButtonsHint |
                            QtCore.Qt.WindowType.WindowCloseButtonHint)
        if self.app.project_name:
            self.setWindowTitle(_("Segment links") + " - " + self.app.project_name)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        doc_font = f'font: {self.app.settings["docfontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.textBrowser_source.setStyleSheet(doc_font)
        self.ui.textBrowser_target.setStyleSheet(doc_font)
        self.ui.textEdit_memo.setStyleSheet(doc_font)
        self.memo_timer = QtCore.QTimer(self)
        self.memo_timer.setSingleShot(True)
        self.memo_timer.setInterval(700)
        self.memo_timer.timeout.connect(self._save_pending_memo)
        self.strength_timer = QtCore.QTimer(self)
        self.strength_timer.setSingleShot(True)
        self.strength_timer.setInterval(400)
        self.strength_timer.timeout.connect(self._save_pending_strength)
        self.relation_timer = QtCore.QTimer(self)  # Applies after the suggestion list has finished its own update
        self.relation_timer.setSingleShot(True)
        self.relation_timer.setInterval(0)
        self.relation_timer.timeout.connect(self._apply_relation_from_editor)
        self.reload_timer = QtCore.QTimer(self)  # Several change notices in one turn reload once
        self.reload_timer.setSingleShot(True)
        self.reload_timer.setInterval(0)
        self.reload_timer.timeout.connect(self.load_links)
        self._setup_toolbar()
        self._setup_relations_tree()
        self._setup_links_table()
        self._setup_details()
        self._restore_layout()
        self.load_links()
        self.ui.tableWidget_links.setFocus()
        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

    # --- setup --- 2026-12-02

    def _setup_toolbar(self):
        """ Icons and connections of the top button bar. """

        buttons = (
            (self.ui.pushButton_change_relation, 'mdi6.tag-edit-outline', self.change_relation_of_selected),
            (self.ui.pushButton_invert, 'mdi6.swap-horizontal', self.invert_selected_links),
            (self.ui.pushButton_memo, 'mdi6.text-box-edit-outline', self.edit_memo_in_dialog),
            (self.ui.pushButton_export, 'mdi6.file-export-outline', self.export_links_to_excel),
            (self.ui.pushButton_refresh, 'mdi6.refresh', self.reload_links),
            (self.ui.pushButton_remove_orphans, 'mdi6.link-variant-remove', self.remove_links_to_deleted_segments),
            (self.ui.pushButton_unlink, 'mdi6.link-off', self.unlink_selected),
        )
        for button, icon_name, slot in buttons:
            button.setIcon(qta.icon(icon_name, options=[{'scale_factor': 1.4}]))
            button.setAutoDefault(False)  # Enter in the search fields or the table must not press a button
            button.clicked.connect(slot)

    def _setup_relations_tree(self):
        """ Relation list on the left, used as a filter for the table. """

        self.ui.lineEdit_search_relations.setPlaceholderText(_("Search relations"))
        self.ui.lineEdit_search_relations.textChanged.connect(self._filter_relations_tree)
        tree = self.ui.treeWidget_relations
        tree.setHeaderLabels([_("Relation"), _("Links")])
        tree.header().setStretchLastSection(False)
        tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        tree.currentItemChanged.connect(self._relation_selection_changed)
        tree.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        tree.customContextMenuRequested.connect(self.relations_tree_menu)

    def _setup_links_table(self):
        """ Link table: columns, sorting, menus and keyboard. """

        self.ui.lineEdit_search_links.setPlaceholderText(_("Search links"))
        self.ui.lineEdit_search_links.textChanged.connect(self._apply_link_filter)
        self.ui.pushButton_clear_filter.setIcon(qta.icon('mdi6.filter-off-outline', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_clear_filter.setAutoDefault(False)
        self.ui.pushButton_clear_filter.clicked.connect(self.clear_filters)
        retain = self.ui.pushButton_clear_filter.sizePolicy()
        retain.setRetainSizeWhenHidden(True)  # The search box does not jump when the button shows
        self.ui.pushButton_clear_filter.setSizePolicy(retain)
        self.ui.pushButton_clear_filter.setVisible(False)  # Hidden until a filter is active
        table = self.ui.tableWidget_links
        self.header_filters = {}  # Column -> set of excluded value keys
        self.header_filter_popup = None
        self.filter_header = FilterHeaderView(table)  # Excel style funnels, as in Manage files
        table.setHorizontalHeader(self.filter_header)
        self.filter_header.filter_clicked.connect(self.show_header_filter_popup)
        self.column_labels = [_("Source"), _("Source code"), _("Relation"), _("Target"), _("Target code"),
                              _("Strength"), _("Memo"), _("Coder"), _("Date"), _("Source file"), _("Target file")]
        table.setColumnCount(len(self.column_labels))
        table.setHorizontalHeaderLabels(self.column_labels)
        table.verticalHeader().hide()
        table.verticalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        table.setIconSize(THUMBNAIL_SIZE)  # Image thumbnails; other icons are fixed small pixmaps
        table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        table.setTabKeyNavigation(False)
        table.horizontalHeader().setSortIndicator(self.COL_SOURCE_CODE, QtCore.Qt.SortOrder.AscendingOrder)
        table.setSortingEnabled(True)
        table.horizontalHeader().setToolTip(_("Right click header row to hide columns"))
        table.horizontalHeader().setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        table.horizontalHeader().customContextMenuRequested.connect(self.table_header_menu)
        table.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        table.customContextMenuRequested.connect(self.table_menu)
        table.itemSelectionChanged.connect(self._link_selection_changed)
        table.cellDoubleClicked.connect(self.table_cell_double_clicked)
        table.installEventFilter(self)
        default_widths = {self.COL_SOURCE: 240, self.COL_SOURCE_CODE: 120, self.COL_RELATION: 100,
                          self.COL_TARGET: 240, self.COL_TARGET_CODE: 120, self.COL_STRENGTH: 70,
                          self.COL_MEMO: 140, self.COL_OWNER: 100, self.COL_DATE: 140,
                          self.COL_SOURCE_FILE: 130, self.COL_TARGET_FILE: 130}
        self.filter_header.ensurePolished()  # Picks up the font size from the settings
        funnel = FilterHeaderView.ICON_SIZE + 2 * FilterHeaderView.ICON_MARGIN
        for col, width in default_widths.items():  # Centred header text clear of the funnel on the right
            header_width = self.filter_header.sectionSizeFromContents(col).width() + funnel
            table.setColumnWidth(col, max(width + FilterHeaderView.ICON_SIZE, header_width))

    def _setup_details(self):
        """ Relation, strength and memo editors under the table. """

        self.ui.comboBox_relation.activated.connect(lambda _index: self._schedule_relation_apply())
        self.ui.comboBox_relation.lineEdit().returnPressed.connect(self._schedule_relation_apply)
        self.ui.horizontalSlider_strength.valueChanged.connect(self._strength_slider_changed)
        self.ui.textEdit_memo.textChanged.connect(self._memo_text_changed)
        for side, browser in (('source', self.ui.textBrowser_source), ('target', self.ui.textBrowser_target)):
            browser.setPlaceholderText(_("Select a link"))
            browser.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
            browser.customContextMenuRequested.connect(
                lambda position, side_=side: self.preview_menu(side_, position))
        bold = f'font: bold {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.label_source.setStyleSheet(bold)
        self.ui.label_target.setStyleSheet(bold)

    def _splitter_settings(self):
        """ Splitters with their settings key and default sizes. """

        return ((self.ui.splitter_main, "splitter_main", [390, 230]),
                (self.ui.splitter_top, "splitter_top", [220, 760]),
                (self.ui.splitter_details, "splitter_details", [340, 340, 300]))

    def _restore_layout(self):
        """ Window geometry, splitter sizes and hidden columns from the settings. """

        geometry = self.app.settings.get(SETTINGS_PREFIX + "geometry")
        if not geometry or not self.restoreGeometry(QtCore.QByteArray.fromHex(str(geometry).encode('utf-8'))):
            self.resize(1150, 720)
        for splitter, key, default in self._splitter_settings():
            sizes = self._parse_int_list(self.app.settings.get(SETTINGS_PREFIX + key))
            if len(sizes) != splitter.count() or sum(sizes) <= 0:
                sizes = default
            splitter.setSizes(sizes)
        stored = self.app.settings.get(SETTINGS_PREFIX + "hidden_columns")
        hidden = self.DEFAULT_HIDDEN_COLUMNS if stored is None else self._parse_int_list(stored)
        column_count = self.ui.tableWidget_links.columnCount()
        if set(range(column_count)) <= set(hidden):  # Never start with every column hidden
            hidden = self.DEFAULT_HIDDEN_COLUMNS
        for col in range(column_count):
            self.ui.tableWidget_links.setColumnHidden(col, col in hidden)

    def _save_layout(self):
        """ Store window geometry, splitter sizes and hidden columns in the settings. """

        self.app.settings[SETTINGS_PREFIX + "geometry"] = self.saveGeometry().toHex().data().decode('utf-8')
        for splitter, key, _default in self._splitter_settings():
            self.app.settings[SETTINGS_PREFIX + key] = ",".join(str(size) for size in splitter.sizes())
        table = self.ui.tableWidget_links
        hidden = [str(col) for col in range(table.columnCount()) if table.isColumnHidden(col)]
        self.app.settings[SETTINGS_PREFIX + "hidden_columns"] = ",".join(hidden)

    @staticmethod
    def _parse_int_list(value):
        """ Integers from a comma separated settings value. """

        if value is None:
            return []
        result = []
        for part in str(value).split(","):
            try:
                result.append(int(part))
            except ValueError:
                continue
        return result

    # --- loading --- 2026-12-02

    def reload_links(self):
        """ Refresh button: re-read links and drop cached images. """

        self.image_cache = {}
        self.thumbnails = {}
        self.load_links()

    def load_links(self):
        """ Read all links and their coded segments, then refill the relation list and the table. """

        self.reload_timer.stop()
        self._reload_when_shown = False
        self._save_pending_edits()
        selected_keys = self._selected_keys()
        current_key = self._current_key()
        cur = self.app.conn.cursor()
        try:
            cur.execute("select fromtype, fromid, totype, toid, ifnull(reltype,''), relstrength, ifnull(memo,''), "
                        "ifnull(date,''), ifnull(owner,'') from coded_links")
            rows = cur.fetchall()
        except sqlite3.OperationalError as err:
            logger.warning(f"coded_links: {err}")
            rows = []
        wanted = {seg_type: set() for seg_type in SEGMENT_KINDS}
        for row in rows:
            if row[0] in wanted and row[1] is not None:  # A missing id shows as a deleted segment
                wanted[row[0]].add(row[1])
            if row[2] in wanted and row[3] is not None:
                wanted[row[2]].add(row[3])
        segments = self._load_segments(wanted)
        self.links = []
        for row in rows:
            link = {'key': (row[0], row[1], row[2], row[3]), 'reltype': str(row[4]),
                    'relstrength': self._to_strength(row[5]), 'memo': str(row[6]), 'date': str(row[7]),
                    'owner': str(row[8]),
                    'source': segments.get((row[0], row[1])), 'target': segments.get((row[2], row[3]))}
            link['search_text'] = self._link_search_text(link)
            self.links.append(link)
        self.links_by_key = {link['key']: link for link in self.links}
        self._fill_relations_tree()
        self._fill_links_table()
        self._prune_header_filters()
        self._restore_selection(selected_keys, current_key)
        self._apply_link_filter()

    def _load_segments(self, wanted):
        """ Coded segments by (type, id), queried in chunks.
        Args:
            wanted : dictionary of segment type to set of ids
        Returns:
            dictionary of (type, id) to segment dictionary
        """

        segments = {}
        cur = self.app.conn.cursor()
        for seg_type, ids in wanted.items():
            sql, keys = SEGMENT_SQL[seg_type]
            id_list = sorted(ids)
            for start in range(0, len(id_list), SQL_CHUNK):
                chunk = id_list[start:start + SQL_CHUNK]
                cur.execute(sql.format(",".join("?" * len(chunk))), chunk)
                for row in cur.fetchall():
                    segment = dict(zip(keys, row))
                    segment['type'] = seg_type
                    segment['kind'] = SEGMENT_KINDS[seg_type]
                    segments[(seg_type, segment['id'])] = segment
        return segments

    @staticmethod
    def _is_orphan(link):
        """ True when a side of a known segment type no longer exists. Unknown types are kept. """

        key = link['key']
        return (link['source'] is None and key[0] in SEGMENT_KINDS) or \
            (link['target'] is None and key[2] in SEGMENT_KINDS)

    @staticmethod
    def _to_strength(value):
        """ Relation strength as a float between -1 (strong negative) and 1 (strong positive). """

        try:
            return min(1.0, max(-1.0, float(value)))
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _is_pdf(segment):
        return segment['mediapath'].lower().endswith(".pdf")

    @staticmethod
    def _area_text(segment):
        """ Image area rounded to whole pixels. """

        values = [segment[key] or 0 for key in ('x1', 'y1', 'width', 'height')]
        return "x{:.0f} y{:.0f} w{:.0f} h{:.0f}".format(*values)

    def _segment_summary(self, segment, max_chars=200):
        """ One line description of a coded segment. """

        if segment is None:
            return _("Deleted segment")
        if segment['kind'] == 'text':
            return " ".join(segment['text'].split())[:max_chars]
        if segment['kind'] == 'image':
            summary = _("Area") + " " + self._area_text(segment)
            if self._is_pdf(segment):
                summary += ", " + _("page") + f" {(segment['pdf_page'] or 0) + 1}"
        else:
            summary = f"[{msecs_to_mins_and_secs(segment['pos0'])} - {msecs_to_mins_and_secs(segment['pos1'])}]"
        if segment['memo']:
            summary += " " + " ".join(segment['memo'].split())[:max_chars]
        return summary

    def _segment_full_text(self, segment):
        """ Segment content for exports: full text, area or time range. """

        if segment is not None and segment['kind'] == 'text':
            return segment['text']
        return self._segment_summary(segment, max_chars=100000)

    def _link_search_text(self, link):
        """ Lower case text used by the link search. """

        parts = [link['reltype'], link['memo'], link['owner']]
        for segment in (link['source'], link['target']):
            parts.append(self._segment_summary(segment, max_chars=100000))
            if segment is not None:
                parts.extend([segment['codename'], segment['file_name']])
        return "\n".join(parts).lower()

    def _link_description(self, link):
        """ Short text for confirmations: source, relation, target. """

        source = self._segment_summary(link['source'], 60)
        target = self._segment_summary(link['target'], 60)
        return f"{source}  → {link['reltype']} →  {target}"

    # --- relation list --- 2026-12-02

    def _fill_relations_tree(self):
        """ All links item plus one item per relation, with link counts. """

        tree = self.ui.treeWidget_relations
        tree.blockSignals(True)
        tree.clear()
        counts = {}
        for link in self.links:
            counts[link['reltype']] = counts.get(link['reltype'], 0) + 1
        all_item = QtWidgets.QTreeWidgetItem([_("All links"), str(len(self.links))])
        all_item.setData(0, LINK_KEY_ROLE, None)
        font = QtGui.QFont(all_item.font(0))
        font.setBold(True)
        all_item.setFont(0, font)
        all_item.setTextAlignment(1, QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        tree.addTopLevelItem(all_item)
        current = all_item
        for reltype in sorted(counts, key=str.lower):
            item = QtWidgets.QTreeWidgetItem([reltype if reltype else _("(no relation)"), str(counts[reltype])])
            item.setData(0, LINK_KEY_ROLE, reltype)
            item.setToolTip(0, _("Right click to rename the relation or delete its links"))
            item.setTextAlignment(1, QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            tree.addTopLevelItem(item)
            if reltype == self.relation_filter:
                current = item
        if current is all_item:
            self.relation_filter = None
        tree.setCurrentItem(current)
        tree.blockSignals(False)
        fill_relation_combobox(self.ui.comboBox_relation, list(counts))
        self._filter_relations_tree()

    def _filter_relations_tree(self):
        """ Hide relations that do not contain the search text. """

        text = self.ui.lineEdit_search_relations.text().strip().lower()
        tree = self.ui.treeWidget_relations
        for i in range(1, tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            item.setHidden(text != "" and text not in item.text(0).lower())
        self._update_clear_filter_button()

    def _relation_selection_changed(self, current, _previous):
        """ Show only the links of the selected relation. """

        self.relation_filter = None if current is None else current.data(0, LINK_KEY_ROLE)
        self._apply_link_filter()

    def relations_tree_menu(self, position):
        """ Rename a relation or delete all its links. """

        item = self.ui.treeWidget_relations.itemAt(position)
        if item is None or item.data(0, LINK_KEY_ROLE) is None:
            return
        reltype = item.data(0, LINK_KEY_ROLE)
        menu = QtWidgets.QMenu(self)
        action_rename = menu.addAction(_("Rename relation"))
        action_delete = menu.addAction(_("Delete links with this relation"))
        action = menu.exec(self.ui.treeWidget_relations.viewport().mapToGlobal(position))
        menu.deleteLater()
        if action == action_rename:
            self.rename_relation(reltype)
        if action == action_delete:
            self.delete_links_with_relation(reltype)

    def rename_relation(self, reltype):
        """ Rename a relation in all its links. An existing name merges both relations. """

        self._save_pending_edits()
        new_name, ok = QtWidgets.QInputDialog.getText(self, _("Rename relation"), _("New name:"),
                                                      QtWidgets.QLineEdit.EchoMode.Normal, reltype)
        new_name = new_name.strip()
        if not ok or new_name == "" or new_name == reltype:
            return
        if new_name in {link['reltype'] for link in self.links}:
            msg = _("The relation already exists. Merge the links into it?") + f"\n{reltype} → {new_name}"
            reply = QtWidgets.QMessageBox.question(self, _("Merge relations"), msg)
            if reply != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        cur = self.app.conn.cursor()
        try:
            cur.execute("update coded_links set reltype=? where ifnull(reltype,'')=?", [new_name, reltype])
            self.app.conn.commit()
        except sqlite3.Error as err:
            self.app.conn.rollback()
            Message(self.app, _("Rename relation"), str(err), "warning").exec()
            return
        if self.relation_filter == reltype:
            self.relation_filter = new_name
        self.parent_text_edit.append(_("Segment link relation renamed: ") + f"{reltype} → {new_name}")
        self._emit_project_table_changes(["coded_links"])
        self.load_links()

    def delete_links_with_relation(self, reltype):
        """ Delete every link that uses this relation. """

        self._save_pending_edits()
        count = sum(1 for link in self.links if link['reltype'] == reltype)
        msg = _("Delete all links with this relation?") + f"\n{reltype or _('(no relation)')}: {count}"
        ui = DialogConfirmDelete(self.app, msg, _("Delete links"))
        if not ui.exec():
            return
        cur = self.app.conn.cursor()
        try:
            cur.execute("delete from coded_links where ifnull(reltype,'')=?", [reltype])
            self.app.conn.commit()
        except sqlite3.Error as err:
            self.app.conn.rollback()
            Message(self.app, _("Delete links"), str(err), "warning").exec()
            return
        self.parent_text_edit.append(_("Segment links deleted: ") + f"{reltype or _('(no relation)')} ({count})")
        self._emit_project_table_changes(["coded_links"])
        self.load_links()

    # --- link table --- 2026-12-02

    def _fill_links_table(self):
        """ One row per link. Sorting is paused while filling. """

        table = self.ui.tableWidget_links
        self._begin_table_update()
        table.clearContents()
        table.setRowCount(len(self.links))
        for row, link in enumerate(self.links):
            self._set_row_items(row, link)
        self._end_table_update()

    def _begin_table_update(self):
        """ Pause sorting, signals, painting and row height fitting while many items change. """

        table = self.ui.tableWidget_links
        table.blockSignals(True)
        table.setUpdatesEnabled(False)
        table.setSortingEnabled(False)
        table.verticalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Fixed)

    def _end_table_update(self):
        """ Fit row heights once and sort again. """

        table = self.ui.tableWidget_links
        table.verticalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        table.setSortingEnabled(True)
        table.setUpdatesEnabled(True)
        table.blockSignals(False)

    def _set_row_items(self, row, link):
        """ Items of one table row. Every item keeps the link key. """

        table = self.ui.tableWidget_links
        items = {}
        for side, segment_col, code_col, file_col in (('source', self.COL_SOURCE, self.COL_SOURCE_CODE,
                                                        self.COL_SOURCE_FILE),
                                                       ('target', self.COL_TARGET, self.COL_TARGET_CODE,
                                                        self.COL_TARGET_FILE)):
            segment = link[side]
            segment_item = QtWidgets.QTableWidgetItem(self._segment_summary(segment))
            code_item = QtWidgets.QTableWidgetItem("")
            file_item = QtWidgets.QTableWidgetItem("")
            if segment is None:
                segment_item.setIcon(self._icon('mdi6.link-variant-off', '#C62828'))
                segment_item.setForeground(QtGui.QBrush(QtGui.QColor('#C62828')))
                italic = segment_item.font()
                italic.setItalic(True)
                segment_item.setFont(italic)
                segment_item.setToolTip(_("The coded segment was deleted. Remove the link or keep it as a record."))
            else:
                thumbnail = self._segment_thumbnail(segment) if segment['kind'] == 'image' else None
                segment_item.setIcon(thumbnail or self._icon(SEGMENT_ICONS[segment['kind']]))
                segment_item.setToolTip(self._segment_tooltip(segment))
                code_item.setText(segment['codename'])
                code_item.setIcon(self._icon(CODE_ICON, segment['color']))
                code_item.setToolTip(segment['codename'])
                file_item.setText(segment['file_name'])
            items[segment_col], items[code_col], items[file_col] = segment_item, code_item, file_item
        relation_item = QtWidgets.QTableWidgetItem(link['reltype'])
        strength_item = NumericTableItem(link['relstrength'], f"{link['relstrength']:.1f}")
        strength_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        memo_item = QtWidgets.QTableWidgetItem(" ".join(link['memo'].split())[:120])
        memo_item.setToolTip(self._tooltip_text(link['memo']))
        items[self.COL_RELATION] = relation_item
        items[self.COL_STRENGTH] = strength_item
        items[self.COL_MEMO] = memo_item
        items[self.COL_OWNER] = QtWidgets.QTableWidgetItem(link['owner'])
        items[self.COL_DATE] = QtWidgets.QTableWidgetItem(link['date'])
        for col, item in items.items():
            item.setData(LINK_KEY_ROLE, link['key'])  # Before insertion: no change signal per item
            table.setItem(row, col, item)

    def _icon(self, name, color=None):
        """ Cached small icon, a fixed size pixmap so the thumbnail icon size does not enlarge it. """

        key = (name, color)
        if key not in self._icons:
            icon = qta.icon(name, color=color) if color else qta.icon(name)
            size = QtCore.QSize(SMALL_ICON, SMALL_ICON)
            small = QtGui.QIcon(icon.pixmap(size, 1.0))
            ratio = self._pixel_ratio()
            if ratio > 1:  # Sharp version; the 1x one keeps the drawn size at 16 points
                small.addPixmap(icon.pixmap(size, ratio))
            self._icons[key] = small
        return self._icons[key]

    def _segment_thumbnail(self, segment):
        """ Cached thumbnail icon of a coded image area, or None. """

        key = (segment['id'], segment['mediapath'], segment['pdf_page'], segment['x1'], segment['y1'],
               segment['width'], segment['height'])
        if key not in self.thumbnails:
            image = self._segment_image(segment, THUMBNAIL_SIZE.width(), THUMBNAIL_SIZE.height())
            self.thumbnails[key] = None if image is None else QtGui.QIcon(QtGui.QPixmap.fromImage(image))
        return self.thumbnails[key]

    def _pixel_ratio(self):
        """ Device pixels per screen point, at least 1. """

        return max(1.0, self.devicePixelRatioF())

    def _segment_tooltip(self, segment):
        """ Code, file, coder and segment memo. """

        tooltip = _("Code: ") + segment['codename'] + "\n" + _("File: ") + segment['file_name']
        tooltip += "\n" + _("Coder: ") + segment['owner']
        if segment['important'] == 1:
            tooltip += "\n" + _("IMPORTANT")
        if segment['memo']:
            tooltip += "\n" + self._tooltip_text(_("Memo: ") + segment['memo'])
        return tooltip

    @staticmethod
    def _tooltip_text(text):
        """ Long text cut and wrapped, so a tooltip never grows wider or taller than the screen. """

        if len(text) > TOOLTIP_MEMO_CHARS:
            text = text[:TOOLTIP_MEMO_CHARS] + "..."
        return "\n".join(textwrap.fill(line, 90) if line else "" for line in text.splitlines())

    def _refresh_rows(self, keys):
        """ Rebuild the rows of these links after an edit, keeping selection. """

        table = self.ui.tableWidget_links
        wanted = set(keys)
        self._begin_table_update()
        for row in range(table.rowCount()):
            key = self._key_at_row(row)
            if key in wanted and key in self.links_by_key:
                self._set_row_items(row, self.links_by_key[key])
        self._end_table_update()

    def _key_at_row(self, row):
        item = self.ui.tableWidget_links.item(row, self.COL_SOURCE)
        return None if item is None else item.data(LINK_KEY_ROLE)

    def _selected_keys(self):
        """ Keys of the selected links, in table order. """

        table = self.ui.tableWidget_links
        rows = sorted({index.row() for index in table.selectionModel().selectedRows()})
        keys = [self._key_at_row(row) for row in rows if not table.isRowHidden(row)]
        return [key for key in keys if key in self.links_by_key]

    def _current_key(self):
        table = self.ui.tableWidget_links
        row = table.currentRow()
        if row < 0 or table.isRowHidden(row):
            return None
        key = self._key_at_row(row)
        return key if key in self.links_by_key else None

    def _current_link(self):
        """ The focused link, or the first selected one. """

        key = self._current_key()
        keys = self._selected_keys()
        if key not in keys:
            key = keys[0] if keys else None
        return self.links_by_key.get(key)

    def _restore_selection(self, keys, current_key):
        """ Select these links again after a reload. """

        table = self.ui.tableWidget_links
        wanted = set(keys)
        table.blockSignals(True)
        table.clearSelection()
        selection = QtCore.QItemSelection()
        model = table.model()
        current_row = -1
        for row in range(table.rowCount()):
            key = self._key_at_row(row)
            if key in wanted:
                selection.select(model.index(row, 0), model.index(row, table.columnCount() - 1))
            if key == current_key:
                current_row = row
        if current_row >= 0:
            table.setCurrentCell(current_row, self.COL_SOURCE, QtCore.QItemSelectionModel.SelectionFlag.NoUpdate)
        table.selectionModel().select(selection, QtCore.QItemSelectionModel.SelectionFlag.Select)
        table.blockSignals(False)

    def _apply_link_filter(self):
        """ Show the links that pass the relation list, the search words and the column filters.
        Hidden rows are deselected so actions only apply to shown links. """

        table = self.ui.tableWidget_links
        vertical = table.verticalHeader()
        table.setUpdatesEnabled(False)
        vertical.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Fixed)  # Fit row heights once, not per row
        shown = 0
        for row in range(table.rowCount()):
            link = self.links_by_key.get(self._key_at_row(row))
            visible = link is not None and self._link_passes_filters(link)
            if table.isRowHidden(row) == visible:
                table.setRowHidden(row, not visible)
            shown += int(visible)
        vertical.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        table.setUpdatesEnabled(True)
        self._deselect_hidden_rows()
        self._update_count_label(shown)
        self._update_clear_filter_button()
        self._update_details()

    def _deselect_hidden_rows(self):
        """ Links hidden by the filters are never part of the selection. """

        table = self.ui.tableWidget_links
        selection_model = table.selectionModel()
        for index in selection_model.selectedRows():
            if table.isRowHidden(index.row()):
                selection_model.select(index, QtCore.QItemSelectionModel.SelectionFlag.Deselect |
                                       QtCore.QItemSelectionModel.SelectionFlag.Rows)

    def _link_passes_filters(self, link, skip_col=None):
        """ True when the relation list, the search words and the column filters (except skip_col) keep the link. """

        if self.relation_filter is not None and link['reltype'] != self.relation_filter:
            return False
        words = self.ui.lineEdit_search_links.text().lower().split()
        if words and not all(word in link['search_text'] for word in words):
            return False
        for col, excluded in self.header_filters.items():
            if col != skip_col and excluded and any(key in excluded for key in self._filter_keys(link, col)):
                return False
        return True

    def filters_active(self):
        """ True when any search, relation choice or column filter restricts what is shown. """

        return bool(self.ui.lineEdit_search_links.text() or self.ui.lineEdit_search_relations.text()
                    or self.relation_filter is not None or any(self.header_filters.values()))

    def _update_clear_filter_button(self):
        """ Blue clear filters button, shown only while a filter is active, as in Manage files. """

        active = self.filters_active()
        self.ui.pushButton_clear_filter.setVisible(active)
        self.ui.pushButton_clear_filter.setStyleSheet("background-color: #1e90ff; color: white;" if active else "")

    def clear_filters(self):
        """ Show all links: clear both searches, the relation choice and every column filter. """

        for line_edit in (self.ui.lineEdit_search_links, self.ui.lineEdit_search_relations):
            line_edit.blockSignals(True)
            line_edit.clear()
            line_edit.blockSignals(False)
        self.header_filters = {}
        self.relation_filter = None
        tree = self.ui.treeWidget_relations
        tree.blockSignals(True)
        if tree.topLevelItemCount():
            tree.setCurrentItem(tree.topLevelItem(0))
        tree.blockSignals(False)
        self._filter_relations_tree()
        self._update_header_filter_icons()
        self._apply_link_filter()

    # --- column filters --- 2026-12-02

    def _segment_kind_key(self, segment):
        if segment is None:
            return 'deleted'
        if segment['kind'] == 'image' and self._is_pdf(segment):
            return 'pdf_area'
        return segment['kind']

    def _filter_keys(self, link, col):
        """ Filter value keys of one link for one column. Segment columns filter by segment type. """

        if col in (self.COL_SOURCE, self.COL_TARGET):
            return [self._segment_kind_key(link['source' if col == self.COL_SOURCE else 'target'])]
        if col in (self.COL_SOURCE_CODE, self.COL_TARGET_CODE, self.COL_SOURCE_FILE, self.COL_TARGET_FILE):
            segment = link['source' if col in (self.COL_SOURCE_CODE, self.COL_SOURCE_FILE) else 'target']
            if segment is None:
                return [NO_VALUE_KEY]
            value = segment['codename' if col in (self.COL_SOURCE_CODE, self.COL_TARGET_CODE) else 'file_name']
            return [value or NO_VALUE_KEY]
        if col == self.COL_RELATION:
            return [link['reltype'] or NO_VALUE_KEY]
        if col == self.COL_STRENGTH:
            return [f"{link['relstrength']:.1f}"]
        if col == self.COL_MEMO:
            return ["memo" if link['memo'] else NO_VALUE_KEY]
        if col == self.COL_OWNER:
            return [link['owner'] or NO_VALUE_KEY]
        if col == self.COL_DATE:
            return [link['date'][:10] or NO_VALUE_KEY]
        return []

    def header_filter_options(self, col):
        """ (key, label) options for one column: values of the links that pass every other filter. """

        keys = {key for link in self.links if self._link_passes_filters(link, skip_col=col)
                for key in self._filter_keys(link, col)}
        if col in (self.COL_SOURCE, self.COL_TARGET):
            labels = {'text': _("Text"), 'image': _("Image"), 'pdf_area': _("PDF area"), 'av': _("Audio/video"),
                      'deleted': _("Deleted segment")}
            return [(key, label) for key, label in labels.items() if key in keys]
        if col == self.COL_MEMO:
            return [(key, label) for key, label in (("memo", _("Memo")), (NO_VALUE_KEY, _("No memo")))
                    if key in keys]
        values = keys - {NO_VALUE_KEY}
        if col == self.COL_STRENGTH:
            ordered = sorted(values, key=float)
        elif col == self.COL_DATE:
            ordered = sorted(values, reverse=True)
        else:
            ordered = sorted(values, key=str.lower)
        options = [(value, value if len(value) <= 40 else value[:40] + "...") for value in ordered]
        if NO_VALUE_KEY in keys:
            empty_labels = {self.COL_RELATION: _("(no relation)"), self.COL_OWNER: _("(no coder)"),
                            self.COL_DATE: _("No date")}
            options.append((NO_VALUE_KEY, empty_labels.get(col, _("(none)"))))
        return options

    def show_header_filter_popup(self, col):
        """ Value picker under the clicked column header. """

        options = self.header_filter_options(col)
        excluded = self.header_filters.get(col, set())
        if self.header_filter_popup is not None:  # One popup at a time, the previous one is freed
            try:
                self.header_filter_popup.deleteLater()
            except RuntimeError:
                pass
        self.header_filter_popup = HeaderFilterPopup(
            self, options, excluded, lambda excl, col_=col: self.set_header_filter(col_, excl))
        x = self.filter_header.sectionViewportPosition(col)
        pos = self.filter_header.viewport().mapToGlobal(QtCore.QPoint(x, self.filter_header.height()))
        screen = self.screen().availableGeometry()
        pos.setX(max(screen.left(), min(pos.x(), screen.right() - self.header_filter_popup.width())))
        self.header_filter_popup.move(pos)
        self.header_filter_popup.show()

    def set_header_filter(self, col, excluded):
        """ Store the excluded values of one column and filter again. """

        if excluded:
            self.header_filters[col] = set(excluded)
        else:
            self.header_filters.pop(col, None)
        self._update_header_filter_icons()
        self._apply_link_filter()

    def _update_header_filter_icons(self):
        self.filter_header.set_filtered_sections({col for col, excluded in self.header_filters.items() if excluded})

    def _prune_header_filters(self):
        """ After a reload, drop excluded values that no longer exist so the funnels stay truthful. """

        pruned = {}
        for col, excluded in self.header_filters.items():
            keep = excluded & {key for link in self.links for key in self._filter_keys(link, col)}
            if keep:
                pruned[col] = keep
        self.header_filters = pruned
        self._update_header_filter_icons()

    def _update_count_label(self, shown):
        """ Links shown and total, plus links to deleted segments. """

        total = len(self.links)
        text = _("Links: ") + (str(total) if shown == total else f"{shown} / {total}")
        orphans = sum(1 for link in self.links if self._is_orphan(link))
        if orphans:
            text += "    " + _("Links to deleted segments: ") + str(orphans)
        self.ui.label_links.setText(text)
        self.ui.pushButton_remove_orphans.setEnabled(orphans > 0)

    def _link_selection_changed(self):
        self._save_pending_edits()
        self._update_details()

    def table_cell_double_clicked(self, row, col):
        """ Segment columns open the context, relation and memo columns open their editors. """

        if col in self.SOURCE_COLUMNS:
            self.view_segment_in_context('source')
        elif col in self.TARGET_COLUMNS:
            self.view_segment_in_context('target')
        elif col == self.COL_RELATION:
            self.change_relation_of_selected()
        elif col == self.COL_MEMO:
            self.edit_memo_in_dialog()
        elif col == self.COL_STRENGTH:
            self.ui.horizontalSlider_strength.setFocus()

    def table_menu(self, position):
        """ Context menu for the selected links. """

        link = self._current_link()
        if link is None:
            return
        keys = self._selected_keys()
        menu = QtWidgets.QMenu(self)
        action_source_context = menu.addAction(_("View source in context"))
        action_target_context = menu.addAction(_("View target in context"))
        action_source_go = menu.addAction(_("Go to source segment"))
        action_target_go = menu.addAction(_("Go to target segment"))
        for action, segment in ((action_source_context, link['source']), (action_target_context, link['target']),
                                (action_source_go, link['source']), (action_target_go, link['target'])):
            action.setEnabled(segment is not None)
        for action in (action_source_go, action_target_go):
            action.setEnabled(action.isEnabled() and self.main_window is not None)
        menu.addSeparator()
        action_relation = menu.addAction(_("Change relation"))
        action_invert = menu.addAction(_("Invert direction"))
        action_memo = menu.addAction(_("Edit memo"))
        action_memo.setEnabled(len(keys) == 1)
        menu.addSeparator()
        action_unlink = menu.addAction(_("Unlink"))
        action = menu.exec(self.ui.tableWidget_links.viewport().mapToGlobal(position))
        menu.deleteLater()
        if action is None:
            return
        handlers = {action_source_context: lambda: self.view_segment_in_context('source'),
                    action_target_context: lambda: self.view_segment_in_context('target'),
                    action_source_go: lambda: self.go_to_segment('source'),
                    action_target_go: lambda: self.go_to_segment('target'),
                    action_relation: self.change_relation_of_selected,
                    action_invert: self.invert_selected_links,
                    action_memo: self.edit_memo_in_dialog,
                    action_unlink: self.unlink_selected}
        handlers[action]()

    def table_header_menu(self, position):
        """ Show or hide table columns. At least one column stays visible. """

        table = self.ui.tableWidget_links
        menu = QtWidgets.QMenu(self)
        for col, label in enumerate(self.column_labels):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(not table.isColumnHidden(col))
            action.setData(col)
        action = menu.exec(table.horizontalHeader().mapToGlobal(position))
        menu.deleteLater()
        if action is None:
            return
        col = action.data()
        visible = [c for c in range(table.columnCount()) if not table.isColumnHidden(c)]
        if not action.isChecked() and visible == [col]:
            return
        table.setColumnHidden(col, not action.isChecked())
        self._save_layout()

    # --- details pane --- 2026-12-02

    def _update_details(self):
        """ Previews of both segments and editors for the selected links. """

        keys = self._selected_keys()
        link = self._current_link()
        self._show_segment_preview(self.ui.textBrowser_source, link['source'] if link else None, link is not None)
        self._show_segment_preview(self.ui.textBrowser_target, link['target'] if link else None, link is not None)
        self._filling_details = True
        self.ui.comboBox_relation.setEditText(link['reltype'] if link else "")
        self.ui.horizontalSlider_strength.setValue(round(link['relstrength'] * 10) if link else 0)
        self.ui.label_strength_value.setText(f"{self.ui.horizontalSlider_strength.value() / 10:.1f}")
        self.ui.textEdit_memo.blockSignals(True)
        if len(keys) == 1:
            self.ui.textEdit_memo.setPlainText(link['memo'])
            self.ui.textEdit_memo.setPlaceholderText(_("Link memo"))
            self._memo_key = link['key']
        else:
            self.ui.textEdit_memo.clear()
            self.ui.textEdit_memo.setPlaceholderText(_("Select one link to edit its memo") if keys else "")
            self._memo_key = None
        self.ui.textEdit_memo.blockSignals(False)
        self._filling_details = False
        relation_label = _("Relation")
        if len(keys) > 1:
            relation_label += " " + _("({} links)").format(len(keys))
        self.ui.label_relation.setText(relation_label)
        self.ui.comboBox_relation.setEnabled(bool(keys))
        self.ui.horizontalSlider_strength.setEnabled(bool(keys))
        self.ui.textEdit_memo.setEnabled(len(keys) == 1)
        for button in (self.ui.pushButton_change_relation, self.ui.pushButton_invert, self.ui.pushButton_unlink):
            button.setEnabled(bool(keys))
        self.ui.pushButton_memo.setEnabled(len(keys) == 1)

    def preview_menu(self, side, position):
        """ Preview context menu: view in context, go to the segment, plus copy and select all. """

        browser = self.ui.textBrowser_source if side == 'source' else self.ui.textBrowser_target
        link = self._current_link()
        segment = link[side] if link is not None else None
        menu = browser.createStandardContextMenu()
        first = menu.actions()[0] if menu.actions() else None
        action_context = QtGui.QAction(_("View in context"), menu)
        action_go = QtGui.QAction(_("Go to segment in its file"), menu)
        action_context.setEnabled(segment is not None)
        action_go.setEnabled(segment is not None and self.main_window is not None)
        menu.insertAction(first, action_context)
        menu.insertAction(first, action_go)
        if first is not None:
            menu.insertSeparator(first)
        action = menu.exec(browser.viewport().mapToGlobal(position))
        menu.deleteLater()
        if action == action_context:
            self.view_segment_in_context(side)
        elif action == action_go:
            self.go_to_segment(side)

    def _show_segment_preview(self, browser, segment, has_link):
        """ Code heading and segment content: text, image area or time range. """

        browser.clear()
        if not has_link:
            return
        if segment is None:
            browser.setHtml("<p style='color:#C62828'><i>" +
                            html.escape(_("This coded segment no longer exists.")) + "</i></p>")
            return
        cursor = browser.textCursor()
        self._insert_segment_header(browser, cursor, segment)
        if segment['kind'] == 'text':
            cursor.insertBlock()
            cursor.insertText(segment['text'])
        elif segment['kind'] == 'image':
            image = self._segment_image(segment)
            cursor.insertBlock()
            if image is None:
                cursor.insertText(_("Image not available: ") + segment['mediapath'])
            else:
                url = QtCore.QUrl(f"segmentlink://{segment['type']}/{segment['id']}")
                browser.document().addResource(QtGui.QTextDocument.ResourceType.ImageResource.value, url, image)
                image_format = QtGui.QTextImageFormat()
                image_format.setName(url.toString())
                image_format.setWidth(image.deviceIndependentSize().width())
                image_format.setHeight(image.deviceIndependentSize().height())
                cursor.insertImage(image_format)
            cursor.insertBlock()
            cursor.insertText(_("Area") + ": " + self._area_text(segment))
        else:
            cursor.insertBlock()
            cursor.insertText(_("Time: ") + f"[{msecs_to_mins_and_secs(segment['pos0'])} - "
                              f"{msecs_to_mins_and_secs(segment['pos1'])}]")
        if segment['memo']:
            cursor.insertBlock()
            memo_format = QtGui.QTextCharFormat()
            memo_format.setFontItalic(True)
            cursor.insertText(_("Memo: ") + segment['memo'], memo_format)
        browser.moveCursor(QtGui.QTextCursor.MoveOperation.Start)

    def _insert_segment_header(self, browser, cursor, segment):
        """ Code icon and name as in the code trees, then file, position and coder. """

        size = SMALL_ICON
        url = QtCore.QUrl(f"segmentlink-code://{segment['color'].lstrip('#')}")
        pixmap = qta.icon(CODE_ICON, color=segment['color']).pixmap(QtCore.QSize(size, size),
                                                                     browser.devicePixelRatioF())
        browser.document().addResource(QtGui.QTextDocument.ResourceType.ImageResource.value, url, pixmap.toImage())
        icon_format = QtGui.QTextImageFormat()
        icon_format.setName(url.toString())
        icon_format.setWidth(size)
        icon_format.setHeight(size)
        icon_format.setVerticalAlignment(QtGui.QTextCharFormat.VerticalAlignment.AlignMiddle)
        cursor.insertImage(icon_format)
        name = " " + segment['codename'] + (" [!]" if segment['important'] == 1 else "")
        cursor.insertText(name, QtGui.QTextCharFormat())
        details = _("File: ") + segment['file_name']
        if segment['kind'] == 'text':
            details += f", [{segment['pos0']} - {segment['pos1']}]"
        if segment['kind'] == 'image' and self._is_pdf(segment):
            details += ", " + _("page") + f" {(segment['pdf_page'] or 0) + 1}"
        details += f" ({segment['owner']})"
        cursor.insertBlock()
        cursor.insertText(details)
        cursor.insertBlock()

    def _media_file_path(self, mediapath):
        """ Absolute path of an imported or linked media file. """

        for prefix in LINKED_MEDIA_PREFIXES:
            if mediapath.startswith(prefix):
                return mediapath[len(prefix):]
        if mediapath.startswith("/docs/"):
            return f"{self.app.project_path}/documents/{mediapath[6:]}"
        return self.app.project_path + mediapath

    def _page_image(self, mediapath, pdf_page):
        """ PDF page, rendered once and cached.
        Returns:
            image, and its pixels per page point (follows the screen resolution)
        """

        page = pdf_page or 0
        cache_key = (mediapath, page)
        if cache_key in self.image_cache:
            return self.image_cache[cache_key]
        path = self._media_file_path(mediapath)
        image = QtGui.QImage()
        scale = self._pixel_ratio()  # Areas are stored in page points
        try:
            pdf = pymupdf.open(path)
            try:
                if 0 <= page < len(pdf):
                    pix = pdf.load_page(page).get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False,
                                                         annots=False)
                    image = QtGui.QImage(pix.samples, pix.width, pix.height, pix.stride,
                                         QtGui.QImage.Format.Format_RGB888).copy()
            finally:
                pdf.close()
        except Exception as err:
            logger.warning(f"Segment link preview: {path} {err}")
        cached_bytes = sum(cached[0].sizeInBytes() for cached in self.image_cache.values())
        while self.image_cache and (len(self.image_cache) >= IMAGE_CACHE_SIZE or
                                    cached_bytes + image.sizeInBytes() > IMAGE_CACHE_BYTES):
            oldest = self.image_cache.pop(next(iter(self.image_cache)))
            cached_bytes -= oldest[0].sizeInBytes()
        self.image_cache[cache_key] = (image, scale)
        return image, scale

    def _segment_image(self, segment, max_width=PREVIEW_IMAGE_MAX, max_height=PREVIEW_IMAGE_MAX):
        """ Coded area cropped from its image or PDF page, scaled down to fit the given size in screen points.
        The image carries its device pixel ratio, so it stays sharp on high resolution screens. """

        is_pdf = self._is_pdf(segment)
        if is_pdf:
            page_image, scale = self._page_image(segment['mediapath'], segment['pdf_page'])
            bounds = page_image.rect()
        else:  # Image files: only the coded area is decoded, so large photos do not fill the memory
            reader = QtGui.QImageReader(self._media_file_path(segment['mediapath']))
            bounds = QtCore.QRect(QtCore.QPoint(0, 0), reader.size())
            scale = 1.0
        if bounds.isEmpty():
            return None
        rect = QtCore.QRectF(segment['x1'] * scale, segment['y1'] * scale, segment['width'] * scale,
                             segment['height'] * scale).toRect().intersected(bounds)
        if rect.isEmpty():
            return None
        size = QtCore.QSizeF(rect.width() / scale, rect.height() / scale)  # In screen points
        if size.width() > max_width or size.height() > max_height:
            size = size.scaled(QtCore.QSizeF(max_width, max_height), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
        ratio = self._pixel_ratio()
        target = QtCore.QSize(max(1, round(size.width() * ratio)), max(1, round(size.height() * ratio)))
        if is_pdf:
            image = page_image.copy(rect)
        else:
            reader.setClipRect(rect)
            if target.width() < rect.width():
                reader.setScaledSize(target)
            image = reader.read()
            if image.isNull():
                logger.warning(f"Segment link preview: {reader.fileName()} {reader.errorString()}")
                return None
        if image.width() > target.width():  # Only scale down
            image = image.scaled(target, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                 QtCore.Qt.TransformationMode.SmoothTransformation)
        image.setDevicePixelRatio(image.width() / size.width())
        return image

    # --- editing --- 2026-12-02

    def _now(self):
        return datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")

    def _write_link_fields(self, keys, **fields):
        """ Update reltype, relstrength or memo of these links in one transaction.
        Returns:
            True if saved
        """

        if not keys or not fields:
            return False
        columns = list(fields.keys())
        sql = "update coded_links set " + ", ".join(f"{column}=?" for column in columns) + \
              ", date=? where fromtype is ? and fromid is ? and totype is ? and toid is ?"
        now = self._now()
        cur = self.app.conn.cursor()
        try:
            for key in keys:
                cur.execute(sql, [fields[column] for column in columns] + [now] + list(key))
            self.app.conn.commit()
        except sqlite3.Error as err:
            self.app.conn.rollback()
            logger.warning(f"Segment links update: {err}")
            Message(self.app, _("Segment links"), str(err), "warning").exec()
            self._update_details()  # Show the stored values again, not the edit that failed
            return False
        for key in keys:
            link = self.links_by_key.get(key)
            if link is None:
                continue
            link.update(fields)
            link['date'] = now
            link['search_text'] = self._link_search_text(link)
        self._emit_project_table_changes(["coded_links"])
        return True

    def _schedule_relation_apply(self):
        """ Keep the relation and the selected links now; apply them once the suggestion list has finished. """

        if self._filling_details:
            return
        self._pending_relation = (self.ui.comboBox_relation.currentText().strip(), self._selected_keys())
        self.relation_timer.start()

    def _apply_relation_from_editor(self):
        """ Relation typed or chosen in the details pane, applied to the links selected at that moment. """

        self.relation_timer.stop()
        pending, self._pending_relation = self._pending_relation, None
        if pending is None:
            return
        reltype, keys = pending
        keys = [key for key in keys if key in self.links_by_key]
        if not keys:
            return
        if reltype == "":
            link = self._current_link()
            self.ui.comboBox_relation.setEditText(link['reltype'] if link else "")
            return
        keys = [key for key in keys if self.links_by_key[key]['reltype'] != reltype]
        if keys and self._write_link_fields(keys, reltype=reltype):
            self.load_links()

    def change_relation_of_selected(self):
        """ Choose an existing relation or type a new one for the selected links. """

        self._save_pending_edits()
        keys = self._selected_keys()
        if not keys:
            return
        current = self._current_link()['reltype']
        reltypes = [link['reltype'] for link in self.links]
        dialog = QtWidgets.QInputDialog(self)
        dialog.setWindowTitle(_("Change relation"))
        dialog.setLabelText(_("Relation") if len(keys) == 1 else _("Relation for {} links").format(len(keys)))
        dialog.setComboBoxEditable(True)
        dialog.setComboBoxItems([current or " "])  # Switches the dialog to its combo box
        combobox = dialog.findChild(QtWidgets.QComboBox)
        if combobox is not None:
            fill_relation_combobox(combobox, reltypes, current)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        reltype = (combobox.currentText() if combobox is not None else dialog.textValue()).strip()
        if reltype == "":
            return
        keys = [key for key in keys if self.links_by_key[key]['reltype'] != reltype]
        if keys and self._write_link_fields(keys, reltype=reltype):
            self.load_links()

    def _strength_slider_changed(self, value):
        self.ui.label_strength_value.setText(f"{value / 10:.1f}")
        if self._filling_details:
            return
        self._strength_keys = self._selected_keys()
        self.strength_timer.start()

    def _save_pending_strength(self):
        """ Store the slider value in the selected links. """

        self.strength_timer.stop()
        keys, self._strength_keys = self._strength_keys, []
        strength = self.ui.horizontalSlider_strength.value() / 10
        keys = [key for key in keys if key in self.links_by_key and
                abs(self.links_by_key[key]['relstrength'] - strength) > 0.001]
        if keys and self._write_link_fields(keys, relstrength=strength):
            self._refresh_rows(keys)

    def _memo_text_changed(self):
        if self._filling_details or self._memo_key is None:
            return
        self._memo_dirty = True
        self.memo_timer.start()

    def _save_pending_memo(self):
        """ Store the memo typed in the details pane. """

        self.memo_timer.stop()
        if not self._memo_dirty:
            return
        self._memo_dirty = False
        link = self.links_by_key.get(self._memo_key)
        if link is None:
            return
        memo = self.ui.textEdit_memo.toPlainText()
        if memo != link['memo'] and self._write_link_fields([link['key']], memo=memo):
            self._refresh_rows([link['key']])

    def _save_pending_edits(self):
        """ Flush memo and strength edits before the selection or the data change. """

        if self._memo_dirty:
            self._save_pending_memo()
        if self.strength_timer.isActive():
            self._save_pending_strength()
        if self.relation_timer.isActive():
            self._apply_relation_from_editor()

    def edit_memo_in_dialog(self):
        """ Memo dialog for the selected link. """

        self._save_pending_edits()
        keys = self._selected_keys()
        if len(keys) != 1:
            return
        link = self.links_by_key[keys[0]]
        ui = DialogMemo(self.app, _("Memo for link: ") + link['reltype'], link['memo'],
                        tooltip=self._link_description(link))
        ui.exec()
        if ui.memo != link['memo'] and self._write_link_fields([link['key']], memo=ui.memo):
            self._refresh_rows([link['key']])
            self._update_details()

    def invert_selected_links(self):
        """ Swap source and target. Skips links whose inverse already exists. """

        self._save_pending_edits()
        keys = self._selected_keys()
        if not keys:
            return
        cur = self.app.conn.cursor()
        now = self._now()
        inverted = []
        skipped = 0
        try:
            for key in keys:
                inverse = (key[2], key[3], key[0], key[1])
                cur.execute("select 1 from coded_links where fromtype is ? and fromid is ? and totype is ? and toid is ?",
                            list(inverse))
                if cur.fetchone() is not None:
                    skipped += 1
                    continue
                cur.execute("update coded_links set fromtype=?, fromid=?, totype=?, toid=?, date=? "
                            "where fromtype is ? and fromid is ? and totype is ? and toid is ?", list(inverse) + [now] + list(key))
                inverted.append(inverse)
            self.app.conn.commit()
        except sqlite3.Error as err:
            self.app.conn.rollback()
            Message(self.app, _("Invert direction"), str(err), "warning").exec()
            return
        if inverted:
            self._emit_project_table_changes(["coded_links"])
            current = self._current_key()
            current_inverse = None if current is None else (current[2], current[3], current[0], current[1])
            self.load_links()
            self._restore_selection(inverted, current_inverse)
            self._deselect_hidden_rows()  # An inverted link may no longer pass a column filter
            self._update_details()
        if skipped:
            Message(self.app, _("Invert direction"),
                    _("Links not inverted because the inverse link already exists: ") + str(skipped)).exec()

    def unlink_selected(self):
        """ Delete the selected links. The coded segments are kept. """

        self._save_pending_edits()
        keys = self._selected_keys()
        if not keys:
            return
        descriptions = [self._link_description(self.links_by_key[key]) for key in keys[:10]]
        if len(keys) > 10:
            descriptions.append(_("and more. Total links: ") + str(len(keys)))
        ui = DialogConfirmDelete(self.app, "\n".join(descriptions), _("Unlink"))
        if not ui.exec():
            return
        self._delete_links(keys)

    def remove_links_to_deleted_segments(self):
        """ Delete links whose source or target segment no longer exists. """

        self._save_pending_edits()
        keys = [link['key'] for link in self.links if self._is_orphan(link)]
        if not keys:
            return
        msg = _("Delete links to deleted coded segments?") + f"\n{len(keys)}"
        ui = DialogConfirmDelete(self.app, msg, _("Remove links"))
        if not ui.exec():
            return
        self._delete_links(keys)

    def _delete_links(self, keys):
        """ Delete these links in one transaction and reload. """

        cur = self.app.conn.cursor()
        try:
            for key in keys:
                cur.execute("delete from coded_links where fromtype is ? and fromid is ? and totype is ? and toid is ?", list(key))
            self.app.conn.commit()
        except sqlite3.Error as err:
            self.app.conn.rollback()
            Message(self.app, _("Unlink"), str(err), "warning").exec()
            return
        self.parent_text_edit.append(_("Segment links deleted: ") + str(len(keys)))
        self._emit_project_table_changes(["coded_links"])
        self.load_links()

    # --- context and navigation --- 2026-12-02

    def _context_data(self, segment):
        """ Data dictionary expected by the Code in all files context dialogs. """

        data = {'codename': segment['codename'], 'color': segment['color'], 'cid': segment['cid'],
                'fid': segment['fid'], 'file_or_case': "File", 'file_or_casename': segment['file_name'],
                'source_name': segment['file_name'], 'memo': segment['memo'], 'owner': segment['owner'],
                'coder': segment['owner'], 'important': segment['important'], 'mediapath': segment['mediapath']}
        if segment['kind'] == 'text':
            data.update({'ctid': segment['id'], 'pos0': segment['pos0'], 'pos1': segment['pos1'],
                         'text': segment['text']})
        elif segment['kind'] == 'image':
            data.update({'imid': segment['id'], 'x1': segment['x1'], 'y1': segment['y1'],
                         'width': segment['width'], 'height': segment['height'], 'pdf_page': segment['pdf_page']})
        else:
            data.update({'avid': segment['id'], 'pos0': segment['pos0'], 'pos1': segment['pos1']})
        return data

    def view_segment_in_context(self, side):
        """ Show the segment in its file. The linked segment is also shown when it is in the same file. """

        self._save_pending_edits()
        link = self._current_link()
        if link is None or link[side] is None:
            return
        segment = link[side]
        other = link['target' if side == 'source' else 'source']
        same_file = other is not None and other['kind'] == segment['kind'] and other['fid'] == segment['fid']
        try:
            if segment['kind'] == 'text':
                ui = DialogCodeInText(self.app, self._context_data(segment))
                if same_file:
                    ui.add_coded_text(self._context_data(other))
            elif segment['kind'] == 'image':
                ui = DialogCodeInImage(self.app, self._context_data(segment))
                if getattr(ui, 'scene', None) is None:  # Image could not be opened; already reported
                    return
                if same_file and other['pdf_page'] == segment['pdf_page']:
                    ui.add_coded_area(self._context_data(other))
            else:
                ui = DialogCodeInAV(self.app, self._context_data(segment))
                if same_file:
                    ui.add_coded_segment(self._context_data(other))
            ui.exec()
        except Exception as err:
            logger.warning(f"Segment link context: {err}")
            Message(self.app, _("Context"), str(err), "warning").exec()
            return
        if segment['kind'] == 'text':
            self.load_links()  # The context dialog can resize the coding

    def go_to_segment(self, side):
        """ Open the coding dialog for the segment's file and show the segment. """

        self._save_pending_edits()
        link = self._current_link()
        if link is None or link[side] is None or self.main_window is None:
            return
        segment = link[side]
        try:
            if segment['kind'] == 'text':
                self.main_window.text_coding(task='documents', doc_id=segment['fid'],
                                             doc_sel_start=segment['pos0'], doc_sel_end=segment['pos1'])
                if not self._is_pdf(segment):  # Code PDF reports a missing file itself
                    self._check_text_file_shown(segment['fid'])
            elif segment['kind'] == 'image' and self._is_pdf(segment):
                self._go_to_pdf_area(segment)
            elif segment['kind'] == 'image':
                self._go_to_image_area(segment)
            else:
                self._go_to_av_segment(segment)
        except Exception as err:
            logger.warning(f"Go to segment: {err}")
            Message(self.app, _("Go to segment"), str(err), "warning").exec()
            return
        self._bring_main_window_forward()

    def _bring_main_window_forward(self):
        """ Show the main window with the segment; this window stays open behind it. """

        if self.main_window.isMinimized():
            self.main_window.showNormal()
        self.main_window.raise_()
        self.main_window.activateWindow()

    def _find_coding_dialog(self, dialog_class):
        """ The live coding dialog of this class in the Coding tab, or None. """

        layout = self.main_window.ui.tab_coding.layout()
        if layout is None:
            return None
        for i in range(layout.count()):
            widget = layout.itemAt(i).widget()
            if not isinstance(widget, dialog_class):
                continue
            try:
                widget.objectName()  # Detects a deleted C++ object
            except RuntimeError:
                continue
            return widget
        return None

    def _check_text_file_shown(self, fid):
        """ Code text silently keeps its current file when the file is hidden by a file filter. """

        from .code_text import DialogCodeText

        dialog = self._find_coding_dialog(DialogCodeText)
        if dialog is not None and (dialog.file_ is None or dialog.file_['id'] != fid):
            Message(self.app, _("Go to segment"),
                    _("The file is not in the file list of the coding dialog. Clear any file filter.")).exec()

    def _file_row(self, dialog, fid):
        """ Row of the file in a coding dialog's file list, or -1 with a message. """

        row = next((i for i, file_ in enumerate(dialog.files) if file_['id'] == fid), -1)
        if row == -1:
            Message(self.app, _("Go to segment"),
                    _("The file is not in the file list of the coding dialog. Clear any file filter.")).exec()
        return row

    def _go_to_pdf_area(self, segment):
        """ Coded PDF area: open Code PDF at the file and scroll to the area. """

        from .code_pdf import DialogCodePdf

        self.main_window.pdf_coding(doc_id=segment['fid'])
        dialog = self._find_coding_dialog(DialogCodePdf)
        if dialog is not None:
            QtCore.QTimer.singleShot(80, lambda: self._scroll_pdf_to_area(dialog, segment))

    @staticmethod
    def _scroll_pdf_to_area(dialog, segment):
        """ Runs after Code PDF has placed its pages. """

        try:
            if dialog.file_ is None or int(dialog.file_['id']) != int(segment['fid']):
                return  # The file could not be opened; Code PDF already said so
            page = segment['pdf_page'] or 0
            if page >= len(dialog.view.items_):
                return
            rect = QtCore.QRectF(segment['x1'], segment['y1'], segment['width'], segment['height'])
            dialog.view.scroll_to_scene_rect(dialog.view.items_[page].mapRectToScene(rect))
        except (AttributeError, IndexError, RuntimeError) as err:
            logger.debug(f"Scroll to pdf area: {err}")

    def _go_to_image_area(self, segment):
        """ Coded image area: open Code image at the file, center and flash the area. """

        from .view_image import DialogCodeImage

        dialog = self._find_coding_dialog(DialogCodeImage)
        if dialog is None:
            self.main_window.image_coding()
            dialog = self._find_coding_dialog(DialogCodeImage)
        if dialog is None:
            return
        self.main_window.ui.tabWidget.setCurrentWidget(self.main_window.ui.tab_coding)
        row = self._file_row(dialog, segment['fid'])
        if row == -1:
            return
        if dialog.ui.listWidget.currentRow() != row:
            dialog.ui.listWidget.setCurrentRow(row)  # Loads the file
        if dialog.file_ is None or dialog.file_['id'] != segment['fid']:
            dialog.file_ = dialog.files[row]
            dialog.load_file()
        QtCore.QTimer.singleShot(0, lambda: self._center_image_area(dialog, segment))

    @staticmethod
    def _center_image_area(dialog, segment):
        """ Center the coded area and outline it briefly. """

        try:
            scale = dialog.scale
            rect = QtCore.QRectF(segment['x1'] * scale, segment['y1'] * scale,
                                 segment['width'] * scale, segment['height'] * scale)
            dialog.ui.graphicsView.centerOn(rect.center())
            scene = dialog.scene
            flash = QtWidgets.QGraphicsRectItem(rect)
            flash.setPen(QtGui.QPen(QtGui.QColor(segment['color']), 5))
            flash.setZValue(900)
            scene.addItem(flash)
        except (AttributeError, RuntimeError) as err:
            logger.debug(f"Center image area: {err}")
            return

        def remove_flash():
            try:
                if flash.scene() is scene:
                    scene.removeItem(flash)
            except RuntimeError:
                pass

        QtCore.QTimer.singleShot(1600, remove_flash)

    def _go_to_av_segment(self, segment):
        """ Coded A/V segment: open Code A/V at the file and seek to the segment start. """

        from .code_av import DialogCodeAV

        dialog = self._find_coding_dialog(DialogCodeAV)
        if dialog is None:
            self.main_window.av_coding()
            dialog = self._find_coding_dialog(DialogCodeAV)
        if dialog is None:
            return
        self.main_window.ui.tabWidget.setCurrentWidget(self.main_window.ui.tab_coding)
        row = self._file_row(dialog, segment['fid'])
        if row == -1:
            return
        if dialog.ui.listWidget.currentRow() != row:
            dialog.ui.listWidget.setCurrentRow(row)  # Loads the media
        elif dialog.file_ is None or dialog.file_['id'] != segment['fid']:
            dialog.file_selection_changed()
        self._seek_when_media_ready(dialog, segment['pos0'], 25)

    def _seek_when_media_ready(self, dialog, msecs, attempts):
        """ Media duration is only known after loading; retry for a few seconds. """

        try:
            player = dialog.mediaplayer
            media = player.get_media() if player is not None else None
            if media is not None and media.get_duration() > 0:
                dialog.seek_to_ms(msecs)
                return
        except (AttributeError, RuntimeError):
            return
        if attempts > 0:
            QtCore.QTimer.singleShot(200, lambda: self._seek_when_media_ready(dialog, msecs, attempts - 1))

    # --- export --- 2026-12-02

    def export_links_to_excel(self):
        """ Export the displayed links, with full segment text, to an Excel file. """

        self._save_pending_edits()
        table = self.ui.tableWidget_links
        links = [self.links_by_key[self._key_at_row(row)] for row in range(table.rowCount())
                 if not table.isRowHidden(row) and self._key_at_row(row) in self.links_by_key]
        if not links:
            Message(self.app, _("Export"), _("No links to export")).exec()
            return
        shortname = self.app.project_name.split(".qda")[0]
        filepath = ExportDirectoryPathDialog(self.app, f"{shortname}_segment_links.xlsx").filepath
        if filepath is None:
            return
        header = [_("Source file"), _("Source code"), _("Source"), _("Relation"), _("Strength"),
                  _("Target file"), _("Target code"), _("Target"), _("Memo"), _("Coder"), _("Date")]
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Segment links"
        ws.append(header)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for link in links:
            row = []
            for side in ('source', 'target'):
                segment = link[side]
                row.extend([segment['file_name'] if segment else "", segment['codename'] if segment else "",
                            self._segment_full_text(segment)])
                if side == 'source':
                    row.extend([link['reltype'], link['relstrength']])
            row.extend([link['memo'], link['owner'], link['date']])
            ws.append([ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value
                       for value in row])  # Control characters from PDF or transcript text are refused by Excel
        for col_letter, width in zip("ABCDEFGHIJK", (20, 20, 50, 16, 9, 20, 20, 50, 40, 14, 20)):
            ws.column_dimensions[col_letter].width = width
        try:
            wb.save(filepath)
        except OSError as err:  # e.g. the file is open in Excel
            Message(self.app, _("Export"), str(err), "warning").exec()
            return
        msg = _("Segment links exported to: ") + filepath
        Message(self.app, _("Export"), msg).exec()
        self.parent_text_edit.append(msg)

    # --- events --- 2026-12-02

    def _emit_project_table_changes(self, tables):
        """ Notify other open dialogs about changed project tables. """

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def _on_project_data_changed(self, tables, source):
        """ Reload when links or the linked segments change elsewhere. """

        if source is self or not isinstance(tables, list) or self.WATCHED_TABLES.isdisjoint(tables):
            return
        try:
            if self.isVisible() and not self.isMinimized():
                self.reload_timer.start()
            else:
                self._reload_when_shown = True  # Minimized or hidden: reload when shown again
        except RuntimeError:
            pass

    def showEvent(self, event):
        """ Reload when the window is shown again, in case links changed while it was hidden. """

        super().showEvent(event)
        if self._shown_once:
            self.reload_timer.start()
        self._shown_once = True

    def changeEvent(self, event):
        """ Restored from minimized: reload if links changed meanwhile. """

        super().changeEvent(event)
        if event.type() == QtCore.QEvent.Type.WindowStateChange and not self.isMinimized() \
                and self._reload_when_shown:
            self.reload_timer.start()

    def eventFilter(self, obj, event):
        """ Delete key in the table unlinks the selected links. """

        if obj is self.ui.tableWidget_links and event.type() == QtCore.QEvent.Type.KeyPress \
                and event.key() == QtCore.Qt.Key.Key_Delete:
            self.unlink_selected()
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        """ Ctrl+F searches links. Escape does not close the workspace. """

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        if event.key() == QtCore.Qt.Key.Key_F and event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
            self.ui.lineEdit_search_links.setFocus()
            self.ui.lineEdit_search_links.selectAll()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        """ Save pending edits and the layout. """

        try:
            self._save_pending_edits()
        except (sqlite3.Error, AttributeError) as err:
            logger.debug(f"Segment links close: {err}")
        for timer in (self.reload_timer, self.relation_timer, self.strength_timer, self.memo_timer):
            timer.stop()  # Nothing may run after the project connection closes
        self._save_layout()
        if getattr(self.app, "project_events", None) is not None:
            try:
                self.app.project_events.project_data_changed.disconnect(self._on_project_data_changed)
            except (TypeError, RuntimeError):
                pass
        super().closeEvent(event)
