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

"""Create the empty project fixture used by the fork's tests.

Runs QualCoder's own MainWindow.new_project() headless, so the fixture always has
exactly the schema that upstream creates for a new project (tables, views, project row).
Run it again after every upstream merge that changes the database version:

    uv run python tools/make_fixture_project.py

Writes tests/fixtures/empty_v18.qda/data.qda (the version suffix follows the project).
"""

import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import traceback
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures"


def main() -> int:
    home = Path(tempfile.mkdtemp(prefix="qc_fixture_home_"))
    os.environ["HOME"] = str(home)
    os.environ["USERPROFILE"] = str(home)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    config_dir = home / ".qualcoder"
    config_dir.mkdir()
    # Upstream test config: AI off, no first-start AI prompt
    shutil.copy(REPO / "tests" / "fixtures" / "config-ai-ec4c0559.ini", config_dir / "config.ini")

    from PyQt6 import QtWidgets
    qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    import qualcoder.__main__ as qc_main

    # Fail loudly instead of showing QualCoder's modal error dialog
    sys.excepthook = lambda typ, val, tb: (traceback.print_exception(typ, val, tb), os._exit(3))

    target = home / "projects" / "empty"
    target.parent.mkdir()
    with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=(str(target), "")), \
            patch.object(qc_main.Message, "exec", return_value=0):
        window = qc_main.MainWindow(qc_main.App())
        if not window.new_project():
            print("new_project() failed", file=sys.stderr)
            return 1
        project_path = Path(window.app.project_path)
        window.close_project()

    conn = sqlite3.connect(project_path / "data.qda")
    version = conn.execute("select databaseversion from project").fetchone()[0]
    # Neutral, reproducible project row
    conn.execute("update project set date='2026-01-01 00:00:00', codername='default'")
    conn.commit()
    conn.execute("vacuum")
    conn.close()

    out_dir = FIXTURES / f"empty_{version}.qda"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    shutil.copy(project_path / "data.qda", out_dir / "data.qda")
    shutil.rmtree(home, ignore_errors=True)
    print(f"Wrote {out_dir / 'data.qda'} ({version})")
    del qt_app
    return 0


if __name__ == "__main__":
    sys.exit(main())
