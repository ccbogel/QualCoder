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

"""The empty project fixture matches what upstream QualCoder creates."""

from pathlib import Path
import sqlite3

UPSTREAM_TABLES = {
    "annotation", "attribute", "attribute_type", "case_text", "cases", "code_av", "code_cat",
    "code_image", "code_name", "code_text", "coded_links", "coder_names", "files_filter",
    "gr_av_item", "gr_case_text_item", "gr_cdct_line_item", "gr_cdct_text_item",
    "gr_file_text_item", "gr_free_line_item", "gr_free_text_item", "gr_memo_item",
    "gr_pix_item", "graph", "journal", "manage_files_display", "project", "ris", "source",
    "stored_sql",
}


def test_fixture_is_an_empty_v18_project(qda_project):
    project, conn = qda_project
    version, about = conn.execute("select databaseversion, about from project").fetchone()
    assert version == "v18"
    assert about.startswith("QualCoder ")  # vanilla QualCoder only opens projects whose 'about' says so
    tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert UPSTREAM_TABLES <= tables
    assert conn.execute("select count(*) from source").fetchone()[0] == 0
    for folder in ("documents", "images", "audio", "video"):
        assert (project / folder).is_dir()


def test_each_test_gets_its_own_copy(qda_project, tmp_path):
    project, conn = qda_project
    assert project.is_relative_to(tmp_path)
    conn.execute("insert into code_cat (name, owner, date) values ('x', 'default', '2026-01-01')")
    conn.commit()
    empty_project = Path(__file__).resolve().parents[1] / "fixtures" / "empty_v18.qda"
    original = sqlite3.connect(empty_project / "data.qda")
    try:
        assert original.execute("select count(*) from code_cat").fetchone()[0] == 0
    finally:
        original.close()
