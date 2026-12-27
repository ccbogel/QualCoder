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

"""Tokenisation, normalisation, stopwords and light stemming.

The stemming is deliberately light (a few rules per language, no heavy
dependency such as spaCy): the "stem" option of the analyses uses light_stem,
the "none" option keeps the surface forms. Function words can be removed, or
kept as supplementary forms as IRaMuTeQ does (see segment_forms).
"""

from functools import lru_cache
import logging
import re
from pathlib import Path
from typing import Iterable, NamedTuple, Optional

from .. import stopwords as qc_stopwords

logger = logging.getLogger(__name__)

# A token is a run of letters/digits, keeping intra-word hyphens
# (porte-monnaie). Intra-word apostrophes are split afterwards (elisions:
# l'homme -> l, homme), so elided stopwords are filtered out and lexical
# forms are counted separately.
TOKEN_RE = re.compile(r"[^\W_]+(?:['\u2019\-][^\W_]+)*", re.UNICODE)
# French words written with an apostrophe that are not elisions: kept whole
KEEP_APOSTROPHE = frozenset({"aujourd'hui", "quelqu'un", "quelqu'une", "prud'homme", "prud'hommes",
                             "presqu'île", "presqu'îles"})
# Transcript timestamps such as 12:45, 00:12:45 or 00:12:45.320 are not words.
TIMESTAMP_RE = re.compile(r"(?<![\w:])\d{1,2}(?::\d{2}){1,2}(?:[.,\-]\d+)?(?![\w:])")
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


# French suffixes, longest first. Only stripped when the remaining stem is at
# least 4 characters long.
FR_SUFFIXES = (
    "ements", "ement", "ations", "ation", "atrices", "atrice", "ateurs", "ateur",
    "tions", "tion", "ences", "ence", "ments", "ment", "ités", "ité",
    "ives", "ive", "ifs", "if", "euses", "euse", "eux", "ants", "ant",
    "ées", "ée", "és", "é", "ers", "er", "ir", "re", "s",
)


class StemRules(NamedTuple):
    """Light stemming rules of a language, applied in this order. """

    plural: tuple = ()  # (ending, replacement), first match only
    plural_s_after: str = ""  # a final s is dropped after these letters
    final_vowels: tuple = ()  # (vowels, letters left at least), dropped at the end of the word
    endings_after_vowel: tuple = ()  # one of these is dropped when a final vowel was
    endings: tuple = ()  # one of these is dropped otherwise
    min_stem: int = 4


STEM_RULES = {
    "es": StemRules(
        plural=(("ces", "c"), ("z", "c"), ("eses", "es"), ("dades", "dad"), ("tades", "tad"), ("nes", "n"),
                ("res", "r")),
        plural_s_after="aeiou", final_vowels=(("ao", 4), ("e", 3)),
        endings_after_vowel=(
            "amient", "imient", "acion", "icion", "ador", "edor", "idor", "ment", "ariam", "eriam", "iriam",
            "ieram", "abam", "iend", "and", "ari", "eri", "iri", "ab", "ad", "id", "am", "em", "im"),
        endings=(
            "acion", "icion", "ador", "edor", "idor", "arian", "erian", "irian", "ieron", "aron", "aban",
            "ian", "ar", "er", "ir", "an", "en")),
    "pt": StemRules(
        plural=(("ões", "ão"), ("ães", "ão"), ("ais", "al"), ("éis", "el"), ("eis", "el"), ("óis", "ol"),
                ("res", "r"), ("zes", "z"), ("eses", "es"), ("ns", "m")),
        plural_s_after="aeiou", final_vowels=(("ao", 4), ("e", 3)),
        endings_after_vowel=(
            "ament", "iment", "ador", "edor", "idor", "ment", "ariam", "eriam", "iriam", "aça", "iça", "and",
            "end", "ind", "ari", "eri", "iri", "av", "ad", "id", "am", "em", "im"),
        endings=("ador", "edor", "idor", "avam", "aram", "eram", "iram", "iam", "ou", "eu", "iu", "ar", "er", "ir",
                 "am", "em")),
    "it": StemRules(
        plural=(("io", "i"), ("ia", "i"), ("ie", "i"), ("ii", "i")), final_vowels=(("aeio", 3),),
        endings_after_vowel=(
            "ament", "iment", "azion", "izion", "ator", "itor", "ment", "aron", "iron", "avan", "evan", "ivan",
            "iam", "and", "end", "av", "ev", "iv", "at", "ut", "it", "ar", "er", "ir", "an", "on"), min_stem=3),
    "de": StemRules(
        plural=(("nissen", "nis"), ("nisse", "nis"), ("innen", "in"), ("ern", "er"), ("eln", "el"), ("en", ""),
                ("es", ""), ("e", "")),
        plural_s_after="aobdfghklmnrt", endings=("er",), min_stem=3),
    "en": StemRules(
        plural=(("ies", "y"), ("sses", "ss"), ("xes", "x"), ("ches", "ch"), ("shes", "sh")),
        plural_s_after="abcdefghiklmnoprtvwyz", final_vowels=(("e", 3),), endings=("ing", "ed"), min_stem=3),
}
# accents are ignored in the stems (camión, camiones), except the tilde of ñ
STEM_ACCENTS = str.maketrans("áàâãäéèêëíìîïóòôõöúùûü", "aaaaaeeeeiiiiooooouuuu")
# words that only look like a plural or a verb form
STEM_EXCEPTIONS = frozenset({"dios", "deus", "seis", "fils", "fois", "voix", "prix", "taux", "faux"})
# frequent plurals that the rules do not join with their singular
IRREGULAR_PLURALS = {
    "es": {"autobuses": "autobús"},
    "pt": {"mães": "mãe", "pais": "pai", "leis": "lei", "reis": "rei", "pés": "pé", "difíceis": "difícil",
           "fáceis": "fácil"},
    "it": {"uomini": "uomo", "ore": "ora", "usi": "uso", "vie": "via", "cose": "cosa", "questioni": "questione",
           "doveri": "dovere", "chiavi": "chiave"},
    "fr": {"ans": "an", "maux": "mal", "travaux": "travail", "yeux": "œil"},
    "en": {"children": "child", "men": "man", "women": "woman", "wives": "wife", "notes": "note", "themes": "theme"},
    "de": {"themen": "thema", "firmen": "firma", "ehen": "ehe", "seiten": "seite"},
}
STEMMING_LANGUAGES = ("fr", *STEM_RULES)

# languages without light stemming: a warning is logged once per language
_WARNED_LANGUAGES = set()


def _is_number(token: str) -> bool:
    """Numbers, also in dates and ranges (2019-2020). """

    return token.replace("-", "").isdigit()


def token_spans(text: str) -> list:
    """(start, end, token) of every token of a raw text, numbers included.
    Elisions are split (l'homme -> l, homme). """

    spans = []
    for match in TOKEN_RE.finditer(text or ""):
        token = match.group().replace("\u2019", "'")
        if token.lower() in KEEP_APOSTROPHE:
            spans.append((match.start(), match.end(), token))
            continue
        start = match.start()
        for part in token.split("'"):
            if part:
                spans.append((start, start + len(part), part))
            start += len(part) + 1
    return spans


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
    has_spaces = " " in raw_text
    split = []
    for _start, _end, part in token_spans(raw_text):
        if drop_numbers and _is_number(part):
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


def stemming_available(language: str) -> bool:
    return language in STEMMING_LANGUAGES


def light_stem(token: str, language: str = "fr") -> str:
    """Light stemming by rules (no heavy NLP dependency): joins the singular and
    plural of a word, and its most regular verb forms. Languages without rules
    are returned unchanged. """

    if token in STEM_EXCEPTIONS:
        return token
    token = IRREGULAR_PLURALS.get(language, {}).get(token, token)
    if language == "fr":
        return _stem_french(token)
    rules = STEM_RULES.get(language)
    if rules is None:
        return token
    word = token
    for ending, replacement in rules.plural:
        if word.endswith(ending) and len(word) - len(ending) + len(replacement) >= 3:
            word = word[:-len(ending)] + replacement
            break
    word = word.translate(STEM_ACCENTS)
    if len(word) >= 4 and word[-1] == "s" and word[-2] in rules.plural_s_after \
            and (len(word) > 4 or word[-2] not in "iu"):
        word = word[:-1]
    endings = rules.endings
    if any(word[-1] in vowels and len(word) > letters for vowels, letters in rules.final_vowels):
        word = word[:-1]
        endings = rules.endings_after_vowel or endings
        if language == "it" and word.endswith(("ch", "gh")):  # amico, amiche
            word = word[:-1]
    for ending in endings:
        if word.endswith(ending) and len(word) - len(ending) >= rules.min_stem and not word.endswith("eed"):
            word = word[:-len(ending)]
            if language == "en" and word[-1] == word[-2] and word[-1] not in "lsz":  # stopped, stop
                word = word[:-1]
            break
    return word


def _is_function_word(token: str, function_words: set) -> bool:
    """In the list, or made only of words of the list (est-ce, a-t-il). """

    return token in function_words or ("-" in token and all(part in function_words for part in token.split("-")))


def _stem_content_word(token: str, language: str, function_words: set) -> str:
    """Stem of a content word. It stays whole when the stem is a function word
    (seres and ser, beings and being). """

    stem = light_stem(token, language)
    if stem in function_words:
        return IRREGULAR_PLURALS.get(language, {}).get(token, token)
    return stem


def _stem_french(token: str) -> str:
    if len(token) >= 4:
        if len(token) > 4 and token.endswith("aux"):
            token = token[:-1] if token.endswith("eaux") else token[:-2] + "l"
        elif token[-1] in "sx" and not token.endswith("ss"):
            token = token[:-1]
    for suffix in FR_SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[:-len(suffix)]
    return token


def normalize_tokens(tokens: list, stopwords: Optional[set] = None, stem: bool = False,
                     language: str = "fr") -> list:
    """Apply stopword removal and optional light stemming to tokens.
    Stemming a language without a light stemmer is a no-op and logs a warning
    once per language. """

    stopwords = stopwords or set()
    if stem and not stemming_available(language) and language not in _WARNED_LANGUAGES:
        _WARNED_LANGUAGES.add(language)
        logger.warning("Light stemming is not available for language '%s'; "
                       "surface forms are kept unchanged.", language)
    normalized = []
    for token in tokens:
        if _is_function_word(token, stopwords):
            continue
        normalized.append(_stem_content_word(token, language, stopwords) if stem else token)
    return normalized


def segment_tokens(text: str, language: str = "fr", lowercase: bool = True,
                   stopwords: Optional[set] = None, stem: bool = False) -> list:
    """Full normalisation pipeline for one segment text: tokenize then normalize. """

    return normalize_tokens(tokenize(text, lowercase=lowercase, language=language), stopwords=stopwords,
                            stem=stem, language=language)


def segment_forms(text: str, language: str = "fr", lowercase: bool = True, stopwords: Optional[set] = None,
                  stem: bool = False) -> list:
    """Every token of a segment as (form, is_function_word), keeping the function
    words so they can become supplementary forms. Numbers count as function words.
    Timestamps are left out. """

    stopwords = stopwords or set()
    forms = []
    for token in tokenize(TIMESTAMP_RE.sub(" ", text or ""), lowercase=lowercase, drop_numbers=False,
                          language=language):
        is_function = _is_number(token) or _is_function_word(token, stopwords)
        forms.append((_stem_content_word(token, language, stopwords) if stem and not is_function else token,
                      is_function))
    return forms
