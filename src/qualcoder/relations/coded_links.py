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

"""Takes QualCoder's segment links (table coded_links) over as relations (REL-14, REL-15).

Runs on every project open, so links made later in vanilla QualCoder follow too. A link is
recognised by its natural key (fromtype, fromid, totype, toid), stored in relation.origin,
never by its rowid: coded_links has no primary key and the vacuum on every open may
renumber it. The table coded_links itself is never changed.
"""

import json
import sqlite3
from dataclasses import dataclass, field

from ..fork_i18n import tr
from . import schema
from .model import RelationsModel

ORIGIN_PREFIX = "coded_links:"
CODING_TYPES = ('ctid', 'imid', 'avid')
_ORPHANS_KEY = "coded_links_orphans_reported"


@dataclass
class SyncResult:
    imported: int = 0
    orphans: list[str] = field(default_factory=list)  # all links whose segments are missing
    new_orphans: list[str] = field(default_factory=list)  # orphans not reported in the journal before
    types_created: list[str] = field(default_factory=list)


def origin_key(fromtype, fromid, totype, toid) -> str:
    return f"{ORIGIN_PREFIX}{fromtype}:{fromid}>{totype}:{toid}"


def _type_and_roles(model: RelationsModel, reltype, result: SyncResult) -> tuple[int, int, int]:
    """Directed type named like the link's reltype, with a source and a target role.
    An existing type is reused when it is directed and has exactly two roles; otherwise a
    separate type '<name> (coded_links)' is used."""

    name = (str(reltype) if reltype is not None else "").strip() or tr("linked with")
    for candidate in (name, f"{name} (coded_links)"):
        rel_type = model.find_type(candidate)
        if rel_type is None:
            rtid = model.create_type(candidate, directed=True, roles=[tr("Source"), tr("Target")],
                                     memo=tr("Taken over from QualCoder's links between coded segments."))
            result.types_created.append(candidate)
            roles = model.roles(rtid)
            return rtid, roles[0].roleid, roles[1].roleid
        if rel_type.directed and len(rel_type.roles) == 2:
            return rel_type.rtid, rel_type.roles[0].roleid, rel_type.roles[1].roleid
    raise RuntimeError(f"No usable relation type for coded_links reltype {name!r}")


def sync(conn: sqlite3.Connection, owner: str) -> SyncResult:
    """Create a relation for every coded_links row that has none yet.
    Runs inside the caller's transaction."""

    result = SyncResult()
    try:
        rows = conn.execute("SELECT fromtype, fromid, totype, toid, reltype, relstrength, memo, date, owner "
                            "FROM coded_links").fetchall()
    except sqlite3.OperationalError:
        return result  # project older than v18
    model = RelationsModel(conn, owner, autocommit=False)
    done = {r[0] for r in conn.execute("SELECT origin FROM relation WHERE origin LIKE ?", [ORIGIN_PREFIX + "%"])}
    types: dict[str, tuple[int, int, int]] = {}
    for fromtype, fromid, totype, toid, reltype, strength, memo, date, link_owner in rows:
        key = origin_key(fromtype, fromid, totype, toid)
        if key in done:
            continue
        if fromtype not in CODING_TYPES or totype not in CODING_TYPES or fromid is None or toid is None \
                or not model.item_exists(fromtype, fromid) or not model.item_exists(totype, toid):
            result.orphans.append(key)
            continue
        type_key = (str(reltype) if reltype is not None else "").strip()
        if type_key not in types:
            types[type_key] = _type_and_roles(model, reltype, result)
        rtid, source_role, target_role = types[type_key]
        weight = None
        if strength is not None:
            try:
                weight = max(-1.0, min(1.0, float(strength)))
            except (TypeError, ValueError):
                weight = None
        model.create_relation(rtid, memo=memo or None, weight=weight, origin=key, owner=link_owner or owner,
                              date=date or None,
                              members=[(source_role, fromtype, fromid), (target_role, totype, toid)])
        done.add(key)
        result.imported += 1
    reported = set(json.loads(schema.meta_get(conn, _ORPHANS_KEY) or "[]"))
    result.new_orphans = [k for k in result.orphans if k not in reported]
    if result.new_orphans:
        schema.meta_set(conn, _ORPHANS_KEY, json.dumps(sorted(reported | set(result.new_orphans))))
    return result


def journal_text(result: SyncResult) -> str:
    """Journal entry for a sync that imported links or found new orphans."""

    lines = [tr("Links between coded segments (coded_links) taken over as relations: ") + str(result.imported)]
    if result.types_created:
        lines.append(tr("New relation types: ") + ", ".join(result.types_created))
    if result.new_orphans:
        lines.append(tr("Skipped because a linked segment no longer exists:"))
        lines += [f"  {k[len(ORIGIN_PREFIX):]}" for k in result.new_orphans]
    return "\n".join(lines)
