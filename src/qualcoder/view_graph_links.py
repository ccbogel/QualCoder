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

Links of the project shown in the graph: links between coded segments (Segment links) and links between
memos (Manage memos). They come in as lines of the graph, so a label changed in the graph never changes
the stored link, and each kind of link can be hidden and shown again.
"""

import itertools
import logging
import sqlite3

from PyQt6 import QtCore

from .helpers import Message, msecs_to_hours_mins_secs
from .manage_memos import describe_memos, get_linked_memo_keys, memo_key, memo_link_graph, memo_type_label
from .select_items import DialogSelectItems
from .select_linked_coded import (SEGMENT_KINDS, SEGMENT_TABLES, get_linked_segment_keys, get_links_of_segments,
                                  link_direction_symbol, load_coded_segments)

logger = logging.getLogger(__name__)

# Graph item classes are imported inside the functions that use them, because view_graph imports this module.

# --- links between coded segments and between memos 2026-12-25 ---
LINK_KINDS = ("segment", "memo")
# memo owner type in the memo links: source type of the memo nodes of the graph
MEMO_NODE_TYPES = {'project': 'project', 'file': 'file', 'case': 'case', 'code': 'code', 'category': 'category',
                   'attribute': 'attribute', 'coded_text': 'code_text', 'coded_image': 'code_image',
                   'coded_av': 'code_av', 'annotation': 'annotation', 'segment_link': 'segment_link'}
MEMO_KEY_TYPES = {node_type: memo_type for memo_type, node_type in MEMO_NODE_TYPES.items()}
SEGMENT_ID_ATTRIBUTES = {"FreeTextGraphicsItem": "ctid", "PixmapGraphicsItem": "imid", "AVGraphicsItem": "avid"}
SEGMENT_MEMO_TYPES = {'ctid': 'code_text', 'imid': 'code_image', 'avid': 'code_av'}
LINE_CLASS_NAMES = ("LinkGraphicsItem", "FreeLineGraphicsItem")
NODE_CLASS_NAMES = ("TextGraphicsItem", "FreeTextGraphicsItem", "CaseTextGraphicsItem", "FileTextGraphicsItem",
                    "PixmapGraphicsItem", "AVGraphicsItem", "MemoGraphicsItem")
ATTRIBUTE_ID_PREFIX = "name:"  # keeps attribute names that look like numbers as text in gr_memo_item
LINK_COLUMN_GAP = 160  # between a node and the nodes linked to it, room for the relation label
SEGMENT_ROW_GAP = 45  # between linked segments, room for the labels of their lines
MEMO_ROW_GAP = 20
MEMO_COLUMN_GAP = 50  # between a memo moved to the right and the nodes it was covering
PARALLEL_LINE_GAP = 18
PARALLEL_LABEL_GAP = 12
CAPTION_CHARS = 60
TOOLTIP_CHARS = 400


def segment_key(node):
    """ (type, id) of the coded segment shown by a node, as stored in coded_links, or None. """

    attribute = SEGMENT_ID_ATTRIBUTES.get(type(node).__name__)
    if attribute is None:
        return None
    segment_id = getattr(node, attribute, None)
    if segment_id is None or segment_id <= 0:
        return None
    return attribute, segment_id


def memo_node_key(node):
    """ Key of the memo shown by a memo node, as used by the memo links, or None. """

    try:
        return memo_key(MEMO_KEY_TYPES.get(node.memo_source_type), node.memo_source_id)
    except (TypeError, ValueError):
        return None


def memo_has_links(app, source_type, source_id):
    """ True when the memo of this item is linked to other memos. """

    try:
        return bool(get_linked_memo_keys(app, memo_key(MEMO_KEY_TYPES.get(source_type), source_id)))
    except (TypeError, ValueError, sqlite3.Error):
        return False


def memo_owner_captions(app, memo_nodes):
    """ {memo node: whose memo it shows, e.g. "Code: Trust"}, read together. Empty when the item no longer
    exists. """

    keys = {node: memo_node_key(node) for node in memo_nodes}
    try:
        described = describe_memos(app, {key for key in keys.values() if key is not None})
    except sqlite3.Error as err:
        logger.debug(f"Memo owners: {err}")
        described = {}
    captions = {}
    for node, key in keys.items():
        row = described.get(key)
        captions[node] = f"{memo_type_label(key[0])}: {row['name']}" if row is not None else ""
    return captions


def memo_owner_caption(app, node):
    """ Whose memo a memo node shows. """

    return memo_owner_captions(app, [node])[node]


def memo_owner_key(node):
    """ (source type, id) of the memo that belongs to the item shown by a node, or None. Project, attribute,
    annotation and link memos have no node of their own. """

    name = type(node).__name__
    if name == "TextGraphicsItem":
        if node.code_or_cat.get('cid') is not None:
            return 'code', node.code_or_cat['cid']
        return 'category', node.code_or_cat.get('catid')
    if name == "CaseTextGraphicsItem":
        return 'case', node.case_id
    if name == "FileTextGraphicsItem":
        return 'file', node.file_id
    key = segment_key(node)
    return (SEGMENT_MEMO_TYPES[key[0]], key[1]) if key is not None else None


def is_memo_owner_node(node, source_type, source_id):
    """ True when the node is the item a memo belongs to. """

    return memo_owner_key(node) == (source_type, source_id)


def memo_nodes_joined_to_their_item(scene):
    """ Memo nodes that a line joins to the node of the item they belong to. """

    joined = set()
    for line in scene.items():
        if type(line).__name__ != "FreeLineGraphicsItem":
            continue
        for memo, other in ((line.from_widget, line.to_widget), (line.to_widget, line.from_widget)):
            if type(memo).__name__ == "MemoGraphicsItem" \
                    and is_memo_owner_node(other, memo.memo_source_type, memo.memo_source_id):
                joined.add(memo)
    return joined


def memo_headings(scene, app):
    """ {memo node: heading above its text}. A memo joined to its item needs none; one apart from its item
    says whose memo it is. """

    joined = memo_nodes_joined_to_their_item(scene)
    apart = [item for item in scene.items() if type(item).__name__ == "MemoGraphicsItem" and item not in joined]
    headings = memo_owner_captions(app, apart)
    headings.update((node, "") for node in joined)
    return headings


def stored_memo_source_id(source_type, source_id):
    """ Memo source id as saved in gr_memo_item. """

    return f"{ATTRIBUTE_ID_PREFIX}{source_id}" if source_type == 'attribute' else source_id


def loaded_memo_source_id(source_type, stored_id):
    """ Memo source id read from gr_memo_item. """

    if source_type == 'attribute' and str(stored_id).startswith(ATTRIBUTE_ID_PREFIX):
        return str(stored_id)[len(ATTRIBUTE_ID_PREFIX):]
    return stored_id


def linked_pairs(app, kind):
    """ Pairs of coded segments, or of memos, linked in the project. """

    try:
        if kind == "memo":
            return {frozenset((key, other)) for key, linked in memo_link_graph(app).items() for other in linked}
        cur = app.conn.cursor()
        cur.execute("select fromtype, fromid, totype, toid from coded_links")
        return {frozenset((row[:2], row[2:])) for row in cur.fetchall()}
    except sqlite3.Error as err:  # e.g. an older project without these links
        logger.debug(f"Linked pairs: {err}")
        return set()


def mark_project_links(scene):
    """ Mark the lines that show a link of the project, whose two segments or two memos are linked in it.
    Other lines between two segments or two memos are relations of the graph only. """

    unmarked = {kind: [] for kind in LINK_KINDS}
    for item in scene.items():
        if type(item).__name__ != "FreeLineGraphicsItem" or item.project_link is not None:
            continue
        ends = (item.from_widget, item.to_widget)
        if all(type(end).__name__ == "MemoGraphicsItem" for end in ends):
            unmarked["memo"].append((item, frozenset(memo_node_key(end) for end in ends)))
        elif all(segment_key(end) is not None for end in ends):
            unmarked["segment"].append((item, frozenset(segment_key(end) for end in ends)))
    for kind, lines in unmarked.items():
        pairs = linked_pairs(lines[0][0].from_widget.app, kind) if lines else ()
        for line, pair in lines:
            if pair in pairs:
                line.project_link = kind


def link_kind(line):
    """ "segment" or "memo" for a line that shows a link of the project between segments or memos, else None. """

    return getattr(line, 'project_link', None)


def link_lines(scene, kind):
    """ Lines of a kind of link in the scene, shown or hidden. """

    mark_project_links(scene)
    return [item for item in scene.items() if link_kind(item) == kind]


def hidden_link_kinds(scene):
    """ Kinds of link hidden in the graph of this scene. A scene outside the graph dialog, as the preview
    of the graph picker, has none. """

    kinds = getattr(getattr(scene, 'parent', None), 'hidden_link_kinds', None)
    return kinds if isinstance(kinds, set) else set()


def drop_outdated_hidden_kinds(scene):
    """ A kind of link stops being hidden when no line of it is left, or when a line of it was drawn
    after hiding, so a new link is never lost from view. """

    kinds = hidden_link_kinds(scene)
    for kind in list(kinds):
        lines = link_lines(scene, kind)
        if not lines or any(line.isVisible() for line in lines):
            kinds.discard(kind)


def line_may_show(line, hidden_kinds):
    """ A line shows when both its nodes are visible, and neither it nor its kind of link is hidden. """

    if getattr(line, 'hidden_by_user', False):
        return False
    if not line.from_widget.isVisible() or not line.to_widget.isVisible():
        return False
    return not hidden_kinds or link_kind(line) not in hidden_kinds


def _lines_of_node(scene, node):
    return [item for item in scene.items() if type(item).__name__ in LINE_CLASS_NAMES
            and node in (item.from_widget, item.to_widget)]


def lines_by_node(scene):
    """ {node: [lines that end at it]} for every line of the scene. """

    found = {}
    for item in scene.items():
        if type(item).__name__ in LINE_CLASS_NAMES:
            found.setdefault(item.from_widget, []).append(item)
            found.setdefault(item.to_widget, []).append(item)
    return found


def hide_link_kind(scene, kind):
    """ Hide the lines of a kind of link, and the nodes left without any visible line. """

    ends = []
    for line in link_lines(scene, kind):
        if line.isVisible():
            ends.extend((line.from_widget, line.to_widget))
        line.hide()
    lines = lines_by_node(scene) if ends else {}
    for node in dict.fromkeys(ends):
        if node.isVisible() and not any(line.isVisible() for line in lines.get(node, ())):
            node.hidden_with_links = kind
            node.hide()


def show_nodes_hidden_with_links(scene, hidden_kinds):
    """ Show the nodes hidden with a kind of link once that kind is shown again,
    or once another visible line reaches them. """

    hidden = [node for node in scene.items() if getattr(node, 'hidden_with_links', None) is not None]
    if not hidden:
        return
    lines = lines_by_node(scene)
    for node in hidden:
        if node.hidden_with_links in hidden_kinds and not any(
                link_kind(line) not in hidden_kinds
                and (line.to_widget if line.from_widget is node else line.from_widget).isVisible()
                for line in lines.get(node, ())):
            continue
        node.hidden_with_links = None
        node.show()


def saved_hidden_link_kinds(conn, grid):
    """ Kinds of link hidden in a saved graph. """

    from .view_graph import table_has_columns

    if not table_has_columns(conn, "graph", ("hidden_link_kinds",)):
        return set()
    cur = conn.cursor()
    cur.execute("select ifnull(hidden_link_kinds,'') from graph where grid=?", [grid])
    row = cur.fetchone()
    if row is None:
        return set()
    return {kind for kind in str(row[0]).split(",") if kind in LINK_KINDS}


def shifted_line_ends(p1, p2, shift):
    """ Both ends of a line moved sideways, to the left of its direction for a positive shift. """

    if not shift:
        return p1, p2
    length = QtCore.QLineF(p1, p2).length()
    if length == 0:
        return p1, p2
    offset = QtCore.QPointF(-(p2.y() - p1.y()) / length * shift, (p2.x() - p1.x()) / length * shift)
    return p1 + offset, p2 + offset


def label_line_ends(p1, p2, shift):
    """ Ends of the line a label is centred on: the line itself, or a parallel on its outer side when
    another line runs beside it, so the two labels do not cover each other. """

    if not shift:
        return p1, p2
    return shifted_line_ends(p1, p2, PARALLEL_LABEL_GAP if shift > 0 else -PARALLEL_LABEL_GAP)


def assign_parallel_line_shifts(scene):
    """ Lines that join the same two nodes run side by side, so each keeps its own arrow and label. """

    groups = {}
    for item in scene.items():
        if type(item).__name__ == "FreeLineGraphicsItem":
            groups.setdefault(frozenset((id(item.from_widget), id(item.to_widget))), []).append(item)
    for lines in groups.values():
        lines.sort(key=id)
        start = min(id(lines[0].from_widget), id(lines[0].to_widget))
        for index, line in enumerate(lines):
            shift = (index - (len(lines) - 1) / 2) * PARALLEL_LINE_GAP
            if id(line.from_widget) != start:
                shift = -shift  # same side of the pair for lines drawn in opposite directions
            if shift != getattr(line, 'parallel_shift', 0):
                line.parallel_shift = shift
                line.redraw()


def node_boxes(scene, new_nodes):
    """ Scene rectangles of the visible nodes other than the new ones. """

    return [item.sceneBoundingRect() for item in scene.items()
            if type(item).__name__ in NODE_CLASS_NAMES and item.isVisible() and item not in new_nodes]


def distance_to_free_area(block, others, to_the_right, gap):
    """ How far a block of new nodes has to move, to the right or down, to stop covering other nodes. """

    moved = QtCore.QRectF(block)
    for _attempt in others:
        covered = [rect for rect in others if rect.intersects(moved)]
        if not covered:
            break
        if to_the_right:
            moved.moveLeft(max(rect.right() for rect in covered) + gap)
        else:
            moved.moveTop(max(rect.bottom() for rect in covered) + gap)
    return moved.left() - block.left() if to_the_right else moved.top() - block.top()


def shift_to_free_area(block, others, column_gap, row_gap):
    """ Shortest move, to the right or down, that takes a block of new nodes off the other nodes. """

    right = distance_to_free_area(block, others, True, column_gap)
    down = distance_to_free_area(block, others, False, row_gap)
    return QtCore.QPointF(right, 0) if right <= down else QtCore.QPointF(0, down)


def move_memo_off_other_nodes(memo_node, owner_node):
    """ A new memo node that covers nodes other than its own item moves right or down, whichever is nearer. """

    scene = memo_node.scene()
    shift = shift_to_free_area(memo_node.sceneBoundingRect(), node_boxes(scene, {memo_node, owner_node}),
                               MEMO_COLUMN_GAP, MEMO_ROW_GAP)
    if shift.isNull():
        return
    memo_node.setPos(memo_node.pos() + shift)
    for line in _lines_of_node(scene, memo_node):
        line.redraw()


def segment_caption(segment):
    """ Code, file and a short excerpt or position of a coded segment. """

    if segment['kind'] == 'text':
        text = " ".join(str(segment['text']).split())
        detail = text if len(text) <= CAPTION_CHARS else text[:CAPTION_CHARS].rstrip() + "..."
    elif segment['kind'] == 'image':
        detail = f"x:{int(segment['x1'])} y:{int(segment['y1'])} w:{int(segment['width'])} h:{int(segment['height'])}"
        if segment['pdf_page'] is not None:
            detail += " " + _("page") + f" {int(segment['pdf_page']) + 1}"
    else:
        detail = f"{msecs_to_hours_mins_secs(segment['pos0'])} - {msecs_to_hours_mins_secs(segment['pos1'])}"
    return f"{segment['codename']} ({segment['file_name']}): {detail}"


def add_segment_link_actions(menu, node):
    """ Entries of a coded segment menu: add its linked segments, and show or hide the linked segments.
    Returns (add action, toggle action), None for an entry that is not offered. """

    key = segment_key(node)
    if key is None or node.scene() is None:
        return None, None
    has_links = key in get_linked_segment_keys(node.app)
    add_action = menu.addAction(_("Add linked segments")) if has_links else None
    toggle_action = None
    if has_links or link_lines(node.scene(), "segment"):
        toggle_action = menu.addAction(_("Toggle linked segments"))
    return add_action, toggle_action


def add_memo_link_actions(menu, node):
    """ Entries of a memo node menu: add its linked memos, and show or hide the linked memos.
    Returns (add action, toggle action), None for an entry that is not offered. """

    if node.scene() is None:
        return None, None
    has_links = memo_has_links(node.app, node.memo_source_type, node.memo_source_id)
    add_action = menu.addAction(_("Add linked memos")) if has_links else None
    toggle_action = None
    if has_links or link_lines(node.scene(), "memo"):
        toggle_action = menu.addAction(_("Toggle linked memos"))
    return add_action, toggle_action


def code_has_linked_segments(app, cid):
    """ True when a coded segment of this code is linked to another coded segment. """

    cur = app.conn.cursor()
    try:
        for segment_type, (table, id_column) in SEGMENT_TABLES.items():
            cur.execute(f"select 1 from {table} where cid=? and {id_column} in "
                        "(select fromid from coded_links where fromtype=? "
                        "union select toid from coded_links where totype=?) limit 1",
                        [cid, segment_type, segment_type])
            if cur.fetchone() is not None:
                return True
    except sqlite3.Error as err:
        logger.debug(f"Linked segments of code: {err}")
    return False


class GraphLinksMixin:
    """ Linked coded segments and linked memos of the project in the graph. Mixed into ViewGraph. """

    def _setup_link_display(self):
        """ Kinds of link whose lines are hidden. Saved with the graph. """

        self.hidden_link_kinds = set()

    # --- nodes and lines in the scene ---
    def _segment_nodes_by_key(self):
        nodes = {}
        for item in self.scene.items():
            key = segment_key(item)
            if key is not None:
                nodes.setdefault(key, item)
        return nodes

    def _memo_nodes_by_key(self):
        nodes = {}
        for item in self.scene.items():
            if type(item).__name__ == "MemoGraphicsItem":
                key = memo_node_key(item)
                if key is not None:
                    nodes.setdefault(key, item)
        return nodes

    def _memo_owner_nodes(self):
        """ {(memo source type, id): node of the item that memo belongs to}. """

        owners = {}
        for item in self.scene.items():
            key = memo_owner_key(item)
            if key is not None:
                owners.setdefault(key, item)
        return owners

    def _free_lines_by_pair(self):
        """ {the two nodes of a line: [lines drawn between them, in either direction]}. """

        drawn = {}
        for item in self.scene.items():
            if type(item).__name__ == "FreeLineGraphicsItem":
                drawn.setdefault(frozenset((item.from_widget, item.to_widget)), []).append(item)
        return drawn

    def _next_free_text_id(self):
        """ First id not used by the text nodes of the graph. """

        used = [item.freetextid for item in self.scene.items() if type(item).__name__ == "FreeTextGraphicsItem"]
        return max(used, default=0) + 1

    # --- linked coded segments ---
    def add_linked_segments(self, nodes):
        """ Import the coded segments linked to these coded segment nodes. """

        keys = [key for key in (segment_key(node) for node in nodes) if key is not None]
        if keys:
            self._import_segment_links(keys, nodes[0])

    def add_linked_segments_of_code(self, code_node):
        """ Import the linked coded segments of a code, each with the segments it is linked to. """

        cur = self.app.conn.cursor()
        keys = []
        for segment_type, (table, id_column) in SEGMENT_TABLES.items():
            cur.execute(f"select {id_column} from {table} where cid=?", [code_node.code_or_cat['cid']])
            keys.extend((segment_type, row[0]) for row in cur.fetchall())
        self._import_segment_links(keys, code_node)

    def _stored_segment_links(self, keys):
        """ Stored links of these coded segments, once each, with the segments of both ends.
        Links to a deleted segment are left out. """

        found = {}
        for links in get_links_of_segments(self.app, keys).values():
            for link in links:
                found.setdefault(link['key'], link)
        wanted = {segment_type: set() for segment_type in SEGMENT_KINDS}
        for fromtype, fromid, totype, toid in found:
            for segment_type, segment_id in ((fromtype, fromid), (totype, toid)):
                if segment_type in wanted and segment_id is not None:
                    wanted[segment_type].add(segment_id)
        segments = load_coded_segments(self.app, wanted)
        stored = []
        for key, link in found.items():
            ends = (key[:2], key[2:])
            if ends[0] == ends[1] or ends[0] not in segments or ends[1] not in segments:
                continue
            stored.append({'key': key, 'ends': ends, 'reltype': link['reltype'], 'direction': link['direction'],
                           'from': segments[ends[0]], 'to': segments[ends[1]]})
        stored.sort(key=lambda link: (link['from']['codename'].lower(), link['reltype'].lower(),
                                      link['to']['codename'].lower(), link['key']))
        return stored

    def _segment_links_without_line(self, links, nodes):
        """ Links not drawn yet. A line drawn by hand between the two segments stands for one link,
        whatever its direction. """

        drawn = self._free_lines_by_pair()
        pairs = {}
        for link in links:
            pairs.setdefault(frozenset(link['ends']), []).append(link)
        missing = []
        for pair_links in pairs.values():
            lines = list(drawn.get(frozenset(nodes.get(end) for end in pair_links[0]['ends']), ()))
            unmatched = []
            for link in pair_links:
                same_direction = [line for line in lines if line.from_widget is nodes.get(link['ends'][0])]
                if same_direction:
                    lines.remove(same_direction[0])
                else:
                    unmatched.append(link)
            missing.extend(unmatched[len(lines):])
        return missing

    def _import_segment_links(self, keys, anchor):
        """ Ask which links to bring in, then add the missing segments and a line for each link. """

        links = self._stored_segment_links(keys)
        pending = self._segment_links_without_line(links, self._segment_nodes_by_key())
        if not pending:
            if links and "segment" in self.hidden_link_kinds:
                self._toggle_link_display("segment")  # they are in the graph, hidden
                return
            text = _("The linked segments are already in the graph.") if links \
                else _("There are no linked segments to add.")
            Message(self.app, _("Linked segments"), text).exec()
            return
        rows = []
        for link in pending:
            relation = link['reltype'] if link['reltype'] else _("(no relation)")
            rows.append({'name': f"{relation}: {segment_caption(link['from'])} "
                                 f"{link_direction_symbol(link['direction'])} {segment_caption(link['to'])}",
                         'id': ":".join(str(part) for part in link['key']), 'link': link,
                         'tooltip': "\n---\n".join(str(segment.get('text') or segment_caption(segment))[:TOOLTIP_CHARS]
                                                   for segment in (link['from'], link['to']))})
        ui = DialogSelectItems(self.app, rows, _("Add linked segments"), "multi", preselected=rows)
        if not ui.exec():
            return
        selected = [row['link'] for row in ui.get_selected()]
        if not selected:
            return
        self._save_undo_state()
        self.hidden_link_kinds.discard("segment")
        nodes = self._segment_nodes_by_key()
        self._add_missing_segment_nodes(selected, nodes, anchor, set(keys))
        self._add_segment_link_lines(selected, nodes)
        self.finalize_graph_operation(fit_view=False)

    def _place_linked_nodes(self, children, row_gap):
        """ Put new nodes to the right of the node they are linked to, from its row down, in the columns of
        the left to right organization. Under the row of a code, as its coded segments, which leaves the
        place of its memo free. Where they would cover other nodes they move right or down, whichever is
        nearer. children: {node: [new nodes linked to it]}. """

        new_nodes = {child for linked in children.values() for child in linked}
        others = node_boxes(self.scene, new_nodes)
        for root in [node for node in children if node not in new_nodes and children[node]]:
            positions = self._layout_tree_horizontal(root, children, "LR", LINK_COLUMN_GAP, row_gap)
            root_x = positions.pop(root)[0]
            first_row = min(y for _x, y in positions.values())
            top = root.pos().y()
            if type(root).__name__ == "TextGraphicsItem":
                top += root.sceneBoundingRect().height() + row_gap
            block = QtCore.QRectF()
            for node, (x, y) in positions.items():
                node.setPos(root.pos().x() + x - root_x, top + y - first_row)
                block = block.united(node.sceneBoundingRect())
            shift = shift_to_free_area(block, others, LINK_COLUMN_GAP / 2, row_gap)
            for node in positions:
                node.setPos(node.pos() + shift)
            others.extend(node.sceneBoundingRect() for node in positions)

    def _add_missing_segment_nodes(self, links, nodes, anchor, own_keys):
        """ A node for each linked segment not in the graph. The segments asked for (own_keys, an end of
        every link) go next to the anchor, the others next to the segment they are linked to. """

        children = {}
        text_ids = itertools.count(self._next_free_text_id())
        for link in links:
            for end, segment in zip(link['ends'], (link['from'], link['to'])):
                if end in own_keys and end not in nodes:
                    nodes[end] = self._add_segment_node(segment, text_ids)
                    children.setdefault(anchor, []).append(nodes[end])
        for link in links:
            first, second = link['ends']
            for end, other, segment in ((first, second, link['from']), (second, first, link['to'])):
                if end not in nodes:
                    nodes[end] = self._add_segment_node(segment, text_ids)
                    children.setdefault(nodes[other], []).append(nodes[end])
        self._place_linked_nodes(children, SEGMENT_ROW_GAP)

    def _add_segment_node(self, segment, text_ids):
        """ Node of a coded segment, as the coded segments imported from a code node.
        text_ids: ids not used yet by the text nodes of the graph. """

        from .view_graph import AVGraphicsItem, FreeTextGraphicsItem, PixmapGraphicsItem

        if segment['kind'] == 'text':
            node = FreeTextGraphicsItem(self.app, next(text_ids), 0, 0, segment['text'], 9, "black", False,
                                        segment['id'])
        elif segment['kind'] == 'image':
            node = PixmapGraphicsItem(self.app, segment['id'], 0, 0, int(segment['x1']), int(segment['y1']),
                                      int(segment['width']), int(segment['height']), segment['mediapath'], None,
                                      segment['pdf_page'])
        else:
            node = AVGraphicsItem(self.app, segment['id'], 0, 0, int(segment['pos0']), int(segment['pos1']),
                                  segment['mediapath'])
        node.code_or_cat['cid'] = segment['cid']
        self.scene.addItem(node)
        return node

    def _add_segment_link_lines(self, links, nodes):
        """ One line per link, labelled with its relation and with the arrow of its direction. """

        from .view_graph import FreeLineGraphicsItem

        for link in links:
            line = FreeLineGraphicsItem(nodes[link['ends'][0]], nodes[link['ends'][1]], color="gray", line_width=2,
                                        line_type="solid", label=link['reltype'])
            line.arrow_mode = link['direction']  # forward, both or none: also arrow modes of a line
            self.scene.addItem(line)
            line.redraw()

    # --- linked memos ---
    def add_linked_memos(self, memo_node):
        """ Import the memos linked to the memo of a memo node, each joined to it with a line. """

        key = memo_node_key(memo_node)
        linked = get_linked_memo_keys(self.app, key) if key is not None else []
        described = describe_memos(self.app, linked)
        nodes = self._memo_nodes_by_key()
        drawn = self._free_lines_by_pair()
        rows = []
        for other in linked:
            row = described.get(other)
            if row is None or other[0] not in MEMO_NODE_TYPES:
                continue
            if other in nodes and frozenset((memo_node, nodes[other])) in drawn:
                continue
            label = memo_type_label(other[0])
            rows.append({'name': f"{label}: {row['name']}", 'group': label, 'id': f"{other[0]}:{other[1]}",
                         'key': other, 'tooltip': row['memo'][:TOOLTIP_CHARS]})
        if not rows:
            if linked and "memo" in self.hidden_link_kinds:
                self._toggle_link_display("memo")  # they are in the graph, hidden
                return
            text = _("The linked memos are already in the graph.") if linked else _("This memo has no linked memos.")
            Message(self.app, _("Linked memos"), text).exec()
            return
        ui = DialogSelectItems(self.app, rows, _("Add linked memos"), "multi", preselected=rows)
        if not ui.exec():
            return
        selected = [row['key'] for row in ui.get_selected()]
        if not selected:
            return
        self._save_undo_state()
        self.hidden_link_kinds.discard("memo")
        new_nodes = []
        owners = self._memo_owner_nodes()
        for other in selected:
            if other not in nodes:
                nodes[other] = self._add_memo_node(other, owners)
                new_nodes.append(nodes[other])
            self._add_memo_link_line(memo_node, nodes[other])
        self._place_linked_nodes({memo_node: new_nodes}, MEMO_ROW_GAP)
        self.finalize_graph_operation(fit_view=False)

    def _add_memo_node(self, key, owners):
        """ Memo node of a linked memo, joined to the node of its item when that node is in the graph.
        owners: the nodes of the graph by the memo that belongs to them. """

        from .view_graph import MemoGraphicsItem, join_memo_to_node

        node = MemoGraphicsItem(self.app, MEMO_NODE_TYPES[key[0]], key[1], 0, 0)
        self.scene.addItem(node)
        owner = owners.get((node.memo_source_type, node.memo_source_id))
        if owner is not None:
            join_memo_to_node(owner, node)
        return node

    def _add_memo_link_line(self, first, second):
        from .view_graph import FreeLineGraphicsItem

        line = FreeLineGraphicsItem(first, second, color="green", line_width=2, line_type="solid")
        line.arrow_mode = "none"  # memo links have no direction
        self.scene.addItem(line)
        line.redraw()

    def _memo_links_without_line(self):
        """ Pairs of memo nodes in the graph whose memos are linked but have no line between them. """

        nodes = self._memo_nodes_by_key()
        drawn = self._free_lines_by_pair()
        pairs = []
        seen = set()
        for key, linked in memo_link_graph(self.app).items():
            for other in linked:
                pair = frozenset((key, other))
                if pair in seen or key not in nodes or other not in nodes:
                    continue
                seen.add(pair)
                if frozenset((nodes[key], nodes[other])) not in drawn:
                    pairs.append((nodes[key], nodes[other]))
        return pairs

    # --- show and hide ---
    def toggle_linked_segments(self):
        self._toggle_link_display("segment")

    def toggle_linked_memos(self):
        self._toggle_link_display("memo")

    def add_link_toggle_actions(self, menu):
        """ Entries of the blank area menu for the kinds of link drawn in the graph. Returns {action: kind}. """

        actions = {}
        for kind, text in (("segment", _("Toggle linked segments")), ("memo", _("Toggle linked memos"))):
            if link_lines(self.scene, kind):
                actions[menu.addAction(text)] = kind
        return actions

    def _toggle_link_display(self, kind):
        """ Hide the lines of a kind of link with the nodes that only they join to the graph, or show them
        again together with the stored links between the nodes that are in the graph. """

        lines = link_lines(self.scene, kind)
        if any(line.isVisible() for line in lines):
            self._save_undo_state()
            self.hidden_link_kinds.add(kind)
            hide_link_kind(self.scene, kind)
            self.scene.update()
            self._refresh_minimap()
            return
        if kind == "segment":
            nodes = self._segment_nodes_by_key()
            stored = [link for link in self._stored_segment_links(list(nodes))
                      if link['ends'][0] in nodes and link['ends'][1] in nodes]
            missing = self._segment_links_without_line(stored, nodes)
        else:
            missing = self._memo_links_without_line()
        if not lines and not missing:
            if kind == "segment":
                Message(self.app, _("Linked segments"),
                        _("The coded segments in the graph are not linked to each other.")).exec()
            else:
                Message(self.app, _("Linked memos"), _("The memos in the graph are not linked to each other.")).exec()
            return
        self._save_undo_state()
        self.hidden_link_kinds.discard(kind)
        if kind == "segment":
            self._add_segment_link_lines(missing, nodes)
        else:
            for first, second in missing:
                self._add_memo_link_line(first, second)
        self.finalize_graph_operation(fit_view=False)

    def _load_link_display(self, grid):
        """ Hide again the kinds of link that were hidden when the graph was saved. """

        self.hidden_link_kinds = saved_hidden_link_kinds(self.app.conn, grid)
        for kind in self.hidden_link_kinds:
            hide_link_kind(self.scene, kind)
