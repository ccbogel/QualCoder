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

Author: Volker Peter Strauß (fork with relation level)
https://github.com/v-strauss/QualCoder
https://github.com/ccbogel/QualCoder
"""

"""Lossless exchange of level 2 as JSON (RFI-06); also used to carry relations over when
projects are merged (DAT-08).

Ids differ between projects, so the file names things instead: codes and categories by
name, sources by file name, codings by code, file, position and owner, passages by file and
position. The output is canonical (sorted, fixed formatting): export, import into a project
with the same codes, files and codings, and export again gives the same bytes.

Format (version 1):
    {"format": "qualcoder-fork-relations", "version": 1,
     "types": [{name, inverse_name, directed, groupname, color, memo, owner, date,
                roles: [{name, sortorder, min_count, max_count}]}],
     "passages": [{key, file, kind, pos0, pos1, x1, y1, width, height, pdf_page, seltext,
                   needs_review, owner, date}],
     "relations": [{key, type, title, memo, status, weight, origin, owner, date,
                    members: [{role, item, owner, date}],
                    evidence: [{passage, comment, owner, date}]}]}
An item is {"type": "code", "name"} | {"type": "category", "name"} |
{"type": "ctid", "code", "file", "pos0", "pos1", "owner"} |
{"type": "imid", "code", "file", "x1", "y1", "width", "height", "pdf_page", "owner"} |
{"type": "avid", "code", "file", "pos0", "pos1", "owner"} |
{"type": "passage", "passage": <passage key>} | {"type": "relation", "relation": <relation key>}
"""

import json
import sqlite3
from dataclasses import dataclass, field

from ..fork_i18n import tr
from . import schema, text_anchor
from .model import RelationsError, RelationsModel

FORMAT = "qualcoder-fork-relations"
VERSION = 1
_P_FIELDS = ('kind', 'pos0', 'pos1', 'x1', 'y1', 'width', 'height', 'pdf_page')


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


# ---- export ----------------------------------------------------------------------------

def _item(conn, item_type: str, item_id: int, passage_keys: dict, relation_keys: dict) -> dict | None:
    q = lambda sql: conn.execute(sql, [item_id]).fetchone()
    if item_type == 'code':
        r = q("SELECT name FROM code_name WHERE cid = ?")
        return r and {'type': 'code', 'name': r[0]}
    if item_type == 'category':
        r = q("SELECT name FROM code_cat WHERE catid = ?")
        return r and {'type': 'category', 'name': r[0]}
    if item_type in ('ctid', 'avid'):
        table, col = schema.ITEM_TABLES[item_type]
        fid_col = 'fid' if item_type == 'ctid' else 'id'
        r = q(f"SELECT c.name, s.name, t.pos0, t.pos1, t.owner FROM {table} t JOIN code_name c ON c.cid = t.cid "
              f"JOIN source s ON s.id = t.{fid_col} WHERE t.{col} = ?")
        return r and {'type': item_type, 'code': r[0], 'file': r[1], 'pos0': r[2], 'pos1': r[3], 'owner': r[4]}
    if item_type == 'imid':
        r = q("SELECT c.name, s.name, t.x1, t.y1, t.width, t.height, t.pdf_page, t.owner FROM code_image t "
              "JOIN code_name c ON c.cid = t.cid JOIN source s ON s.id = t.id WHERE t.imid = ?")
        return r and {'type': 'imid', 'code': r[0], 'file': r[1], 'x1': r[2], 'y1': r[3], 'width': r[4],
                      'height': r[5], 'pdf_page': r[6], 'owner': r[7]}
    if item_type == 'passage':
        return item_id in passage_keys and {'type': 'passage', 'passage': passage_keys[item_id]} or None
    if item_type == 'relation':
        return item_id in relation_keys and {'type': 'relation', 'relation': relation_keys[item_id]} or None
    return None


def export_data(conn: sqlite3.Connection, with_ids: bool = False) -> dict:
    """Level 2 of a project as a dict (see module docstring).
    with_ids adds the source relid as "_relid" (used by project merge)."""

    if not schema.tables_exist(conn):
        return {'format': FORMAT, 'version': VERSION, 'types': [], 'passages': [], 'relations': []}
    types = []
    role_info = {}
    for rtid, name, inv, directed, group, color, memo, owner, date in conn.execute(
            "SELECT rtid, name, inverse_name, directed, groupname, color, memo, owner, date FROM rel_type"):
        roles = []
        for roleid, rname, order, min_c, max_c in conn.execute(
                "SELECT roleid, name, sortorder, min_count, max_count FROM rel_role WHERE rtid = ?", [rtid]):
            roles.append({'name': rname, 'sortorder': order, 'min_count': min_c, 'max_count': max_c})
            role_info[roleid] = (rname, order)
        roles.sort(key=lambda r: (r['sortorder'], r['name']))
        types.append({'name': name, 'inverse_name': inv, 'directed': bool(directed), 'groupname': group,
                      'color': color, 'memo': memo, 'owner': owner, 'date': date, 'roles': roles})
    types.sort(key=lambda t: t['name'])

    passages = []
    for row in conn.execute("SELECT p.psid, s.name, p.kind, p.pos0, p.pos1, p.x1, p.y1, p.width, p.height, "
                            "p.pdf_page, p.seltext, p.needs_review, p.owner, p.date FROM rel_passage p "
                            "JOIN source s ON s.id = p.fid"):
        passages.append({'_psid': row[0], 'file': row[1], **dict(zip(_P_FIELDS, row[2:10])), 'seltext': row[10],
                         'needs_review': bool(row[11]), 'owner': row[12], 'date': row[13]})
    passages.sort(key=lambda p: _dump({k: v for k, v in p.items() if k != '_psid'}))
    passage_keys = {}
    for i, p in enumerate(passages, 1):
        p['key'] = f"p{i}"
        passage_keys[p.pop('_psid')] = p['key']

    type_names = dict(conn.execute("SELECT rtid, name FROM rel_type").fetchall())
    relations = []
    for relid, rtid, title, memo, status, weight, origin, owner, date in conn.execute(
            "SELECT relid, rtid, title, memo, status, weight, origin, owner, date FROM relation"):
        members = []
        for roleid, item_type, item_id, m_owner, m_date in conn.execute(
                "SELECT roleid, item_type, item_id, owner, date FROM relation_member WHERE relid = ?", [relid]):
            members.append({'_role': role_info.get(roleid, (None, 0)), '_item': (item_type, item_id),
                            'owner': m_owner, 'date': m_date})
        evidence = []
        for psid, comment, e_owner, e_date in conn.execute(
                "SELECT psid, comment, owner, date FROM relation_evidence WHERE relid = ?", [relid]):
            if psid in passage_keys:
                evidence.append({'passage': passage_keys[psid], 'comment': comment, 'owner': e_owner,
                                 'date': e_date})
        evidence.sort(key=_dump)
        relations.append({'_relid': relid, 'type': type_names.get(rtid), 'title': title, 'memo': memo,
                          'status': status, 'weight': weight, 'origin': origin, 'owner': owner, 'date': date,
                          '_members': members, 'evidence': evidence})

    # Resolve all members except meta-relations, sort, give keys, then resolve meta-relations.
    for rel in relations:
        for m in rel['_members']:
            item_type, item_id = m['_item']
            m['item'] = None if item_type == 'relation' else _item(conn, item_type, item_id, passage_keys, {})
    def sort_key(rel):
        stripped = {k: v for k, v in rel.items() if not k.startswith('_')}
        stripped['members'] = sorted(_dump([m['_role'], m['item'], m['owner'], m['date']]) for m in rel['_members'])
        return _dump(stripped)
    relations.sort(key=sort_key)
    relation_keys = {}
    for i, rel in enumerate(relations, 1):
        rel['key'] = rel['origin'] or f"r{i}"
        relation_keys[rel['_relid']] = rel['key']
    for rel in relations:
        members = []
        for m in rel.pop('_members'):
            item_type, item_id = m['_item']
            if item_type == 'relation':
                m['item'] = _item(conn, item_type, item_id, passage_keys, relation_keys)
            if m['item'] is None:
                continue  # dangling reference; maintenance on open removes it
            role_name, role_order = m['_role']
            members.append((role_order, {'role': role_name, 'item': m['item'], 'owner': m['owner'],
                                         'date': m['date']}))
        members.sort(key=lambda om: (om[0], _dump(om[1])))
        rel['members'] = [m for _, m in members]
        relid = rel.pop('_relid')
        if with_ids:
            rel['_relid'] = relid
    return {'format': FORMAT, 'version': VERSION, 'types': types, 'passages': passages, 'relations': relations}


def export_json(conn: sqlite3.Connection) -> str:
    """Canonical JSON text of level 2."""

    return json.dumps(export_data(conn), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


# ---- import ----------------------------------------------------------------------------

@dataclass
class ImportReport:
    types_created: list[str] = field(default_factory=list)
    relations_created: int = 0
    relations_skipped: int = 0  # already in the project (same origin)
    missing: list[str] = field(default_factory=list)  # members and passages that could not be found


def _describe(item: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in sorted(item.items()))


class _Resolver:
    def __init__(self, conn):
        self.conn = conn
        self.codes = dict(conn.execute("SELECT name, cid FROM code_name").fetchall())
        self.categories = dict(conn.execute("SELECT name, catid FROM code_cat").fetchall())
        self.files = dict(conn.execute("SELECT name, id FROM source").fetchall())
        self.passages: dict[str, int] = {}
        self.relations: dict[str, int] = {}

    def item(self, item: dict) -> int | None:
        t = item.get('type')
        if t == 'code':
            return self.codes.get(item.get('name'))
        if t == 'category':
            return self.categories.get(item.get('name'))
        if t == 'passage':
            return self.passages.get(item.get('passage'))
        if t == 'relation':
            return self.relations.get(item.get('relation'))
        cid, fid = self.codes.get(item.get('code')), self.files.get(item.get('file'))
        if cid is None or fid is None:
            return None
        if t == 'ctid':
            sql = ("SELECT ctid FROM code_text WHERE cid = ? AND fid = ? AND pos0 IS ? AND pos1 IS ? AND owner IS ? "
                   "ORDER BY ctid")
            params = [cid, fid, item.get('pos0'), item.get('pos1'), item.get('owner')]
        elif t == 'avid':
            sql = ("SELECT avid FROM code_av WHERE cid = ? AND id = ? AND pos0 IS ? AND pos1 IS ? AND owner IS ? "
                   "ORDER BY avid")
            params = [cid, fid, item.get('pos0'), item.get('pos1'), item.get('owner')]
        elif t == 'imid':
            sql = ("SELECT imid FROM code_image WHERE cid = ? AND id = ? AND x1 IS ? AND y1 IS ? AND width IS ? "
                   "AND height IS ? AND pdf_page IS ? AND owner IS ? ORDER BY imid")
            params = [cid, fid, item.get('x1'), item.get('y1'), item.get('width'), item.get('height'),
                      item.get('pdf_page'), item.get('owner')]
        else:
            return None
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None


def _origin_for_merge(conn, rel: dict, merge_source: str) -> str | None:
    """Origin to store when relations come from a merged project. None = skip the relation.
    coded_links origins hold ids of the other project, so they get a merge key instead."""

    origin = rel.get('origin')
    exists = lambda o: conn.execute("SELECT 1 FROM relation WHERE origin = ?", [o]).fetchone()
    if origin and not origin.startswith("coded_links:"):
        return None if exists(origin) else origin
    key = f"merge:{merge_source}:{rel.get('_relid', rel.get('key'))}"
    return None if exists(key) else key


def import_data(conn: sqlite3.Connection, data: dict, owner: str = "", autocommit: bool = True,
                merge_source: str | None = None) -> ImportReport:
    """Add the content of an export to a project. Relations whose origin is already in the
    project are skipped, so importing the same file twice adds nothing the second time.
    Members and passages whose code, file or coding is missing are left out and listed.
    Args:
        merge_source: name of the merged project (project merge, DAT-08)
    """

    if data.get('format') != FORMAT or not isinstance(data.get('version'), int):
        raise RelationsError(tr("This is not a relations file of QualCoder."))
    if data['version'] > VERSION:
        raise RelationsError(tr("The relations file was written by a newer version of the program."))
    model = RelationsModel(conn, owner, autocommit=autocommit)
    report = ImportReport()
    with model.write() as cur:
        res = _Resolver(conn)
        roles: dict[tuple[str, str], int] = {}
        rtids: dict[str, int] = {}
        for t in data.get('types', []):
            existing = model.find_type(t['name'])
            if existing is None:
                cur.execute("INSERT INTO rel_type (name, inverse_name, directed, groupname, color, memo, owner, date) "
                            "VALUES (?,?,?,?,?,?,?,?)", [t['name'], t.get('inverse_name'), int(t.get('directed', True)),
                                                        t.get('groupname'), t.get('color'), t.get('memo'),
                                                        t.get('owner'), t.get('date')])
                rtid, new_type = cur.lastrowid, True
                report.types_created.append(t['name'])
            else:
                rtid, new_type = existing.rtid, False
            rtids[t['name']] = rtid
            have = {r.name: r.roleid for r in model.roles(rtid)}
            for r in t.get('roles', []):
                if r['name'] not in have:
                    cur.execute("INSERT INTO rel_role (rtid, name, sortorder, min_count, max_count) VALUES (?,?,?,?,?)",
                                [rtid, r['name'], r.get('sortorder', 0),
                                 r.get('min_count', 1) if new_type else 0, r.get('max_count')])
                    have[r['name']] = cur.lastrowid
                roles[(t['name'], r['name'])] = have[r['name']]

        for p in data.get('passages', []):
            fid = res.files.get(p.get('file'))
            if fid is None:
                report.missing.append(tr("Passage, file missing: ") + str(p.get('file')))
                continue
            values = [p.get(k) for k in _P_FIELDS]
            row = cur.execute("""SELECT psid FROM rel_passage WHERE fid = ? AND kind = ? AND pos0 IS ? AND pos1 IS ?
                AND x1 IS ? AND y1 IS ? AND width IS ? AND height IS ? AND pdf_page IS ?""", [fid, *values]).fetchone()
            if row:
                res.passages[p['key']] = row[0]
                continue
            cur.execute("INSERT INTO rel_passage (fid, kind, pos0, pos1, x1, y1, width, height, pdf_page, seltext, "
                        "needs_review, owner, date) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        [fid, *values, p.get('seltext'), int(bool(p.get('needs_review'))), p.get('owner'),
                         p.get('date')])
            res.passages[p['key']] = cur.lastrowid

        created = []
        for rel in data.get('relations', []):
            rtid = rtids.get(rel.get('type'))
            if rtid is None:
                existing = model.find_type(rel.get('type') or "")
                if existing is None:
                    report.missing.append(tr("Relation type missing: ") + str(rel.get('type')))
                    continue
                rtid = rtids[rel['type']] = existing.rtid
            origin = rel.get('origin')
            if merge_source is not None:
                origin = _origin_for_merge(conn, rel, merge_source)
                if origin is None:
                    report.relations_skipped += 1
                    continue
            elif origin and cur.execute("SELECT 1 FROM relation WHERE origin = ?", [origin]).fetchone():
                report.relations_skipped += 1
                continue
            weight = rel.get('weight')
            model._check_status_weight(rel.get('status', 'hypothesis'), weight)
            cur.execute("INSERT INTO relation (rtid, title, memo, status, weight, origin, owner, date) "
                        "VALUES (?,?,?,?,?,?,?,?)", [rtid, rel.get('title'), rel.get('memo'),
                                                     rel.get('status', 'hypothesis'), weight, origin,
                                                     rel.get('owner'), rel.get('date')])
            relid = cur.lastrowid
            res.relations[rel['key']] = relid
            created.append((relid, rel))
            report.relations_created += 1

        # Members after all relations exist, so that meta-relations resolve.
        for relid, rel in created:
            for m in rel.get('members', []):
                roleid = roles.get((rel['type'], m.get('role')))
                if roleid is None:
                    row = cur.execute("SELECT roleid FROM rel_role WHERE rtid = (SELECT rtid FROM relation "
                                      "WHERE relid = ?) AND name = ?", [relid, m.get('role')]).fetchone()
                    roleid = row[0] if row else None
                item_id = res.item(m.get('item') or {})
                if roleid is None or item_id is None:
                    report.missing.append(tr("Member not found: ") + _describe(m.get('item') or {}))
                    continue
                cur.execute("INSERT OR IGNORE INTO relation_member (relid, roleid, item_type, item_id, owner, date) "
                            "VALUES (?,?,?,?,?,?)", [relid, roleid, m['item']['type'], item_id, m.get('owner'),
                                                    m.get('date')])
            for e in rel.get('evidence', []):
                psid = res.passages.get(e.get('passage'))
                if psid is None:
                    report.missing.append(tr("Evidence not found: ") + str(e.get('passage')))
                    continue
                cur.execute("INSERT OR IGNORE INTO relation_evidence (relid, psid, comment, owner, date) "
                            "VALUES (?,?,?,?,?)", [relid, psid, e.get('comment'), e.get('owner'), e.get('date')])
        text_anchor.reanchor_all(conn)
    return report


def import_json(conn: sqlite3.Connection, text: str, owner: str = "") -> ImportReport:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise RelationsError(tr("The relations file cannot be read: ") + str(err)) from None
    return import_data(conn, data, owner)


def report_text(report: ImportReport) -> str:
    lines = [tr("Relations added: ") + str(report.relations_created)]
    if report.relations_skipped:
        lines.append(tr("Relations already present: ") + str(report.relations_skipped))
    if report.types_created:
        lines.append(tr("New relation types: ") + ", ".join(report.types_created))
    if report.missing:
        lines.append(tr("Not found in this project:"))
        lines += [f"  {m}" for m in report.missing]
    return "\n".join(lines)
