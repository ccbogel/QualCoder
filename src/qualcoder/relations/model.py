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

"""Data layer of level 2 (DAT-07). Dialogs and other modules read and write the relation
tables only through RelationsModel.

Transactions: a method that changes data commits on its own when no transaction is open.
Inside an open transaction (for example a hook called from upstream code that commits
later) it uses a savepoint and leaves the commit to the caller. With autocommit=False the
model never commits; it opens a transaction if none is open.
"""

import datetime
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from ..fork_i18n import tr
from . import schema, text_anchor

ROLE_FIELDS = ('name', 'sortorder', 'min_count', 'max_count')
TYPE_FIELDS = ('name', 'inverse_name', 'directed', 'groupname', 'color', 'memo')
RELATION_FIELDS = ('title', 'memo', 'status', 'weight')


class RelationsError(Exception):
    """Base class of the model's errors; the message is meant for the user."""


class DuplicateName(RelationsError):
    pass


class InUse(RelationsError):
    """A relation type or role that is still used cannot be deleted."""


class InvalidItem(RelationsError):
    """Item does not exist, role does not belong to the relation's type, or a limit is hit."""


@dataclass
class Role:
    roleid: int
    rtid: int
    name: str
    sortorder: int = 0
    min_count: int = 1
    max_count: int | None = None


@dataclass
class RelType:
    rtid: int
    name: str
    inverse_name: str | None = None
    directed: bool = True
    groupname: str | None = None
    color: str | None = None
    memo: str | None = None
    owner: str | None = None
    date: str | None = None
    roles: list[Role] = field(default_factory=list)


@dataclass
class Passage:
    psid: int
    fid: int
    kind: str
    pos0: int | None = None
    pos1: int | None = None
    x1: int | None = None
    y1: int | None = None
    width: int | None = None
    height: int | None = None
    pdf_page: int | None = None
    seltext: str | None = None
    needs_review: bool = False
    owner: str | None = None
    date: str | None = None


@dataclass
class Member:
    rmid: int
    relid: int
    roleid: int
    item_type: str
    item_id: int
    owner: str | None = None
    date: str | None = None


@dataclass
class Evidence:
    reid: int
    relid: int
    psid: int
    comment: str | None = None
    owner: str | None = None
    date: str | None = None
    passage: Passage | None = None


@dataclass
class Relation:
    relid: int
    rtid: int
    title: str | None = None
    memo: str | None = None
    status: str = 'hypothesis'
    weight: float | None = None
    incomplete: bool = False
    origin: str | None = None
    owner: str | None = None
    date: str | None = None
    members: list[Member] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class RelationSummary:
    """One row of the relation overview (REL-11, REL-20)."""
    relid: int
    rtid: int
    type_name: str
    title: str | None
    status: str
    weight: float | None
    incomplete: bool
    members: int
    evidence: int
    sources: int


@dataclass
class ItemRelation:
    """A relation an item takes part in (REL-21). via is the item type that is the member,
    e.g. 'ctid' when a coding of the code is the member rather than the code itself."""
    relid: int
    type_name: str
    role_name: str
    via: str
    via_id: int


_PASSAGE_COLS = "psid, fid, kind, pos0, pos1, x1, y1, width, height, pdf_page, seltext, needs_review, owner, date"


def _passage(row) -> Passage:
    p = Passage(*row)
    p.needs_review = bool(p.needs_review)
    return p


class RelationsModel:
    """Repository for relation types, roles, relations, members, passages and evidence."""

    def __init__(self, conn: sqlite3.Connection, owner: str = "", autocommit: bool = True):
        self.conn = conn
        self.owner = owner
        self.autocommit = autocommit

    # ---- infrastructure -------------------------------------------------------------

    @staticmethod
    def now() -> str:
        return datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")

    @contextmanager
    def write(self) -> Iterator[sqlite3.Cursor]:
        """Run a group of changes atomically (see module docstring)."""

        cur = self.conn.cursor()
        if self.conn.in_transaction or not self.autocommit:
            if not self.conn.in_transaction:
                cur.execute("BEGIN")
            cur.execute("SAVEPOINT fork_relations")
            try:
                yield cur
            except BaseException:
                cur.execute("ROLLBACK TO fork_relations")
                cur.execute("RELEASE fork_relations")
                raise
            cur.execute("RELEASE fork_relations")
            return
        try:
            yield cur
        except BaseException:
            self.conn.rollback()
            raise
        self.conn.commit()

    def _one(self, sql: str, params=()):
        return self.conn.execute(sql, params).fetchone()

    def item_exists(self, item_type: str, item_id: int) -> bool:
        if item_type not in schema.ITEM_TABLES:
            raise InvalidItem(tr("Unknown item type: ") + str(item_type))
        table, col = schema.ITEM_TABLES[item_type]
        return self._one(f"SELECT 1 FROM {table} WHERE {col} = ?", [item_id]) is not None

    def sync_text(self) -> list[int]:
        """Apply text edits made since the last call to the text passages (DAT-04).
        Returns the passages that now need review."""

        if self._one("SELECT 1 FROM rel_text_pending LIMIT 1") is None:
            return []
        with self.write():
            return text_anchor.apply_pending(self.conn)

    # ---- relation types and roles (REL-01..05) ---------------------------------------

    def create_type(self, name: str, directed: bool = True, inverse_name: str | None = None,
                    roles: list | None = None, groupname: str | None = None, color: str | None = None,
                    memo: str | None = None) -> int:
        """Create a relation type with its roles.
        Args:
            roles: names or dicts with name, min_count, max_count. Default: Source and Target
                for directed types, one role Participants (at least 2) for undirected ones.
        Returns:
            rtid
        """

        name = (name or "").strip()
        if not name:
            raise RelationsError(tr("A relation type needs a name."))
        if roles is None:
            if directed:
                roles = [tr("Source"), tr("Target")]
            else:
                roles = [{'name': tr("Participants"), 'min_count': 2}]
        if not roles:
            raise RelationsError(tr("A relation type needs at least one role."))
        with self.write() as cur:
            try:
                cur.execute("INSERT INTO rel_type (name, inverse_name, directed, groupname, color, memo, owner, date) "
                            "VALUES (?,?,?,?,?,?,?,?)",
                            [name, inverse_name if directed else None, int(bool(directed)), groupname, color, memo,
                             self.owner, self.now()])
            except sqlite3.IntegrityError:
                raise DuplicateName(tr("A relation type with this name exists already: ") + name) from None
            rtid = cur.lastrowid
            for i, role in enumerate(roles):
                if isinstance(role, str):
                    role = {'name': role}
                self._insert_role(cur, rtid, role['name'], role.get('min_count', 1), role.get('max_count'),
                                  role.get('sortorder', i))
        return rtid

    def _insert_role(self, cur, rtid, name, min_count=1, max_count=None, sortorder=0) -> int:
        name = (name or "").strip()
        if not name:
            raise RelationsError(tr("A role needs a name."))
        if min_count < 0 or (max_count is not None and max_count < max(min_count, 1)):
            raise RelationsError(tr("Invalid number of members for role: ") + name)
        try:
            cur.execute("INSERT INTO rel_role (rtid, name, sortorder, min_count, max_count) VALUES (?,?,?,?,?)",
                        [rtid, name, sortorder, min_count, max_count])
        except sqlite3.IntegrityError:
            raise DuplicateName(tr("This relation type has a role with this name already: ") + name) from None
        return cur.lastrowid

    def roles(self, rtid: int) -> list[Role]:
        rows = self.conn.execute("SELECT roleid, rtid, name, sortorder, min_count, max_count FROM rel_role "
                                 "WHERE rtid = ? ORDER BY sortorder, roleid", [rtid]).fetchall()
        return [Role(*r) for r in rows]

    def get_role(self, roleid: int) -> Role | None:
        row = self._one("SELECT roleid, rtid, name, sortorder, min_count, max_count FROM rel_role WHERE roleid = ?",
                        [roleid])
        return None if row is None else Role(*row)

    def get_type(self, rtid: int) -> RelType | None:
        row = self._one("SELECT rtid, name, inverse_name, directed, groupname, color, memo, owner, date "
                        "FROM rel_type WHERE rtid = ?", [rtid])
        if row is None:
            return None
        rel_type = RelType(*row)
        rel_type.directed = bool(rel_type.directed)
        rel_type.roles = self.roles(rtid)
        return rel_type

    def find_type(self, name: str) -> RelType | None:
        row = self._one("SELECT rtid FROM rel_type WHERE name = ?", [name])
        return None if row is None else self.get_type(row[0])

    def list_types(self) -> list[RelType]:
        rows = self.conn.execute("SELECT rtid FROM rel_type ORDER BY ifnull(groupname, ''), name").fetchall()
        return [self.get_type(r[0]) for r in rows]

    def update_type(self, rtid: int, **fields) -> None:
        """Change name, inverse_name, directed, groupname, color or memo."""

        unknown = set(fields) - set(TYPE_FIELDS)
        if unknown:
            raise ValueError(f"Unknown fields: {unknown}")
        if 'name' in fields:
            fields['name'] = (fields['name'] or "").strip()
            if not fields['name']:
                raise RelationsError(tr("A relation type needs a name."))
        if 'directed' in fields:
            fields['directed'] = int(bool(fields['directed']))
            if not fields['directed']:
                fields['inverse_name'] = None
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self.write() as cur:
            try:
                cur.execute(f"UPDATE rel_type SET {sets} WHERE rtid = ?", [*fields.values(), rtid])
            except sqlite3.IntegrityError:
                raise DuplicateName(tr("A relation type with this name exists already: ") + fields['name']) from None

    def delete_type(self, rtid: int) -> None:
        """Delete a type and its roles. Refused while relations of this type exist."""

        if self._one("SELECT 1 FROM relation WHERE rtid = ?", [rtid]):
            raise InUse(tr("The relation type is still used by relations."))
        with self.write() as cur:
            cur.execute("DELETE FROM rel_type WHERE rtid = ?", [rtid])

    def merge_types(self, from_rtid: int, into_rtid: int) -> None:
        """Move all relations of one type to another and delete the first (REL-01).
        Roles are matched by name; roles missing in the target are added with min_count 0,
        so that existing relations of the target stay complete."""

        if from_rtid == into_rtid:
            return
        source, target = self.get_type(from_rtid), self.get_type(into_rtid)
        if source is None or target is None:
            raise RelationsError(tr("Relation type not found."))
        with self.write() as cur:
            target_roles = {r.name.casefold(): r.roleid for r in target.roles}
            next_order = max([r.sortorder for r in target.roles], default=0) + 1
            for role in source.roles:
                key = role.name.casefold()
                if key not in target_roles:
                    target_roles[key] = self._insert_role(cur, into_rtid, role.name, 0, role.max_count, next_order)
                    next_order += 1
                cur.execute("UPDATE relation_member SET roleid = ? WHERE roleid = ?", [target_roles[key], role.roleid])
            cur.execute("UPDATE relation SET rtid = ? WHERE rtid = ?", [into_rtid, from_rtid])
            memo = (target.memo or "").strip()
            merged = f"[{tr('Merged from relation type:')} {source.name}]"
            if source.memo:
                merged += "\n" + source.memo.strip()
            cur.execute("UPDATE rel_type SET memo = ? WHERE rtid = ?", [(memo + "\n\n" + merged).strip(), into_rtid])
            cur.execute("DELETE FROM rel_role WHERE rtid = ?", [from_rtid])
            cur.execute("DELETE FROM rel_type WHERE rtid = ?", [from_rtid])

    def add_role(self, rtid: int, name: str, min_count: int = 1, max_count: int | None = None) -> int:
        with self.write() as cur:
            row = cur.execute("SELECT ifnull(max(sortorder), -1) + 1 FROM rel_role WHERE rtid = ?", [rtid]).fetchone()
            return self._insert_role(cur, rtid, name, min_count, max_count, row[0])

    def update_role(self, roleid: int, **fields) -> None:
        unknown = set(fields) - set(ROLE_FIELDS)
        if unknown:
            raise ValueError(f"Unknown fields: {unknown}")
        role = self.get_role(roleid)
        if role is None:
            raise RelationsError(tr("Role not found."))
        min_count = fields.get('min_count', role.min_count)
        max_count = fields.get('max_count', role.max_count)
        if min_count < 0 or (max_count is not None and max_count < max(min_count, 1)):
            raise RelationsError(tr("Invalid number of members for role: ") + role.name)
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self.write() as cur:
            try:
                cur.execute(f"UPDATE rel_role SET {sets} WHERE roleid = ?", [*fields.values(), roleid])
            except sqlite3.IntegrityError:
                raise DuplicateName(tr("This relation type has a role with this name already: ")
                                    + str(fields.get('name'))) from None

    def delete_role(self, roleid: int) -> None:
        if self._one("SELECT 1 FROM relation_member WHERE roleid = ?", [roleid]):
            raise InUse(tr("The role still has members."))
        with self.write() as cur:
            cur.execute("DELETE FROM rel_role WHERE roleid = ?", [roleid])

    # ---- relations (REL-06..15) --------------------------------------------------------

    def create_relation(self, rtid: int, title: str | None = None, memo: str | None = None,
                        status: str = 'hypothesis', weight: float | None = None, origin: str | None = None,
                        members: list | None = None, owner: str | None = None, date: str | None = None) -> int:
        """Create a relation.
        Args:
            members: (role, item_type, item_id) tuples; role is a roleid or a role name
        Returns:
            relid
        """

        if self.get_type(rtid) is None:
            raise RelationsError(tr("Relation type not found."))
        self._check_status_weight(status, weight)
        with self.write() as cur:
            try:
                cur.execute("INSERT INTO relation (rtid, title, memo, status, weight, origin, owner, date) "
                            "VALUES (?,?,?,?,?,?,?,?)",
                            [rtid, title, memo, status, weight, origin, owner or self.owner, date or self.now()])
            except sqlite3.IntegrityError:
                raise DuplicateName(tr("A relation with this origin exists already: ") + str(origin)) from None
            relid = cur.lastrowid
            for role, item_type, item_id in members or []:
                self.add_member(relid, role, item_type, item_id)
        return relid

    @staticmethod
    def _check_status_weight(status, weight):
        if status not in schema.STATUSES:
            raise RelationsError(tr("Unknown status: ") + str(status))
        if weight is not None and not -1 <= weight <= 1:
            raise RelationsError(tr("The weight must lie between -1 and +1."))

    def get_relation(self, relid: int) -> Relation | None:
        row = self._one("SELECT relid, rtid, title, memo, status, weight, incomplete, origin, owner, date "
                        "FROM relation WHERE relid = ?", [relid])
        if row is None:
            return None
        self.sync_text()
        relation = Relation(*row)
        relation.incomplete = bool(relation.incomplete)
        relation.members = self.members(relid)
        relation.evidence = self.evidence(relid)
        return relation

    def update_relation(self, relid: int, **fields) -> None:
        """Change title, memo, status or weight."""

        unknown = set(fields) - set(RELATION_FIELDS)
        if unknown:
            raise ValueError(f"Unknown fields: {unknown}")
        current = self._one("SELECT status, weight FROM relation WHERE relid = ?", [relid])
        if current is None:
            raise RelationsError(tr("Relation not found."))
        self._check_status_weight(fields.get('status', current[0]), fields.get('weight', current[1]))
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self.write() as cur:
            cur.execute(f"UPDATE relation SET {sets} WHERE relid = ?", [*fields.values(), relid])

    def delete_relation(self, relid: int) -> None:
        """Delete a relation; triggers remove its members, its evidence and its meta-memberships."""

        with self.write() as cur:
            cur.execute("DELETE FROM relation WHERE relid = ?", [relid])

    def list_relations(self, rtid: int | None = None, status: str | None = None,
                       item: tuple[str, int] | None = None, fid: int | None = None,
                       incomplete: bool | None = None) -> list[RelationSummary]:
        """Relations with member, evidence and source counts, filtered (REL-11, REL-20).
        Args:
            item: (item_type, item_id) that must be a member
            fid: source that must hold evidence or a member coding or passage
        """

        where, params = [], []
        if rtid is not None:
            where.append("r.rtid = ?")
            params.append(rtid)
        if status is not None:
            where.append("r.status = ?")
            params.append(status)
        if incomplete is not None:
            where.append("r.incomplete = ?")
            params.append(int(incomplete))
        if item is not None:
            where.append("EXISTS (SELECT 1 FROM relation_member m WHERE m.relid = r.relid "
                         "AND m.item_type = ? AND m.item_id = ?)")
            params += list(item)
        if fid is not None:
            where.append("""(EXISTS (SELECT 1 FROM relation_evidence e JOIN rel_passage p ON p.psid = e.psid
                    WHERE e.relid = r.relid AND p.fid = ?)
                OR EXISTS (SELECT 1 FROM relation_member m WHERE m.relid = r.relid AND (
                    (m.item_type = 'ctid' AND m.item_id IN (SELECT ctid FROM code_text WHERE fid = ?))
                    OR (m.item_type = 'imid' AND m.item_id IN (SELECT imid FROM code_image WHERE id = ?))
                    OR (m.item_type = 'avid' AND m.item_id IN (SELECT avid FROM code_av WHERE id = ?))
                    OR (m.item_type = 'passage' AND m.item_id IN (SELECT psid FROM rel_passage WHERE fid = ?)))))""")
            params += [fid] * 5
        sql = """SELECT r.relid, r.rtid, t.name, r.title, r.status, r.weight, r.incomplete,
            (SELECT count(*) FROM relation_member m WHERE m.relid = r.relid),
            (SELECT count(*) FROM relation_evidence e WHERE e.relid = r.relid),
            (SELECT count(DISTINCT p.fid) FROM relation_evidence e JOIN rel_passage p ON p.psid = e.psid
                WHERE e.relid = r.relid)
            FROM relation r JOIN rel_type t ON t.rtid = r.rtid"""
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY t.name, ifnull(r.title, ''), r.relid"
        rows = self.conn.execute(sql, params).fetchall()
        return [RelationSummary(r[0], r[1], r[2], r[3], r[4], r[5], bool(r[6]), r[7], r[8], r[9]) for r in rows]

    # ---- members (REL-07, REL-08, REL-12) ---------------------------------------------

    def _resolve_role(self, relid: int, role) -> Role:
        rtid_row = self._one("SELECT rtid FROM relation WHERE relid = ?", [relid])
        if rtid_row is None:
            raise RelationsError(tr("Relation not found."))
        for r in self.roles(rtid_row[0]):
            if r.roleid == role or (isinstance(role, str) and r.name == role):
                return r
        raise InvalidItem(tr("The role does not belong to the relation's type: ") + str(role))

    def add_member(self, relid: int, role, item_type: str, item_id: int) -> int:
        """Add a member in a role; adding it a second time returns the existing member.
        Args:
            role: roleid or role name
        Returns:
            rmid
        """

        role_ = self._resolve_role(relid, role)
        if not self.item_exists(item_type, item_id):
            raise InvalidItem(tr("The item does not exist: ") + f"{item_type} {item_id}")
        if item_type == 'relation' and item_id == relid:
            raise InvalidItem(tr("A relation cannot be a member of itself."))
        existing = self._one("SELECT rmid FROM relation_member WHERE relid = ? AND roleid = ? AND item_type = ? "
                             "AND item_id = ?", [relid, role_.roleid, item_type, item_id])
        if existing:
            return existing[0]
        if role_.max_count is not None:
            count = self._one("SELECT count(*) FROM relation_member WHERE relid = ? AND roleid = ?",
                              [relid, role_.roleid])[0]
            if count >= role_.max_count:
                raise InvalidItem(tr("The role is full: ") + role_.name)
        with self.write() as cur:
            cur.execute("INSERT INTO relation_member (relid, roleid, item_type, item_id, owner, date) "
                        "VALUES (?,?,?,?,?,?)", [relid, role_.roleid, item_type, item_id, self.owner, self.now()])
            return cur.lastrowid

    def remove_member(self, rmid: int) -> None:
        with self.write() as cur:
            cur.execute("DELETE FROM relation_member WHERE rmid = ?", [rmid])

    def members(self, relid: int) -> list[Member]:
        rows = self.conn.execute("""SELECT m.rmid, m.relid, m.roleid, m.item_type, m.item_id, m.owner, m.date
            FROM relation_member m JOIN rel_role r ON r.roleid = m.roleid
            WHERE m.relid = ? ORDER BY r.sortorder, m.rmid""", [relid]).fetchall()
        return [Member(*r) for r in rows]

    # ---- passages (DAT-01) -----------------------------------------------------------

    def add_passage(self, fid: int, kind: str, pos0: int | None = None, pos1: int | None = None,
                    x1: int | None = None, y1: int | None = None, width: int | None = None,
                    height: int | None = None, pdf_page: int | None = None, seltext: str | None = None,
                    owner: str | None = None, date: str | None = None) -> int:
        """Store a location in a source; an identical existing passage is reused.
        Text passages take their seltext from the source text.
        Returns:
            psid
        """

        if kind not in schema.PASSAGE_KINDS:
            raise InvalidItem(tr("Unknown passage kind: ") + str(kind))
        src = self._one("SELECT fulltext FROM source WHERE id = ?", [fid])
        if src is None:
            raise InvalidItem(tr("The source does not exist: ") + str(fid))
        if kind in ('text', 'av'):
            if pos0 is None or pos1 is None or pos0 < 0 or pos1 <= pos0:
                raise InvalidItem(tr("Invalid passage position."))
        if kind == 'text':
            text = src[0] or ""
            if pos1 > len(text):
                raise InvalidItem(tr("Invalid passage position."))
            seltext = text[pos0:pos1]
        if kind == 'image' and (x1 is None or y1 is None or not width or not height):
            raise InvalidItem(tr("Invalid passage area."))
        self.sync_text()
        existing = self._one("""SELECT psid FROM rel_passage WHERE fid = ? AND kind = ? AND pos0 IS ? AND pos1 IS ?
            AND x1 IS ? AND y1 IS ? AND width IS ? AND height IS ? AND pdf_page IS ?""",
                             [fid, kind, pos0, pos1, x1, y1, width, height, pdf_page])
        if existing:
            return existing[0]
        with self.write() as cur:
            cur.execute(f"INSERT INTO rel_passage ({_PASSAGE_COLS[6:]}) VALUES (?,?,?,?,?,?,?,?,?,?,0,?,?)",
                        [fid, kind, pos0, pos1, x1, y1, width, height, pdf_page, seltext, owner or self.owner,
                         date or self.now()])
            return cur.lastrowid

    def passage_for_coding(self, item_type: str, item_id: int) -> int:
        """Passage at the same place as a coding (REL-09: a coded place becomes evidence)."""

        if item_type == 'ctid':
            row = self._one("SELECT fid, pos0, pos1 FROM code_text WHERE ctid = ?", [item_id])
            if row:
                return self.add_passage(row[0], 'text', row[1], row[2])
        elif item_type == 'imid':
            row = self._one("SELECT id, x1, y1, width, height, pdf_page FROM code_image WHERE imid = ?", [item_id])
            if row:
                return self.add_passage(row[0], 'image', x1=row[1], y1=row[2], width=row[3], height=row[4],
                                        pdf_page=row[5])
        elif item_type == 'avid':
            row = self._one("SELECT id, pos0, pos1 FROM code_av WHERE avid = ?", [item_id])
            if row:
                return self.add_passage(row[0], 'av', row[1], row[2])
        else:
            raise InvalidItem(tr("Unknown item type: ") + str(item_type))
        raise InvalidItem(tr("The item does not exist: ") + f"{item_type} {item_id}")

    def get_passage(self, psid: int) -> Passage | None:
        self.sync_text()
        row = self._one(f"SELECT {_PASSAGE_COLS} FROM rel_passage WHERE psid = ?", [psid])
        return None if row is None else _passage(row)

    def passages(self, fid: int | None = None, needs_review: bool | None = None) -> list[Passage]:
        self.sync_text()
        where, params = [], []
        if fid is not None:
            where.append("fid = ?")
            params.append(fid)
        if needs_review is not None:
            where.append("needs_review = ?")
            params.append(int(needs_review))
        sql = f"SELECT {_PASSAGE_COLS} FROM rel_passage"
        if where:
            sql += " WHERE " + " AND ".join(where)
        return [_passage(r) for r in self.conn.execute(sql + " ORDER BY fid, pos0, psid", params).fetchall()]

    def set_text_passage(self, psid: int, pos0: int, pos1: int) -> None:
        """Place a text passage by hand; clears needs_review."""

        row = self._one("SELECT s.fulltext FROM rel_passage p JOIN source s ON s.id = p.fid "
                        "WHERE p.psid = ? AND p.kind = 'text'", [psid])
        if row is None:
            raise InvalidItem(tr("Text passage not found."))
        text = row[0] or ""
        if pos0 < 0 or pos1 <= pos0 or pos1 > len(text):
            raise InvalidItem(tr("Invalid passage position."))
        with self.write() as cur:
            cur.execute("UPDATE rel_passage SET pos0 = ?, pos1 = ?, seltext = ?, needs_review = 0 WHERE psid = ?",
                        [pos0, pos1, text[pos0:pos1], psid])

    def delete_passage(self, psid: int) -> None:
        with self.write() as cur:
            cur.execute("DELETE FROM rel_passage WHERE psid = ?", [psid])

    # ---- evidence (REL-10) -----------------------------------------------------------

    def add_evidence(self, relid: int, psid: int, comment: str | None = None) -> int:
        if self._one("SELECT 1 FROM relation WHERE relid = ?", [relid]) is None:
            raise RelationsError(tr("Relation not found."))
        if not self.item_exists('passage', psid):
            raise InvalidItem(tr("The passage does not exist: ") + str(psid))
        existing = self._one("SELECT reid FROM relation_evidence WHERE relid = ? AND psid = ?", [relid, psid])
        if existing:
            return existing[0]
        with self.write() as cur:
            cur.execute("INSERT INTO relation_evidence (relid, psid, comment, owner, date) VALUES (?,?,?,?,?)",
                        [relid, psid, comment, self.owner, self.now()])
            return cur.lastrowid

    def set_evidence_comment(self, reid: int, comment: str | None) -> None:
        with self.write() as cur:
            cur.execute("UPDATE relation_evidence SET comment = ? WHERE reid = ?", [comment, reid])

    def remove_evidence(self, reid: int) -> None:
        with self.write() as cur:
            cur.execute("DELETE FROM relation_evidence WHERE reid = ?", [reid])

    def evidence(self, relid: int) -> list[Evidence]:
        rows = self.conn.execute("""SELECT e.reid, e.relid, e.psid, e.comment, e.owner, e.date
            FROM relation_evidence e JOIN rel_passage p ON p.psid = e.psid
            WHERE e.relid = ? ORDER BY p.fid, p.pos0, e.reid""", [relid]).fetchall()
        result = []
        for r in rows:
            ev = Evidence(*r)
            ev.passage = self.get_passage(ev.psid)
            result.append(ev)
        return result

    # ---- queries (REL-21) -------------------------------------------------------------

    def relations_for_item(self, item_type: str, item_id: int, include_codings: bool = True) -> list[ItemRelation]:
        """All relations an item takes part in, with the role (Steckbrief, REL-21).
        For a code, relations whose members are codings of that code count too."""

        members = [(item_type, item_id)]
        if item_type == 'code' and include_codings:
            for table, col, kind in (('code_text', 'ctid', 'ctid'), ('code_image', 'imid', 'imid'),
                                     ('code_av', 'avid', 'avid')):
                members += [(kind, r[0]) for r in
                            self.conn.execute(f"SELECT {col} FROM {table} WHERE cid = ?", [item_id])]
        result = []
        for kind, id_ in members:
            rows = self.conn.execute("""SELECT r.relid, t.name, ro.name FROM relation_member m
                JOIN relation r ON r.relid = m.relid JOIN rel_type t ON t.rtid = r.rtid
                JOIN rel_role ro ON ro.roleid = m.roleid
                WHERE m.item_type = ? AND m.item_id = ? ORDER BY t.name, r.relid""", [kind, id_]).fetchall()
            result += [ItemRelation(r[0], r[1], r[2], kind, id_) for r in rows]
        return result

    def item_label(self, item_type: str, item_id: int) -> str:
        """Short readable name of a member, for lists and messages."""

        if item_type == 'code':
            row = self._one("SELECT name FROM code_name WHERE cid = ?", [item_id])
        elif item_type == 'category':
            row = self._one("SELECT name FROM code_cat WHERE catid = ?", [item_id])
        elif item_type == 'ctid':
            row = self._one("SELECT c.name || ': ' || substr(t.seltext, 1, 60) FROM code_text t "
                            "JOIN code_name c ON c.cid = t.cid WHERE t.ctid = ?", [item_id])
        elif item_type in ('imid', 'avid'):
            table, col = schema.ITEM_TABLES[item_type]
            row = self._one(f"SELECT c.name || ' (' || s.name || ')' FROM {table} t JOIN code_name c ON c.cid = t.cid "
                            f"JOIN source s ON s.id = t.id WHERE t.{col} = ?", [item_id])
        elif item_type == 'passage':
            row = self._one("SELECT s.name || ': ' || ifnull(substr(p.seltext, 1, 60), p.kind) FROM rel_passage p "
                            "JOIN source s ON s.id = p.fid WHERE p.psid = ?", [item_id])
        elif item_type == 'relation':
            row = self._one("SELECT t.name || ifnull(': ' || r.title, '') FROM relation r "
                            "JOIN rel_type t ON t.rtid = r.rtid WHERE r.relid = ?", [item_id])
        else:
            row = None
        return row[0] if row and row[0] is not None else f"{item_type} {item_id}"

    # ---- maintenance (DAT-03, REL-13) ---------------------------------------------------

    def repoint_members(self, item_type: str, old_id: int, new_id: int) -> int:
        """Move memberships from one item to another; a membership the new item already has
        in the same role of the same relation is not duplicated. Returns the moved count."""

        if old_id == new_id:
            return 0
        moved = 0
        with self.write() as cur:
            rows = cur.execute("SELECT rmid, relid, roleid FROM relation_member WHERE item_type = ? AND item_id = ?",
                               [item_type, old_id]).fetchall()
            for rmid, relid, roleid in rows:
                twin = cur.execute("SELECT 1 FROM relation_member WHERE relid = ? AND roleid = ? AND item_type = ? "
                                   "AND item_id = ?", [relid, roleid, item_type, new_id]).fetchone()
                if twin:
                    cur.execute("DELETE FROM relation_member WHERE rmid = ?", [rmid])
                else:
                    cur.execute("UPDATE relation_member SET item_id = ? WHERE rmid = ?", [new_id, rmid])
                    moved += 1
        return moved

    def recompute_incomplete(self) -> None:
        with self.write() as cur:
            cur.execute(f"UPDATE relation SET incomplete = {schema._INCOMPLETE}")

    def sweep_orphans(self) -> dict[str, int]:
        """Remove references to rows that no longer exist (a safety net for projects where
        the triggers were missing for a while). Relations themselves are never deleted."""

        removed = {}
        with self.write() as cur:
            cur.execute("DELETE FROM rel_passage WHERE fid NOT IN (SELECT id FROM source)")
            removed['passages'] = cur.rowcount
            count = 0
            for item_type, (table, col) in schema.ITEM_TABLES.items():
                cur.execute(f"DELETE FROM relation_member WHERE item_type = ? AND item_id NOT IN "
                            f"(SELECT {col} FROM {table})", [item_type])
                count += cur.rowcount
            cur.execute("DELETE FROM relation_member WHERE item_type NOT IN ("
                        + ",".join("?" * len(schema.ITEM_TABLES)) + ")", list(schema.ITEM_TABLES))
            count += cur.rowcount
            cur.execute("DELETE FROM relation_member WHERE relid NOT IN (SELECT relid FROM relation) "
                        "OR roleid NOT IN (SELECT roleid FROM rel_role)")
            count += cur.rowcount
            removed['members'] = count
            cur.execute("DELETE FROM relation_evidence WHERE relid NOT IN (SELECT relid FROM relation) "
                        "OR psid NOT IN (SELECT psid FROM rel_passage)")
            removed['evidence'] = cur.rowcount
            cur.execute("DELETE FROM rel_text_pending WHERE fid NOT IN (SELECT id FROM source)")
            cur.execute(f"UPDATE relation SET incomplete = {schema._INCOMPLETE}")
        return removed
