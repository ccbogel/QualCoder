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
import sqlite3
from PyQt6 import QtCore, QtGui, QtWidgets
import qtawesome as qta

from.helpers import MarkdownHighlighter, Message
from .select_items import DialogSelectItems  
from .GUI.ui_dialog_link_coded import Ui_Dialog_link_coded


# Direction of a link, stored in coded_links.direction: source to target, both ways, or no direction
LINK_DIRECTIONS = ('forward', 'both', 'none')
LINK_DIRECTION_ICONS = {'forward': 'mdi6.arrow-right', 'both': 'mdi6.arrow-left-right', 'none': 'mdi6.minus'}


def normalized_link_direction(value):
    """ Stored direction as one of LINK_DIRECTIONS. Links made before the direction existed are forward. """

    return value if value in LINK_DIRECTIONS else 'forward'


def link_direction_label(direction):
    """ Translated name of a link direction. """

    labels = {'forward': _("Unidirectional"), 'both': _("Bidirectional"), 'none': _("Undirected")}
    return labels[normalized_link_direction(direction)]


def link_direction_symbol(direction, outgoing=True):
    """ Text symbol of a link direction, seen from the source of the link (outgoing) or from its target. """

    direction = normalized_link_direction(direction)
    if direction == 'both':
        return "\u2194"
    if direction == 'none':
        return "-"
    return "\u2192" if outgoing else "\u2190"


def fill_direction_combobox(combobox, direction='forward'):
    """ Combo box with the three link directions. The stored value is the item data. """

    combobox.clear()
    for value in LINK_DIRECTIONS:
        combobox.addItem(qta.icon(LINK_DIRECTION_ICONS[value]), link_direction_label(value), value)
    combobox.setCurrentIndex(LINK_DIRECTIONS.index(normalized_link_direction(direction)))


def fill_relation_combobox(combobox, reltypes, current=""):
    """ Editable combo box with the existing relations; matching relations are suggested while typing. """

    names = sorted({str(reltype) for reltype in reltypes if reltype}, key=str.lower)
    combobox.clear()
    combobox.addItems(names)
    combobox.setEditText(str(current or ""))
    combobox.lineEdit().setPlaceholderText(_("Type or choose a relation"))
    completer = combobox.completer()
    if completer is None or not completer.property("relation_completer"):  # Reused on refills
        completer = QtWidgets.QCompleter(combobox)
        completer.setProperty("relation_completer", True)
        completer.setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QtWidgets.QCompleter.CompletionMode.PopupCompletion)
        combobox.setCompleter(completer)
    model = completer.model()
    if isinstance(model, QtCore.QStringListModel) and model.parent() is completer:
        model.setStringList(names)
    else:
        completer.setModel(QtCore.QStringListModel(names, completer))


def prepare_link_dialog(ui_link, reltypes, reltype="", direction='forward'):
    """ Link dialog: relation list with suggestions, direction, the strength value shown next to its label,
    OK enabled only when there is a relation name, and the memo formatting buttons. """

    from .memo import setup_markdown_format_buttons  # memo imports this module
    setup_markdown_format_buttons(ui_link.textEdit, ui_link)
    MarkdownHighlighter(ui_link.textEdit, None)
    fill_relation_combobox(ui_link.comboBox_reltype, reltypes, reltype)
    fill_direction_combobox(ui_link.comboBox_direction, direction)

    def show_strength(value):
        ui_link.label_strength_value.setText(f"{value / 10:.1f}")

    ui_link.horizontalSlider.valueChanged.connect(show_strength)
    show_strength(ui_link.horizontalSlider.value())
    ok_button = ui_link.buttonBox.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)

    def enable_ok_button(*_args):
        # A link needs a relation name, unless the dialog is being used to delete the link
        named = ui_link.comboBox_reltype.currentText().strip() != ""
        ok_button.setEnabled(named or ui_link.checkBox.isChecked())

    ui_link.comboBox_reltype.editTextChanged.connect(enable_ok_button)
    ui_link.checkBox.toggled.connect(enable_ok_button)
    enable_ok_button()



def get_linked_segment_keys(app):
    """ Coded segments with at least one link, as a set of (type, id), e.g. ('ctid', 12) or ('imid', 3). """

    keys = set()
    try:
        cur = app.conn.cursor()
        cur.execute("select fromtype, fromid, totype, toid from coded_links")
        for fromtype, fromid, totype, toid in cur.fetchall():
            keys.add((fromtype, fromid))
            keys.add((totype, toid))
    except (sqlite3.Error, AttributeError):  # e.g. no coded_links table yet, or the project was closed
        pass
    return keys


SEGMENT_KINDS = {'ctid': 'text', 'imid': 'image', 'avid': 'av'}
SQL_CHUNK = 500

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


def load_coded_segments(app, wanted):
    """ Coded segments by (type, id), queried in chunks.
    Args:
        app : App class
        wanted : dictionary of segment type to set of ids
    Returns:
        dictionary of (type, id) to segment dictionary
    """

    segments = {}
    cur = app.conn.cursor()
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


def segment_context_data(segment):
    """ Data dictionary expected by the Code in all files context dialogs. """

    data = {'codename': segment['codename'], 'color': segment['color'], 'cid': segment['cid'],
            'fid': segment['fid'], 'file_or_case': "File", 'file_or_casename': segment['file_name'],
            'source_name': segment['file_name'], 'memo': segment['memo'], 'owner': segment['owner'],
            'coder': segment['owner'], 'important': segment['important'], 'mediapath': segment['mediapath'],
            'result_type': segment['kind']}
    if segment['kind'] == 'text':
        data.update({'ctid': segment['id'], 'pos0': segment['pos0'], 'pos1': segment['pos1'],
                     'text': segment['text']})
    elif segment['kind'] == 'image':
        data.update({'imid': segment['id'], 'x1': segment['x1'], 'y1': segment['y1'],
                     'width': segment['width'], 'height': segment['height'], 'pdf_page': segment['pdf_page']})
    else:
        data.update({'avid': segment['id'], 'pos0': segment['pos0'], 'pos1': segment['pos1']})
    return data


def get_links_of_segments(app, segment_keys):
    """ Links of coded segments, each with the coded segment at its other end.
    Args:
        app : App class
        segment_keys : (type, id) of the coded segments, e.g. ('ctid', 12)
    Returns:
        Dictionary of (type, id) to its list of links, outgoing links first. Segments without links are left out.
        Each link is a dictionary of key (fromtype, fromid, totype, toid), outgoing, reltype, relstrength, memo,
        direction and other, the segment dictionary of the other end, or None when that segment was deleted.
    """

    segment_keys = set(segment_keys)
    try:
        cur = app.conn.cursor()
        cur.execute("select fromtype, fromid, totype, toid, ifnull(reltype,''), relstrength, ifnull(memo,''), "
                    "direction from coded_links")
        rows = [row for row in cur.fetchall()
                if (row[0], row[1]) in segment_keys or (row[2], row[3]) in segment_keys]
    except (sqlite3.Error, AttributeError):  # e.g. no coded_links table yet, or the project was closed
        return {}
    wanted = {segment_type: set() for segment_type in SEGMENT_KINDS}
    for row in rows:
        for segment_type, segment_id in ((row[0], row[1]), (row[2], row[3])):
            if segment_type in wanted and segment_id is not None:
                wanted[segment_type].add(segment_id)
    segments = load_coded_segments(app, wanted)
    links_by_segment = {}
    for row in rows:
        try:
            strength = float(row[5] or 0)
        except (TypeError, ValueError):
            strength = 0.0
        ends = ((row[0], row[1]), (row[2], row[3]))
        for own_key, other_key, outgoing in ((ends[0], ends[1], True), (ends[1], ends[0], False)):
            if own_key in segment_keys:
                links_by_segment.setdefault(own_key, []).append(
                    {'key': tuple(row[:4]), 'outgoing': outgoing, 'reltype': str(row[4]), 'relstrength': strength,
                     'memo': str(row[6]), 'direction': normalized_link_direction(row[7]),
                     'other': segments.get(other_key)})
    for links in links_by_segment.values():
        links.sort(key=lambda link: (not link['outgoing'], link['reltype'].lower(),
                                     (link['other'] or {}).get('codename', '').lower()))
    return links_by_segment


SEGMENT_TABLES = {'ctid': ('code_text', 'ctid'), 'imid': ('code_image', 'imid'), 'avid': ('code_av', 'avid')}
LINK_COLUMNS = "fromtype, fromid, totype, toid, reltype, relstrength, memo, date, owner, direction"


def _segment_creation_stamp(cur, segment_type, segment_id):
    """ (date, owner) of a coded segment, or None if it does not exist. These never change after creation. """

    table, id_column = SEGMENT_TABLES.get(segment_type, (None, None))
    if table is None:
        return None
    cur.execute(f"select date, owner from {table} where {id_column}=?", [segment_id])
    return cur.fetchone()


def delete_segment_links(app, segment_type, segment_ids):
    """ Delete the links of coded segments that are being removed, e.g. unmarked. Does not commit.
    Without this a later coding that gets the same id would inherit the links.
    Args:
        segment_type : 'ctid', 'imid' or 'avid'
        segment_ids : ids of the removed segments
    Returns:
        The deleted links, for restore_segment_links if the removal is undone.
        Each is the link row plus the creation stamps of its two segments.
    """

    links = []
    try:
        cur = app.conn.cursor()
        for segment_id in segment_ids:
            ends = [segment_type, segment_id, segment_type, segment_id]
            cur.execute(f"select {LINK_COLUMNS} from coded_links "
                        "where (fromtype=? and fromid=?) or (totype=? and toid=?)", ends)
            for row in cur.fetchall():
                links.append(tuple(row) + (_segment_creation_stamp(cur, row[0], row[1]),
                                           _segment_creation_stamp(cur, row[2], row[3])))
            cur.execute("delete from coded_links where (fromtype=? and fromid=?) or (totype=? and toid=?)", ends)
    except (sqlite3.Error, AttributeError):  # e.g. no coded_links table yet
        pass
    return links


def linked_ids_without_segment(app, segment_type):
    """ Ids of this type used in links whose coded segment does not exist. """

    table, id_column = SEGMENT_TABLES[segment_type]
    ids = set()
    try:
        cur = app.conn.cursor()
        for side in ("from", "to"):
            cur.execute(f"select {side}id from coded_links where {side}type=? "
                        f"and {side}id not in (select {id_column} from {table})", [segment_type])
            ids.update(row[0] for row in cur.fetchall())
    except (sqlite3.Error, AttributeError):
        pass
    return ids


def delete_links_of_removed_segments(app, segment_type, already_without_segment):
    """ After removing several codings at once: delete the links of the segments that have just gone.
    Does not commit.
    Args:
        segment_type : 'ctid', 'imid' or 'avid'
        already_without_segment : result of linked_ids_without_segment taken before the removal
    Returns:
        The deleted links, as delete_segment_links.
    """

    removed_ids = linked_ids_without_segment(app, segment_type) - set(already_without_segment)
    return delete_segment_links(app, segment_type, removed_ids)


def delete_orphan_segment_links(cur):
    """ Delete the links that have lost a coded segment, so a later coding that gets the same id does not
    inherit them. Call it after deleting codings, in the same transaction. Does not commit.
    Args:
        cur : cursor of the connection that deleted the codings
    Returns:
        The deleted links, as delete_segment_links.
    """

    without_segment = " or ".join(
        f"({side}type='{segment_type}' and not exists (select 1 from {table} where {id_column}={side}id))"
        for segment_type, (table, id_column) in SEGMENT_TABLES.items() for side in ("from", "to"))
    try:
        cur.execute(f"select {LINK_COLUMNS} from coded_links where {without_segment}")
    except sqlite3.OperationalError:  # No coded_links table yet
        return []
    links = [tuple(row) + (_segment_creation_stamp(cur, row[0], row[1]), _segment_creation_stamp(cur, row[2], row[3]))
             for row in cur.fetchall()]
    if links:
        cur.execute(f"delete from coded_links where {without_segment}")
    return links


def cancel_link_started_on_deleted_segment(app):
    """ Forget a started link whose coded segment was deleted, so it does not end on a later coding
    that gets the same id. """

    start = app.link_coded
    if start['fromtype'] is not None and \
            _segment_creation_stamp(app.conn.cursor(), start['fromtype'], start['fromid']) is None:
        start['fromtype'] = start['fromid'] = None


def restore_segment_links(app, links, new_ids):
    """ Put back links deleted by delete_segment_links, after their segments were restored. Does not commit.
    Args:
        links : links returned by delete_segment_links
        new_ids : {(type, old id): new id} of the restored segments
    Returns:
        Number of links restored. A link whose other segment has gone, or had its id reused, is left out.
    The links to the restored segments written in memos and journals ({imquote:...}) work again.
    """

    def current_id(cur, segment_type, old_id, stamp):
        """ Id the segment has now, or None if it is no longer there. """
        if (segment_type, old_id) in new_ids:
            return new_ids[(segment_type, old_id)]
        if stamp is None or _segment_creation_stamp(cur, segment_type, old_id) != stamp:
            return None
        return old_id

    restored = 0
    try:
        cur = app.conn.cursor()
        for fromtype, fromid, totype, toid, reltype, relstrength, memo, date, owner, direction, from_stamp, \
                to_stamp in links:
            fromid = current_id(cur, fromtype, fromid, from_stamp)
            toid = current_id(cur, totype, toid, to_stamp)
            if fromid is None or toid is None:
                continue
            cur.execute(f"insert or ignore into coded_links ({LINK_COLUMNS}) values (?,?,?,?,?,?,?,?,?,?)",
                        [fromtype, fromid, totype, toid, reltype, relstrength, memo, date, owner, direction])
            restored += cur.rowcount
        from .memo import restore_links_of_restored_segments  # memo imports this module
        restore_links_of_restored_segments(app, new_ids)
    except (sqlite3.Error, AttributeError):
        pass
    return restored


def save_segment_link(app, fromtype, fromid, totype, toid, description=""):
    """ Ask for relation, direction, strength and memo, then store one link. Returns True when saved. """

    if (fromtype, fromid) == (totype, toid):
        return False
    cur = app.conn.cursor()
    cur.execute("select 1 from coded_links where fromtype=? and fromid=? and totype=? and toid=?",
                [fromtype, fromid, totype, toid])
    if cur.fetchone() is not None:
        Message(app, _("Link warning"), _("Link already exists."), "warning").exec()
        SelectLinkedCodedSegment(app, {"fromtype": fromtype, "fromid": fromid, "totype": totype, "toid": toid})
        return False
    cur.execute("select distinct reltype from coded_links order by reltype")
    reltypes = [row[0] for row in cur.fetchall()]
    dialog = QtWidgets.QDialog()
    ui_link = Ui_Dialog_link_coded()
    ui_link.setupUi(dialog)
    if description:
        dialog.setWindowTitle(dialog.windowTitle() + ": " + description)
    prepare_link_dialog(ui_link, reltypes)
    ui_link.checkBox.hide()
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return False
    reltype = ui_link.comboBox_reltype.currentText().strip()
    if reltype == "":
        Message(app, _("Relationship error"), _("Define the relationship using a word or phrase.")).exec()
        return False
    now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    try:
        cur.execute("insert into coded_links (fromtype, fromid, totype, toid, reltype, relstrength, memo, date, owner, "
                    "direction) values (?,?,?,?,?,?,?,?,?,?)",
                    [fromtype, fromid, totype, toid, reltype, ui_link.horizontalSlider.value() / 10,
                     ui_link.textEdit.toPlainText(), now_date, app.settings['codername'],
                     ui_link.comboBox_direction.currentData()])
        app.conn.commit()
    except sqlite3.IntegrityError:
        Message(app, _("Link exists"), _("Link already exists.")).exec()
        return False
    except sqlite3.Error as err:  # e.g. a read-only or locked project
        app.conn.rollback()
        Message(app, _("Segment links"), str(err), "warning").exec()
        return False
    app.project_events.emit_table_changes(["coded_links"])
    return True


class SegmentLinkDrag(QtCore.QObject):
    """ Drag from one coded segment to another in a coding margin to link them.
    A press released without dragging is a click and is handed back to the margin. """

    EDGE = 28  # Autoscroll zone at the top and bottom of the margin

    def __init__(self, margin, app, scroll_bar, segment_at, segment_top=None):
        """ Args:
            margin : the coding margin widget
            app : App class
            scroll_bar : vertical scroll bar of the text or PDF view, for autoscroll
            segment_at : function returning the coded segment dictionary under a margin point
            segment_top : function returning the y of the top of a segment's stripe in the margin,
                or None when the segment is out of view. Keeps the line start on its segment.
        """

        super().__init__(margin)
        self.margin = margin
        self.app = app
        self.scroll_bar = scroll_bar
        self.segment_at = segment_at
        self.segment_top = segment_top
        self.source = None
        self.start = QtCore.QPoint()
        self.start_scroll = 0
        self.start_below_segment_top = None  # Pressed y minus the top of the pressed segment
        self.pos = QtCore.QPoint()
        self.dragging = False
        self.mouse_buttons = QtWidgets.QApplication.mouseButtons  # Replaceable in tests
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._autoscroll)

    @staticmethod
    def segment_key(segment):
        """ ('ctid', id) for coded text, ('imid', id) for a coded area, or None. """

        if segment is None:
            return None
        if segment.get('ctid') is not None:
            return 'ctid', segment['ctid']
        if segment.get('imid') is not None:
            return 'imid', segment['imid']
        return None

    def press(self, pos):
        """ Left press: remember the segment under the pointer and return it, or None. """

        self.source = self.segment_at(pos)
        self.start = QtCore.QPoint(pos)
        self.start_scroll = self.scroll_bar.value()
        top = self._source_top()
        self.start_below_segment_top = None if top is None else pos.y() - top
        self.pos = QtCore.QPoint(pos)
        self.dragging = False
        return self.source

    def move(self, pos):
        """ Pointer moved with the button down. Returns True while a press or a drag is in progress. """

        if self.source is None:
            return False
        self.pos = QtCore.QPoint(pos)
        if not self.dragging:
            if (self.pos - self.start).manhattanLength() < QtWidgets.QApplication.startDragDistance():
                return True
            self.dragging = True
            self.margin.setCursor(QtCore.Qt.CursorShape.DragLinkCursor)
            self.timer.start()
        self._show_target()
        self.margin.update()
        return True

    def release(self, pos):
        """ Left release: links when dropped on another segment. Returns the pressed segment for a plain click. """

        source, dragging = self.source, self.dragging
        self.cancel()
        if source is None or not dragging:
            return source
        target = self.segment_at(pos)
        source_key, target_key = self.segment_key(source), self.segment_key(target)
        if source_key is not None and target_key is not None and source_key != target_key:
            save_segment_link(self.app, *source_key, *target_key,
                              description=f"{source.get('name', '')} \u2192 {target.get('name', '')}")
        return None

    def cancel(self):
        self.source = None
        self.dragging = False
        self.timer.stop()
        QtWidgets.QToolTip.hideText()
        self.margin.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
        self.margin.update()

    def _show_target(self):
        """ Tooltip naming both codes over a valid target, a hint elsewhere. """

        target = self.segment_at(self.pos)
        if target is not None and self.segment_key(target) != self.segment_key(self.source):
            text = f"{self.source.get('name', '')}  \u2192  {target.get('name', '')}"
        else:
            text = _("Drop on another coded segment to link them")
        QtWidgets.QToolTip.showText(self.margin.mapToGlobal(self.pos), text, self.margin)

    def _autoscroll(self):
        """ Scroll the view while the pointer is near the top or bottom edge. """

        if not self.mouse_buttons() & QtCore.Qt.MouseButton.LeftButton:  # Release lost, e.g. the window lost focus
            self.cancel()
            return
        y = self.pos.y()
        height = self.margin.height()
        if y < self.EDGE:
            step = -max(4, (self.EDGE - y) // 2)
        elif y > height - self.EDGE:
            step = max(4, (y - height + self.EDGE) // 2)
        else:
            return
        self.scroll_bar.setValue(self.scroll_bar.value() + step)
        self._show_target()
        self.margin.update()

    def _source_top(self):
        """ Current y of the top of the pressed segment in the margin, or None. """

        if self.segment_top is None or self.source is None:
            return None
        try:
            return self.segment_top(self.source)
        except (AttributeError, KeyError, TypeError, ValueError, RuntimeError):
            return None

    def _start_point(self):
        """ Pressed point, kept on its segment when the view scrolls during the drag.
        When the segment has left the view the point is outside the margin, so the line is cut at that edge. """

        if self.start_below_segment_top is None:  # No segment positions: follow the scroll bar
            return QtCore.QPoint(self.start.x(), self.start.y() - (self.scroll_bar.value() - self.start_scroll))
        top = self._source_top()
        if top is not None:
            return QtCore.QPoint(self.start.x(), top + self.start_below_segment_top)
        if self.scroll_bar.value() >= self.start_scroll:
            return QtCore.QPoint(self.start.x(), -40)
        return QtCore.QPoint(self.start.x(), self.margin.height() + 40)

    def paint(self, painter):
        """ Dashed line from the pressed segment, marked with a ring, to an arrowhead at the pointer. """

        if not self.dragging or self.source is None:
            return
        start = QtCore.QPointF(self._start_point())
        end = QtCore.QPointF(self.pos)
        color = self.margin.palette().color(QtGui.QPalette.ColorRole.Highlight)  # Readable on any code color
        painter.save()
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(QtGui.QPen(color, 2, QtCore.Qt.PenStyle.DashLine))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawLine(start, end)
        painter.setPen(QtGui.QPen(color, 2))
        painter.setBrush(self.margin.palette().color(QtGui.QPalette.ColorRole.Base))
        painter.drawEllipse(start, 5, 5)
        painter.setBrush(color)
        line = QtCore.QLineF(start, end)
        if line.length() < 14:
            painter.drawEllipse(end, 4, 4)
        else:
            along = QtCore.QPointF(line.dx() / line.length(), line.dy() / line.length())
            across = QtCore.QPointF(-along.y(), along.x())
            base = end - along * 12
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawPolygon(QtGui.QPolygonF([end, base + across * 6, base - across * 6]))
        painter.restore()


def link_summary_html(app, item, reltype=None, relstrength=None, memo=None, direction=None):
    """ Rich text table of a link: both segments with their code color, relation, direction, strength and memo.
    New values are shown after the old ones, only when they changed. """

    cur = app.conn.cursor()
    cur.execute("select name, color from code_name")
    colors = dict(cur.fetchall())

    def segment(detail, codename, file_name):
        excerpt = " ".join(str(detail or "").split())
        if len(excerpt) > 150:
            excerpt = excerpt[:150] + "..."
        color = html.escape(str(colors.get(codename) or "#AAAAAA"), quote=True)
        return (f'<span style="color:{color};">&#9632;</span> {html.escape(str(codename))} '
                f'<span style="color:#808080;">({html.escape(str(file_name))})</span><br><i>{html.escape(excerpt)}</i>')

    def value(old, new, empty_text):
        old = str(old)  # Old projects may hold numbers here
        old_text = html.escape(old) if old else f"<i>{html.escape(empty_text)}</i>"
        if new is None or new == old:
            return old_text
        new_text = html.escape(new) if new else f"<i>{html.escape(empty_text)}</i>"
        return f'<span style="color:#808080;"><s>{old_text}</s></span> &#8594; <b>{new_text}</b>'

    old_strength = f"{float(item['relstrength'] or 0):.1f}"
    new_strength = None if relstrength is None else f"{relstrength:.1f}"
    rows = [(_("Source"), segment(item['from_detail'], item['from_codename'], item['from_file'])),
            (_("Relation"), value(item['reltype'] or "", reltype, _("(no relation)"))),
            (_("Direction"), value(link_direction_label(item.get('direction')),
                                   None if direction is None else link_direction_label(direction), "")),
            (_("Strength"), value(old_strength, new_strength, "0.0")),
            (_("Target"), segment(item['to_detail'], item['to_codename'], item['to_file']))]
    if (item['memo'] or "") or memo:
        rows.append((_("Memo"), value(item['memo'] or "", memo, _("No memo")).replace("\n", "<br>")))
    cells = "".join(f'<tr><td valign="top"><b>{html.escape(label)}</b></td><td>{content}</td></tr>'
                    for label, content in rows)
    return f'<table cellspacing="2" cellpadding="3">{cells}</table>'


def show_link_summary(app, title, summary):
    """ Message box with the rich text link summary. """

    message = Message(app, title, summary)
    message.setTextFormat(QtCore.Qt.TextFormat.RichText)  # The message box wraps it to fit the screen
    message.exec()


class SelectLinkedCodedSegment():
    """ FInd and edit or delete selected Linked coded Segment. """

    sql = '-- Linked text to text coded items.\n\
    SELECT coded_links.fromtype,coded_links.fromid, coded_links.totype,coded_links.toid, fromsource.name, fromtext.seltext, fromcodename.name, reltype, relstrength, \n\
    tosource.name, totext.seltext, tocodename.name, coded_links.memo FROM \n\
    coded_links join code_text as fromtext on fromid=fromtext.ctid \n\
    join code_text as totext on toid=totext.ctid \n\
    join code_name as fromcodename on fromcodename.cid=fromtext.cid \n\
    join source as fromsource on fromtext.fid=fromsource.id \n\
    join code_name as tocodename on tocodename.cid=totext.cid \n\
    join source as tosource on totext.fid=tosource.id \n\
    where coded_links.fromtype = \'ctid\' and coded_links.totype = \'ctid\' \n\
    union \n\
    -- Linked image to text coded items. \n\
    SELECT coded_links.fromtype,coded_links.fromid, coded_links.totype,coded_links.toid, fromsource.name, \
        printf(\'x%.0f y%.0f w%.0f h%.0f\', fromimage.x1, fromimage.y1, fromimage.width, fromimage.height), fromcodename.name, reltype, relstrength, \n\
    tosource.name, totext.seltext, tocodename.name, coded_links.memo FROM \n\
    coded_links join code_image as fromimage on fromid=fromimage.imid \n\
    join code_text as totext on toid=totext.ctid \n\
    join code_name as fromcodename on fromcodename.cid=fromimage.cid \n\
    join source as fromsource on fromimage.id=fromsource.id \n\
    join code_name as tocodename on tocodename.cid=totext.cid \n\
    join source as tosource on totext.fid=tosource.id \n\
    where coded_links.fromtype = \'imid\' and coded_links.totype = \'ctid\' \n\
    union \n\
    -- Linked text to image coded items. \n\
    SELECT coded_links.fromtype,coded_links.fromid, coded_links.totype,coded_links.toid, fromsource.name, fromtext.seltext, fromcodename.name, reltype, relstrength,   \n\
    tosource.name, printf(\'x%.0f y%.0f w%.0f h%.0f\', toimage.x1, toimage.y1, toimage.width, toimage.height), tocodename.name, coded_links.memo FROM \n\
    coded_links join code_text as fromtext on fromid=fromtext.ctid \n\
    join code_image as toimage on toid=toimage.imid \n\
    join code_name as fromcodename on fromcodename.cid=fromtext.cid \n\
    join source as fromsource on fromtext.fid=fromsource.id \n\
    join code_name as tocodename on tocodename.cid=toimage.cid \n\
    join source as tosource on toimage.id=tosource.id \n\
    where coded_links.fromtype = \'ctid\' and coded_links.totype = \'imid\' \n\
    union \n\
    -- Linked image to image coded items. \n\
    SELECT coded_links.fromtype,coded_links.fromid, coded_links.totype,coded_links.toid, fromsource.name, printf(\'x%.0f y%.0f w%.0f h%.0f\', fromimage.x1, fromimage.y1, fromimage.width, fromimage.height) as "from_detail", \
        fromcodename.name, reltype, relstrength, \n\
    tosource.name,printf(\'x%.0f y%.0f w%.0f h%.0f\', toimage.x1, toimage.y1, toimage.width, toimage.height), tocodename.name, coded_links.memo FROM \n\
    coded_links join code_image as fromimage on fromid=fromimage.imid \n\
    join code_image as toimage on toid=toimage.imid \n\
    join code_name as fromcodename on fromcodename.cid=fromimage.cid \n\
    join source as fromsource on fromimage.id=fromsource.id \n\
    join code_name as tocodename on tocodename.cid=toimage.cid \n\
    join source as tosource on toimage.id=tosource.id \n\
    where coded_links.fromtype = \'imid\' and coded_links.totype = \'imid\' \n\
    order by fromcodename.name, tocodename.name'

    def __init__(self, app, prepped_item=None):
        """ 
        Args:
            app : class containing app details such as database connection
            prepared_item : None or a disctionary of a linked item
        """

        self.app = app
        cur = self.app.conn.cursor()
        cur.execute(self.sql)
        result = cur.fetchall()
        linked_coded = []
        linked_item = None
        keys = 'fromtype','fromid', 'totype','toid', 'from_file', 'from_detail', 'from_codename', 'reltype', 'relstrength', 'to_file', 'to_detail', 'to_codename', 'memo'
        for row in result:
            item = dict(zip(keys, row))
            item['name'] = f"≡ {str(item['from_detail'] or '')[:300]}\n▆ {item['from_codename']} ❒ {item['from_file']}\n→→→\n≡ {str(item['to_detail'] or '')[:300]}\n▆ {item['to_codename']}  ❒ {item['to_file']}\n⚑ {item['memo'] or ''}\n"
            linked_coded.append(item)
            if prepped_item and prepped_item['fromtype'] == item['fromtype'] and prepped_item['fromid'] == item['fromid'] and prepped_item['totype'] == item['totype'] and prepped_item['toid'] == item['toid']:
                linked_item = item
                break
        
        if linked_item is None and prepped_item is not None:
            return  # The given link is not in the list, e.g. an A/V link
        if linked_item is None:
            ui = DialogSelectItems(self.app, linked_coded, _("Select linked item"), "single")
            ui.setMinimumSize(700, 600)
            ok = ui.exec()
            if not ok:
                return
            linked_item = ui.get_selected()
            if not linked_item:
                return            
        
        cur = self.app.conn.cursor()
        link_key = [linked_item['fromtype'], linked_item['fromid'], linked_item['totype'], linked_item['toid']]
        cur.execute("select direction from coded_links where fromtype=? and fromid=? and totype=? and toid=?", link_key)
        stored = cur.fetchone()
        linked_item['direction'] = normalized_link_direction(stored[0] if stored else None)
        # Existing relations for the drop-down list
        cur.execute("select distinct reltype from coded_links order by reltype")
        reltypes = [row[0] for row in cur.fetchall()]
        dialog = QtWidgets.QDialog()
        ui_link = Ui_Dialog_link_coded()
        ui_link.setupUi(dialog)
        ui_link.label.setToolTip(linked_item['name'])
        ui_link.label_3.setToolTip(linked_item['name'])
        prepare_link_dialog(ui_link, reltypes, linked_item['reltype'], linked_item['direction'])
        ui_link.horizontalSlider.setValue(round(float(linked_item['relstrength'] or 0) * 10))
        ui_link.textEdit.setPlainText(linked_item['memo'] or "")
        # Fill widgets
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        # Get data
        reltype = ui_link.comboBox_reltype.currentText().strip()
        relstrength = ui_link.horizontalSlider.value() / 10
        memo = ui_link.textEdit.toPlainText()
        direction = ui_link.comboBox_direction.currentData()
        if ui_link.checkBox.isChecked():
            cur.execute("delete from coded_links where fromtype=? and fromid=? and totype=? and toid=?", 
                        [linked_item['fromtype'],linked_item['fromid'],linked_item['totype'],linked_item['toid']])
            self.app.conn.commit()
            self.app.project_events.emit_table_changes(["coded_links"])
            show_link_summary(self.app, _("Link deleted"), link_summary_html(self.app, linked_item))
            return
        if reltype == "":
            Message(self.app, _("Relationship error"), _("Define the relationship using a word or phrase.")).exec()
            return
        if reltype == linked_item['reltype'] and relstrength == float(linked_item['relstrength'] or 0) \
                and memo == (linked_item['memo'] or "") and direction == linked_item['direction']:
            return  # Nothing changed
        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("update coded_links set reltype=?,relstrength=?,memo=?,date=?,direction=? "
                    "where fromtype=? and fromid=? and totype=? and toid=?",
                    [reltype, relstrength, memo, now_date, direction] + link_key)
        self.app.conn.commit()
        self.app.project_events.emit_table_changes(["coded_links"])
        show_link_summary(self.app, _("Link updated"),
                          link_summary_html(self.app, linked_item, reltype, relstrength, memo, direction))