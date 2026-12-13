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

Authors: Colin Curtain C, Kai Droege, Justin Missaghieh--Poncet, Lorenzo Salomao
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

"""KWIC concordance (concordancier) over the segments of a corpus, as in IRaMuTeQ.

The query is matched against the token sequence of each segment text: a plain
query matches whole tokens (one or several words), so "chat" does not match
"chats" or "chien"; with regex=True the query is a Python regular expression
applied to the raw text. Each hit is returned with its left and right word
context, and the hits can be sorted KWIC-style (by right context, then left).
"""

import logging
import re
from typing import Optional

from .errors import AnalysisCancelled
from .text import TOKEN_RE, tokenize

logger = logging.getLogger(__name__)


def _token_spans(text: str) -> list:
    """Token spans of a raw text as a list of (start, end, token). """

    return [(m.start(), m.end(), m.group()) for m in TOKEN_RE.finditer(text)]


def _find_matches_in_spans(text: str, spans: list, query: str, ignore_case: bool, regex: bool) -> list:
    """Spans (start, end, matched text, first token index, last token index) of the
    query in a text whose token spans are already computed. """

    if not query:
        return []
    if regex:
        flags = re.IGNORECASE if ignore_case else 0
        try:
            pattern = re.compile(query, flags)
        except re.error as exc:
            raise ValueError(f"Invalid regular expression: {exc}") from exc
        matches = []
        for m in pattern.finditer(text):
            if m.end() == m.start():
                continue  # skip zero-width matches (e.g. "x*"): no token to anchor the context on
            first = next((i for i, span in enumerate(spans) if span[0] >= m.start()), len(spans))
            last = next((i for i in range(len(spans) - 1, -1, -1) if spans[i][1] <= m.end()), -1)
            matches.append((m.start(), m.end(), m.group(), first, max(first, last)))
        return matches
    query_tokens = tokenize(query, lowercase=ignore_case)
    if not query_tokens:
        return []
    haystack = [span[2].lower() if ignore_case else span[2] for span in spans]
    needle = [token.lower() if ignore_case else token for token in query_tokens]
    width = len(needle)
    matches = []
    for i in range(len(spans) - width + 1):
        if haystack[i:i + width] == needle:
            matches.append((spans[i][0], spans[i + width - 1][1], text[spans[i][0]:spans[i + width - 1][1]],
                            i, i + width - 1))
    return matches


def find_matches(text: str, query: str, ignore_case: bool = True, regex: bool = False) -> list:
    """Spans (start, end, matched text) of the query in a raw text.

    Args:
        text: raw text to search
        query: search string; whole-token match unless regex=True
        ignore_case: case-insensitive matching
        regex: interpret query as a Python regular expression on the raw text
    Returns:
        List of (start, end, matched_text), in text order.
    """

    return [(start, end, matched) for start, end, matched, _, _ in
            _find_matches_in_spans(text, _token_spans(text), query, ignore_case, regex)]


def _context(spans: list, first: int, last: int, context: int) -> tuple:
    """Left and right word context around the token span [first, last] (inclusive). """

    left = " ".join(span[2] for span in spans[max(0, first - context):first])
    right = " ".join(span[2] for span in spans[last + 1:last + 1 + context])
    return left, right


def concordance(segments: list, query: str, context: int = 5, ignore_case: bool = True,
                regex: bool = False, sort: str = "none", max_results: Optional[int] = None,
                cancel_check=None) -> list:
    """KWIC concordance of a query over a list of segments.

    Args:
        segments: list of segment dicts from irastats.corpus.build_segments
        query: search string (whole tokens, or regex with regex=True)
        context: number of words of left/right context
        ignore_case: case-insensitive matching
        regex: interpret query as a regular expression
        sort: "none" (corpus order), "right" (KWIC: right context, then left,
            then match), "left" or "match"
        max_results: keep at most this many hits (after sorting)
        cancel_check: optional callable returning True to abort (AnalysisCancelled)
    Returns:
        List of hit dicts {segment, document, case, codes, pos, left, match,
        right}, sorted as requested.
    """

    if sort not in ("none", "right", "left", "match"):
        raise ValueError(f"Unknown sort order: {sort}")
    hits = []
    for index, segment in enumerate(segments):
        if cancel_check is not None and cancel_check():
            raise AnalysisCancelled()
        text = segment.get("text", "") or ""
        spans = _token_spans(text)
        for start, end, matched, first, last in _find_matches_in_spans(text, spans, query, ignore_case, regex):
            left, right = _context(spans, first, last, context)
            hits.append({
                "segment": index,
                "document": segment.get("document", ""),
                "case": segment.get("case", ""),
                "codes": segment.get("codes", []),
                "pos": start,
                "left": left,
                "match": matched,
                "right": right,
            })
    if sort == "right":
        hits.sort(key=lambda h: (h["right"].lower(), h["left"].lower(), h["match"].lower(),
                                 h["segment"], h["pos"]))
    elif sort == "left":
        hits.sort(key=lambda h: (h["left"].lower(), h["right"].lower(), h["match"].lower(),
                                 h["segment"], h["pos"]))
    elif sort == "match":
        hits.sort(key=lambda h: (h["match"].lower(), h["segment"], h["pos"]))
    if max_results is not None:
        hits = hits[:max_results]
    return hits


def concordance_rows(hits: list) -> list:
    """CSV/HTML rows of a concordance: [document, case, left context, match, right context]. """

    return [[h["document"], h["case"], h["left"], h["match"], h["right"]] for h in hits]
