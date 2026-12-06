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

"""REL-14, REL-15: QualCoder's links between coded segments become relations."""

from qualcoder import fork_migrations
from qualcoder.relations import coded_links


def add_link(conn, fromtype, fromid, totype, toid, reltype="verursacht", strength=0.5, memo="m"):
    conn.execute("insert into coded_links (fromtype, fromid, totype, toid, reltype, relstrength, memo, date, owner) "
                 "values (?,?,?,?,?,?,?,?,?)", [fromtype, fromid, totype, toid, reltype, strength, memo,
                                                "2026-01-02 03:04:05", "linker"])
    conn.commit()


def test_links_are_taken_over_once_orphans_reported_once(model, rel_project):
    _, conn, ids = rel_project
    add_link(conn, 'ctid', ids['ct_intransparenz'], 'ctid', ids['ct_vertrauen'])
    add_link(conn, 'ctid', ids['ct_zeitdruck'], 'imid', ids['im_rueckzug'], strength=-0.3)
    add_link(conn, 'avid', ids['av_zeitdruck'], 'ctid', ids['ct_rueckzug'], reltype="", strength=None, memo="")
    add_link(conn, 'ctid', 9999, 'ctid', ids['ct_vertrauen'])  # orphan
    report = fork_migrations.maintain(conn, 'tester')['coded_links']
    assert report.imported == 3
    assert report.new_orphans == [coded_links.origin_key('ctid', 9999, 'ctid', ids['ct_vertrauen'])]
    assert sorted(report.types_created) == ["linked with", "verursacht"]

    rows = model.list_relations()
    assert len(rows) == 3 and not any(r.incomplete for r in rows)
    origin = coded_links.origin_key('ctid', ids['ct_zeitdruck'], 'imid', ids['im_rueckzug'])
    relid = conn.execute("select relid from relation where origin = ?", [origin]).fetchone()[0]
    rel = model.get_relation(relid)
    roles = {r.roleid: r.name for r in model.roles(rel.rtid)}
    assert {(roles[m.roleid], m.item_type, m.item_id) for m in rel.members} == {
        ("Source", 'ctid', ids['ct_zeitdruck']), ("Target", 'imid', ids['im_rueckzug'])}
    assert (rel.weight, rel.memo, rel.owner, rel.date) == (-0.3, "m", "linker", "2026-01-02 03:04:05")
    journal = conn.execute("select jentry from journal").fetchall()
    assert len(journal) == 1 and "9999" in journal[0][0]

    # second open: nothing new, no new journal entry; coded_links is unchanged
    report = fork_migrations.maintain(conn, 'tester')['coded_links']
    assert (report.imported, report.new_orphans, len(report.orphans)) == (0, [], 1)
    assert conn.execute("select count(*) from journal").fetchone()[0] == 1
    assert conn.execute("select count(*) from coded_links").fetchone()[0] == 4

    # a link made later in vanilla follows on the next open, also after vacuum
    conn.execute("vacuum")
    add_link(conn, 'ctid', ids['ct_vertrauen'], 'ctid', ids['ct_rueckzug'])
    assert fork_migrations.maintain(conn, 'tester')['coded_links'].imported == 1
    assert len(model.list_relations()) == 4


def test_incompatible_existing_type_gets_own_type(model, rel_project):
    _, conn, ids = rel_project
    model.create_type("verursacht", roles=["Ursache", "Wirkung", "Kontext"])
    add_link(conn, 'ctid', ids['ct_intransparenz'], 'ctid', ids['ct_vertrauen'])
    report = fork_migrations.maintain(conn, 'tester')['coded_links']
    assert report.types_created == ["verursacht (coded_links)"]


def test_compatible_existing_type_is_reused(model, rel_project):
    _, conn, ids = rel_project
    rtid = model.create_type("verursacht", roles=["Ursache", "Wirkung"])
    add_link(conn, 'ctid', ids['ct_intransparenz'], 'ctid', ids['ct_vertrauen'], strength=3)
    fork_migrations.maintain(conn, 'tester')
    rows = model.list_relations()
    assert [r.rtid for r in rows] == [rtid] and rows[0].weight == 1.0


def test_project_without_coded_links_table(rel_project):
    _, conn, _ = rel_project
    conn.execute("drop table coded_links")
    conn.commit()
    assert coded_links.sync(conn, 'tester').imported == 0
