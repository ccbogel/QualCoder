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

"""Versioned database migrations of the fork (DAT-05, DAT-06) and the work done on every
project open.

QualCoder's own upgrades (v2..v18) run first in MainWindow._open_project_steps; the fork's
migrations run after them. Their version is kept in fork_meta.schema_version, never in
project.databaseversion, so vanilla QualCoder still opens fork projects.

Before a migration runs, data.qda is copied (sqlite3 backup API) to
<project>_BKUP_fork_<date>_<time>_<reason>.sqlite next to the project folder. QualCoder backs
up only after its own upgrades, so the fork also makes a copy before them when an older
project is opened (before_upstream_upgrades). Each migration runs in its own transaction;
a failing migration is rolled back and stops the later ones.

Two FORK-HOOKs in __main__.py call before_upstream_upgrades() and on_project_open().
Both catch every error: a fork problem must never stop a project from opening.
"""

import datetime
import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path

from .fork_i18n import set_language, tr
from .relations import coded_links, schema, text_anchor
from .relations.model import RelationsModel

logger = logging.getLogger(__name__)

UPSTREAM_DB_VERSION = 18  # project.databaseversion that the fork's base commit writes


def _migration_1(conn: sqlite3.Connection) -> None:
    """Level 2 tables (DAT-01)."""
    schema.create_tables(conn)


# (version, description, function); append only, never change a released migration
MIGRATIONS: list[tuple[int, str, Callable[[sqlite3.Connection], None]]] = [
    (1, "relation tables", _migration_1),
]
LATEST = MIGRATIONS[-1][0]


def schema_version(conn: sqlite3.Connection) -> int:
    value = schema.meta_get(conn, 'schema_version')
    return int(value) if value else 0


def upstream_version(conn: sqlite3.Connection) -> int | None:
    """Number of project.databaseversion ('v18' -> 18), None if unreadable."""

    try:
        row = conn.execute("SELECT databaseversion FROM project").fetchone()
        return int(str(row[0]).strip().lstrip('vV'))
    except (sqlite3.Error, TypeError, ValueError):
        return None


def backup_database(conn: sqlite3.Connection, project_path: str, reason: str) -> Path:
    """Copy data.qda to a timestamped file next to the project folder.
    Raises OSError or sqlite3.Error when the copy fails."""

    project = Path(project_path)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    name = project.name[:-4] if project.name.lower().endswith(".qda") else project.name
    target = project.parent / f"{name}_BKUP_fork_{stamp}_{reason}.sqlite"
    n = 1
    while target.exists():
        n += 1
        target = project.parent / f"{name}_BKUP_fork_{stamp}_{reason}_{n}.sqlite"
    if conn.in_transaction:
        conn.commit()
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    return target


def _commit_open_transaction(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:
        conn.commit()


def run_migrations(conn: sqlite3.Connection, project_path: str, make_backup: bool = True,
                   log: Callable[[str], None] = logger.info) -> bool:
    """Bring the fork schema up to LATEST. Returns True when the schema is current."""

    _commit_open_transaction(conn)
    schema.ensure_meta_table(conn)
    _commit_open_transaction(conn)
    version = schema_version(conn)
    if version > LATEST:
        log(tr("This project was saved by a newer version of the program; its relations are left unchanged."))
        return False
    todo = [m for m in MIGRATIONS if m[0] > version]
    if not todo:
        return True
    if make_backup:
        try:
            target = backup_database(conn, project_path, f"fork-v{version}")
            log(tr("Backup before the relations database update: ") + str(target))
        except (OSError, sqlite3.Error) as err:
            logger.exception("Fork backup failed")
            log(tr("No backup possible, the relations database update was skipped: ") + str(err))
            return False
    for number, description, function in todo:
        try:
            conn.execute("BEGIN IMMEDIATE")
            function(conn)
            schema.meta_set(conn, 'schema_version', str(number))
            conn.commit()
            log(tr("Relations database update: ") + f"{number} ({description})")
        except Exception as err:
            conn.rollback()
            logger.exception(f"Fork migration {number} failed")
            log(tr("Relations database update failed, nothing was changed: ") + f"{number}: {err}")
            return False
    return True


def _journal(conn: sqlite3.Connection, text: str, owner: str) -> None:
    now = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    base = tr("Relations update") + " " + now
    name, n = base, 1
    while conn.execute("SELECT 1 FROM journal WHERE name = ?", [name]).fetchone():
        n += 1
        name = f"{base} ({n})"
    conn.execute("INSERT INTO journal (name, jentry, date, owner) VALUES (?,?,?,?)", [name, text, now, owner])


def maintain(conn: sqlite3.Connection, owner: str, log: Callable[[str], None] = logger.info) -> dict:
    """Work done on every open, in one transaction: triggers (DAT-02), text edits (DAT-04),
    orphans, coded_links (REL-14). Returns counts for tests and messages."""

    _commit_open_transaction(conn)
    report = {}
    try:
        conn.execute("BEGIN IMMEDIATE")
        report['triggers_created'] = schema.ensure_triggers(conn)
        review = text_anchor.apply_pending(conn) + text_anchor.reanchor_all(conn)
        report['needs_review'] = sorted(set(review))
        report['orphans_removed'] = RelationsModel(conn, owner, autocommit=False).sweep_orphans()
        result = coded_links.sync(conn, owner)
        report['coded_links'] = result
        if result.imported or result.new_orphans:
            _journal(conn, coded_links.journal_text(result), owner)
        conn.commit()
    except Exception as err:
        conn.rollback()
        logger.exception("Fork maintenance on open failed")
        log(tr("Relations: checking failed: ") + str(err))
        report['error'] = str(err)
        return report
    if report['needs_review']:
        log(tr("Relations: passages to check after text edits: ") + str(len(report['needs_review'])))
    if result.imported:
        log(tr("Relations: links between coded segments taken over: ") + str(result.imported))
    return report


def before_upstream_upgrades(app, log: Callable[[str], None] | None = None) -> Path | None:
    """FORK-HOOK(DAT-06): back up a project that QualCoder is about to upgrade."""

    log = log or logger.info
    try:
        version = upstream_version(app.conn)
        if version is None or version >= UPSTREAM_DB_VERSION:
            return None
        target = backup_database(app.conn, app.project_path, f"qualcoder-v{version}")
        log(tr("Backup before QualCoder's database update: ") + str(target))
        return target
    except Exception as err:
        logger.exception("Fork backup before upstream upgrades failed")
        log(tr("No backup before QualCoder's database update: ") + str(err))
        return None


def on_project_open(app, newproject: str = "no", log: Callable[[str], None] | None = None) -> dict:
    """FORK-HOOK(DAT-05): fork migrations and maintenance after QualCoder's own upgrades."""

    log = log or logger.info
    try:
        set_language(app.settings.get('language', 'en'))
        owner = app.settings.get('codername', '')
        if not run_migrations(app.conn, app.project_path, make_backup=(newproject != "yes"), log=log):
            return {'error': 'migration'}
        return maintain(app.conn, owner, log)
    except Exception as err:
        logger.exception("Fork on_project_open failed")
        log(tr("Relations could not be prepared: ") + str(err))
        return {'error': str(err)}
