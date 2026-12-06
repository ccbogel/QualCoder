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

"""DAT-07, REL-01..15: the data layer of level 2."""

import pytest

from qualcoder.relations.model import DuplicateName, InUse, InvalidItem, RelationsError


def test_relation_with_three_members_in_two_roles_round_trips(model, rel_project):
    """M1 acceptance: a relation with 3 members in each of 2 roles is saved and read back."""
    _, conn, ids = rel_project
    rtid = model.create_type("verursacht", inverse_name="wird verursacht von",
                             roles=["Ursache", "Wirkung"], memo="Definition")
    relid = model.create_relation(rtid, title="Kernaussage", memo="Memo", status='supported', weight=0.7, members=[
        ("Ursache", 'code', ids['Intransparenz']), ("Ursache", 'category', ids['Arbeit']),
        ("Ursache", 'ctid', ids['ct_zeitdruck']),
        ("Wirkung", 'code', ids['Vertrauensverlust']), ("Wirkung", 'imid', ids['im_rueckzug']),
        ("Wirkung", 'avid', ids['av_zeitdruck'])])
    psid = model.add_passage(ids['interview1.txt'], 'text', 0, 4)
    model.add_evidence(relid, psid, "Beleg")

    rel = model.get_relation(relid)
    roles = {r.roleid: r.name for r in model.roles(rtid)}
    by_role = {}
    for m in rel.members:
        by_role.setdefault(roles[m.roleid], set()).add((m.item_type, m.item_id))
    assert by_role == {
        "Ursache": {('code', ids['Intransparenz']), ('category', ids['Arbeit']), ('ctid', ids['ct_zeitdruck'])},
        "Wirkung": {('code', ids['Vertrauensverlust']), ('imid', ids['im_rueckzug']), ('avid', ids['av_zeitdruck'])}}
    assert (rel.title, rel.memo, rel.status, rel.weight, rel.incomplete) == ("Kernaussage", "Memo", 'supported', 0.7,
                                                                             False)
    assert rel.evidence[0].comment == "Beleg" and rel.evidence[0].passage.seltext == "Weil"
    assert model.get_type(rtid).inverse_name == "wird verursacht von"


def test_default_roles_and_type_errors(model):
    directed = model.get_type(model.create_type("verstärkt"))
    assert [r.name for r in directed.roles] == ["Source", "Target"]
    undirected = model.get_type(model.create_type("widerspricht", directed=False, inverse_name="x"))
    assert undirected.inverse_name is None
    assert [(r.name, r.min_count) for r in undirected.roles] == [("Participants", 2)]
    with pytest.raises(DuplicateName):
        model.create_type("verstärkt")
    with pytest.raises(RelationsError):
        model.create_type("  ")
    with pytest.raises(RelationsError):
        model.create_type("leer", roles=[])
    with pytest.raises(RelationsError):
        model.create_type("kaputt", roles=[{'name': "A", 'min_count': 3, 'max_count': 2}])
    assert model.find_type("verstärkt").rtid == directed.rtid
    assert [t.name for t in model.list_types()] == ["verstärkt", "widerspricht"]


def test_update_type_and_roles(model, rel_project):
    _, _, ids = rel_project
    rtid = model.create_type("A")
    model.update_type(rtid, name="B", color="#ff0000", groupname="G", directed=False)
    t = model.get_type(rtid)
    assert (t.name, t.color, t.groupname, t.directed, t.inverse_name) == ("B", "#ff0000", "G", False, None)
    model.create_type("C")
    with pytest.raises(DuplicateName):
        model.update_type(rtid, name="C")
    with pytest.raises(ValueError):
        model.update_type(rtid, owner="x")
    roleid = model.add_role(rtid, "Kontext", min_count=0, max_count=1)
    assert model.roles(rtid)[-1].name == "Kontext"
    model.update_role(roleid, name="Umfeld")
    with pytest.raises(DuplicateName):
        model.update_role(roleid, name="Source")
    with pytest.raises(RelationsError):
        model.update_role(roleid, min_count=3)
    relid = model.create_relation(rtid, members=[(roleid, 'code', ids['Spare'])])
    with pytest.raises(InUse):
        model.delete_role(roleid)
    with pytest.raises(InUse):
        model.delete_type(rtid)
    model.delete_relation(relid)
    model.delete_role(roleid)
    model.delete_type(rtid)
    assert model.get_type(rtid) is None
    assert model.get_role(roleid) is None


def test_member_rules(model, rel_project):
    """REL-07: an item once per role, max_count respected; unknown items are refused."""
    _, _, ids = rel_project
    rtid = model.create_type("ist Teil von", roles=[{'name': "Teil"}, {'name': "Ganzes", 'max_count': 1}])
    relid = model.create_relation(rtid)
    first = model.add_member(relid, "Teil", 'code', ids['Zeitdruck'])
    assert model.add_member(relid, "Teil", 'code', ids['Zeitdruck']) == first
    model.add_member(relid, "Ganzes", 'category', ids['Arbeit'])
    with pytest.raises(InvalidItem):
        model.add_member(relid, "Ganzes", 'category', ids['Führung'])
    with pytest.raises(InvalidItem):
        model.add_member(relid, "Teil", 'code', 99999)
    with pytest.raises(InvalidItem):
        model.add_member(relid, "Nicht da", 'code', ids['Zeitdruck'])
    with pytest.raises(InvalidItem):
        model.add_member(relid, "Teil", 'unknown', 1)
    with pytest.raises(InvalidItem):
        model.add_member(relid, "Teil", 'relation', relid)
    other = model.create_relation(rtid)
    model.add_member(other, "Teil", 'relation', relid)  # REL-12 meta-relation
    with pytest.raises(RelationsError):
        model.add_member(424242, "Teil", 'code', ids['Zeitdruck'])
    model.remove_member(first)
    assert [m.item_type for m in model.members(relid)] == ['category']


def test_incomplete_follows_members(model, rel_project):
    """REL-13: incomplete is set by the triggers whenever a required role is empty."""
    _, _, ids = rel_project
    rtid = model.create_type("verursacht")
    relid = model.create_relation(rtid)
    assert model.get_relation(relid).incomplete
    model.add_member(relid, "Source", 'code', ids['Zeitdruck'])
    assert model.get_relation(relid).incomplete
    rm = model.add_member(relid, "Target", 'code', ids['Rückzug'])
    assert not model.get_relation(relid).incomplete
    model.remove_member(rm)
    assert model.get_relation(relid).incomplete
    model.update_role(model.roles(rtid)[1].roleid, min_count=0)
    assert not model.get_relation(relid).incomplete
    model.add_role(rtid, "Pflicht")
    assert model.get_relation(relid).incomplete


def test_status_weight_and_update(model, rel_project):
    _, _, ids = rel_project
    rtid = model.create_type("verursacht")
    with pytest.raises(RelationsError):
        model.create_relation(rtid, status="unsure")
    with pytest.raises(RelationsError):
        model.create_relation(rtid, weight=1.5)
    with pytest.raises(RelationsError):
        model.create_relation(9999)
    relid = model.create_relation(rtid, origin="x:1")
    with pytest.raises(DuplicateName):
        model.create_relation(rtid, origin="x:1")
    model.update_relation(relid, title="T", status='rejected', weight=-1)
    rel = model.get_relation(relid)
    assert (rel.title, rel.status, rel.weight) == ("T", 'rejected', -1)
    with pytest.raises(RelationsError):
        model.update_relation(relid, weight=-2)
    with pytest.raises(RelationsError):
        model.update_relation(9999, title="x")
    with pytest.raises(ValueError):
        model.update_relation(relid, rtid=1)
    model.update_relation(relid)
    assert model.get_relation(9999) is None


def test_merge_types(model, rel_project):
    """REL-01: relations move to the target type, roles are matched by name."""
    _, _, ids = rel_project
    a = model.create_type("bewirkt", roles=["Ursache", "Wirkung", "Kontext"], memo="alt")
    b = model.create_type("verursacht", roles=["Ursache", "Wirkung"])
    keep = model.create_relation(b, members=[("Ursache", 'code', ids['Spare']), ("Wirkung", 'code', ids['Rückzug'])])
    moved = model.create_relation(a, members=[("Ursache", 'code', ids['Zeitdruck']),
                                              ("Wirkung", 'code', ids['Rückzug']), ("Kontext", 'code', ids['Spare'])])
    model.merge_types(a, b)
    assert model.get_type(a) is None
    assert {r.name: r.min_count for r in model.roles(b)} == {"Ursache": 1, "Wirkung": 1, "Kontext": 0}
    assert model.get_relation(moved).rtid == b and len(model.get_relation(moved).members) == 3
    assert not model.get_relation(keep).incomplete
    assert "bewirkt" in model.get_type(b).memo and "alt" in model.get_type(b).memo
    model.merge_types(b, b)
    with pytest.raises(RelationsError):
        model.merge_types(b, 999)


def test_passages_and_evidence(model, rel_project):
    """DAT-01, REL-10: passages of all kinds, reused when identical; evidence per relation."""
    _, conn, ids = rel_project
    fid = ids['interview1.txt']
    p_text = model.add_passage(fid, 'text', 5, 11)
    assert model.add_passage(fid, 'text', 5, 11) == p_text
    assert model.get_passage(p_text).seltext == "keiner"
    p_img = model.add_passage(ids['photo.png'], 'image', x1=1, y1=2, width=3, height=4)
    p_av = model.add_passage(ids['talk.mp3'], 'av', 0, 100)
    for bad in (dict(fid=fid, kind='text', pos0=5, pos1=5), dict(fid=fid, kind='text', pos0=0, pos1=10**6),
                dict(fid=fid, kind='video', pos0=0, pos1=1), dict(fid=9999, kind='text', pos0=0, pos1=1),
                dict(fid=ids['photo.png'], kind='image', x1=1, y1=1, width=0, height=1)):
        with pytest.raises(InvalidItem):
            model.add_passage(**bad)
    assert model.passage_for_coding('ctid', ids['ct_zeitdruck']) == model.add_passage(fid, 'text', 59, 78)
    p_coded_img = model.passage_for_coding('imid', ids['im_rueckzug'])
    assert model.get_passage(p_coded_img).width == 100
    assert model.get_passage(model.passage_for_coding('avid', ids['av_zeitdruck'])).pos1 == 5000
    with pytest.raises(InvalidItem):
        model.passage_for_coding('ctid', 9999)
    with pytest.raises(InvalidItem):
        model.passage_for_coding('code', 1)

    rtid = model.create_type("verursacht")
    r1, r2 = model.create_relation(rtid), model.create_relation(rtid)
    e1 = model.add_evidence(r1, p_text, "eins")
    assert model.add_evidence(r1, p_text) == e1
    model.add_evidence(r2, p_text)  # one passage, evidence for two relations
    model.add_evidence(r1, p_img)
    model.set_evidence_comment(e1, "geändert")
    assert [e.comment for e in model.evidence(r1)][0] == "geändert"
    with pytest.raises(InvalidItem):
        model.add_evidence(r1, 9999)
    with pytest.raises(RelationsError):
        model.add_evidence(9999, p_text)
    model.remove_evidence(e1)
    assert [e.psid for e in model.evidence(r1)] == [p_img]
    model.add_member(r2, "Source", 'passage', p_av)  # a passage can be a member as well
    model.delete_passage(p_av)
    assert model.members(r2) == []
    assert {p.psid for p in model.passages(fid=ids['photo.png'])} == {p_img, p_coded_img}
    model.set_text_passage(p_text, 0, 4)
    assert model.get_passage(p_text).seltext == "Weil"
    with pytest.raises(InvalidItem):
        model.set_text_passage(p_img, 0, 1)
    with pytest.raises(InvalidItem):
        model.set_text_passage(p_text, 4, 2)
    assert model.passages(needs_review=True) == []


def test_list_relations_filters_and_counts(model, rel_project):
    """REL-11, REL-20: counts of members, evidence and sources; filters."""
    _, _, ids = rel_project
    cause = model.create_type("verursacht")
    contra = model.create_type("widerspricht", directed=False)
    r1 = model.create_relation(cause, title="a", members=[("Source", 'code', ids['Zeitdruck']),
                                                          ("Target", 'ctid', ids['ct_rueckzug'])])
    r2 = model.create_relation(contra, status='supported', members=[("Participants", 'code', ids['Zeitdruck'])])
    model.add_evidence(r1, model.add_passage(ids['interview1.txt'], 'text', 0, 4))
    model.add_evidence(r1, model.add_passage(ids['interview2.txt'], 'text', 0, 4))
    model.add_evidence(r1, model.add_passage(ids['interview2.txt'], 'text', 5, 9))
    rows = {r.relid: r for r in model.list_relations()}
    assert (rows[r1].members, rows[r1].evidence, rows[r1].sources, rows[r1].incomplete) == (2, 3, 2, False)
    assert rows[r2].incomplete and rows[r2].type_name == "widerspricht"
    assert [r.relid for r in model.list_relations(rtid=contra)] == [r2]
    assert [r.relid for r in model.list_relations(status='supported')] == [r2]
    assert [r.relid for r in model.list_relations(incomplete=False)] == [r1]
    assert {r.relid for r in model.list_relations(item=('code', ids['Zeitdruck']))} == {r1, r2}
    assert [r.relid for r in model.list_relations(fid=ids['interview2.txt'])] == [r1]
    assert model.list_relations(fid=ids['photo.png']) == []


def test_relations_for_item_and_labels(model, rel_project):
    """REL-21: a code's relations include those of its codings."""
    _, _, ids = rel_project
    rtid = model.create_type("verursacht", roles=["Ursache", "Wirkung"])
    r1 = model.create_relation(rtid, title="T", members=[("Ursache", 'code', ids['Zeitdruck'])])
    r2 = model.create_relation(rtid, members=[("Wirkung", 'avid', ids['av_zeitdruck'])])
    found = model.relations_for_item('code', ids['Zeitdruck'])
    assert {(f.relid, f.role_name, f.via) for f in found} == {(r1, "Ursache", 'code'), (r2, "Wirkung", 'avid')}
    assert [f.relid for f in model.relations_for_item('code', ids['Zeitdruck'], include_codings=False)] == [r1]
    psid = model.add_passage(ids['interview1.txt'], 'text', 0, 4)
    assert model.item_label('code', ids['Zeitdruck']) == "Zeitdruck"
    assert model.item_label('category', ids['Arbeit']) == "Arbeit"
    assert model.item_label('ctid', ids['ct_zeitdruck']) == "Zeitdruck: Zeitdruck ist enorm"
    assert model.item_label('imid', ids['im_rueckzug']) == "Rückzug (photo.png)"
    assert model.item_label('passage', psid) == "interview1.txt: Weil"
    assert model.item_label('relation', r1) == "verursacht: T"
    assert model.item_label('code', 9999) == "code 9999"
    assert model.item_label('nonsense', 1) == "nonsense 1"


def test_repoint_members_deduplicates(model, rel_project):
    """REL-13 / DAT-03: repointing never creates a second identical membership."""
    _, _, ids = rel_project
    rtid = model.create_type("verursacht")
    r1 = model.create_relation(rtid, members=[("Source", 'code', ids['Spare']), ("Source", 'code', ids['Zeitdruck'])])
    r2 = model.create_relation(rtid, members=[("Source", 'code', ids['Spare'])])
    assert model.repoint_members('code', ids['Spare'], ids['Zeitdruck']) == 1
    assert [(m.item_type, m.item_id) for m in model.members(r1)] == [('code', ids['Zeitdruck'])]
    assert [(m.item_type, m.item_id) for m in model.members(r2)] == [('code', ids['Zeitdruck'])]
    assert model.repoint_members('code', 1, 1) == 0


def test_write_rolls_back_on_error(model, rel_project):
    _, conn, _ = rel_project
    with pytest.raises(RuntimeError), model.write() as cur:
        cur.execute("INSERT INTO rel_type (name) VALUES ('weg')")
        raise RuntimeError
    assert model.find_type("weg") is None
    # inside an open transaction the model uses a savepoint and does not commit
    conn.execute("INSERT INTO code_cat (name) VALUES ('offen')")
    model.create_type("innen")
    with pytest.raises(DuplicateName):
        model.create_type("innen")
    assert conn.in_transaction
    conn.rollback()
    assert model.find_type("innen") is None
