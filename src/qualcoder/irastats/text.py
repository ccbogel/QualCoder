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

"""Tokenisation, normalisation, stopwords and light stemming.

The stemming is deliberately light (suffix stripping, no heavy dependency such
as spaCy): the "stem" option of the analyses uses light_stem, the "none" option
keeps the surface forms.
"""

from functools import lru_cache
import logging
import re
from pathlib import Path
from typing import Iterable, Optional

from .. import stopwords as qc_stopwords

logger = logging.getLogger(__name__)

# A token is a run of letters/digits, keeping intra-word hyphens
# (porte-monnaie). Intra-word apostrophes are split afterwards (elisions:
# l'homme -> l, homme), so elided stopwords are filtered out and lexical
# forms are counted separately.
TOKEN_RE = re.compile(r"[^\W_]+(?:['\u2019\-][^\W_]+)*", re.UNICODE)
# Apostrophes (straight and typographic) used to split elisions.
APOSTROPHE_RE = re.compile(r"['\u2019]")
# CJK Unified Ideographs ranges used to split unspaced Chinese/CJK runs.
CJK_SPLIT_RE = re.compile(r"([\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+)")
CJK_RUN_RE = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+$")


@lru_cache(maxsize=1)
def _get_zh_segmenter():
    """Return a callable ``(str) -> list[str]`` backed by ``jieba3`` (preferred)
    or classic ``jieba``, or ``None`` if neither package is installed.
    """
    try:
        from jieba3 import jieba3 as _Jieba3
        return _Jieba3().cut_text
    except ImportError:
        pass
    try:
        import jieba  # type: ignore
        return jieba.lcut
    except ImportError:
        return None


def _tokenize_cjk_run(
    run: str, *, pre_segmented: bool = False, require_segmenter: bool = True
) -> list:
    """Split a contiguous CJK ideograph run into lexical tokens.

    Uses ``jieba3`` (or classic ``jieba`` if installed). If neither segmenter is
    installed, non-Chinese callers (``require_segmenter=False``) and short
    space-separated runs (<= 4 chars) keep the run intact, while unspaced
    Chinese (``language="zh"``) raises ``ImportError`` rather than producing
    synthetic overlapping character bigrams.
    """
    if len(run) <= 1:
        return [run]
    segmenter = _get_zh_segmenter()
    if segmenter is not None:
        return [tok.strip() for tok in segmenter(run) if tok.strip()]
    if not require_segmenter or (pre_segmented and len(run) <= 4):
        return [run]
    raise ImportError(
        "jieba3 (or jieba) is required to segment unspaced Chinese text "
        "(install with: pip install jieba3)."
    )

# Light suffix lists, longest first. Only stripped when the remaining stem is
# at least 4 characters long.
FR_SUFFIXES = (
    "ements", "ement", "ations", "ation", "atrices", "atrice", "ateurs", "ateur",
    "tions", "tion", "ences", "ence", "ments", "ment", "ités", "ité",
    "ives", "ive", "ifs", "if", "euses", "euse", "eux", "ants", "ant",
    "ées", "ée", "és", "é", "ers", "er", "ir", "re", "s",
)
EN_SUFFIXES = ("ing", "ed", "es", "s")
DE_SUFFIXES = (
    "ungen", "heiten", "keit", "schaft", "ern", "em", "en", "er", "es", "e", "n", "s",
)
ES_SUFFIXES = (
    "aciones", "imiento", "adora", "ador", "idad", "mente", "ando", "aban",
    "ados", "adas", "ación", "ción", "es", "os", "as", "a", "s",
)
IT_SUFFIXES = (
    "azioni", "amento", "atrice", "atore", "ità", "mente", "ando", "ati",
    "ate", "iti", "ite", "ano", "ono", "ina", "ine", "ini", "es", "i", "e", "a", "s",
)
PT_SUFFIXES = (
    "ações", "amento", "adora", "ador", "idade", "mente", "ando", "ados",
    "adas", "ção", "ções", "es", "os", "as", "a", "s",
)

SUFFIXES_BY_LANGUAGE = {
    "fr": FR_SUFFIXES,
    "en": EN_SUFFIXES,
    "de": DE_SUFFIXES,
    "es": ES_SUFFIXES,
    "it": IT_SUFFIXES,
    "pt": PT_SUFFIXES,
}

# languages for which no light stemmer exists; stemming them is a no-op and
# logs a warning once per language
_WARNED_LANGUAGES = set()


def tokenize(text: str, lowercase: bool = True, drop_numbers: bool = True,
             language: Optional[str] = None) -> list:
    """Split a text into tokens (formes).

    Args:
        text: raw text
        lowercase: lowercase the tokens
        drop_numbers: drop pure number tokens (years, hours, timestamps such as
            "14:32" which splits into "14" and "32"); they are not lexical forms
        language: optional 2-letter ISO code; when "zh" (or when long unspaced
            CJK runs are present), CJK ideograph runs are segmented via
            jieba3 (or classic jieba if installed).
    Returns:
        List of tokens; punctuation is removed, intra-word hyphens are kept
        and apostrophes split the word (l'homme -> l, homme).
    """

    raw_text = text if text else ""
    tokens = TOKEN_RE.findall(raw_text)
    has_spaces = " " in raw_text
    split = []
    for token in tokens:
        for part in APOSTROPHE_RE.split(token):
            if not part:
                continue
            if drop_numbers and part.isdigit():
                continue
            if CJK_SPLIT_RE.search(part):
                for piece in CJK_SPLIT_RE.split(part):
                    if not piece:
                        continue
                    if drop_numbers and piece.isdigit():
                        continue
                    if CJK_RUN_RE.match(piece):
                        if language == "zh" or len(piece) > 4:
                            split.extend(
                                _tokenize_cjk_run(
                                    piece,
                                    pre_segmented=has_spaces,
                                    require_segmenter=(language == "zh"),
                                )
                            )
                        else:
                            split.append(piece)
                    else:
                        split.append(piece)
            else:
                split.append(part)
    if lowercase:
        split = [token.lower() for token in split]
    return split


def load_stopwords(language: str = "fr", extra_words: Optional[Iterable[str]] = None,
                   custom_path: Optional[str] = None) -> set:
    """Stopwords for a language: built-in ISO list (qualcoder.stopwords) plus
    extra words and an optional editable custom file (one word per line,
    '#' starts a comment).

    Args:
        language: 2-letter ISO code ("fr", "en", "de", "es", ...)
        extra_words: additional words to remove
        custom_path: path of an editable stopword file, or None
    Returns:
        Set of stopwords.
    """

    words = set()
    builtin = getattr(qc_stopwords, language, "") or ""
    words.update(word for word in builtin.split() if word)
    if extra_words:
        words.update(str(word).strip().lower() for word in extra_words if str(word).strip())
    if custom_path:
        path = Path(custom_path)
        if path.is_file():
            with open(path, encoding="utf-8") as file_:
                for line in file_:
                    line = line.split("#", 1)[0].strip().lower()
                    if line:
                        words.add(line)
        else:
            logger.warning("Custom stopwords file not found: %s", custom_path)
    return words


def light_stem(token: str, language: str = "fr") -> str:
    """Light stemming by suffix stripping (no heavy NLP dependency).

    Only one suffix is stripped, and only when the remaining stem is at least
    4 characters long. Languages without a suffix list are returned unchanged.
    """

    suffixes = SUFFIXES_BY_LANGUAGE.get(language)
    if suffixes is None:
        return token
    for suffix in suffixes:
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def normalize_tokens(tokens: list, stopwords: Optional[set] = None, stem: bool = False,
                     language: str = "fr") -> list:
    """Apply stopword removal and optional light stemming to tokens.
    Stemming a language without a light stemmer is a no-op and logs a warning
    once per language. """

    stopwords = stopwords or set()
    if stem and language not in SUFFIXES_BY_LANGUAGE and language not in _WARNED_LANGUAGES:
        _WARNED_LANGUAGES.add(language)
        logger.warning("Light stemming is not available for language '%s'; "
                       "surface forms are kept unchanged.", language)
    normalized = []
    for token in tokens:
        if token in stopwords:
            continue
        if stem:
            token = light_stem(token, language)
        normalized.append(token)
    return normalized


def segment_tokens(text: str, language: str = "fr", lowercase: bool = True,
                   stopwords: Optional[set] = None, stem: bool = False) -> list:
    """Full normalisation pipeline for one segment text: tokenize then normalize. """

    return normalize_tokens(tokenize(text, lowercase=lowercase, language=language), stopwords=stopwords,
                            stem=stem, language=language)
