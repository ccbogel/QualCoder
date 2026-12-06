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

"""Fixtures for the fork's own tests."""

import os
import sys
import traceback
from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def english_fork_strings():
    """Fork strings are module-wide state; every test starts and ends in English."""
    from qualcoder import fork_i18n
    fork_i18n.set_language("en")
    yield
    fork_i18n.set_language("en")


@pytest.fixture
def headless_main_window(qtbot, test_home):
    """Build QualCoder's real MainWindow offscreen with a fresh default config.

    Modal message boxes return immediately; the first-start AI offer is replaced by a
    mock (returned as window.first_ai_offer) so tests can check it without blocking.
    Unhandled exceptions fail fast instead of opening QualCoder's error dialog.
    """
    import qualcoder.__main__ as qc_main

    config = test_home / ".qualcoder" / "config.ini"
    config.parent.mkdir(exist_ok=True)
    if config.exists():
        config.unlink()  # start from QualCoder's built-in defaults
    old_hook = sys.excepthook
    sys.excepthook = lambda typ, val, tb: (traceback.print_exception(typ, val, tb), os._exit(3))
    with patch.object(qc_main.Message, "exec", return_value=0), \
            patch.object(qc_main.MainWindow, "_offer_first_ai_setup") as first_ai_offer:
        window = qc_main.MainWindow(qc_main.App())
        window.force_quit = True  # no "Are you sure you want to quit?" box on close
        window.first_ai_offer = first_ai_offer
        qtbot.addWidget(window)
        try:
            yield window
        finally:
            if window.app.conn is not None:
                window.close_project()
            sys.excepthook = old_hook


def fill_project(conn) -> dict:
    """Add sources, categories, codes and codings to a fresh project; returns their ids.
    Codings are written as QualCoder writes them (plain SQL, no fork code involved)."""

    now = "2026-12-06 10:00:00"
    cur = conn.cursor()
    ids = {}
    texts = {
        'interview1.txt': "Weil keiner was erklärt, vertrau ich denen nicht mehr. Der Zeitdruck ist enorm.",
        'interview2.txt': "Alle ziehen sich zurück. Die Entscheidungen kommen von oben, ohne Begründung.",
    }
    for name, text in texts.items():
        cur.execute("insert into source (name, fulltext, owner, date) values (?,?,?,?)", [name, text, 'tester', now])
        ids[name] = cur.lastrowid
    cur.execute("insert into source (name, mediapath, owner, date) values (?,?,?,?)",
                ['photo.png', '/images/photo.png', 'tester', now])
    ids['photo.png'] = cur.lastrowid
    cur.execute("insert into source (name, mediapath, owner, date) values (?,?,?,?)",
                ['talk.mp3', '/audio/talk.mp3', 'tester', now])
    ids['talk.mp3'] = cur.lastrowid
    for cat in ('Führung', 'Arbeit', 'Vertrauen', 'Verhalten'):
        cur.execute("insert into code_cat (name, owner, date) values (?,?,?)", [cat, 'tester', now])
        ids[cat] = cur.lastrowid
    for code, cat in (('Intransparenz', 'Führung'), ('Zeitdruck', 'Arbeit'),
                      ('Vertrauensverlust', 'Vertrauen'), ('Rückzug', 'Verhalten'), ('Spare', 'Arbeit')):
        cur.execute("insert into code_name (name, catid, owner, date, color) values (?,?,?,?,?)",
                    [code, ids[cat], 'tester', now, '#ffffff'])
        ids[code] = cur.lastrowid
    text1 = texts['interview1.txt']

    def code_text(code, fid, seltext, text, owner='tester'):
        pos0 = text.index(seltext)
        cur.execute("insert into code_text (cid, fid, seltext, pos0, pos1, owner, date) values (?,?,?,?,?,?,?)",
                    [ids[code], fid, seltext, pos0, pos0 + len(seltext), owner, now])
        return cur.lastrowid

    ids['ct_intransparenz'] = code_text('Intransparenz', ids['interview1.txt'], "keiner was erklärt", text1)
    ids['ct_zeitdruck'] = code_text('Zeitdruck', ids['interview1.txt'], "Zeitdruck ist enorm", text1)
    ids['ct_vertrauen'] = code_text('Vertrauensverlust', ids['interview1.txt'], "vertrau ich denen nicht mehr", text1)
    ids['ct_rueckzug'] = code_text('Rückzug', ids['interview2.txt'], "ziehen sich zurück", texts['interview2.txt'])
    cur.execute("insert into code_image (id, x1, y1, width, height, cid, owner, date) values (?,?,?,?,?,?,?,?)",
                [ids['photo.png'], 10, 20, 100, 50, ids['Rückzug'], 'tester', now])
    ids['im_rueckzug'] = cur.lastrowid
    cur.execute("insert into code_av (id, pos0, pos1, cid, owner, date) values (?,?,?,?,?,?)",
                [ids['talk.mp3'], 1000, 5000, ids['Zeitdruck'], 'tester', now])
    ids['av_zeitdruck'] = cur.lastrowid
    conn.commit()
    return ids


@pytest.fixture
def rel_project(qda_project):
    """Filled project with the fork schema in place: yields (project_path, conn, ids)."""

    from qualcoder import fork_migrations

    project, conn = qda_project
    ids = fill_project(conn)
    assert fork_migrations.run_migrations(conn, str(project), make_backup=False)
    fork_migrations.maintain(conn, 'tester')
    yield project, conn, ids


@pytest.fixture
def project_filler():
    """fill_project as a fixture."""
    return fill_project


@pytest.fixture
def model(rel_project):
    from qualcoder.relations.model import RelationsModel

    return RelationsModel(rel_project[1], 'tester')
