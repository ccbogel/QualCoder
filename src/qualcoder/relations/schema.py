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

"""Tables and triggers of level 2 (DAT-01, DAT-02).

The tables are created once by fork migration 1 (fork_migrations.py). The triggers are
(re)created on every project open by ensure_triggers(): an upstream upgrade that rebuilds
a table drops the triggers on it, and the triggers must also exist in projects that were
last opened by vanilla QualCoder.

The triggers keep level 2 consistent no matter who deletes or edits: the fork, vanilla
QualCoder or a SQL tool. Nothing here uses PRAGMA foreign_keys, which QualCoder leaves off.
"""

import sqlite3

# Item types a relation member can point to, with the table and id column that holds them.
ITEM_TABLES = {
    'code': ('code_name', 'cid'),
    'category': ('code_cat', 'catid'),
    'ctid': ('code_text', 'ctid'),
    'imid': ('code_image', 'imid'),
    'avid': ('code_av', 'avid'),
    'passage': ('rel_passage', 'psid'),
    'relation': ('relation', 'relid'),
}
PASSAGE_KINDS = ('text', 'image', 'av')
STATUSES = ('hypothesis', 'supported', 'rejected')

TABLES_V1 = [
    """CREATE TABLE rel_type (
        rtid INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        inverse_name TEXT,
        directed INTEGER NOT NULL DEFAULT 1,
        groupname TEXT,
        color TEXT,
        memo TEXT,
        owner TEXT, date TEXT)""",
    """CREATE TABLE rel_role (
        roleid INTEGER PRIMARY KEY AUTOINCREMENT,
        rtid INTEGER NOT NULL,
        name TEXT NOT NULL,
        sortorder INTEGER NOT NULL DEFAULT 0,
        min_count INTEGER NOT NULL DEFAULT 1,
        max_count INTEGER,
        UNIQUE (rtid, name))""",
    "CREATE INDEX idx_rel_role_rtid ON rel_role (rtid)",
    """CREATE TABLE relation (
        relid INTEGER PRIMARY KEY AUTOINCREMENT,
        rtid INTEGER NOT NULL,
        title TEXT,
        memo TEXT,
        status TEXT NOT NULL DEFAULT 'hypothesis',
        weight REAL,
        incomplete INTEGER NOT NULL DEFAULT 0,
        origin TEXT UNIQUE,
        owner TEXT, date TEXT)""",
    "CREATE INDEX idx_relation_rtid ON relation (rtid)",
    """CREATE TABLE rel_passage (
        psid INTEGER PRIMARY KEY AUTOINCREMENT,
        fid INTEGER NOT NULL,
        kind TEXT NOT NULL,
        pos0 INTEGER, pos1 INTEGER,
        x1 INTEGER, y1 INTEGER, width INTEGER, height INTEGER, pdf_page INTEGER,
        seltext TEXT,
        needs_review INTEGER NOT NULL DEFAULT 0,
        owner TEXT, date TEXT)""",
    "CREATE INDEX idx_rel_passage_fid ON rel_passage (fid)",
    """CREATE TABLE relation_member (
        rmid INTEGER PRIMARY KEY AUTOINCREMENT,
        relid INTEGER NOT NULL,
        roleid INTEGER NOT NULL,
        item_type TEXT NOT NULL,
        item_id INTEGER NOT NULL,
        owner TEXT, date TEXT,
        UNIQUE (relid, roleid, item_type, item_id))""",
    "CREATE INDEX idx_relation_member_item ON relation_member (item_type, item_id)",
    "CREATE INDEX idx_relation_member_role ON relation_member (roleid)",
    """CREATE TABLE relation_evidence (
        reid INTEGER PRIMARY KEY AUTOINCREMENT,
        relid INTEGER NOT NULL,
        psid INTEGER NOT NULL,
        comment TEXT,
        owner TEXT, date TEXT,
        UNIQUE (relid, psid))""",
    "CREATE INDEX idx_relation_evidence_psid ON relation_evidence (psid)",
    # Text of a source as it was before the first edit that has not yet been applied to
    # the passages of that source (filled by a trigger, emptied by text_anchor.py).
    """CREATE TABLE rel_text_pending (
        fid INTEGER PRIMARY KEY,
        old_text TEXT,
        date TEXT)""",
]

# Bump when a trigger changes: ensure_triggers() then drops and recreates all of them.
TRIGGER_VERSION = 1

_INCOMPLETE = """EXISTS (SELECT 1 FROM rel_role ro WHERE ro.rtid = relation.rtid AND ro.min_count >
    (SELECT count(*) FROM relation_member m WHERE m.relid = relation.relid AND m.roleid = ro.roleid))"""

TRIGGERS = {
    # REL-13: deleting an item removes only its memberships.
    'fork_code_name_delete': """AFTER DELETE ON code_name BEGIN
        DELETE FROM relation_member WHERE item_type = 'code' AND item_id = OLD.cid; END""",
    'fork_code_cat_delete': """AFTER DELETE ON code_cat BEGIN
        DELETE FROM relation_member WHERE item_type = 'category' AND item_id = OLD.catid; END""",
    'fork_code_text_delete': """AFTER DELETE ON code_text BEGIN
        DELETE FROM relation_member WHERE item_type = 'ctid' AND item_id = OLD.ctid; END""",
    'fork_code_image_delete': """AFTER DELETE ON code_image BEGIN
        DELETE FROM relation_member WHERE item_type = 'imid' AND item_id = OLD.imid; END""",
    'fork_code_av_delete': """AFTER DELETE ON code_av BEGIN
        DELETE FROM relation_member WHERE item_type = 'avid' AND item_id = OLD.avid; END""",
    'fork_source_delete': """AFTER DELETE ON source BEGIN
        DELETE FROM rel_passage WHERE fid = OLD.id;
        DELETE FROM rel_text_pending WHERE fid = OLD.id; END""",
    'fork_rel_passage_delete': """AFTER DELETE ON rel_passage BEGIN
        DELETE FROM relation_evidence WHERE psid = OLD.psid;
        DELETE FROM relation_member WHERE item_type = 'passage' AND item_id = OLD.psid; END""",
    'fork_relation_delete': """AFTER DELETE ON relation BEGIN
        DELETE FROM relation_member WHERE relid = OLD.relid;
        DELETE FROM relation_evidence WHERE relid = OLD.relid;
        DELETE FROM relation_member WHERE item_type = 'relation' AND item_id = OLD.relid; END""",
    # A type or role in use cannot be deleted; relations are never deleted silently.
    'fork_rel_type_delete_guard': """BEFORE DELETE ON rel_type BEGIN
        SELECT RAISE(ABORT, 'relation type is in use')
        WHERE EXISTS (SELECT 1 FROM relation WHERE rtid = OLD.rtid); END""",
    'fork_rel_type_delete': """AFTER DELETE ON rel_type BEGIN
        DELETE FROM rel_role WHERE rtid = OLD.rtid; END""",
    'fork_rel_role_delete_guard': """BEFORE DELETE ON rel_role BEGIN
        SELECT RAISE(ABORT, 'relation role is in use')
        WHERE EXISTS (SELECT 1 FROM relation_member WHERE roleid = OLD.roleid); END""",
    # REL-13: incomplete = a role has fewer members than its min_count.
    'fork_member_insert': f"""AFTER INSERT ON relation_member BEGIN
        UPDATE relation SET incomplete = {_INCOMPLETE} WHERE relid = NEW.relid; END""",
    'fork_member_delete': f"""AFTER DELETE ON relation_member BEGIN
        UPDATE relation SET incomplete = {_INCOMPLETE} WHERE relid = OLD.relid; END""",
    'fork_member_update': f"""AFTER UPDATE OF relid, roleid ON relation_member BEGIN
        UPDATE relation SET incomplete = {_INCOMPLETE} WHERE relid IN (OLD.relid, NEW.relid); END""",
    'fork_relation_insert': f"""AFTER INSERT ON relation BEGIN
        UPDATE relation SET incomplete = {_INCOMPLETE} WHERE relid = NEW.relid; END""",
    'fork_relation_type_change': f"""AFTER UPDATE OF rtid ON relation BEGIN
        UPDATE relation SET incomplete = {_INCOMPLETE} WHERE relid = NEW.relid; END""",
    'fork_role_insert': f"""AFTER INSERT ON rel_role BEGIN
        UPDATE relation SET incomplete = {_INCOMPLETE} WHERE rtid = NEW.rtid; END""",
    'fork_role_update': f"""AFTER UPDATE OF min_count, rtid ON rel_role BEGIN
        UPDATE relation SET incomplete = {_INCOMPLETE} WHERE rtid IN (OLD.rtid, NEW.rtid); END""",
    'fork_role_delete': f"""AFTER DELETE ON rel_role BEGIN
        UPDATE relation SET incomplete = {_INCOMPLETE} WHERE rtid = OLD.rtid; END""",
    # DAT-04: remember the text before an edit, so passage positions can follow it.
    # Covers every place that edits text, in the fork and in vanilla QualCoder.
    'fork_source_text_update': """AFTER UPDATE OF fulltext ON source
        WHEN OLD.fulltext IS NOT NEW.fulltext
        AND EXISTS (SELECT 1 FROM rel_passage WHERE fid = NEW.id AND kind = 'text') BEGIN
        INSERT OR IGNORE INTO rel_text_pending (fid, old_text, date)
        VALUES (NEW.id, OLD.fulltext, datetime('now')); END""",
}


def create_tables(conn: sqlite3.Connection) -> None:
    """Create the level 2 tables (fork migration 1). The caller handles the transaction."""

    for ddl in TABLES_V1:
        conn.execute(ddl)


def ensure_meta_table(conn: sqlite3.Connection) -> None:
    """fork_meta holds the fork's own versions; project.databaseversion stays upstream's."""

    conn.execute("CREATE TABLE IF NOT EXISTS fork_meta (key TEXT PRIMARY KEY, value TEXT)")


def meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    """Read one value from fork_meta, None if the key or the table is missing."""

    try:
        row = conn.execute("SELECT value FROM fork_meta WHERE key = ?", [key]).fetchone()
    except sqlite3.OperationalError:
        return None
    return None if row is None else row[0]


def meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Write one value to fork_meta (inside the caller's transaction)."""

    conn.execute("INSERT INTO fork_meta (key, value) VALUES (?, ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value", [key, value])


def tables_exist(conn: sqlite3.Connection) -> bool:
    """True when fork migration 1 has created the level 2 tables."""

    row = conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name IN "
                       "('rel_type', 'rel_role', 'relation', 'rel_passage', 'relation_member', "
                       "'relation_evidence', 'rel_text_pending')").fetchone()
    return row[0] == 7


def ensure_triggers(conn: sqlite3.Connection) -> int:
    """Create missing triggers; recreate all of them when TRIGGER_VERSION changed.
    Args:
        conn: project connection, inside the caller's transaction
    Returns:
        number of triggers created
    """

    existing = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'fork_%'")}
    if meta_get(conn, 'trigger_version') != str(TRIGGER_VERSION):
        for name in existing:
            conn.execute(f'DROP TRIGGER IF EXISTS "{name}"')
        existing = set()
        meta_set(conn, 'trigger_version', str(TRIGGER_VERSION))
    created = 0
    for name, body in TRIGGERS.items():
        if name not in existing:
            conn.execute(f'CREATE TRIGGER IF NOT EXISTS "{name}" {body}')
            created += 1
    return created
