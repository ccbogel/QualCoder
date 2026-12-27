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

Authors: Colin Curtain C, Kai Droege, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

"""KWIC concordance (concordancier) over the segments of a corpus, as in IRaMuTeQ.

The query is matched against the token sequence of each segment text: a plain
query matches whole tokens (one or several words, numbers included), so "chat"
does not match "chats" or "chien"; with regex=True the query is a Python regular
expression applied to the raw text, and each hit is the whole word containing
the match. Each hit is returned with its left and right context as written in the
text, and the hits can be sorted KWIC-style (by right context, then left).
"""

import logging
import re
import unicodedata
from bisect import bisect_left, bisect_right
from typing import Optional

from .errors import AnalysisCancelled
from .text import CJK_SPLIT_RE, token_spans

logger = logging.getLogger(__name__)

# one Chinese character, or a run of anything else
CJK_PIECE_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]|[^\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")


def _searchable_spans(text: str, ignore_case: bool) -> list:
    """Token spans of a raw text as a list of (start, end, token). Chinese
    characters are taken one by one, so a search does not depend on where the
    words are segmented. """

    spans = []
    for start, end, token in token_spans(text):
        if ignore_case:
            token = token.lower()
        if len(token) == end - start and CJK_SPLIT_RE.search(token):
            spans += [(start + piece.start(), start + piece.end(), piece.group())
                      for piece in CJK_PIECE_RE.finditer(token)]
        else:
            spans.append((start, end, token))
    return spans


def _compile(query: str, ignore_case: bool):
    try:
        return re.compile(query, re.IGNORECASE if ignore_case else 0)
    except re.error as err:
        raise ValueError(_("Invalid regular expression: ") + str(err)) from err


def _find_phrase(spans: list, needle: list) -> list:
    """(first, last) token index of every occurrence of a sequence of tokens. """

    width = len(needle)
    return [(i, i + width - 1) for i in range(len(spans) - width + 1)
            if spans[i][2] == needle[0] and [span[2] for span in spans[i:i + width]] == needle]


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

    if not query:
        return []
    if regex:
        # zero-width matches (e.g. "x*") have no text to show
        return [(m.start(), m.end(), m.group()) for m in _compile(query, ignore_case).finditer(text)
                if m.end() > m.start()]
    needle = [span[2] for span in _searchable_spans(query, ignore_case)]
    if not needle:
        return []
    spans = _searchable_spans(text, ignore_case)
    return [(spans[first][0], spans[last][1], text[spans[first][0]:spans[last][1]])
            for first, last in _find_phrase(spans, needle)]


def _hits_in_text(text: str, spans: list, needle: list, pattern) -> list:
    """(start, end, first token, last token) of every hit. A match of a regular
    expression is widened to the whole words it touches; matches in the same
    words count once. When it touches no word, last is first - 1. """

    if pattern is None:
        return [(spans[first][0], spans[last][1], first, last) for first, last in _find_phrase(spans, needle)]
    starts = [span[0] for span in spans]
    ends = [span[1] for span in spans]
    hits = []
    for match in pattern.finditer(text):
        if match.end() == match.start():
            continue
        first = bisect_right(ends, match.start())
        last = bisect_left(starts, match.end()) - 1
        start, end = match.start(), match.end()
        if last >= first:
            start, end = min(start, starts[first]), max(end, ends[last])
        if not hits or hits[-1] != (start, end, first, last):
            hits.append((start, end, first, last))
    return hits


def _context(text: str, spans: list, hit: tuple, context: int) -> tuple:
    """Text around a hit, up to `context` words on each side, on a single line. """

    start, end, first, last = hit
    left = text[spans[max(0, first - context)][0]:start] if context and first > 0 else ""
    right = text[end:spans[min(last + context, len(spans) - 1)][1]] if context and last + 1 < len(spans) else ""
    return " ".join(left.split()), " ".join(right.split())


def _sort_words(text: str) -> list:
    return re.findall(r"\w+", text.lower())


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
    query = unicodedata.normalize("NFC", query)  # as the texts of the corpus
    pattern = _compile(query, ignore_case) if regex and query else None
    needle = [] if regex else [span[2] for span in _searchable_spans(query, ignore_case)]
    hits = []
    for index, segment in enumerate(segments):
        if cancel_check is not None and cancel_check():
            raise AnalysisCancelled()
        if pattern is None and not needle:
            break
        text = segment.get("text", "") or ""
        spans = _searchable_spans(text, ignore_case)
        for hit in _hits_in_text(text, spans, needle, pattern):
            left, right = _context(text, spans, hit, context)
            hits.append({
                "segment": index,
                "document": segment.get("document", ""),
                "case": segment.get("case", ""),
                "codes": segment.get("codes", []),
                "pos": hit[0],
                "left": left,
                "match": " ".join(text[hit[0]:hit[1]].split()),
                "right": right,
            })
    if sort == "right":
        hits.sort(key=lambda h: (_sort_words(h["right"]), _sort_words(h["left"])[::-1], h["match"].lower(),
                                 h["segment"], h["pos"]))
    elif sort == "left":  # from the word next to the match backwards
        hits.sort(key=lambda h: (_sort_words(h["left"])[::-1], _sort_words(h["right"]), h["match"].lower(),
                                 h["segment"], h["pos"]))
    elif sort == "match":
        hits.sort(key=lambda h: (h["match"].lower(), h["segment"], h["pos"]))
    if max_results is not None:
        hits = hits[:max_results]
    return hits


def concordance_rows(hits: list) -> list:
    """CSV/HTML rows of a concordance: [document, case, left context, match, right context]. """

    return [[h["document"], h["case"], h["left"], h["match"], h["right"]] for h in hits]
