from __future__ import annotations

from itertools import islice
import locale
from pathlib import Path

import re

from charset_normalizer import from_bytes

# Code pages for Latin scripts. charset-normalizer cannot tell them apart on the same bytes and
# may choose cp1250 for Spanish, which changes accented letters. Within this family the detected
# language decides for long text and the system code page for short text.
LATIN_CODE_PAGES = ("cp1250", "cp1252", "cp1254", "cp1257", "cp1258", "latin_1", "iso8859_2",
                    "iso8859_3", "iso8859_4", "iso8859_9", "iso8859_10", "iso8859_13", "iso8859_14",
                    "iso8859_15", "iso8859_16")
# On short text a DOS code page is a guess, on long text it is kept.
DOS_LATIN_CODE_PAGES = ("cp437", "cp775", "cp850", "cp852", "cp857", "cp858")
LANGUAGE_CODE_PAGES = {
    "Danish": "cp1252", "Dutch": "cp1252", "English": "cp1252", "Finnish": "cp1252", "French": "cp1252",
    "German": "cp1252", "Indonesian": "cp1252", "Italian": "cp1252", "Norwegian": "cp1252",
    "Portuguese": "cp1252", "Spanish": "cp1252", "Swedish": "cp1252",
    "Croatian": "cp1250", "Czech": "cp1250", "Hungarian": "cp1250", "Polish": "cp1250",
    "Romanian": "cp1250", "Serbian": "cp1250", "Slovak": "cp1250", "Slovene": "cp1250",
    "Turkish": "cp1254", "Estonian": "cp1257", "Lithuanian": "cp1257", "Vietnamese": "cp1258"}
MIN_BYTES_TO_TRUST_LANGUAGE = 200
# Accented letters of the languages usually written in each code page. The letters found together
# tell the code pages apart, also in short or tagged text where the language guess fails.
WESTERN_ALPHABETS = ("áéíóúüñªº", "áàâãçéêíóôõúüªº", "àâæçéèêëîïôœùûüÿ", "àèéìíîòóùúªº", "àçèéíïòóúü", "äöüß",
                     "åäöæøé", "áðéíóúýþæö")
CENTRAL_ALPHABETS = ("ąćęłńóśźż", "áčďéěíňóřšťúůýž", "áäčďéíĺľňóôŕšťúýž", "áéíóöőúüű", "ăâîşţ", "čćđšž")
CODE_PAGE_ALPHABETS = {
    "cp1252": WESTERN_ALPHABETS,
    "cp1250": CENTRAL_ALPHABETS,
    "iso8859_2": CENTRAL_ALPHABETS,
    "cp1254": ("çğıİöşüâîû",),
    "cp1257": ("ąčęėįšųūž", "āčēģīķļņšūž", "äöõüšž"),
    "cp1258": ("ăâđêôơư\u0300\u0301\u0303\u0309\u0323",)}  # Vietnamese, with its combining tone marks
MIN_DISTINCT_LETTERS = 3
MAX_LETTERS_COMPARED = 2000
# Share of the letters explained by one language that overrules a detected encoding of another script
SURE_LETTERS_SHARE = 0.9


def _is_latin_script(text: str) -> bool:
    """True when every letter is in the Latin blocks of Unicode."""

    return all(ord(ch) < 0x250 or 0x1E00 <= ord(ch) <= 0x1EFF or not ch.isalpha() for ch in set(text))


def _alphabet_score(text: str, positions: list, alphabet: set, code_page_letters: set) -> tuple[float, int]:
    """Score of the non ASCII characters of a text against an alphabet, and its distinct letters found."""

    score = 0.0
    found = set()
    for position in positions:
        ch = text[position]
        before = text[position - 1] if position else " "
        after = text[position + 1] if position + 1 < len(text) else " "
        if ch in alphabet:
            score += 1
            found.add(ch.lower())
        elif ch in "¿¡" and "ñ" in alphabet:  # Spanish opening marks
            score += 1 if after.isalpha() and not before.isalpha() else -1
        elif ch.isalpha():
            score -= 0.5 if ch in code_page_letters else 1  # A foreign name, or no letter of these languages
        elif ch < "\xa0" or (before.isalpha() and after.isalpha()):
            score -= 1  # Control character, or a symbol inside a word
    return score, len(found)


def _code_page_by_letters(raw_bytes: bytes) -> tuple[str | None, float]:
    """Latin code page whose languages explain the accented letters best, and the share of the letters
    it explains. None without a clear answer."""

    results = []
    for code_page, alphabets in CODE_PAGE_ALPHABETS.items():
        try:
            text = raw_bytes.decode(code_page)
        except UnicodeDecodeError:
            continue
        positions = [match.start() for match in islice(re.finditer(r"[^\x00-\x7f]", text), MAX_LETTERS_COMPARED)]
        letter_sets = [set(letters + letters.upper()) for letters in alphabets]
        code_page_letters = set().union(*letter_sets)
        score, distinct = max(_alphabet_score(text, positions, letters, code_page_letters) for letters in letter_sets)
        results.append((score, distinct, code_page, text, len(positions)))
    if not results:
        return None, 0
    results.sort(key=lambda result: result[0], reverse=True)
    score, distinct, code_page, text, letters_compared = results[0]
    others = [result for result in results[1:] if result[3] != text]  # The same text is the same answer
    if score <= 0 or distinct < MIN_DISTINCT_LETTERS or (others and others[0][0] >= score):
        return None, 0
    return code_page, score / letters_compared


def _latin_code_page(raw_bytes: bytes, best_match, trust_language: bool) -> str | None:
    """Code page for text detected as a Latin script code page, None to keep the detection."""

    long_text = len(raw_bytes) >= MIN_BYTES_TO_TRUST_LANGUAGE
    code_page, letters_share = _code_page_by_letters(raw_bytes)
    if letters_share >= SURE_LETTERS_SHARE:
        return code_page
    if not trust_language:
        if best_match.encoding.startswith("utf_") or not _is_latin_script(str(best_match)):
            return None
    elif best_match.encoding not in LATIN_CODE_PAGES and (
            long_text or best_match.encoding not in DOS_LATIN_CODE_PAGES):
        return None
    if code_page is not None:
        return code_page
    language = best_match.language.split("\u2014")[0]
    if trust_language and long_text and language in LANGUAGE_CODE_PAGES:
        return LANGUAGE_CODE_PAGES[language]
    system_code_page = locale.getpreferredencoding(False).lower()
    return system_code_page if system_code_page.startswith("cp125") else "cp1252"


def decode_text_with_best_encoding(import_file: str | Path, trust_language: bool = True) -> tuple[str, str]:
    """Decode text bytes using UTF-8 first, then charset-normalizer and fallbacks.
    trust_language: False for tagged records such as RIS, where the language guess is unreliable."""

    path = Path(import_file)
    with open(path, "rb") as sourcefile:
        raw_bytes = sourcefile.read()
    if not raw_bytes:
        return "", "empty"

    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return raw_bytes.decode(encoding), encoding
        except UnicodeDecodeError:
            pass

    best_match = from_bytes(raw_bytes).best()
    if best_match is not None:
        code_page = _latin_code_page(raw_bytes, best_match, trust_language)
        if code_page is not None:
            try:
                return raw_bytes.decode(code_page), code_page
            except UnicodeDecodeError:
                pass
        detected_encoding = best_match.encoding if best_match.encoding else "unknown"
        return str(best_match), detected_encoding

    for encoding in ("cp1252", "latin-1"):
        try:
            return raw_bytes.decode(encoding), encoding
        except UnicodeDecodeError:
            pass

    return raw_bytes.decode("utf-8", errors="backslashreplace"), "utf-8(backslashreplace)"