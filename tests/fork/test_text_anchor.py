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

"""DAT-04: text passages follow edits of the source text, made anywhere."""

import diff_match_patch

from qualcoder import fork_migrations
from qualcoder.relations import text_anchor


def edit(conn, fid, new_text):
    """Change a text as QualCoder does: a plain UPDATE of source.fulltext."""
    conn.execute("update source set fulltext = ? where id = ?", [new_text, fid])
    conn.commit()


def test_passages_move_with_edits_before_and_inside(model, rel_project):
    _, conn, ids = rel_project
    fid = ids['interview1.txt']
    text = conn.execute("select fulltext from source where id = ?", [fid]).fetchone()[0]
    p_word = model.add_passage(fid, 'text', text.index("Zeitdruck"), text.index("Zeitdruck") + 9)
    p_sentence = model.add_passage(fid, 'text', 0, text.index("."))
    edit(conn, fid, "Interview vom Montag. " + text.replace("vertrau ich", "vertraue ich"))
    assert conn.execute("select count(*) from rel_text_pending").fetchone()[0] == 1
    new_text = conn.execute("select fulltext from source where id = ?", [fid]).fetchone()[0]
    word = model.get_passage(p_word)
    assert new_text[word.pos0:word.pos1] == "Zeitdruck" and not word.needs_review
    sentence = model.get_passage(p_sentence)  # edited inside: the new wording is taken over
    assert sentence.seltext == "Weil keiner was erklärt, vertraue ich denen nicht mehr"
    assert not sentence.needs_review
    assert conn.execute("select count(*) from rel_text_pending").fetchone()[0] == 0


def test_several_edits_are_applied_from_the_first_old_text(model, rel_project):
    _, conn, ids = rel_project
    fid = ids['interview2.txt']
    text = conn.execute("select fulltext from source where id = ?", [fid]).fetchone()[0]
    psid = model.add_passage(fid, 'text', text.index("oben"), text.index("oben") + 4)
    edit(conn, fid, "X" + text)
    edit(conn, fid, "YY" + "X" + text)
    p = model.get_passage(psid)
    assert (p.pos0 - text.index("oben"), p.seltext) == (3, "oben")


def test_deleted_passage_text_is_flagged_for_review(model, rel_project):
    _, conn, ids = rel_project
    fid = ids['interview2.txt']
    text = conn.execute("select fulltext from source where id = ?", [fid]).fetchone()[0]
    psid = model.add_passage(fid, 'text', text.index("ohne Begründung"), len(text) - 1)
    edit(conn, fid, text.replace("ohne Begründung", "xyz"))
    assert model.sync_text() == [psid] or model.get_passage(psid).needs_review
    assert model.passages(needs_review=True)[0].psid == psid


def test_edit_in_vanilla_is_applied_on_next_open(model, rel_project):
    """The trigger lives in the database, so vanilla edits are recorded too; the fork
    applies them when it opens the project."""
    _, conn, ids = rel_project
    fid = ids['interview1.txt']
    psid = model.add_passage(fid, 'text', 5, 11)
    edit(conn, fid, "Na ja. Weil keiner was erklärt, vertrau ich denen nicht mehr.")
    fork_migrations.maintain(conn, 'tester')
    p = model.get_passage(psid)
    assert (p.seltext, p.needs_review) == ("keiner", False)


def test_reanchor_without_pending_text(model, rel_project):
    """Safety net: positions that no longer hold seltext are searched again."""
    _, conn, ids = rel_project
    fid = ids['interview1.txt']
    psid = model.add_passage(fid, 'text', 5, 11)
    conn.execute("drop trigger fork_source_text_update")
    edit(conn, fid, "ABC " + conn.execute("select fulltext from source where id = ?", [fid]).fetchone()[0])
    fork_migrations.maintain(conn, 'tester')
    p = model.get_passage(psid)
    assert (p.pos0, p.seltext) == (9, "keiner")


def test_locate_cases():
    dmp = diff_match_patch.diff_match_patch()
    text = "aaa Zeitdruck bbb Zeitdruck ccc"
    assert text_anchor.locate(dmp, text, "Zeitdruck", 18, 27) == (18, 27, "Zeitdruck", False)
    assert text_anchor.locate(dmp, text, "Zeitdruck", 16, 25)[:2] == (18, 27)  # nearest occurrence
    assert text_anchor.locate(dmp, text, "Zeitdrück", 4, 13) == (4, 13, "Zeitdruck", False)  # similar
    pos0, pos1, sel, review = text_anchor.locate(dmp, "völlig anderer Inhalt", "Zeitdruck ist enorm", 0, 19)
    assert review
    assert text_anchor.locate(dmp, "", "weg", 0, 3) == (0, 0, "", True)
