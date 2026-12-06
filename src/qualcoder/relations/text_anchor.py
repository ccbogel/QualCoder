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

"""Keeps text passages (rel_passage, kind 'text') in place when a text is edited (DAT-04).

QualCoder changes source.fulltext in several places (text editor, edit mode of the coding
view, PDF text, A/V transcripts, file replacement, Manage files), and vanilla QualCoder may
edit a fork project too. Instead of a hook in each of them, the trigger
fork_source_text_update stores the text as it was before the first edit in
rel_text_pending. apply_pending() then maps every passage of that source from the old to
the new text:

1. map pos0 and pos1 through the diff (diff-match-patch, as edit_textfile.py does);
2. if the mapped place does not hold seltext, take the occurrence of seltext nearest to it;
3. if seltext is gone but the mapped place is still similar (an edit inside the passage),
   keep the mapped place and take its text as the new seltext;
4. otherwise mark needs_review = 1 and keep the best guess (fuzzy match or mapped place).

reanchor_all() checks every text passage against its seltext; it runs on each project
open as a safety net for edits made while the trigger was missing.
"""

import sqlite3

import diff_match_patch

SIMILAR = 0.8  # share of unchanged characters for an edit inside a passage to count as safe


def _similarity(dmp, a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    diffs = dmp.diff_main(a, b, False)
    return 1 - dmp.diff_levenshtein(diffs) / max(len(a), len(b))


def locate(dmp, new_text: str, seltext: str, n0: int, n1: int) -> tuple[int, int, str, bool]:
    """Find a passage in new_text near the expected place n0..n1.
    Returns:
        pos0, pos1, seltext, needs_review
    """

    length = len(new_text)
    n0, n1 = max(0, min(n0, length)), max(0, min(n1, length))
    if seltext and new_text[n0:n1] == seltext:
        return n0, n1, seltext, False
    if seltext:
        best, start = None, new_text.find(seltext)
        while start != -1:
            if best is None or abs(start - n0) < abs(best - n0):
                best = start
            start = new_text.find(seltext, start + 1)
        if best is not None:
            return best, best + len(seltext), seltext, False
    if n1 > n0 and seltext and _similarity(dmp, seltext, new_text[n0:n1]) >= SIMILAR:
        return n0, n1, new_text[n0:n1], False
    if seltext and length:
        pattern = seltext[:dmp.Match_MaxBits]
        loc = dmp.match_main(new_text, pattern, n0)
        if loc != -1:
            p1 = min(length, loc + len(seltext))
            return loc, p1, new_text[loc:p1], True
    if n1 <= n0:
        n1 = min(length, n0 + max(1, len(seltext or "")))
    return n0, n1, new_text[n0:n1], True


def remap(conn: sqlite3.Connection, fid: int, old_text: str, new_text: str) -> list[int]:
    """Map the text passages of one source from old_text to new_text.
    Returns:
        psids that now need review
    """

    dmp = diff_match_patch.diff_match_patch()
    dmp.Diff_Timeout = 2.0
    diffs = dmp.diff_main(old_text or "", new_text or "")
    review = []
    rows = conn.execute("SELECT psid, pos0, pos1, seltext, needs_review FROM rel_passage "
                        "WHERE fid = ? AND kind = 'text'", [fid]).fetchall()
    for psid, pos0, pos1, seltext, flagged in rows:
        n0 = dmp.diff_xIndex(diffs, pos0 or 0)
        n1 = dmp.diff_xIndex(diffs, pos1 or 0)
        p0, p1, sel, uncertain = locate(dmp, new_text or "", seltext or "", n0, n1)
        needs_review = 1 if (uncertain or flagged) else 0
        if needs_review and not flagged:
            review.append(psid)
        if (p0, p1, sel, needs_review) != (pos0, pos1, seltext, flagged):
            conn.execute("UPDATE rel_passage SET pos0 = ?, pos1 = ?, seltext = ?, needs_review = ? WHERE psid = ?",
                         [p0, p1, sel, needs_review, psid])
    return review


def apply_pending(conn: sqlite3.Connection) -> list[int]:
    """Apply all stored text edits to the passages; the caller handles the transaction.
    Returns:
        psids that now need review
    """

    review = []
    for fid, old_text in conn.execute("SELECT fid, old_text FROM rel_text_pending").fetchall():
        row = conn.execute("SELECT fulltext FROM source WHERE id = ?", [fid]).fetchone()
        if row is not None:
            review += remap(conn, fid, old_text, row[0])
        conn.execute("DELETE FROM rel_text_pending WHERE fid = ?", [fid])
    return review


def reanchor_all(conn: sqlite3.Connection) -> list[int]:
    """Check every text passage against its seltext and relocate the ones that moved.
    Returns:
        psids that now need review
    """

    dmp = diff_match_patch.diff_match_patch()
    review = []
    rows = conn.execute("""SELECT p.psid, p.pos0, p.pos1, p.seltext, p.needs_review, s.fulltext
        FROM rel_passage p JOIN source s ON s.id = p.fid WHERE p.kind = 'text'""").fetchall()
    for psid, pos0, pos1, seltext, flagged, text in rows:
        text = text or ""
        if seltext is not None and pos0 is not None and pos1 is not None and text[pos0:pos1] == seltext:
            continue
        p0, p1, sel, uncertain = locate(dmp, text, seltext or "", pos0 or 0, pos1 or 0)
        needs_review = 1 if (uncertain or flagged) else 0
        if needs_review and not flagged:
            review.append(psid)
        conn.execute("UPDATE rel_passage SET pos0 = ?, pos1 = ?, seltext = ?, needs_review = ? WHERE psid = ?",
                     [p0, p1, sel, needs_review, psid])
    return review
