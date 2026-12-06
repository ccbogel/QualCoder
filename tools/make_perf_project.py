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

"""Build a large project for NFR-03 and time the level 2 queries.

200 sources, 20,000 coded segments and 2,000 relations (by default). The project is made
from the empty v18 fixture, filled with plain SQL as QualCoder writes it, then migrated by
the fork. Timings are printed; the NFR-03 target is under 1 second for the relation
overview (list_relations) and the code profile (relations_for_item).

    uv run python tools/make_perf_project.py [target_folder] [--sources 200 --segments 20000 --relations 2000]
"""

import argparse
import random
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from qualcoder import fork_migrations
from qualcoder.relations import exchange
from qualcoder.relations.model import RelationsModel

FIXTURE = ROOT / "tests" / "fixtures" / "empty_v18.qda"
WORDS = ["Vertrauen", "Zeitdruck", "Führung", "Entscheidung", "Rückzug", "Team", "Arbeit", "Konflikt", "Wandel", "Klarheit", "Begründung", "Unsicherheit", "Leistung", "Kontrolle", "Beteiligung"]


def build(project: Path, n_sources: int, n_segments: int, n_relations: int, seed: int = 1) -> dict:
    rnd = random.Random(seed)
    project.mkdir(parents=True)
    shutil.copy(FIXTURE / "data.qda", project / "data.qda")
    conn = sqlite3.connect(project / "data.qda")
    timings = {}
    t = time.perf_counter()
    cur = conn.cursor()
    fids = []
    for i in range(n_sources):
        text = " ".join(rnd.choice(WORDS) for _ in range(3000))
        cur.execute("insert into source (name, fulltext, owner, date) values (?,?,?,?)",
                    [f"doc{i:04}.txt", text, "perf", "2026-12-06 00:00:00"])
        fids.append((cur.lastrowid, len(text)))
    catids = []
    for i in range(20):
        cur.execute("insert into code_cat (name, owner) values (?, 'perf')", [f"Kategorie {i}"])
        catids.append(cur.lastrowid)
    cids = []
    for i in range(200):
        cur.execute("insert into code_name (name, catid, owner, color) values (?,?, 'perf', '#cccccc')",
                    [f"Code {i}", catids[i % 20]])
        cids.append(cur.lastrowid)
    seen = set()
    while len(seen) < n_segments:
        fid, length = rnd.choice(fids)
        pos0 = rnd.randrange(0, length - 200)
        key = (rnd.choice(cids), fid, pos0, pos0 + rnd.randrange(20, 200))
        if key in seen:
            continue
        seen.add(key)
        cur.execute("insert into code_text (cid, fid, pos0, pos1, seltext, owner) values (?,?,?,?, '', 'perf')", key)
    conn.commit()
    timings['fill QualCoder tables'] = time.perf_counter() - t

    t = time.perf_counter()
    fork_migrations.run_migrations(conn, str(project), make_backup=False)
    fork_migrations.maintain(conn, "perf")
    timings['migrate + maintain (empty level 2)'] = time.perf_counter() - t

    t = time.perf_counter()
    model = RelationsModel(conn, "perf", autocommit=False)
    ctids = [r[0] for r in conn.execute("select ctid from code_text")]
    types = [model.create_type(f"Typ {i}", roles=["Ursache", "Wirkung"]) for i in range(10)]
    for i in range(n_relations):
        relid = model.create_relation(rnd.choice(types), title=f"Relation {i}")
        for role in ("Ursache", "Wirkung"):
            for _ in range(rnd.randint(1, 3)):
                kind = rnd.choice(('code', 'ctid', 'category'))
                item = {'code': cids, 'ctid': ctids, 'category': catids}[kind]
                model.add_member(relid, role, kind, rnd.choice(item))
        for _ in range(rnd.randint(1, 3)):
            fid, length = rnd.choice(fids)
            pos0 = rnd.randrange(0, length - 100)
            model.add_evidence(relid, model.add_passage(fid, 'text', pos0, pos0 + 80))
    conn.commit()
    timings['create relations'] = time.perf_counter() - t

    model = RelationsModel(conn, "perf")
    for label, func in (
            ("relation overview (list_relations)", lambda: model.list_relations()),
            ("overview filtered by source", lambda: model.list_relations(fid=fids[0][0])),
            ("code profile (relations_for_item)", lambda: model.relations_for_item('code', cids[0])),
            ("maintain on open", lambda: fork_migrations.maintain(conn, "perf")),
            ("JSON export", lambda: exchange.export_json(conn))):
        t = time.perf_counter()
        func()
        timings[label] = time.perf_counter() - t
    conn.close()
    return timings


def main() -> int:
    parser = argparse.ArgumentParser(description="NFR-03 performance project")
    parser.add_argument("target", nargs="?", help="folder for perf.qda (default: a temporary folder)")
    parser.add_argument("--sources", type=int, default=200)
    parser.add_argument("--segments", type=int, default=20000)
    parser.add_argument("--relations", type=int, default=2000)
    args = parser.parse_args()
    base = Path(args.target) if args.target else Path(tempfile.mkdtemp(prefix="qc_perf_"))
    project = base / "perf.qda"
    if project.exists():
        print(f"{project} exists already")
        return 1
    timings = build(project, args.sources, args.segments, args.relations)
    print(f"Project: {project}")
    for label, seconds in timings.items():
        print(f"  {label:40} {seconds:8.3f} s")
    slow = [k for k in ("relation overview (list_relations)", "code profile (relations_for_item)")
            if timings[k] >= 1.0]
    print("NFR-03:", "FAILED " + ", ".join(slow) if slow else "ok (overview and code profile under 1 s)")
    return 1 if slow else 0


if __name__ == "__main__":
    sys.exit(main())
