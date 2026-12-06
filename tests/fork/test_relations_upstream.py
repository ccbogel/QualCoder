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

"""Level 2 together with unchanged upstream code: merges (DAT-03, DAT-08) and
opening fork projects the way vanilla QualCoder does (NFR-05)."""

import shutil
import sqlite3
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PyQt6 import QtWidgets

from qualcoder import fork_migrations
from qualcoder.relations import exchange
from qualcoder.relations.model import RelationsModel


def items(model, relid):
    return {(m.item_type, m.item_id) for m in model.members(relid)}


def fake_app(conn):
    return SimpleNamespace(conn=conn, settings={'codername': 'tester', 'fontsize': 12}, delete_backup=True)


def tree_item(name, cid):
    item = MagicMock()
    item.text.side_effect = lambda col: name if col == 0 else f"cid:{cid}"
    return item


def test_code_tree_merge_codes_repoints_members(model, rel_project):
    """M1 acceptance: merging two codes moves memberships, also of duplicate codings."""
    from qualcoder.code_tree import CodeTreeController

    _, conn, ids = rel_project
    # a Spare coding at exactly the place of the Zeitdruck coding: deleted as duplicate on merge
    conn.execute("insert into code_text (cid, fid, seltext, pos0, pos1, owner) "
                 "select ?, fid, seltext, pos0, pos1, owner from code_text where ctid = ?",
                 [ids['Spare'], ids['ct_zeitdruck']])
    dup_ctid = conn.execute("select max(ctid) from code_text").fetchone()[0]
    conn.commit()
    rtid = model.create_type("verursacht")
    r1 = model.create_relation(rtid, members=[("Source", 'code', ids['Spare']), ("Target", 'ctid', dup_ctid)])
    r2 = model.create_relation(rtid, members=[("Source", 'code', ids['Spare']), ("Source", 'code', ids['Zeitdruck'])])
    controller = SimpleNamespace(app=fake_app(conn), codes=[{'cid': ids['Zeitdruck'], 'memo': ''}],
                                 code_is_descendant=lambda a, b: False, tree=None, parent_textEdit=MagicMock(),
                                 codes_changed=MagicMock(), on_codes_deleted=None)
    spare = {'cid': ids['Spare'], 'name': "Spare", 'memo': "", 'owner': 'tester'}
    with patch.object(QtWidgets.QMessageBox, 'question', return_value=QtWidgets.QMessageBox.StandardButton.Yes):
        CodeTreeController.merge_codes(controller, spare, tree_item("Zeitdruck", ids['Zeitdruck']))
    assert conn.execute("select 1 from code_text where ctid = ?", [dup_ctid]).fetchone() is None
    assert items(model, r1) == {('code', ids['Zeitdruck']), ('ctid', ids['ct_zeitdruck'])}
    assert items(model, r2) == {('code', ids['Zeitdruck'])}
    assert not model.get_relation(r1).incomplete


def test_code_tree_merge_category_repoints_members(model, rel_project):
    from qualcoder import code_tree

    _, conn, ids = rel_project
    rtid = model.create_type("ist Teil von")
    relid = model.create_relation(rtid, members=[("Source", 'category', ids['Verhalten']),
                                                 ("Target", 'category', ids['Vertrauen'])])
    controller = SimpleNamespace(
        app=fake_app(conn), tree=MagicMock(), recursive_non_merge_item=lambda item, lst: lst,
        categories=[{'catid': ids['Verhalten'], 'name': "Verhalten", 'memo': "", 'owner': 't', 'supercatid': None},
                    {'catid': ids['Vertrauen'], 'name': "Vertrauen", 'memo': "", 'owner': 't', 'supercatid': None}],
        codes=[], codes_changed=MagicMock())
    dialog = MagicMock()
    dialog.return_value.exec.return_value = True
    dialog.return_value.get_selected.return_value = {'catid': ids['Vertrauen'], 'name': "Vertrauen"}
    with patch.object(code_tree, 'DialogSelectItems', dialog):
        code_tree.CodeTreeController.merge_category(controller, ids['Verhalten'])
    assert items(model, relid) == {('category', ids['Vertrauen'])}


def test_code_organiser_merge_repoints_members(model, rel_project):
    from qualcoder.code_organiser import CodeOrganiser
    from qualcoder.relations import hooks

    _, conn, ids = rel_project
    rtid = model.create_type("verursacht")
    relid = model.create_relation(rtid, members=[("Source", 'code', ids['Spare']), ("Target", 'code', ids['Rückzug']),
                                                 ("Target", 'category', ids['Arbeit'])])
    CodeOrganiser.update_merged_coded_segments(SimpleNamespace(app=fake_app(conn)), ids['Spare'], ids['Zeitdruck'])
    hooks.before_category_merge(conn.cursor(), ids['Arbeit'], ids['Führung'])  # as apply_model_changes calls it
    conn.execute("delete from code_cat where catid = ?", [ids['Arbeit']])
    conn.commit()
    assert items(model, relid) == {('code', ids['Zeitdruck']), ('code', ids['Rückzug']),
                                   ('category', ids['Führung'])}
    hooks.before_category_merge(conn, ids['Führung'], None)  # merge to top level: nothing to repoint
    hooks.before_category_merge(conn, ids['Führung'], 9999)
    assert ('category', ids['Führung']) in items(model, relid)


def build_relations(model, ids) -> int:
    rtid = model.create_type("verursacht", inverse_name="wird verursacht von", roles=["Ursache", "Wirkung"],
                             color="#123456", memo="Definition")
    other = model.create_type("widerspricht", directed=False)
    psid = model.add_passage(ids['interview1.txt'], 'text', 0, 4)
    relid = model.create_relation(rtid, title="Kern", memo="Memo", status='supported', weight=-0.5, members=[
        ("Ursache", 'code', ids['Intransparenz']), ("Ursache", 'category', ids['Arbeit']),
        ("Ursache", 'ctid', ids['ct_zeitdruck']), ("Wirkung", 'imid', ids['im_rueckzug']),
        ("Wirkung", 'avid', ids['av_zeitdruck']), ("Wirkung", 'passage', psid)])
    model.add_evidence(relid, psid, "Beleg")
    model.add_evidence(relid, model.add_passage(ids['photo.png'], 'image', x1=1, y1=2, width=3, height=4))
    meta = model.create_relation(other, origin="maxqda-link:abc", members=[("Participants", 'relation', relid)])
    return meta


def test_json_round_trip_is_lossless(model, rel_project, tmp_path, empty_project_copier, project_filler):
    """RFI-06 / M1 acceptance: export -> import -> export gives identical bytes."""
    _, conn, ids = rel_project
    build_relations(model, ids)
    first = exchange.export_json(conn)
    target = empty_project_copier(tmp_path / "copy")
    with sqlite3.connect(target / "data.qda") as conn2:
        project_filler(conn2)
        assert fork_migrations.run_migrations(conn2, str(target), make_backup=False)
        report = exchange.import_json(conn2, first, 'other')
        assert (report.relations_created, report.missing) == (2, [])
        assert exchange.export_json(conn2) == first
        again = exchange.import_json(conn2, first)  # second import: only relations with an origin are skipped
        assert again.relations_skipped == 1
    assert '"format": "qualcoder-fork-relations"' in first


def test_import_reports_what_is_missing(model, rel_project, tmp_path, empty_project_copier):
    _, conn, ids = rel_project
    build_relations(model, ids)
    data = exchange.export_data(conn)
    target = empty_project_copier(tmp_path / "empty")
    with sqlite3.connect(target / "data.qda") as conn2:
        fork_migrations.run_migrations(conn2, str(target), make_backup=False)
        report = exchange.import_data(conn2, data)
        assert report.relations_created == 2 and len(report.missing) >= 6
        assert "Not found" in exchange.report_text(report)
        for bad in ('{"format": "x", "version": 1}', '{"format": "qualcoder-fork-relations", "version": 99}', "{"):
            try:
                exchange.import_json(conn2, bad)
                raise AssertionError("accepted")
            except exchange.RelationsError:
                pass


def open_fork_project(window, path):
    window.open_project(str(path))
    assert window.app.conn is not None, "project did not open"
    return window.app.conn


def make_fork_project(copier, filler, tmp_path, name="fork"):
    project = copier(tmp_path, name)
    with sqlite3.connect(project / "data.qda") as conn:
        ids = filler(conn)
        fork_migrations.run_migrations(conn, str(project), make_backup=False)
        fork_migrations.maintain(conn, 'tester')
        meta = build_relations(RelationsModel(conn, 'tester'), ids)
    return project, ids, meta


def test_merge_projects_carries_relations_over(headless_main_window, tmp_path, empty_project_copier,
                                               project_filler):
    """DAT-08: QualCoder's project merge takes level 2 along (hook in merge_projects.py)."""
    from qualcoder.merge_projects import MergeProjects

    source, ids, _ = make_fork_project(empty_project_copier, project_filler, tmp_path / "s", "source")
    dest = empty_project_copier(tmp_path / "d", "dest")
    conn = open_fork_project(headless_main_window, dest)
    with patch.object(headless_main_window.app, 'vectorstore_update', create=True):
        merger = MergeProjects(headless_main_window.app, str(source), show_preview=False)
    assert merger.projects_merged, merger.summary_msg
    from qualcoder.fork_i18n import tr
    assert tr("Relations added: ") + "2" in merger.summary_msg
    model = RelationsModel(conn)
    rows = model.list_relations()
    assert [(r.type_name, r.incomplete, r.members, r.evidence) for r in rows] == [
        ("verursacht", False, 6, 2), ("widerspricht", True, 1, 0)]  # as in the source project
    with patch.object(headless_main_window.app, 'vectorstore_update', create=True):
        MergeProjects(headless_main_window.app, str(source), show_preview=False)
    assert len(model.list_relations()) == 2  # merging again adds nothing


def test_fork_project_opens_in_upstream_code_without_hooks(headless_main_window, tmp_path, empty_project_copier,
                                                           project_filler):
    """NFR-05: upstream's open path (with the fork hooks switched off, as in vanilla
    QualCoder) opens a fork project; a code deleted there leaves level 2 consistent."""
    project, ids, meta = make_fork_project(empty_project_copier, project_filler, tmp_path)
    with patch.object(fork_migrations, 'on_project_open'), patch.object(fork_migrations, 'before_upstream_upgrades'):
        conn = open_fork_project(headless_main_window, project)
        assert headless_main_window.app.project_name == "fork.qda"
        conn.execute("delete from code_name where cid = ?", [ids['Intransparenz']])
        conn.execute("update source set fulltext = 'Neu: ' || fulltext where id = ?", [ids['interview1.txt']])
        conn.commit()
        headless_main_window.close_project()
    conn = open_fork_project(headless_main_window, project)  # the fork again
    model = RelationsModel(conn)
    relid = model.members(meta)[0].item_id
    assert ('code', ids['Intransparenz']) not in items(model, relid)
    passage = model.get_passage(model.evidence(relid)[0].psid)
    assert (passage.pos0, passage.seltext, passage.needs_review) == (5, "Weil", False)
    assert conn.execute("select databaseversion from project").fetchone()[0] == "v18"
    assert conn.execute("select about from project").fetchone()[0].startswith("QualCoder ")


def test_new_and_old_projects_through_main_window(headless_main_window, tmp_path, empty_project_copier):
    """The two hooks in _open_project_steps: fork tables on open, backup of old projects."""
    project = empty_project_copier(tmp_path, "old")
    with sqlite3.connect(project / "data.qda") as conn:
        conn.execute("update project set databaseversion = 'v17'")
    conn = open_fork_project(headless_main_window, project)
    assert conn.execute("select value from fork_meta where key = 'schema_version'").fetchone()[0] == "1"
    names = sorted(p.name for p in tmp_path.glob("old_BKUP_fork_*.sqlite"))
    assert len(names) == 2 and "qualcoder-v17" in names[0] + names[1]
    shutil.rmtree(project)
