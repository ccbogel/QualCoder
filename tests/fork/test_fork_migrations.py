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

"""DAT-05, DAT-06: versioned fork migrations with a backup before them."""

import sqlite3
from types import SimpleNamespace

from qualcoder import fork_migrations
from qualcoder.relations import schema


def backups(project):
    return sorted(project.parent.glob(f"{project.name[:-4]}_BKUP_fork_*.sqlite"))


def test_first_open_backs_up_then_migrates(qda_project):
    project, conn = qda_project
    conn.execute("insert into code_cat (name) values ('vorher')")
    conn.commit()
    messages = []
    assert fork_migrations.run_migrations(conn, str(project), log=messages.append)
    assert fork_migrations.schema_version(conn) == fork_migrations.LATEST
    assert schema.tables_exist(conn)
    [backup] = backups(project)
    assert backup.name.endswith("_fork-v0.sqlite")
    with sqlite3.connect(backup) as copy:
        assert copy.execute("select name from code_cat").fetchall() == [('vorher',)]
        assert copy.execute("select name from sqlite_master where name = 'relation'").fetchone() is None
    assert any("Backup" in m for m in messages)
    # nothing pending on the next open: no second backup
    assert fork_migrations.run_migrations(conn, str(project))
    assert len(backups(project)) == 1
    assert conn.execute("select databaseversion from project").fetchone()[0] == "v18"


def test_failing_migration_changes_nothing(qda_project, monkeypatch):
    project, conn = qda_project

    def broken(c):
        schema.create_tables(c)
        raise RuntimeError("boom")

    monkeypatch.setattr(fork_migrations, 'MIGRATIONS', [(1, "broken", broken)])
    messages = []
    assert not fork_migrations.run_migrations(conn, str(project), log=messages.append)
    assert not schema.tables_exist(conn)
    assert fork_migrations.schema_version(conn) == 0
    assert "boom" in messages[-1]


def test_no_backup_no_migration(qda_project, monkeypatch):
    project, conn = qda_project

    def fail(*args):
        raise OSError("read-only")

    monkeypatch.setattr(fork_migrations, 'backup_database', fail)
    messages = []
    assert not fork_migrations.run_migrations(conn, str(project), log=messages.append)
    assert not schema.tables_exist(conn) and "read-only" in messages[-1]


def test_newer_fork_schema_is_left_alone(qda_project):
    project, conn = qda_project
    schema.ensure_meta_table(conn)
    schema.meta_set(conn, 'schema_version', str(fork_migrations.LATEST + 5))
    conn.commit()
    messages = []
    assert not fork_migrations.run_migrations(conn, str(project), log=messages.append)
    assert not schema.tables_exist(conn) and "newer version" in messages[0]


def test_backup_before_upstream_upgrade_of_old_project(qda_project):
    project, conn = qda_project
    app = SimpleNamespace(conn=conn, project_path=str(project))
    assert fork_migrations.before_upstream_upgrades(app) is None  # v18: nothing to upgrade
    conn.execute("update project set databaseversion = 'v12'")
    conn.commit()
    target = fork_migrations.before_upstream_upgrades(app)
    assert target.name.endswith("_qualcoder-v12.sqlite") and target.exists()
    fork_migrations.before_upstream_upgrades(app)  # same second: a second, numbered file
    assert len(backups(project)) == 2
    app.conn = None
    assert fork_migrations.before_upstream_upgrades(app) is None  # errors never escape


def test_on_project_open_never_raises(qda_project, monkeypatch):
    project, conn = qda_project
    app = SimpleNamespace(conn=conn, project_path=str(project), settings={'codername': 'x', 'language': 'de'})
    assert 'error' not in fork_migrations.on_project_open(app, "yes")
    assert backups(project) == []  # new project: no backup
    monkeypatch.setattr(fork_migrations, 'maintain', lambda *a: 1 / 0)
    assert 'error' in fork_migrations.on_project_open(app)
    monkeypatch.setattr(fork_migrations, 'run_migrations', lambda *a, **k: False)
    assert fork_migrations.on_project_open(app) == {'error': 'migration'}


def test_maintenance_failure_is_rolled_back(rel_project, monkeypatch):
    _, conn, _ = rel_project
    monkeypatch.setattr(fork_migrations.coded_links, 'sync', lambda *a: 1 / 0)
    conn.execute("drop trigger fork_code_name_delete")
    conn.commit()
    messages = []
    assert 'error' in fork_migrations.maintain(conn, 'tester', messages.append)
    assert conn.execute("select 1 from sqlite_master where name = 'fork_code_name_delete'").fetchone() is None
    assert messages


def test_german_strings(qda_project):
    from qualcoder import fork_i18n
    try:
        fork_i18n.set_language("de")
        assert fork_i18n.tr("Source") == "Quelle"
        fork_i18n.set_language("xx")
        assert fork_i18n.tr("Source") == "Source"
    finally:
        fork_i18n.set_language("en")


def test_every_fork_string_has_a_german_translation():
    """CLAUDE.md: new strings are translatable into German and English."""
    import subprocess
    import sys
    from pathlib import Path
    tool = Path(__file__).resolve().parents[2] / "tools" / "build_fork_i18n.py"
    result = subprocess.run([sys.executable, str(tool), "--check"], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout
