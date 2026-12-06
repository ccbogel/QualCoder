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

"""Shared pytest setup for the fork.

Applies to upstream tests as well:
- QT_QPA_PLATFORM=offscreen, so Qt needs no display.
- HOME (and USERPROFILE on Windows) point at a throwaway folder before any qualcoder
  module is imported, so tests never read or write the real ~/.qualcoder.
The `qda_project` fixture gives each test a fresh copy of the empty project that
upstream's own new_project() creates (see tools/make_fixture_project.py).
"""

import atexit
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TEST_HOME = Path(tempfile.mkdtemp(prefix="qc_test_home_"))
os.environ["HOME"] = str(_TEST_HOME)
os.environ["USERPROFILE"] = str(_TEST_HOME)
atexit.register(shutil.rmtree, _TEST_HOME, ignore_errors=True)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EMPTY_PROJECT = FIXTURES / "empty_v18.qda"
PROJECT_SUBFOLDERS = ("documents", "images", "audio", "video")


def copy_empty_project(target_dir: Path, name: str = "test") -> Path:
    """Copy the empty fixture project to target_dir/<name>.qda and return its path."""
    project = Path(target_dir) / f"{name}.qda"
    project.mkdir(parents=True)
    shutil.copy(EMPTY_PROJECT / "data.qda", project / "data.qda")
    for folder in PROJECT_SUBFOLDERS:
        (project / folder).mkdir()
    return project


@pytest.fixture
def empty_project_copier():
    """copy_empty_project as a fixture, for test files that cannot import conftest."""
    return copy_empty_project


@pytest.fixture
def test_home() -> Path:
    """The throwaway home folder used for this test session."""
    return _TEST_HOME


@pytest.fixture
def qda_project(tmp_path):
    """A fresh empty v18 project: yields (project_path, sqlite3 connection)."""
    project = copy_empty_project(tmp_path)
    conn = sqlite3.connect(project / "data.qda")
    try:
        yield project, conn
    finally:
        conn.close()
