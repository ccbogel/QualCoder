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

"""NFR-05: does unchanged QualCoder open a fork project, and does the fork cope with what
vanilla QualCoder did to it?

1. checks out upstream's base commit into a temporary git worktree,
2. makes a fork project with relations (with the fork's code from this checkout),
3. opens it with the vanilla code (offscreen MainWindow.open_project), deletes a code and
   edits a text the way QualCoder does,
4. opens it again with the fork and checks that level 2 is consistent.

    uv run python tools/check_vanilla_compat.py [--base 8570cbe]

Run it after every upstream merge with the new base commit.
"""

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
DEFAULT_BASE = "8570cbe"  # upstream commit the fork is based on (docs/REQUIREMENTS.md)

VANILLA_SCRIPT = r'''
import json, os, sys, traceback
from unittest.mock import patch
src = sys.argv[1]; project = sys.argv[2]
sys.path.insert(0, src)
os.makedirs(os.path.join(os.environ["HOME"], ".qualcoder"), exist_ok=True)
sys.excepthook = lambda t, v, tb: (traceback.print_exception(t, v, tb), os._exit(3))
from PyQt6 import QtWidgets
qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
import qualcoder.__main__ as qc
assert "fork_migrations" not in open(qc.__file__, encoding="utf-8").read(), "not the vanilla code"
with patch.object(qc.Message, "exec", return_value=0), patch.object(qc.MainWindow, "_offer_first_ai_setup"):
    w = qc.MainWindow(qc.App())
    w.force_quit = True
    w.open_project(project)
    conn = w.app.conn
    result = {"opened": conn is not None, "name": w.app.project_name}
    if conn is not None:
        cid = conn.execute("select cid from code_name where name = 'Ursache A'").fetchone()[0]
        conn.execute("delete from code_name where cid = ?", [cid])
        conn.execute("delete from code_text where cid = ?", [cid])
        conn.execute("update source set fulltext = 'Vorwort. ' || fulltext where name = 'a.txt'")
        conn.commit()
        result["log"] = w.ui.textEdit.toPlainText()[-500:]
        w.close_project()
print("RESULT " + json.dumps(result))
'''


def git(*args, cwd=ROOT) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def make_project(folder: Path) -> Path:
    from qualcoder import fork_migrations
    from qualcoder.relations.model import RelationsModel

    project = folder / "compat.qda"
    project.mkdir()
    for sub in ("documents", "images", "audio", "video"):
        (project / sub).mkdir()
    shutil.copy(ROOT / "tests" / "fixtures" / "empty_v18.qda" / "data.qda", project / "data.qda")
    with sqlite3.connect(project / "data.qda") as conn:
        text = "Weil keiner was erklärt, vertrau ich denen nicht mehr."
        conn.execute("insert into source (name, fulltext, owner) values ('a.txt', ?, 'x')", [text])
        for name in ("Ursache A", "Ursache B", "Wirkung"):
            conn.execute("insert into code_name (name, owner, color) values (?, 'x', '#ffffff')", [name])
        conn.execute("insert into code_text (cid, fid, seltext, pos0, pos1, owner) "
                     "select cid, 1, 'keiner', 5, 11, 'x' from code_name where name = 'Ursache A'")
        conn.commit()
        fork_migrations.run_migrations(conn, str(project), make_backup=False)
        fork_migrations.maintain(conn, "x")
        model = RelationsModel(conn, "x")
        rtid = model.create_type("verursacht", roles=["Ursache", "Wirkung"])
        ids = dict(conn.execute("select name, cid from code_name").fetchall())
        relid = model.create_relation(rtid, members=[("Ursache", 'code', ids["Ursache A"]),
                                                     ("Ursache", 'code', ids["Ursache B"]),
                                                     ("Wirkung", 'code', ids["Wirkung"]),
                                                     ("Ursache", 'ctid', 1)])
        model.add_evidence(relid, model.add_passage(1, 'text', 25, 32))  # "vertrau"
    return project


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=DEFAULT_BASE, help="upstream commit to compare with")
    args = parser.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="qc_compat_"))
    worktree = tmp / "upstream"
    ok = False
    try:
        git("worktree", "add", "--detach", str(worktree), args.base)
        project = make_project(tmp)
        env = dict(os.environ, HOME=str(tmp / "home"), USERPROFILE=str(tmp / "home"), QT_QPA_PLATFORM="offscreen")
        (tmp / "home").mkdir()
        run = subprocess.run([sys.executable, "-c", VANILLA_SCRIPT, str(worktree / "src"), str(project)],
                             env=env, capture_output=True, text=True, timeout=300)
        lines = [l for l in run.stdout.splitlines() if l.startswith("RESULT ")]
        if not lines:
            print(run.stdout[-3000:], run.stderr[-3000:])
            print("FAILED: vanilla QualCoder did not report back")
            return 1
        vanilla = json.loads(lines[-1][7:])
        print("vanilla QualCoder", args.base, "->", {k: v for k, v in vanilla.items() if k != "log"})

        from qualcoder import fork_migrations
        from qualcoder.relations.model import RelationsModel
        with sqlite3.connect(project / "data.qda") as conn:
            report = fork_migrations.maintain(conn, "x")
            model = RelationsModel(conn)
            rel = model.get_relation(1)
            members = {(m.item_type, m.item_id) for m in rel.members}
            passage = model.get_passage(rel.evidence[0].psid)
            checks = {
                "opened in vanilla": vanilla.get("opened") is True,
                "fork version untouched": conn.execute("select value from fork_meta where key='schema_version'")
                .fetchone()[0] == str(fork_migrations.LATEST),
                "deleted code and its coding left the relation": members == {('code', 2), ('code', 3)},
                "relation kept, still complete": rel is not None and not rel.incomplete,
                "evidence followed the vanilla text edit": (passage.seltext, passage.needs_review) == ("vertrau", False),
                "maintenance without error": 'error' not in report,
            }
        for name, passed in checks.items():
            print(f"  {'ok  ' if passed else 'FAIL'} {name}")
        ok = all(checks.values())
        print("NFR-05:", "ok" if ok else "FAILED")
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(worktree)], cwd=ROOT, capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
