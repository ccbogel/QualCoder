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

import collections
import datetime
import logging
import re
import sqlite3
import weakref
import webbrowser

import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
from PyQt6 import QtCore, QtGui, QtWidgets

from .GUI.ui_dialog_manage_memos import Ui_Dialog_manage_memos
from .helpers import ExportDirectoryPathDialog, MarkdownHighlighter, Message, msecs_to_hours_mins_secs, \
    setup_search_shortcuts
from .memo import DialogSelectQuote, DialogSelectReference, MARKDOWN_FORMAT_BUTTONS, SegmentLinksInEditor, \
    add_memo_text_to_odt, go_to_segment_link, new_memo_odt, parse_segment_link_url, save_memo_odt, \
    segment_links_as_markdown, setup_markdown_format_buttons, text_without_broken_characters
from .ribbon_bar import RibbonBar
from .segment_navigation import go_to_coded_segment
from .select_items import DialogSelectItems
from .select_linked_coded import link_direction_symbol, load_coded_segments
from .text_positions import TextPositionMap

logger = logging.getLogger(__name__)

SETTINGS_PREFIX = "dialogmanagememos_"
KEY_ROLE = QtCore.Qt.ItemDataRole.UserRole
SQL_CHUNK = 500
TOOLTIP_CHARS = 400
CURRENT_MATCH_COLOR = "#f89407"  # Search match the arrows are on

# Memo owner type: (table, id column). Ids without column: 0 for the project, "ctid:5:imid:3" for a segment link
MEMO_TABLES = {
    'project': ('project', None),
    'file': ('source', 'id'),
    'case': ('cases', 'caseid'),
    'code': ('code_name', 'cid'),
    'category': ('code_cat', 'catid'),
    'attribute': ('attribute_type', 'name'),
    'coded_text': ('code_text', 'ctid'),
    'coded_image': ('code_image', 'imid'),
    'coded_av': ('code_av', 'avid'),
    'annotation': ('annotation', 'anid'),
    'segment_link': ('coded_links', None),
}
MEMO_TYPE_ORDER = ('project', 'file', 'case', 'code', 'category', 'attribute', 'coded_text', 'coded_image', 'coded_av',
                   'annotation', 'segment_link')
MEMO_OWNER_TABLES = frozenset(table for memo_type, (table, _id_column) in MEMO_TABLES.items() if memo_type != 'project')
SEGMENT_TYPES = {'coded_text': 'ctid', 'coded_image': 'imid', 'coded_av': 'avid'}
GO_TO_TYPES = frozenset(SEGMENT_TYPES) | {'annotation'}  # Memos with a place to go to in a file
# Memos that can be many thousands: listed with an empty memo only when their type is chosen
MANY_MEMO_TYPES = frozenset(SEGMENT_TYPES) | {'annotation', 'segment_link'}
SEGMENT_LINK_ID_RE = re.compile(r'^(ctid|imid|avid):(\d+):(ctid|imid|avid):(\d+)$')
SEGMENT_LINK_ID_SQL = "coded_links.fromtype || ':' || coded_links.fromid || ':' || coded_links.totype || ':' || " \
                      "coded_links.toid"
WATCHED_TABLES = {'project', 'source', 'cases', 'code_name', 'code_cat', 'attribute_type', 'code_text', 'code_image',
                  'code_av', 'annotation', 'coded_links', 'memo_links'}


def memo_type_label(memo_type):
    """ Translated label of a memo owner type. """

    return {'project': _("Project"), 'file': _("File"), 'case': _("Case"), 'code': _("Code"),
            'category': _("Category"), 'attribute': _("Attribute"), 'coded_text': _("Coded text"),
            'coded_image': _("Coded image area"), 'coded_av': _("Coded A/V segment"), 'annotation': _("Annotation"),
            'segment_link': _("Segment link")}.get(memo_type, memo_type)


def segment_link_memo_id(fromtype, fromid, totype, toid):
    """ Memo id of a link between coded segments, as "ctid:5:imid:3". """

    return f"{fromtype}:{fromid}:{totype}:{toid}"


def _memo_id_sql(memo_type):
    """ SQL expression of the memo id of a memo owner type. """

    table, id_column = MEMO_TABLES[memo_type]
    return SEGMENT_LINK_ID_SQL if memo_type == 'segment_link' else f"{table}.{id_column}"


def memo_key(memo_type, memo_id):
    """ Normalized (type, id) of a memo: integer ids, attribute names as text and 0 for the project.
    Raises ValueError or TypeError for an unknown type or an invalid id. """

    if memo_type not in MEMO_TABLES:
        raise ValueError(f"Unknown memo type: {memo_type}")
    if memo_type == 'project':
        return 'project', 0
    if memo_type == 'attribute':
        if memo_id is None or str(memo_id) == "":
            raise ValueError("Empty attribute name")
        return memo_type, str(memo_id)
    if memo_type == 'segment_link':
        match = SEGMENT_LINK_ID_RE.match(str(memo_id))
        if match is None:
            raise ValueError(f"Invalid segment link: {memo_id}")
        return memo_type, segment_link_memo_id(match.group(1), int(match.group(2)), match.group(3),
                                               int(match.group(4)))
    return memo_type, int(memo_id)


def get_linked_memo_keys(app, key):
    """ Memos linked to this memo, in either direction, as normalized keys. """

    cur = app.conn.cursor()
    ends = [key[0], str(key[1])]
    cur.execute("select fromtype, fromid, totype, toid from memo_links "
                "where (fromtype=? and fromid=?) or (totype=? and toid=?)", ends + ends)
    keys = []
    for fromtype, fromid, totype, toid in cur.fetchall():
        other = (totype, toid) if [fromtype, fromid] == ends else (fromtype, fromid)
        try:
            other_key = memo_key(*other)
        except (TypeError, ValueError):
            continue
        if other_key != key and other_key not in keys:
            keys.append(other_key)
    return keys


def memo_link_graph(app):
    """ Every memo with the memos linked to it, in either direction: {key: [linked keys]}. One query, for exports
    that follow the links of many memos. """

    graph = {}
    cur = app.conn.cursor()
    cur.execute("select fromtype, fromid, totype, toid from memo_links")
    for fromtype, fromid, totype, toid in cur.fetchall():
        try:
            ends = memo_key(fromtype, fromid), memo_key(totype, toid)
        except (TypeError, ValueError):
            continue
        if ends[0] == ends[1]:
            continue
        for own, other in (ends, ends[::-1]):
            linked = graph.setdefault(own, [])
            if other not in linked:
                linked.append(other)
    return graph


def add_memo_links(app, key, other_keys):
    """ Link a memo to other memos. A link exists once, whatever its direction.
    Returns the number of links added. """

    existing = set(get_linked_memo_keys(app, key))
    now = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    cur = app.conn.cursor()
    added = 0
    try:
        for other in other_keys:
            if other == key or other in existing:
                continue
            cur.execute("insert or ignore into memo_links (fromtype, fromid, totype, toid, date, owner) "
                        "values (?,?,?,?,?,?)",
                        [key[0], str(key[1]), other[0], str(other[1]), now, app.settings['codername']])
            added += cur.rowcount
            existing.add(other)
        app.conn.commit()
    except sqlite3.Error:
        app.conn.rollback()
        raise
    return added


def remove_memo_links(app, key, other_keys):
    """ Remove the links between a memo and other memos, whatever their direction. """

    cur = app.conn.cursor()
    try:
        for other in other_keys:
            ends = [key[0], str(key[1]), other[0], str(other[1])]
            cur.execute("delete from memo_links where (fromtype=? and fromid=? and totype=? and toid=?) "
                        "or (totype=? and toid=? and fromtype=? and fromid=?)", ends + ends)
        app.conn.commit()
    except sqlite3.Error:
        app.conn.rollback()
        raise


def rename_memo_links(app, memo_type, old_id, new_id):
    """ Move the links of a memo to another id of the same type, after the item was renamed (an attribute)
    or merged into another item (a code or category). Links the target already has are not doubled.
    Does not commit. """

    cur = app.conn.cursor()
    for side in ("from", "to"):
        cur.execute(f"update or ignore memo_links set {side}id=? where {side}type=? and {side}id=?",
                    [str(new_id), memo_type, str(old_id)])
        cur.execute(f"delete from memo_links where {side}type=? and {side}id=?", [memo_type, str(old_id)])
    cur.execute("delete from memo_links where fromtype=totype and fromid=toid")  # A merged item linked to its target


def delete_orphan_memo_links(app, tables=None):
    """ Delete the links of memos whose item no longer exists, so a new item that gets the same id
    does not inherit them.
    Args:
        app : App class
        tables : changed tables; only the memo types kept in these tables are checked. None checks all.
    Returns:
        the number of deleted links
    """

    try:
        cur = app.conn.cursor()
        cur.execute("select 1 from memo_links limit 1")
        if cur.fetchone() is None:
            return 0
        deleted = 0
        if tables is None:  # Links of a memo to itself, and of unknown memo types
            known = ",".join("?" * len(MEMO_TABLES))
            cur.execute(f"delete from memo_links where (fromtype=totype and fromid=toid) or fromtype not in ({known}) "
                        f"or totype not in ({known})", list(MEMO_TABLES) * 2)
            deleted += cur.rowcount
        for memo_type, (table, _id_column) in MEMO_TABLES.items():
            if memo_type == 'project' or (tables is not None and table not in tables):
                continue
            for side in ("from", "to"):
                if memo_type == 'segment_link':  # No index on the link id: compare with the set of ids at once
                    existing_ids = f"select {SEGMENT_LINK_ID_SQL} from coded_links " \
                                   f"where {SEGMENT_LINK_ID_SQL} is not null"
                    cur.execute(f"delete from memo_links where {side}type=? and ({side}id is null or {side}id not in "
                                f"({existing_ids}))", [memo_type])
                else:
                    link_id = f"memo_links.{side}id" if memo_type == 'attribute' else \
                        f"cast(memo_links.{side}id as integer)"
                    cur.execute(f"delete from memo_links where {side}type=? and not exists "
                                f"(select 1 from {table} where {_memo_id_sql(memo_type)}={link_id})", [memo_type])
                deleted += cur.rowcount
        app.conn.commit()
        return deleted
    except (sqlite3.Error, AttributeError) as err:  # e.g. no project open
        logger.debug(f"Orphan memo links: {err}")
        return 0


def memo_rows(app, memo_type, ids=None, with_memo_only=False):
    """ Memos of one owner type as dictionaries: key, type, name, memo, owner, date, tooltip, fid,
    and the text position of annotations.
    Args:
        app : App class
        memo_type : key of MEMO_TABLES
        ids : only these ids, or None for all
        with_memo_only : leave out items with an empty memo
    """

    cur = app.conn.cursor()
    rows = []
    if memo_type == 'project':
        cur.execute("select ifnull(memo,''), ifnull(date,'') from project")
        res = cur.fetchone()
        if res is not None and (res[0] != "" or not with_memo_only):
            name = app.project_name if app.project_name else _("Project memo")
            rows.append({'key': ('project', 0), 'type': 'project', 'name': name, 'memo': res[0], 'owner': "",
                         'date': res[1], 'tooltip': "", 'fid': None})
        return rows
    table = MEMO_TABLES[memo_type][0]
    sql = {
        'file': "select id, name, ifnull(memo,''), ifnull(owner,''), ifnull(date,''), id from source",
        'case': "select caseid, name, ifnull(memo,''), ifnull(owner,''), ifnull(date,''), null from cases",
        'code': "select cid, name, ifnull(memo,''), ifnull(owner,''), ifnull(date,''), null from code_name",
        'category': "select catid, name, ifnull(memo,''), ifnull(owner,''), ifnull(date,''), null from code_cat",
        'attribute': "select name, name, ifnull(memo,''), ifnull(owner,''), ifnull(date,''), caseOrFile "
                     "from attribute_type",
        'coded_text': "select code_text.ctid, ifnull(code_name.name,''), ifnull(code_text.memo,''), "
                      "ifnull(code_text.owner,''), ifnull(code_text.date,''), code_text.fid, ifnull(source.name,''), "
                      "code_text.pos0, code_text.pos1, ifnull(code_text.seltext,'') "
                      "from code_text left join code_name on code_name.cid=code_text.cid "
                      "left join source on source.id=code_text.fid",
        'coded_image': "select code_image.imid, ifnull(code_name.name,''), ifnull(code_image.memo,''), "
                       "ifnull(code_image.owner,''), ifnull(code_image.date,''), code_image.id, "
                       "ifnull(source.name,''), code_image.x1, code_image.y1, code_image.width, code_image.height, "
                       "code_image.pdf_page "
                       "from code_image left join code_name on code_name.cid=code_image.cid "
                       "left join source on source.id=code_image.id",
        'coded_av': "select code_av.avid, ifnull(code_name.name,''), ifnull(code_av.memo,''), "
                    "ifnull(code_av.owner,''), ifnull(code_av.date,''), code_av.id, ifnull(source.name,''), "
                    "code_av.pos0, code_av.pos1 "
                    "from code_av left join code_name on code_name.cid=code_av.cid "
                    "left join source on source.id=code_av.id",
        'annotation': "select annotation.anid, ifnull(source.name,''), ifnull(annotation.memo,''), "
                      "ifnull(annotation.owner,''), ifnull(annotation.date,''), annotation.fid, "
                      "ifnull(annotation.pos0,0), ifnull(annotation.pos1,0), ifnull(source.mediapath,'') "
                      "from annotation join source on source.id=annotation.fid",
        'segment_link': f"select {SEGMENT_LINK_ID_SQL}, ifnull(reltype,''), ifnull(memo,''), ifnull(owner,''), "
                        "ifnull(date,''), fromtype, fromid, totype, toid, direction from coded_links",
    }[memo_type]
    conditions = []
    if with_memo_only:
        conditions.append(f"ifnull({table}.memo,'') != ''")
    if ids is None:
        chunks = [None]
    else:
        id_list = sorted(ids, key=str)
        chunks = [id_list[i:i + SQL_CHUNK] for i in range(0, len(id_list), SQL_CHUNK)]
    for chunk in chunks:
        where = list(conditions)
        params = []
        if chunk is not None:
            if not chunk:
                continue
            where.append(f"{_memo_id_sql(memo_type)} in ({','.join('?' * len(chunk))})")
            params = chunk
        query = sql + (" where " + " and ".join(where) if where else "")
        cur.execute(query, params)
        for res in cur.fetchall():
            try:
                rows.append(_memo_row(memo_type, res))
            except (TypeError, ValueError):  # A row with a missing id, as a link with an empty end
                continue
    if memo_type == 'segment_link':
        _name_segment_link_rows(app, rows)
    return rows


def _segment_label(segment):
    """ Short label of a coded segment: code and file. """

    if segment is None:
        return _("deleted segment")
    return f"{segment['codename']} ({segment['file_name']})"


def _name_segment_link_rows(app, rows):
    """ Names and tooltips of segment link rows, from the coded segments at both ends. """

    wanted = {}
    for row in rows:
        for segment_type, segment_id in row['ends']:
            wanted.setdefault(segment_type, set()).add(segment_id)
    segments = load_coded_segments(app, wanted)
    for row in rows:
        from_segment, to_segment = (segments.get(end) for end in row['ends'])
        relation = f"{row['reltype']}: " if row['reltype'] else ""
        row['name'] = f"{relation}{_segment_label(from_segment)} {link_direction_symbol(row['direction'])} " \
                      f"{_segment_label(to_segment)}"
        texts = [segment['text'][:TOOLTIP_CHARS // 2] for segment in (from_segment, to_segment)
                 if segment is not None and segment.get('text')]
        row['tooltip'] = "\n---\n".join(texts)


def _memo_row(memo_type, res):
    """ Row dictionary from a memo_rows query result. """

    row = {'key': memo_key(memo_type, res[0]), 'type': memo_type, 'name': str(res[1]), 'memo': res[2],
           'owner': res[3], 'date': res[4], 'tooltip': "", 'fid': None}
    if memo_type == 'file':
        row['fid'] = res[5]
    elif memo_type == 'attribute':
        owner_type = {'case': _("Case"), 'file': _("File"), 'journal': _("Journal")}.get(res[5], res[5] or "")
        if owner_type:
            row['name'] = f"{res[1]} ({owner_type})"
    elif memo_type == 'coded_text':
        row['fid'] = res[5]
        row['name'] = f"{res[1]} - {res[6]} [{res[7]}-{res[8]}]"
        row['tooltip'] = res[9][:TOOLTIP_CHARS]
    elif memo_type == 'coded_image':
        row['fid'] = res[5]
        position = f"x:{int(res[7] or 0)} y:{int(res[8] or 0)} w:{int(res[9] or 0)} h:{int(res[10] or 0)}"
        if res[11] is not None:
            position += " " + _("page") + f" {int(res[11]) + 1}"
        row['name'] = f"{res[1]} - {res[6]} [{position}]"
    elif memo_type == 'coded_av':
        row['fid'] = res[5]
        row['name'] = f"{res[1]} - {res[6]} [{msecs_to_hours_mins_secs(res[7] or 0)} - " \
                      f"{msecs_to_hours_mins_secs(res[8] or 0)}]"
    elif memo_type == 'annotation':
        row.update(fid=res[5], pos0=res[6], pos1=res[7], mediapath=res[8])
        row['name'] = f"{res[1]} [{res[6]}-{res[7]}]"
    elif memo_type == 'segment_link':
        row.update(reltype=str(res[1]), direction=res[9], ends=((res[5], res[6]), (res[7], res[8])))
    return row


def describe_memos(app, keys):
    """ Row dictionaries of these memos, by key. Memos whose item no longer exists are left out. """

    by_type = {}
    for key in keys:
        by_type.setdefault(key[0], set()).add(key[1])
    described = {}
    for memo_type, ids in by_type.items():
        for row in memo_rows(app, memo_type, None if memo_type == 'project' else ids):
            described[row['key']] = row
    return described


def markdown_for_formatted_view(text):
    """ Markdown joins consecutive lines into one paragraph; memos are written line by line.
    Coded segment links become clickable links. """

    text = segment_links_as_markdown(text)
    return "\n".join(line + "  " if line.strip() else line for line in text.split("\n"))


class DialogManageMemos(QtWidgets.QDialog):
    """ View, edit, link and export the memos of the project in one place: project, files, cases,
    codes, categories, attributes, coded segments, annotations and segment links. Links between memos are kept in the
    memo_links table, so editing a memo never breaks them.
    Opens as its own window, with a taskbar entry, so it stays open while going to coded segments. """

    COL_TYPE = 0
    COL_NAME = 1
    COL_OWNER = 2
    COL_DATE = 3

    def __init__(self, app, parent_text_edit, main_window=None):
        """ Args:
            app : App class, with the database connection and settings
            parent_text_edit : the action log text edit
            main_window : MainWindow, used to open the coding dialogs at a coded segment
        """

        QtWidgets.QDialog.__init__(self)  # No parent: an owned window has no taskbar entry when minimized
        self.app = app
        self.parent_text_edit = parent_text_edit
        self.main_window = main_window
        self.rows = []  # Row dictionaries in table order
        self.current_key = None
        self.search_matches = []  # (memo key, number of matches in that memo), in table order
        self.search_match_index = -1  # Position of the arrows among all the matches
        self.search_match_current = None  # (memo key, ordinal in that memo) of the match the arrows are on
        self._memo_dirty = False
        self._changed_tables = set()
        self._shown_once = False
        self._reload_when_shown = False
        self._notify_on_close = True
        self.ui = Ui_Dialog_manage_memos()
        self.ui.setupUi(self)
        self.setWindowFlags(QtCore.Qt.WindowType.Window | QtCore.Qt.WindowType.WindowMinMaxButtonsHint |
                            QtCore.Qt.WindowType.WindowCloseButtonHint)
        if self.app.project_name:
            self.setWindowTitle(_("Memos") + " - " + self.app.project_name)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        doc_font = f'font: {self.app.settings["docfontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.textEdit_memo.setStyleSheet(doc_font)
        self.ui.textBrowser_formatted.setStyleSheet(doc_font)
        bold = f'font: bold {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.label_memo_name.setStyleSheet(bold)
        self.memo_timer = QtCore.QTimer(self)
        self.memo_timer.setSingleShot(True)
        self.memo_timer.setInterval(800)
        self.memo_timer.timeout.connect(self._save_pending_memo)
        self.reload_timer = QtCore.QTimer(self)  # Several change notices in one turn reload once
        self.reload_timer.setSingleShot(True)
        self.reload_timer.setInterval(0)
        self.reload_timer.timeout.connect(self.reload_memos)
        self._setup_toolbars()
        self._setup_memo_table()
        self._setup_editor()
        self.ribbon = RibbonBar(self.ui.groupBox_toolbar)
        self._restore_layout()
        self.load_memos()
        self.ui.tableWidget_memos.setFocus()
        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

    # --- setup ---

    def _setup_toolbars(self):
        """ Icons and connections of the window and editor button bars. """

        ribbon_buttons = (
            (self.ui.pushButton_refresh, 'mdi6.refresh', self.reload_memos),
            (self.ui.pushButton_add_link, 'mdi6.link-variant-plus', self.add_links),
            (self.ui.pushButton_remove_link, 'mdi6.link-variant-off', self.remove_selected_links),
            (self.ui.pushButton_export_memo, 'mdi6.export', self.export_memo),
            (self.ui.pushButton_export_trail, 'mdi6.export-variant', self.export_memo_trail),
            (self.ui.pushButton_export_listed, 'mdi6.format-list-text', self.export_listed_memos),
        )
        for button, icon_name, slot in ribbon_buttons:
            button.setIcon(qta.icon(icon_name, options=[{'scale_factor': 1.4}]))
            button.clicked.connect(slot)
        buttons = (
            (self.ui.pushButton_insert_datetime, 'mdi6.clock-outline', self.insert_date),
            (self.ui.pushButton_insert_coded_segment, 'mdi6.format-quote-close', self.insert_quote),
            (self.ui.pushButton_insert_reference, 'mdi6.book-open-variant', self.insert_reference),
            (self.ui.pushButton_go_to_segment, 'mdi6.arrow-right-bold-box-outline', self.go_to_current_segment),
        )
        for button, icon_name, slot in buttons:
            button.setIcon(qta.icon(icon_name, options=[{'scale_factor': 1.4}]))
            button.setAutoDefault(False)  # Enter in the search field or the editor must not press a button
            button.clicked.connect(slot)
        setup_markdown_format_buttons(self.ui.textEdit_memo, self.ui)
        self.ui.pushButton_formatted_view.setIcon(qta.icon('mdi6.eye-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_formatted_view.setAutoDefault(False)
        self.ui.pushButton_formatted_view.toggled.connect(self.toggle_formatted_view)

    def _setup_memo_table(self):
        """ Type filter, search and the memo list. """

        # Canonical keys in userData, labels translatable
        type_filters = (("all", _("All memos")), ("project", _("Project")), ("file", _("Files")),
                        ("case", _("Cases")), ("code", _("Codes")), ("category", _("Categories")),
                        ("attribute", _("Attributes")), ("coded_text", _("Coded text")),
                        ("coded_image", _("Coded image areas")), ("coded_av", _("Coded A/V segments")),
                        ("annotation", _("Annotations")), ("segment_link", _("Segment links")))
        for key, label in type_filters:
            self.ui.comboBox_type.addItem(label, key)
        self.ui.comboBox_type.currentIndexChanged.connect(self.reload_memos)
        self.ui.checkBox_show_empty.stateChanged.connect(self.reload_memos)
        self.ui.lineEdit_search.setPlaceholderText(_("Search memos"))
        self.ui.lineEdit_search.textChanged.connect(self.search_text_changed)
        self.ui.label_search_case_sensitive.setPixmap(qta.icon('mdi6.format-letter-case').pixmap(22, 22))
        self.ui.checkBox_search_case.stateChanged.connect(self.search_text_changed)
        self.ui.checkBox_search_all_memos.stateChanged.connect(self.search_text_changed)
        self.ui.pushButton_previous.setIcon(qta.icon('mdi6.arrow-left', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_previous.clicked.connect(self.move_to_previous_search_match)
        self.ui.pushButton_next.setIcon(qta.icon('mdi6.arrow-right', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_next.clicked.connect(self.move_to_next_search_match)
        # The search box keeps these callbacks: strong ones would keep this dialog alive after closing
        setup_search_shortcuts(self.ui.lineEdit_search,
                               next_callback=self._weak_callback(self.move_to_next_search_match),
                               prev_callback=self._weak_callback(self.move_to_previous_search_match),
                               parent_widget=self)
        clear_filter = self.ui.pushButton_clear_filter
        clear_filter.setIcon(qta.icon('mdi6.filter-off-outline', options=[{'scale_factor': 1.3}]))
        clear_filter.clicked.connect(self.clear_filters)
        clear_filter.setVisible(False)  # Shown while a filter is active, as in Manage Files
        table = self.ui.tableWidget_memos
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels([_("Type"), _("Name"), _("Coder"), _("Date")])
        table.verticalHeader().hide()
        table.setTabKeyNavigation(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.itemSelectionChanged.connect(self.memo_selection_changed)

    def _setup_editor(self):
        """ Memo editor, formatted view and linked memos list. """

        self.ui.textEdit_memo.setTabChangesFocus(True)
        self.ui.textEdit_memo.textChanged.connect(self._memo_text_changed)
        SegmentLinksInEditor(self.ui.textEdit_memo, self.open_segment_link, self.app)
        self.ui.textBrowser_formatted.anchorClicked.connect(self.formatted_link_clicked)
        self.highlighter = MarkdownHighlighter(self.ui.textEdit_memo, self.app)
        self.ui.textBrowser_formatted.hide()
        linked = self.ui.tableWidget_linked
        linked.setColumnCount(2)
        linked.setHorizontalHeaderLabels([_("Type"), _("Name")])
        linked.verticalHeader().hide()
        linked.setTabKeyNavigation(False)
        linked.horizontalHeader().setStretchLastSection(True)
        linked.cellDoubleClicked.connect(self.linked_memo_double_clicked)
        linked.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        linked.customContextMenuRequested.connect(self.linked_table_menu)
        linked.itemSelectionChanged.connect(self._update_editor_controls)
        self._show_memo(None)

    def _restore_layout(self):
        """ Window geometry and splitter sizes from the settings. """

        geometry = self.app.settings.get(SETTINGS_PREFIX + "geometry")
        if not geometry or not self.restoreGeometry(QtCore.QByteArray.fromHex(str(geometry).encode('utf-8'))):
            self.resize(1100, 680)
        for splitter, key, default in ((self.ui.splitter_main, "splitter_main", [420, 680]),
                                       (self.ui.splitter_editor, "splitter_editor", [440, 160])):
            try:
                sizes = [int(size) for size in str(self.app.settings.get(SETTINGS_PREFIX + key, "")).split(",")]
            except ValueError:
                sizes = []
            if len(sizes) != splitter.count() or sum(sizes) <= 0:
                sizes = default
            splitter.setSizes(sizes)

    def _save_layout(self):
        """ Store window geometry and splitter sizes in the settings. """

        self.app.settings[SETTINGS_PREFIX + "geometry"] = self.saveGeometry().toHex().data().decode('utf-8')
        for splitter, key in ((self.ui.splitter_main, "splitter_main"), (self.ui.splitter_editor, "splitter_editor")):
            self.app.settings[SETTINGS_PREFIX + key] = ",".join(str(size) for size in splitter.sizes())

    # --- memo list ---

    def load_memos(self):
        """ Fill the memo list with the chosen type, with or without empty memos. """

        delete_orphan_memo_links(self.app)
        type_filter = self.ui.comboBox_type.currentData()
        show_empty = self.ui.checkBox_show_empty.isChecked()
        memo_types = MEMO_TYPE_ORDER if type_filter in (None, "all") else (type_filter,)
        self.rows = []
        for memo_type in memo_types:
            # Empty coded segments can be many thousands: only listed when their type is chosen
            with_memo_only = not show_empty or (memo_type in MANY_MEMO_TYPES and type_filter != memo_type)
            rows = memo_rows(self.app, memo_type, with_memo_only=with_memo_only)
            rows.sort(key=lambda row: row['name'].lower())
            self.rows.extend(rows)
        self._fill_memo_table()

    def reload_memos(self):
        """ Save pending edits, reload the list and keep the current memo selected when still listed. """

        self.reload_timer.stop()
        self._reload_when_shown = False
        self._save_pending_memo()
        current = self.current_key
        self.load_memos()
        row = self._row_of_key(current)
        if row is not None and not self.ui.tableWidget_memos.isRowHidden(row):
            self.ui.tableWidget_memos.setCurrentCell(row, self.COL_NAME)
        else:
            self._leave_current_memo()

    def _fill_memo_table(self):
        """ One table row per memo; empty memos are shown in grey. """

        table = self.ui.tableWidget_memos
        table.blockSignals(True)
        table.clearSelection()
        table.setRowCount(0)
        table.setRowCount(len(self.rows))
        grey = QtGui.QBrush(QtGui.QColor("#808080"))
        for row_index, row in enumerate(self.rows):
            type_item = QtWidgets.QTableWidgetItem(memo_type_label(row['type']))
            type_item.setData(KEY_ROLE, row['key'])
            name_item = QtWidgets.QTableWidgetItem(row['name'])
            tooltip = row['tooltip'] if row['tooltip'] else row['memo'][:TOOLTIP_CHARS]
            name_item.setToolTip(tooltip)
            items = (type_item, name_item, QtWidgets.QTableWidgetItem(row['owner']),
                     QtWidgets.QTableWidgetItem(row['date']))
            for col, item in enumerate(items):
                if row['memo'] == "":
                    item.setForeground(grey)
                table.setItem(row_index, col, item)
        table.resizeColumnsToContents()
        other_cols = sum(
            table.columnWidth(c) for c in range(table.columnCount()) if c != self.COL_NAME
        )
        max_name_width = 360
        viewport_w = table.viewport().width()
        if viewport_w > 0:
            max_name_width = max(140, min(360, viewport_w - other_cols))
        if table.columnWidth(self.COL_NAME) > max_name_width:
            table.setColumnWidth(self.COL_NAME, max_name_width)
        table.blockSignals(False)
        self._apply_search_filter()
        self._collect_search_matches()

    def _row_of_key(self, key):
        """ Table row of a memo, or None. """

        if key is None:
            return None
        for row_index, row in enumerate(self.rows):
            if row['key'] == key:
                return row_index
        return None

    def search_text_changed(self):
        """ Search the open memo or, with All memos, every memo, which also filters the list. """

        self._apply_search_filter()
        self._collect_search_matches()
        self._highlight_search_matches()

    def _search_pattern(self):
        """ The search text as a literal pattern, or None without search text. """

        text_ = self.ui.lineEdit_search.text()
        if text_ == "":
            return None
        return re.compile(re.escape(text_), 0 if self.ui.checkBox_search_case.isChecked() else re.IGNORECASE)

    def _apply_search_filter(self):
        """ With All memos, hide rows whose name and memo text do not contain the search text. """

        pattern = self._search_pattern() if self.ui.checkBox_search_all_memos.isChecked() else None
        table = self.ui.tableWidget_memos
        for row_index, row in enumerate(self.rows):
            match = pattern is None or pattern.search(row['name']) is not None \
                or pattern.search(row['memo']) is not None
            table.setRowHidden(row_index, not match)
        filtered = self.ui.lineEdit_search.text() != "" or self.ui.comboBox_type.currentData() not in (None, "all")
        self.ui.pushButton_clear_filter.setVisible(filtered)
        self.ui.pushButton_clear_filter.setStyleSheet("background-color: #1e90ff; color: white;" if filtered else "")

    def clear_filters(self):
        """ Show all memo types again, without search text. Showing items without memo is left as chosen. """

        self._save_pending_memo()
        current = self.current_key
        self._set_filters("all", False)
        self._highlight_search_matches()
        row = self._row_of_key(current)
        if row is None:
            self._leave_current_memo()
            return
        self.ui.tableWidget_memos.setCurrentCell(row, self.COL_NAME)
        self.ui.tableWidget_memos.scrollToItem(self.ui.tableWidget_memos.item(row, self.COL_NAME))

    def _collect_search_matches(self):
        """ Count the matches of the search text: in the open memo or, with All memos, in the listed memos. """

        self.search_matches = []
        self.search_match_index = -1
        self.search_match_current = None
        pattern = self._search_pattern()
        if pattern is not None:
            open_text = self.ui.textEdit_memo.toPlainText()
            if self.ui.checkBox_search_all_memos.isChecked():
                texts = [(row['key'], open_text if row['key'] == self.current_key else row['memo'])
                         for row in self.rows]
            else:
                texts = [(self.current_key, open_text)] if self.current_key is not None else []
            for key, text_ in texts:
                count = sum(1 for _match in pattern.finditer(text_))
                if count:
                    self.search_matches.append((key, count))
        self._update_search_controls()

    def _update_search_controls(self):
        """ Position among the matches, as in Journals. The arrows work while there are matches. """

        total = sum(count for _key, count in self.search_matches)
        self.ui.label_count.setText(f"{self.search_match_index + 1} / {total}")
        self.ui.pushButton_previous.setEnabled(total > 0)
        self.ui.pushButton_next.setEnabled(total > 0)

    @staticmethod
    def _weak_callback(method):
        """ A callback that does not keep the object of its method alive. """

        weak_method = weakref.WeakMethod(method)

        def call():
            target = weak_method()
            if target is not None:
                target()
        return call

    def move_to_next_search_match(self):
        self._move_to_search_match(1)

    def move_to_previous_search_match(self):
        self._move_to_search_match(-1)

    def _move_to_search_match(self, step):
        """ Go to the next or previous match in the editor, opening its memo when it is another one. """

        pattern = self._search_pattern()
        total = sum(count for _key, count in self.search_matches)
        if pattern is None or total == 0:
            return
        index = self.search_match_index + step
        if index >= total:
            index = 0
        if index < 0:
            index = total - 1
        ordinal = index
        for key, count in self.search_matches:
            if ordinal < count:
                break
            ordinal -= count
        if key != self.current_key:
            row = self._row_of_key(key)
            if row is None:  # Removed since the search
                self._collect_search_matches()
                return
            self.ui.tableWidget_memos.setCurrentCell(row, self.COL_NAME)  # Loads the memo into the editor
            self.ui.tableWidget_memos.scrollToItem(self.ui.tableWidget_memos.item(row, self.COL_NAME))
        text_ = self.ui.textEdit_memo.toPlainText()
        matches = list(pattern.finditer(text_))
        if key != self.current_key or not matches:  # The memo did not open, or its text changed since the search
            self._collect_search_matches()
            self._highlight_search_matches()
            return
        match = matches[min(ordinal, len(matches) - 1)]
        positions = TextPositionMap(text_)  # Python indexes by code point, Qt by UTF-16 unit
        # No selection: it is painted over the marks and would hide which match is the current one
        cursor = self.ui.textEdit_memo.textCursor()
        cursor.setPosition(positions.to_qt(match.start()))
        self.ui.textEdit_memo.setTextCursor(cursor)
        self.ui.textEdit_memo.ensureCursorVisible()
        self.search_match_index = index
        self.search_match_current = (key, min(ordinal, len(matches) - 1))
        self._update_search_controls()
        self._highlight_search_matches()

    def _highlight_search_matches(self):
        """ Mark the search text in the memo editor without changing the text. The match the arrows are on
        stands out. """

        selections = []
        pattern = self._search_pattern()
        if pattern is not None and self.current_key is not None:
            palette = self.ui.textEdit_memo.palette()
            text_ = self.ui.textEdit_memo.toPlainText()
            positions = TextPositionMap(text_)  # Python indexes by code point, Qt by UTF-16 unit
            for ordinal, match in enumerate(pattern.finditer(text_)):
                selection = QtWidgets.QTextEdit.ExtraSelection()
                selection.cursor = QtGui.QTextCursor(self.ui.textEdit_memo.document())
                selection.cursor.setPosition(positions.to_qt(match.start()))
                selection.cursor.setPosition(positions.to_qt(match.end()), QtGui.QTextCursor.MoveMode.KeepAnchor)
                if (self.current_key, ordinal) == self.search_match_current:
                    selection.format.setBackground(QtGui.QColor(CURRENT_MATCH_COLOR))
                    selection.format.setForeground(QtGui.QColor("#202020"))
                else:
                    selection.format.setBackground(palette.color(QtGui.QPalette.ColorRole.Highlight))
                    selection.format.setForeground(palette.color(QtGui.QPalette.ColorRole.HighlightedText))
                selections.append(selection)
        self.ui.textEdit_memo.setExtraSelections(selections)

    def memo_selection_changed(self):
        """ Save the memo being left and show the selected one. """

        self._save_pending_memo()
        self._emit_changed_tables()
        rows = self.ui.tableWidget_memos.selectionModel().selectedRows()
        key = None
        if rows:
            key = self.ui.tableWidget_memos.item(rows[0].row(), self.COL_TYPE).data(KEY_ROLE)
        self._show_memo(key)

    def _leave_current_memo(self):
        """ No memo selected: the editor is cleared and disabled. """

        self.ui.tableWidget_memos.blockSignals(True)
        self.ui.tableWidget_memos.clearSelection()
        self.ui.tableWidget_memos.blockSignals(False)
        self._show_memo(None)

    def _show_memo(self, key):
        """ Load a memo into the editor, reading it from the database. """

        previous_key = self.current_key
        self.current_key = key
        row_index = self._row_of_key(key)
        row = self.rows[row_index] if row_index is not None else None
        text_ = ""
        if row is not None:
            described = describe_memos(self.app, [key]).get(key)
            if described is None:  # Deleted elsewhere
                row = None
                self.current_key = None
            else:
                text_ = described['memo']
                row['memo'] = text_
        # Same memo after a reload: keep the cursor when the text did not change
        if row is None or key != previous_key or text_ != self.ui.textEdit_memo.toPlainText():
            self.ui.textEdit_memo.blockSignals(True)
            self.ui.textEdit_memo.setPlainText(text_)
            self.ui.textEdit_memo.blockSignals(False)
        self._memo_dirty = False
        if row is None:
            self.ui.label_memo_name.setText(_("Select a memo"))
        else:
            self.ui.label_memo_name.setText(f"{memo_type_label(row['type'])}: {row['name']}")
        self._fill_linked_table()
        self._update_editor_controls()
        if self.ui.pushButton_formatted_view.isChecked():
            self._show_formatted_memo()
        if not self.ui.checkBox_search_all_memos.isChecked():
            self._collect_search_matches()  # The search follows the open memo
        self._highlight_search_matches()

    def select_memo(self, memo_type, memo_id):
        """ Show this memo, clearing filters that hide it. Returns False when the item does not exist. """

        try:
            key = memo_key(memo_type, memo_id)
        except (TypeError, ValueError):
            return False
        self._save_pending_memo()
        row = self._row_of_key(key)
        if row is None or self.ui.tableWidget_memos.isRowHidden(row):
            described = describe_memos(self.app, [key]).get(key)
            if described is None:
                Message(self.app, _("Memos"), _("This item no longer exists.")).exec()
                return False
            self._set_filters(key[0] if described['memo'] == "" and key[0] in MANY_MEMO_TYPES else "all",
                              described['memo'] == "")
            row = self._row_of_key(key)
        if row is None:
            return False
        self.ui.tableWidget_memos.setCurrentCell(row, self.COL_NAME)
        self.ui.tableWidget_memos.scrollToItem(self.ui.tableWidget_memos.item(row, self.COL_NAME))
        return True

    def _set_filters(self, type_filter, show_empty):
        """ Set the type filter, the empty memo option and clear the search, then reload once. """

        for widget in (self.ui.comboBox_type, self.ui.checkBox_show_empty, self.ui.lineEdit_search):
            widget.blockSignals(True)
        self.ui.comboBox_type.setCurrentIndex(max(0, self.ui.comboBox_type.findData(type_filter)))
        if show_empty:
            self.ui.checkBox_show_empty.setChecked(True)
        self.ui.lineEdit_search.clear()
        for widget in (self.ui.comboBox_type, self.ui.checkBox_show_empty, self.ui.lineEdit_search):
            widget.blockSignals(False)
        self.load_memos()

    # --- editing ---

    def _memo_text_changed(self):
        """ Autosave shortly after typing stops. """

        if self.current_key is None:
            return
        self._memo_dirty = True
        self.memo_timer.start()

    def _save_pending_memo(self):
        """ Write the edited memo to the database. """

        self.memo_timer.stop()
        if not self._memo_dirty or self.current_key is None:
            return
        self._memo_dirty = False
        key = self.current_key
        text_ = text_without_broken_characters(self.ui.textEdit_memo.toPlainText())
        table, _id_column = MEMO_TABLES[key[0]]
        cur = self.app.conn.cursor()
        try:
            if key[0] == 'project':
                cur.execute("update project set memo=?", [text_])
            else:
                cur.execute(f"update {table} set memo=? where {_memo_id_sql(key[0])}=?", [text_, key[1]])
            self.app.conn.commit()
        except sqlite3.Error as err:
            self.app.conn.rollback()
            logger.warning(f"Save memo: {err}")
            Message(self.app, _("Memos"), str(err), "warning").exec()
            return
        self.app.delete_backup = False
        self._changed_tables.add(table)
        row_index = self._row_of_key(key)
        if row_index is not None:
            self.rows[row_index]['memo'] = text_
            grey = QtGui.QColor("#808080") if text_ == "" else None
            for col in range(self.ui.tableWidget_memos.columnCount()):
                item = self.ui.tableWidget_memos.item(row_index, col)
                item.setForeground(QtGui.QBrush(grey) if grey is not None else QtGui.QBrush())
            self.ui.tableWidget_memos.item(row_index, self.COL_NAME).setToolTip(
                self.rows[row_index]['tooltip'] if self.rows[row_index]['tooltip'] else text_[:TOOLTIP_CHARS])

    def _emit_changed_tables(self):
        """ One notice for the memos saved since the last one; not on every autosave, so the coding
        dialogs do not refill their code trees while typing. """

        if self._changed_tables:
            self._emit_project_table_changes(sorted(self._changed_tables))
            self._changed_tables = set()

    def _update_editor_controls(self):
        """ Enable the controls that apply to the current memo. """

        has_memo = self.current_key is not None
        editing = has_memo and not self.ui.pushButton_formatted_view.isChecked()
        self.ui.textEdit_memo.setReadOnly(not has_memo)
        format_buttons = [getattr(self.ui, name) for name in MARKDOWN_FORMAT_BUTTONS]
        for button in [self.ui.pushButton_insert_datetime, self.ui.pushButton_insert_coded_segment,
                       self.ui.pushButton_insert_reference] + format_buttons:
            button.setEnabled(editing)
        self.ui.pushButton_go_to_segment.setVisible(has_memo and self.current_key[0] in GO_TO_TYPES)
        self.ui.pushButton_go_to_segment.setEnabled(self.main_window is not None)
        self.ui.pushButton_add_link.setEnabled(has_memo)
        for button in (self.ui.pushButton_export_memo, self.ui.pushButton_export_trail):
            button.setEnabled(has_memo)  # The listed memos can be exported without a selection
        self.ui.pushButton_remove_link.setEnabled(bool(self.ui.tableWidget_linked.selectionModel().selectedRows()))

    def insert_date(self):
        """ Insert current date and time at the cursor position. """

        now = f'**{datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")}**'
        self._insert_lines([now])

    def _quote_scope(self):
        """ Scope of the coded segments and references offered for the current memo.
        Coded segment memos use their file; attribute memos the whole project. """

        row_index = self._row_of_key(self.current_key)
        if row_index is None:
            return "project", None
        row = self.rows[row_index]
        if row['type'] in ('file', 'case', 'code', 'category'):
            return row['type'], row['key'][1]
        if row['type'] in GO_TO_TYPES and row['fid'] is not None:
            return "file", row['fid']
        return "project", None

    def insert_quote(self):
        """ Select coded segments scoped to the memo owner and insert them at the cursor. """

        entity_type, entity_id = self._quote_scope()
        ui = DialogSelectQuote(self.app, entity_type, entity_id)
        if not ui.quotes:
            Message(self.app, _("Insert quotes"), _("No coded segments found for this item.")).exec()
            return
        if ui.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self._insert_lines(ui.get_selected())

    def insert_reference(self):
        """ Select bibliographic references scoped to the memo owner, or all, and insert them at the cursor. """

        entity_type, entity_id = self._quote_scope()
        ui = DialogSelectReference(self.app, entity_type, entity_id)
        if not ui.all_refs:
            Message(self.app, _("Insert reference"), _("No references found in this project.")).exec()
            return
        if ui.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self._insert_lines(ui.get_selected())

    def _insert_lines(self, lines):
        """ Insert lines at the cursor: own line, blank line between items, cursor left on the next line. """

        if not lines or self.current_key is None:
            return
        cursor = self.ui.textEdit_memo.textCursor()
        if cursor.positionInBlock() > 0:
            cursor.insertText("\n")
        cursor.insertText("\n\n".join(lines) + "\n")
        self.ui.textEdit_memo.setFocus()

    def toggle_formatted_view(self, checked):
        """ Switch between editing the markdown text and reading it formatted. """

        self._save_pending_memo()
        self.ui.textEdit_memo.setVisible(not checked)
        self.ui.textBrowser_formatted.setVisible(checked)
        if checked:
            self._show_formatted_memo()
        self._update_editor_controls()

    def _show_formatted_memo(self):
        """ Render the memo markdown in the formatted view. """

        self.ui.textBrowser_formatted.setMarkdown(markdown_for_formatted_view(self.ui.textEdit_memo.toPlainText()))

    # --- links between memos ---

    def _fill_linked_table(self):
        """ Memos linked to the current memo, in either direction. """

        table = self.ui.tableWidget_linked
        table.setRowCount(0)
        if self.current_key is None:
            return
        keys = get_linked_memo_keys(self.app, self.current_key)
        described = describe_memos(self.app, keys)
        rows = sorted((described[key] for key in keys if key in described),
                      key=lambda row: (MEMO_TYPE_ORDER.index(row['type']), row['name'].lower()))
        table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            type_item = QtWidgets.QTableWidgetItem(memo_type_label(row['type']))
            type_item.setData(KEY_ROLE, row['key'])
            name_item = QtWidgets.QTableWidgetItem(row['name'])
            name_item.setToolTip(row['memo'][:TOOLTIP_CHARS])
            table.setItem(row_index, 0, type_item)
            table.setItem(row_index, 1, name_item)
        table.resizeColumnToContents(0)
        self.ui.label_linked.setText(_("Linked memos") + f" ({len(rows)})")

    def _selected_linked_keys(self):
        """ Keys of the selected rows in the linked memos list. """

        table = self.ui.tableWidget_linked
        return [table.item(index.row(), 0).data(KEY_ROLE) for index in table.selectionModel().selectedRows()]

    def add_links(self):
        """ Choose memos to link with the current memo. Elements are offered with or without memo,
        coded segments only when they have a memo. """

        if self.current_key is None:
            return
        self._save_pending_memo()
        linked = set(get_linked_memo_keys(self.app, self.current_key))
        candidates = []
        for memo_type in MEMO_TYPE_ORDER:
            for row in memo_rows(self.app, memo_type, with_memo_only=memo_type in MANY_MEMO_TYPES):
                if row['key'] == self.current_key or row['key'] in linked or row['name'] == "":
                    continue
                candidates.append({'name': row['name'], 'group': memo_type_label(memo_type),
                                   'id': f"{row['key'][0]}:{row['key'][1]}", 'key': row['key']})
        if not candidates:
            Message(self.app, _("Link memos"), _("There are no other memos to link.")).exec()
            return
        ui = DialogSelectItems(self.app, candidates, _("Link memos"), "multi")
        if not ui.exec():
            return
        selected = [item['key'] for item in ui.get_selected()]
        if not selected:
            return
        try:
            added = add_memo_links(self.app, self.current_key, selected)
        except sqlite3.Error as err:
            logger.warning(f"Link memos: {err}")
            Message(self.app, _("Link memos"), str(err), "warning").exec()
            return
        if added:
            self._emit_project_table_changes(["memo_links"])
        self._fill_linked_table()
        self._update_editor_controls()

    def remove_selected_links(self):
        """ Remove the links to the selected memos. The memos themselves are not changed. """

        keys = self._selected_linked_keys()
        if not keys or self.current_key is None:
            return
        try:
            remove_memo_links(self.app, self.current_key, keys)
        except sqlite3.Error as err:
            logger.warning(f"Remove memo links: {err}")
            Message(self.app, _("Remove links"), str(err), "warning").exec()
            return
        self._emit_project_table_changes(["memo_links"])
        self._fill_linked_table()
        self._update_editor_controls()

    def linked_memo_double_clicked(self, row, _col):
        """ Show the linked memo in the editor. """

        item = self.ui.tableWidget_linked.item(row, 0)
        if item is not None:
            key = item.data(KEY_ROLE)
            self.select_memo(key[0], key[1])

    def linked_table_menu(self, position):
        """ Context menu of the linked memos list. """

        item = self.ui.tableWidget_linked.itemAt(position)
        if item is None:
            return
        key = self.ui.tableWidget_linked.item(item.row(), 0).data(KEY_ROLE)
        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"font-size:{self.app.settings['fontsize']}pt")
        action_show = menu.addAction(_("Show memo"))
        action_go = None
        if key[0] in GO_TO_TYPES and self.main_window is not None:
            action_go = menu.addAction(_("Go to coded segment"))
        action_remove = menu.addAction(_("Remove link"))
        action = menu.exec(self.ui.tableWidget_linked.viewport().mapToGlobal(position))
        if action is None:
            return
        if action == action_show:
            self.select_memo(key[0], key[1])
        elif action == action_go:
            self._go_to_segment(key)
        elif action == action_remove:
            self.remove_selected_links()

    # --- coded segments ---

    def open_segment_link(self, kind, values):
        """ Ctrl+click on a coded segment link in the memo: open the segment in its file. """

        if self.main_window is None:
            return
        self._save_pending_memo()
        self._emit_changed_tables()
        go_to_segment_link(self.app, kind, values, self.main_window)

    def formatted_link_clicked(self, url):
        """ Links in the formatted view: coded segments open in QualCoder, web links in the browser. """

        link = parse_segment_link_url(url.toString())
        if link is not None:
            self.open_segment_link(*link)
        elif url.scheme() in ("http", "https"):
            webbrowser.open(url.toString())

    def go_to_current_segment(self):
        """ Open the coding dialog at the coded segment of the current memo. """

        if self.current_key is not None and self.current_key[0] in GO_TO_TYPES:
            self._go_to_segment(self.current_key)

    def _go_to_segment(self, key):
        """ Open the coding dialog at a coded segment; this window stays open behind it. """

        if self.main_window is None:
            return
        self._save_pending_memo()
        self._emit_changed_tables()
        if key[0] == 'annotation':
            row = describe_memos(self.app, [key]).get(key)
            segment = None if row is None else {'kind': 'text', 'fid': row['fid'], 'pos0': row['pos0'],
                                                'pos1': row['pos1'], 'mediapath': row['mediapath']}
        else:
            segment_type = SEGMENT_TYPES[key[0]]
            segment = load_coded_segments(self.app, {segment_type: {key[1]}}).get((segment_type, key[1]))
        if segment is None:
            Message(self.app, _("Go to segment"), _("This coded segment no longer exists.")).exec()
            return
        go_to_coded_segment(self.app, self.main_window, segment)

    # --- export ---

    def _export_path(self, name):
        """ Ask for the export file path, or None. """

        filename = re.sub(r'[^\w \-]', '', name).strip().replace(' ', '_')[:100] or "Memo"
        return ExportDirectoryPathDialog(self.app, filename + ".odt").filepath

    def _add_memo_to_odt(self, doc, styles, row, linked_rows=None):
        """ Heading, date, memo text and, optionally, the names of its linked memos. """

        add_memo_text_to_odt(doc, f"**{_('Memo')}: {memo_type_label(row['type'])} - {row['name']}**", styles)
        if row['date']:
            add_memo_text_to_odt(doc, row['date'], styles)
        add_memo_text_to_odt(doc, row['memo'], styles)
        if linked_rows:
            names = "; ".join(f"{memo_type_label(linked['type'])} - {linked['name']}" for linked in linked_rows)
            add_memo_text_to_odt(doc, f"*{_('Linked memos')}: {names}*", styles)

    def export_memo(self):
        """ Export the current memo as ODT. """

        self._save_pending_memo()
        row = describe_memos(self.app, [self.current_key]).get(self.current_key) if self.current_key else None
        if row is None:
            return
        filepath = self._export_path(f"{memo_type_label(row['type'])} {row['name']}")
        if filepath is None:
            return
        doc, styles = new_memo_odt()
        self._add_memo_to_odt(doc, styles, row)
        if save_memo_odt(self.app, doc, filepath):
            self._report_export(filepath)

    def export_memo_trail(self):
        """ Export the current memo and every memo reached through its links, nearest first, as ODT. """

        self._save_pending_memo()
        if self.current_key is None:
            return
        graph = memo_link_graph(self.app)
        order = [self.current_key]
        reached = {self.current_key}
        links = {}
        queue = collections.deque([self.current_key])
        while queue:
            key = queue.popleft()
            links[key] = graph.get(key, [])
            for other in links[key]:
                if other not in reached:
                    reached.add(other)
                    order.append(other)
                    queue.append(other)
        if len(order) < 2:
            Message(self.app, _("Memo trail"), _("This memo has no linked memos.")).exec()
            return
        described = describe_memos(self.app, order)
        root = described.get(self.current_key)
        if root is None:
            return
        filepath = self._export_path(_("Memo trail") + f" {root['name']}")
        if filepath is None:
            return
        doc, styles = new_memo_odt()
        project_name = self.app.project_name if self.app.project_name else ""
        add_memo_text_to_odt(doc, f"**{_('Project')}:** {project_name}", styles)
        add_memo_text_to_odt(doc, f"**{_('Memo type')}:** {memo_type_label(root['type'])}", styles)
        add_memo_text_to_odt(doc, "", styles)
        for position, key in enumerate(order):
            row = described.get(key)
            if row is None:
                continue
            linked_rows = [described[other] for other in links.get(key, []) if other in described]
            self._add_memo_to_odt(doc, styles, row, linked_rows)
            add_memo_text_to_odt(doc, "", styles)
            if position == 0:
                add_memo_text_to_odt(doc, f"**{_('Memo trail')}:**", styles)
            add_memo_text_to_odt(doc, "========", styles)
        if save_memo_odt(self.app, doc, filepath):
            self._report_export(filepath)

    def export_listed_memos(self):
        """ Export the memos shown in the list, in list order, as one ODT file. """

        self._save_pending_memo()
        rows = [row for row_index, row in enumerate(self.rows)
                if not self.ui.tableWidget_memos.isRowHidden(row_index) and row['memo'] != ""]
        if not rows:
            Message(self.app, _("Memos"), _("No memos to export.")).exec()
            return
        filepath = self._export_path(_("Memos"))
        if filepath is None:
            return
        doc, styles = new_memo_odt()
        for row in rows:
            self._add_memo_to_odt(doc, styles, row)
            add_memo_text_to_odt(doc, "========", styles)
        if save_memo_odt(self.app, doc, filepath):
            self._report_export(filepath)

    def _report_export(self, filepath):
        msg = _("Memos exported to: ") + filepath
        self.parent_text_edit.append(msg)
        Message(self.app, _("Memos"), msg, "information").exec()

    # --- window ---

    def _emit_project_table_changes(self, tables):
        """ Notify other open dialogs about changed project tables. """

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def _on_project_data_changed(self, tables, source):
        """ Reload when memos or their items change elsewhere. While another window is in use, as when
        coding, the reload waits until this window is used again, so large projects do not slow coding. """

        if source is self or not isinstance(tables, list) or WATCHED_TABLES.isdisjoint(tables):
            return
        try:
            if self.isActiveWindow() and not self.isMinimized():
                self.reload_timer.start()
            else:
                self._reload_when_shown = True
        except RuntimeError:
            pass

    def showEvent(self, event):
        """ Reload when the window is shown again, in case memos changed while it was hidden. """

        super().showEvent(event)
        if self._shown_once:
            self.reload_timer.start()
        self._shown_once = True

    def changeEvent(self, event):
        """ Used again or restored from minimized: reload if memos changed meanwhile. """

        super().changeEvent(event)
        if event.type() in (QtCore.QEvent.Type.WindowStateChange, QtCore.QEvent.Type.ActivationChange) \
                and self._reload_when_shown and self.isActiveWindow() and not self.isMinimized():
            self.reload_timer.start()

    def keyPressEvent(self, event):
        """ Escape does not close the window. """

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def close_with_project(self):
        """ Close because the project closes: pending edits are saved, but the other windows, which close too,
        are not told, as the notice would reach them after the database is closed. """

        self._notify_on_close = False
        self.close()

    def closeEvent(self, event):
        """ Save pending edits and the layout. """

        try:
            self._save_pending_memo()
            if self._notify_on_close:
                self._emit_changed_tables()
        except (sqlite3.Error, AttributeError) as err:
            logger.debug(f"Memos close: {err}")
        for timer in (self.reload_timer, self.memo_timer):
            timer.stop()  # Nothing may run after the project connection closes
        self._save_layout()
        if getattr(self.app, "project_events", None) is not None:
            try:
                self.app.project_events.project_data_changed.disconnect(self._on_project_data_changed)
            except (TypeError, RuntimeError):
                pass
        super().closeEvent(event)
