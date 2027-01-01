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

Relation analysis for the graph analytical summary: each relation read as a proposition in the
direction of its arrow, the definition of the relation in its framework, and, for two codes, the
share of the codings of each code that overlap the other code.
"""

import heapq
import logging
import os
import sqlite3

from .helpers import msecs_to_hours_mins_secs

logger = logging.getLogger(__name__)

NAME_MAX = 90
ARROW_SYMBOLS = {"forward": "\u2193", "backward": "\u2193", "circle": "\u2193", "both": "\u2195"}
UNDIRECTED_SYMBOL = "\u2013"


# --- node and relation data 2026-11-19 ---
def plain_text(text):
    """ Text on one line, without repeated spaces. """

    return " ".join(str(text or "").split())


def _valid_id(value):
    return value is not None and value != -1


def describe_node(app, node):
    """ Kind, name and code id of a graph node. """

    kind_name = type(node).__name__
    to_plain = getattr(node, 'toPlainText', None)
    shown = plain_text(to_plain() if to_plain else getattr(node, 'text', ''))
    info = {'kind': "Free text", 'name': shown, 'cid': None, 'detail': ""}
    if kind_name == "TextGraphicsItem":
        code = node.code_or_cat
        info['name'] = plain_text(code.get('name', shown))
        if code.get('cid') is not None:
            info.update(kind="Code", cid=code['cid'])
        else:
            info['kind'] = "Category"
    elif kind_name == "FreeTextGraphicsItem":
        if _valid_id(getattr(node, 'ctid', None)):
            info['kind'] = "Coded text"
            cid = node.code_or_cat.get('cid')
            if cid is not None and app.conn is not None:
                row = app.conn.execute("select name from code_name where cid=?", [cid]).fetchone()
                info['detail'] = plain_text(row[0]) if row else ""
        elif any(_valid_id(getattr(node, attr, None)) for attr in ('memo_ctid', 'memo_imid', 'memo_avid')):
            info['kind'] = "Coding memo"
    elif kind_name == "CaseTextGraphicsItem":
        info.update(kind="Case", name=plain_text(node.case_name) or shown)
    elif kind_name == "FileTextGraphicsItem":
        info.update(kind="File", name=plain_text(node.file_name) or shown)
    elif kind_name == "MemoGraphicsItem":
        info['kind'] = "Memo"
    elif kind_name == "PixmapGraphicsItem":
        name = os.path.basename(getattr(node, 'path_', '') or '') or shown
        if getattr(node, 'pdf_page', None) is not None:
            name += f" p.{node.pdf_page + 1}"
        info.update(kind="Image area", name=name)
    elif kind_name == "AVGraphicsItem":
        name = os.path.basename(getattr(node, 'path_', '') or '') or shown
        try:
            name += f" {msecs_to_hours_mins_secs(node.pos0)} - {msecs_to_hours_mins_secs(node.pos1)}"
        except (TypeError, ValueError):
            pass
        info.update(kind="A/V segment", name=name)
    return info


def relation_definition(frameworks, label, preferred_key):
    """ (framework, definition) of a relation label, looking first in the preferred framework. """

    if not label:
        return None, ""
    keys = [preferred_key] + [key for key in frameworks if key != preferred_key]
    for key in keys:
        for relation in frameworks.get(key, {}).get("relations", []):
            if relation.get("name") == label:
                return key, relation.get("definition", "")
    return None, ""


def _rects_overlap(a, b):
    """ Image codings (id, source, x, y, width, height, page) that share some area. """

    try:
        return a[2] < b[2] + b[4] and b[2] < a[2] + a[4] and a[3] < b[3] + b[5] and b[3] < a[3] + a[5]
    except TypeError:  # missing position
        return False


def _overlapping_ranges(rows_a, rows_b):
    """ Ids of ranges (id, source, start, end) of each list that overlap a range of the other list
    in the same source. A sweep by start position, so each range is checked a few times only. """

    hits_a, hits_b, sources = set(), set(), set()
    by_source = {}
    for side, rows in ((0, rows_a), (1, rows_b)):
        for row_id, source, start, end in rows:
            if start is None or end is None or end <= start:
                continue
            by_source.setdefault(source, []).append((start, end, side, row_id))
    for source, ranges in by_source.items():
        ranges.sort()
        open_ends = ([], [])  # heaps of (end, id) still open, for each side
        not_hit = ([], [])  # open ranges not yet counted as hits
        hits = (hits_a, hits_b)
        for start, end, side, row_id in ranges:
            for heap in open_ends + not_hit:
                while heap and heap[0][0] <= start:
                    heapq.heappop(heap)
            other = 1 - side
            if open_ends[other]:
                hits[side].add(row_id)
                hits[other].update(other_id for _end, other_id in not_hit[other])
                not_hit[other].clear()
                sources.add(source)
            else:
                heapq.heappush(not_hit[side], (end, row_id))
            heapq.heappush(open_ends[side], (end, row_id))
    return hits_a, hits_b, sources


def code_overlap(conn, cid_a, cid_b):
    """ Codings of each code that overlap a coding of the other one in text, images and A/V.
    Returns dict with totals, overlapping codings of each code and the sources where they meet. """

    result = {'total_a': 0, 'total_b': 0, 'hits_a': 0, 'hits_b': 0, 'sources': 0}
    hits_a, hits_b, sources = set(), set(), set()
    try:
        cur = conn.cursor()
        for media, sql in (("text", "select ctid, fid, pos0, pos1 from code_text where cid=?"),
                           ("av", "select avid, id, pos0, pos1 from code_av where cid=?")):
            rows_a = cur.execute(sql, [cid_a]).fetchall()
            rows_b = cur.execute(sql, [cid_b]).fetchall()
            result['total_a'] += len(rows_a)
            result['total_b'] += len(rows_b)
            found_a, found_b, found_sources = _overlapping_ranges(rows_a, rows_b)
            hits_a.update((media, row_id) for row_id in found_a)
            hits_b.update((media, row_id) for row_id in found_b)
            sources.update((media, source) for source in found_sources)
        sql = "select imid, id, x1, y1, width, height, pdf_page from code_image where cid=?"
        rows_a = cur.execute(sql, [cid_a]).fetchall()
        rows_b = cur.execute(sql, [cid_b]).fetchall()
        result['total_a'] += len(rows_a)
        result['total_b'] += len(rows_b)
        images_b = {}
        for row in rows_b:
            images_b.setdefault((row[1], row[6]), []).append(row)
        for row_a in rows_a:
            for row_b in images_b.get((row_a[1], row_a[6]), []):
                if _rects_overlap(row_a, row_b):
                    hits_a.add(("image", row_a[0]))
                    hits_b.add(("image", row_b[0]))
                    sources.add(("image", row_a[1]))
    except sqlite3.Error as err:
        logger.warning("Could not compare codings: %s", err)
        return None
    result.update(hits_a=len(hits_a), hits_b=len(hits_b), sources=len(sources))
    return result


# --- report rows 2026-12-02 ---
def kind_label(node):
    kinds = {
        "Code": _("Code"), "Category": _("Category"), "Coded text": _("Coded text"),
        "Coding memo": _("Coding memo"), "Memo": _("Memo"), "Free text": _("Free text"),
        "Case": _("Case"), "File": _("File"), "Image area": _("Image area"), "A/V segment": _("A/V segment"),
    }
    return kinds.get(node['kind'], node['kind'])


def short_name(node, limit=NAME_MAX):
    """ Node name for the report, cut at limit characters. Coded text is quoted. """

    name = node['name'] if len(node['name']) <= limit else node['name'][:limit].rstrip() + "\u2026"
    return f'"{name}"' if node['kind'] == "Coded text" else name


def node_line(node):
    """ Name followed by the kind, and the code of a coded text. """

    kind = kind_label(node) + (f", {node['detail']}" if node.get('detail') else "")
    return f"{short_name(node)} ({kind})"


def _overlap_cell(overlap, first, second):
    if overlap is None:
        return ""
    if not overlap['hits_a'] and not overlap['hits_b']:
        return [_("These two codes never overlap in the coded data")]

    def share(node, hits, total):
        percent = round(100 * hits / total) if total else 0
        return f"{short_name(node, 40)}: " + _("{} of {} ({}%)").format(hits, total, percent)

    return [share(first, overlap['hits_a'], overlap['total_a']),
            share(second, overlap['hits_b'], overlap['total_b']),
            _("In {} sources").format(overlap['sources'])]


def relation_analysis_rows(app, items, frameworks, framework_key):
    """ One row per visible relation line: proposition, definition, overlap of two codes.
    Relations between the same two nodes are listed together. """

    rows = []
    overlaps = {}
    for line in items:
        if type(line).__name__ != "FreeLineGraphicsItem" or not line.isVisible():
            continue
        first_item, second_item = line.from_widget, line.to_widget
        if line.arrow_mode == "backward":
            first_item, second_item = second_item, first_item  # read in the direction of the arrow
        first, second = describe_node(app, first_item), describe_node(app, second_item)
        symbol = ARROW_SYMBOLS.get(line.arrow_mode, UNDIRECTED_SYMBOL)
        label = _(line.label) if line.label else _("No label")
        proposition = [node_line(first), f"{symbol} {label}", node_line(second)]
        found_key, definition = relation_definition(frameworks, line.label, framework_key)
        if not line.label:
            definition_cell = [_("No label")]
        elif found_key is None:
            definition_cell = [_("Custom label, not in a framework")]
        else:
            definition_cell = [_(found_key)] + ([_(definition)] if definition else [])
        overlap = None
        if first['cid'] is not None and second['cid'] is not None and first['cid'] != second['cid'] \
                and app.conn is not None:
            key = (first['cid'], second['cid'])
            if key not in overlaps:
                overlaps[key] = code_overlap(app.conn, *key)
            overlap = overlaps[key]
        pair = " | ".join(sorted([first['name'].lower(), second['name'].lower()]))
        rows.append(((pair, first['name'].lower(), label.lower()),
                     (proposition, definition_cell, _overlap_cell(overlap, first, second))))
    rows.sort(key=lambda row: row[0])
    return [row for _key, row in rows]
