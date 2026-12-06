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

"""DAT-02, REL-13: triggers keep level 2 clean whoever deletes, also vanilla QualCoder (raw SQL)."""

import sqlite3

import pytest

from qualcoder import fork_migrations
from qualcoder.relations import schema


@pytest.fixture
def cause(model, rel_project):
    _, _, ids = rel_project
    rtid = model.create_type("verursacht", roles=["Ursache", "Wirkung"])
    relid = model.create_relation(rtid, members=[
        ("Ursache", 'code', ids['Intransparenz']), ("Ursache", 'ctid', ids['ct_zeitdruck']),
        ("Wirkung", 'code', ids['Vertrauensverlust']), ("Wirkung", 'category', ids['Verhalten']),
        ("Wirkung", 'imid', ids['im_rueckzug']), ("Wirkung", 'avid', ids['av_zeitdruck'])])
    psid = model.add_passage(ids['interview1.txt'], 'text', 0, 4)
    model.add_evidence(relid, psid)
    return relid


def items(model, relid):
    return {(m.item_type, m.item_id) for m in model.members(relid)}


def test_deleting_a_code_removes_only_its_membership(model, rel_project, cause):
    """M1 acceptance: a code delete removes its membership and sets incomplete."""
    _, conn, ids = rel_project
    conn.execute("delete from code_name where cid = ?", [ids['Intransparenz']])  # as vanilla does
    conn.commit()
    assert ('code', ids['Intransparenz']) not in items(model, cause)
    assert not model.get_relation(cause).incomplete  # the coding still holds the role
    conn.execute("delete from code_text where ctid = ?", [ids['ct_zeitdruck']])
    conn.commit()
    rel = model.get_relation(cause)
    assert rel is not None and rel.incomplete
    assert len(rel.evidence) == 1


@pytest.mark.parametrize("sql, key, item", [
    ("delete from code_cat where catid = ?", 'Verhalten', 'category'),
    ("delete from code_image where imid = ?", 'im_rueckzug', 'imid'),
    ("delete from code_av where avid = ?", 'av_zeitdruck', 'avid'),
])
def test_other_deletes(model, rel_project, cause, sql, key, item):
    _, conn, ids = rel_project
    conn.execute(sql, [ids[key]])
    conn.commit()
    assert (item, ids[key]) not in items(model, cause)
    assert len(items(model, cause)) == 5


def test_deleting_a_source_removes_its_passages_and_evidence(model, rel_project, cause):
    _, conn, ids = rel_project
    psid = model.add_passage(ids['interview2.txt'], 'text', 0, 4)
    model.add_member(cause, "Ursache", 'passage', psid)
    conn.execute("delete from source where id = ?", [ids['interview1.txt']])
    conn.execute("delete from source where id = ?", [ids['interview2.txt']])
    conn.commit()
    assert model.evidence(cause) == []
    assert ('passage', psid) not in items(model, cause)
    assert conn.execute("select count(*) from rel_passage").fetchone()[0] == 0


def test_deleting_a_relation_cleans_up(model, rel_project, cause):
    _, conn, ids = rel_project
    meta_type = model.create_type("verstärkt")
    meta = model.create_relation(meta_type, members=[("Source", 'relation', cause)])
    model.delete_relation(cause)
    for table in ("relation_member where relid = ?", "relation_evidence where relid = ?"):
        assert conn.execute(f"select count(*) from {table}", [cause]).fetchone()[0] == 0
    assert model.members(meta) == [] and model.get_relation(meta).incomplete


def test_guards_refuse_deleting_types_and_roles_in_use(rel_project, cause):
    _, conn, _ = rel_project
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("delete from rel_type")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("delete from rel_role")
    conn.rollback()


def test_triggers_are_recreated_on_open_and_survive_vacuum(rel_project, cause, model):
    _, conn, ids = rel_project
    conn.execute("drop trigger fork_code_name_delete")
    conn.commit()
    report = fork_migrations.maintain(conn, 'tester')
    assert report['triggers_created'] == 1
    conn.execute("vacuum")
    conn.execute("delete from code_name where cid = ?", [ids['Vertrauensverlust']])
    conn.commit()
    assert ('code', ids['Vertrauensverlust']) not in items(model, cause)


def test_trigger_version_change_recreates_all(rel_project, monkeypatch):
    _, conn, _ = rel_project
    monkeypatch.setattr(schema, 'TRIGGER_VERSION', schema.TRIGGER_VERSION + 1)
    assert fork_migrations.maintain(conn, 'tester')['triggers_created'] == len(schema.TRIGGERS)
    assert schema.meta_get(conn, 'trigger_version') == str(schema.TRIGGER_VERSION)


def test_sweep_removes_dangling_references(rel_project, cause, model):
    """Safety net when triggers were missing: orphans go, relations stay."""
    _, conn, ids = rel_project
    for name in list(schema.TRIGGERS):
        conn.execute(f"drop trigger {name}")
    conn.execute("delete from code_name where cid = ?", [ids['Vertrauensverlust']])
    conn.execute("delete from source where id = ?", [ids['interview1.txt']])
    conn.execute("insert into relation_member (relid, roleid, item_type, item_id) values (?, 1, 'bogus', 1)", [cause])
    conn.commit()
    report = fork_migrations.maintain(conn, 'tester')
    # triggers are recreated first, so the passage delete takes its evidence along
    assert report['orphans_removed'] == {'passages': 1, 'members': 2, 'evidence': 0}
    rel = model.get_relation(cause)
    assert rel is not None and rel.evidence == []
    assert ('code', ids['Vertrauensverlust']) not in items(model, cause)
