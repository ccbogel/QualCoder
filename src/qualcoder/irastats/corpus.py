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

"""Build the analysable corpus from a QualCoder project database.

A segment is a dictionary:
    {
        "kind": "coded", "case" or "document",
        "text": the segment text,
        "document": file name (source.name),
        "codes": list of code names applied to the segment,
        "case": case name or "" if the segment is not in a case,
        "cases": for each case with text in the segment, its "case" and "case:<attribute name>"
            values, and "whole", False when other cases have the rest of the text,
        "fid", "pos0", "pos1": location in the source document,
        "variables": dict of analysis variables, e.g.
            "code": code names joined with " + ",
            "case": case name,
            "document": file name,
            "file:<attribute name>": file attribute value,
            "case:<attribute name>": case attribute value,
    }

All database access goes through the sqlite connection of the App object
(self.app.conn); no hard-coded database path is used.
"""

import logging
import re
import unicodedata
from collections import Counter
from typing import Iterable, Optional

logger = logging.getLogger(__name__)


def _in_clause(values: Iterable[int]) -> str:
    """SQL placeholders for an IN clause. """
    return ",".join("?" * len(list(values)))


def _attributes_for(conn, attr_type: str, id_: int) -> dict:
    """Attributes of a file or case as {name: value}. attr_type is 'file' or 'case'. """

    cur = conn.cursor()
    cur.execute("select name, value from attribute where attr_type=? and id=?", [attr_type, id_])
    return {name: "" if value is None else value for name, value in cur.fetchall()}


def _cases_for_segment(conn, fid: int, pos0: int, pos1: int, case_ids: Optional[list] = None) -> list:
    """(caseid, name) of every case containing the segment [pos0, pos1] of file fid,
    by caseid. When case_ids is given, only those cases are considered. """

    cur = conn.cursor()
    sql = ("select distinct case_text.caseid, cases.name from case_text join cases on cases.caseid = case_text.caseid "
           "where case_text.fid=? and ? >= case_text.pos0 and ? <= case_text.pos1 ")
    params = [fid, pos0, pos1]
    if case_ids:
        sql += f" and case_text.caseid in ({_in_clause(case_ids)}) "
        params += list(case_ids)
    sql += " order by case_text.caseid"
    cur.execute(sql, params)
    return cur.fetchall()


def _values_by_case(conn, cases: list, case_attributes: dict) -> list:
    """Analysis variables of each (caseid, name, whole): the case name and its
    attributes. The attributes read are kept in case_attributes. """

    values = []
    for caseid, casename, whole in cases:
        if caseid not in case_attributes:
            case_attributes[caseid] = _attributes_for(conn, "case", caseid)
        attributes = {f"case:{name}": value for name, value in case_attributes[caseid].items()}
        values.append({"case": casename, "whole": bool(whole), **attributes})
    return values


def _cases_of_document(conn, fid: int, length: int, case_ids: Optional[list] = None) -> list:
    """(caseid, name, whole) of every case with text in a document, by caseid. whole
    is false when other cases have the rest of the text. When case_ids is given,
    only those cases are considered. """

    cur = conn.cursor()
    # older QualCoder versions linked whole files one character short
    sql = ("select case_text.caseid, cases.name, max(case_text.pos0 <= 0 and case_text.pos1 >= ? - 1) "
           "from case_text join cases on cases.caseid = case_text.caseid "
           "where case_text.fid=? and case_text.pos0 < ? and case_text.pos1 > 0 ")
    params = [length, fid, length]
    if case_ids:
        sql += f"and case_text.caseid in ({_in_clause(case_ids)}) "
        params += list(case_ids)
    cur.execute(sql + "group by case_text.caseid order by case_text.caseid", params)
    cases = cur.fetchall()
    return cases if len(cases) != 1 else [(cases[0][0], cases[0][1], True)]


def _make_variables(document: str, case: str, codes: list, file_attributes: dict, case_attributes: dict) -> dict:
    """Variables dict of a segment: code, case, document and attributes. """

    variables = {
        "document": document,
        "case": case,
        "code": " + ".join(sorted(set(codes))),
    }
    for name, value in file_attributes.items():
        variables[f"file:{name}"] = value
    for name, value in case_attributes.items():
        variables[f"case:{name}"] = value
    return variables


def _full_text(conn, fid: int, cache: dict) -> str:
    """Full text of a file, read once per file. """

    if fid not in cache:
        cur = conn.cursor()
        cur.execute("select fulltext from source where id=?", [fid])
        row = cur.fetchone()
        cache[fid] = row[0] if row is not None and row[0] is not None else ""
    return cache[fid]


def _clean_text(text: str) -> str:
    """Accented letters in one character and no soft hyphens, as both would split the words. """

    return unicodedata.normalize("NFC", text).replace("\u00ad", "")


def build_coded_segments(conn, file_ids: Optional[list] = None, case_ids: Optional[list] = None,
                         code_ids: Optional[list] = None, owner: Optional[str] = None,
                         owners: Optional[list] = None, by_code: bool = False, by_case: bool = False) -> list:
    """Coded text segments of the project as a list of segment dicts.

    Args:
        conn: sqlite connection of the App object (self.app.conn)
        file_ids: restrict to these source ids (None = all files)
        case_ids: restrict to segments inside these cases (None = all)
        code_ids: restrict to these code ids (None = all codes)
        owner: restrict to this coder name (None = all coders)
        owners: restrict to these coder names, e.g. the visible coders only
            (None = all coders, including hidden ones)
        by_code: keep the segments of each code apart, to compare codes. Only
            overlapping spans of the same code are merged
        by_case: keep the segments of each case apart, to compare cases (otherwise
            the case of a segment is the first one containing it, by caseid)
    Returns:
        List of segment dicts, ordered by file and position. Overlapping coded
        spans of a same file are merged into one segment (their text is counted
        once, the code names are joined), so segments never overlap unless
        by_code or by_case is set.
    """

    cur = conn.cursor()
    sql = ("select code_text.ctid, code_text.fid, source.name as filename, code_text.cid, code_name.name as codename, "
           "code_text.pos0, code_text.pos1, code_text.seltext "
           "from code_text join code_name on code_name.cid = code_text.cid "
           "join source on source.id = code_text.fid where 1=1 ")
    params = []
    if owner:
        sql += " and code_text.owner like ? "
        params.append(owner)
    if owners:
        sql += f" and code_text.owner in ({_in_clause(owners)}) "
        params += list(owners)
    if file_ids:
        sql += f" and code_text.fid in ({_in_clause(file_ids)}) "
        params += list(file_ids)
    if code_ids:
        sql += f" and code_text.cid in ({_in_clause(code_ids)}) "
        params += list(code_ids)
    if case_ids:
        sql += (f" and exists (select 1 from case_text where case_text.fid = code_text.fid "
                f"and case_text.caseid in ({_in_clause(case_ids)}) "
                f"and code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1) ")
        params += list(case_ids)
    sql += " order by code_text.fid, code_text.pos0, code_text.pos1, lower(code_name.name)"
    cur.execute(sql, params)
    rows = cur.fetchall()

    # merge overlapping coded spans: rows are ordered by (fid, pos0, pos1), so a
    # row overlapping the segment being built (of its code with by_code) extends it
    texts = {}
    spans = []
    open_spans = {}
    for ctid, fid, filename, cid, codename, pos0, pos1, seltext in rows:
        cases = _cases_for_segment(conn, fid, pos0, pos1, case_ids=case_ids) if by_case else []
        for caseid, casename in cases or [(None, "")]:
            key = (cid if by_code else None, caseid)
            current = open_spans.get(key)
            if current is not None and fid == current["fid"] and pos0 < current["pos1"]:
                if codename not in current["codes"]:
                    current["codes"].append(codename)
                if pos1 > current["pos1"]:
                    # wider than the first coded span: take the text of the union
                    current["pos1"] = pos1
                    fulltext = _full_text(conn, fid, texts)
                    if fulltext:
                        current["text"] = fulltext[current["pos0"]:pos1]
                    elif seltext is not None and len(seltext) > len(current["text"]):
                        current["text"] = seltext
                continue
            open_spans[key] = {
                "kind": "coded",
                "ctid": ctid,
                "fid": fid,
                "document": filename,
                "codes": [codename],
                "case": casename,
                "caseid": caseid,
                "pos0": pos0,
                "pos1": pos1,
                "text": seltext if seltext is not None else _full_text(conn, fid, texts)[pos0:pos1],
                "variables": {},
            }
            spans.append(open_spans[key])

    file_attributes = {}
    case_attributes = {}
    for segment in spans:
        fid = segment["fid"]
        if fid not in file_attributes:
            file_attributes[fid] = _attributes_for(conn, "file", fid)
        cases = [(segment["caseid"], segment["case"])] if segment["caseid"] is not None else []
        if not by_case:
            cases = _cases_for_segment(conn, fid, segment["pos0"], segment["pos1"], case_ids=case_ids)
            segment["caseid"], segment["case"] = cases[0] if cases else (None, "")
        segment["text"] = _clean_text(segment["text"])
        segment["cases"] = _values_by_case(conn, [(*case, True) for case in cases], case_attributes)
        segment["variables"] = _make_variables(segment["document"], segment["case"], segment["codes"],
                                               file_attributes[fid], case_attributes.get(segment["caseid"], {}))
    return spans


def build_case_segments(conn, case_ids: Optional[list] = None, file_ids: Optional[list] = None,
                        by_case: bool = True) -> list:
    """Text assigned to the cases, one segment per case and document.

    Args:
        conn: sqlite connection of the App object (self.app.conn)
        case_ids: cases to include (None = all cases)
        file_ids: restrict to these source ids (None = all text files)
        by_case: every case gets all its text, to compare cases. False = the text
            shared by several cases is only taken once, for the first one
    Returns:
        List of segment dicts with kind "case", ordered by case and file. The
        text ranges of a case in the same document are joined, one per line.
    """

    if case_ids is not None and not case_ids:
        return []
    cur = conn.cursor()
    sql = ("select case_text.caseid, cases.name, source.id, source.name, case_text.pos0, case_text.pos1 "
           "from case_text join cases on cases.caseid = case_text.caseid "
           "join source on source.id = case_text.fid "
           "where source.fulltext is not null ")
    params = []
    if case_ids:
        sql += f" and case_text.caseid in ({_in_clause(case_ids)}) "
        params += list(case_ids)
    if file_ids:
        sql += f" and source.id in ({_in_clause(file_ids)}) "
        params += list(file_ids)
    sql += " order by case_text.pos0, case_text.caseid, case_text.pos1"
    cur.execute(sql, params)
    names = {}
    ranges = {}
    covered = {}  # end of the text already taken in each file (of each case with by_case)
    for caseid, casename, fid, filename, pos0, pos1 in cur.fetchall():
        names[(caseid, fid)] = (casename, filename)
        key = (caseid, fid) if by_case else fid
        pos0 = max(pos0, covered.get(key, 0))
        if pos0 < pos1:
            covered[key] = pos1
            ranges.setdefault((caseid, fid), []).append((pos0, pos1))
    segments = []
    texts = {}
    case_attributes = {}
    for caseid, fid in sorted(ranges, key=lambda k: (names[k][0].lower(), k[0], names[k][1].lower(), k[1])):
        casename, filename = names[(caseid, fid)]
        fulltext = _full_text(conn, fid, texts)
        # adjoining ranges are one: overlapping ones were cut above
        joined = []
        for pos0, pos1 in ranges[(caseid, fid)]:
            if joined and joined[-1][1] == pos0:
                joined[-1][1] = pos1
            else:
                joined.append([pos0, pos1])
        text = _clean_text("\n".join(fulltext[pos0:pos1] for pos0, pos1 in joined))
        if not text.strip():
            continue
        cases = [(caseid, casename, True)]
        if not by_case:
            cases += [case for case in _cases_of_document(conn, fid, len(fulltext), case_ids)
                      if case[2] and case[0] != caseid]
        segments.append({
            "kind": "case",
            "ctid": None,
            "fid": fid,
            "document": filename,
            "codes": [],
            "case": casename,
            "caseid": caseid,
            "cases": _values_by_case(conn, cases, case_attributes),
            "pos0": joined[0][0],
            "pos1": joined[-1][1],
            "text": text,
            "variables": _make_variables(filename, casename, [], _attributes_for(conn, "file", fid),
                                         case_attributes[caseid]),
        })
    return segments


def build_document_segments(conn, file_ids: Optional[list] = None,
                            case_ids: Optional[list] = None) -> list:
    """Whole text documents as segments (one segment per document).

    Args:
        conn: sqlite connection of the App object (self.app.conn)
        file_ids: restrict to these source ids (None = all text files)
        case_ids: restrict to documents overlapping these cases (None = all);
            the first overlapping case (by caseid) and its attributes are
            attached to the document segment. Without a filter, the case is
            attached when it is the only one of the document
    Returns:
        List of segment dicts with kind "document" and the full text. Documents
        without text are left out.
    """

    cur = conn.cursor()
    sql = ("select id, name, fulltext from source "
           "where fulltext is not null and (mediapath is null or mediapath like '/docs/%' or mediapath like 'docs:%') ")
    params = []
    if file_ids:
        sql += f" and id in ({_in_clause(file_ids)}) "
        params += list(file_ids)
    if case_ids:
        sql += (f" and exists (select 1 from case_text where case_text.fid = source.id "
                f"and case_text.caseid in ({_in_clause(case_ids)})) ")
        params += list(case_ids)
    sql += " order by lower(name)"
    cur.execute(sql, params)
    segments = []
    attributes = {}
    for fid, name, fulltext in cur.fetchall():
        if not fulltext.strip():
            continue
        cases = _cases_of_document(conn, fid, len(fulltext), case_ids)
        case_values = _values_by_case(conn, cases, attributes)
        caseid, casename = cases[0][:2] if cases and (case_ids or len(cases) == 1) else (None, "")
        segments.append({
            "kind": "document",
            "ctid": None,
            "fid": fid,
            "document": name,
            "codes": [],
            "case": casename,
            "caseid": caseid,
            "cases": case_values,
            "pos0": 0,
            "pos1": len(fulltext),
            "text": _clean_text(fulltext),
            "variables": _make_variables(name, casename, [], _attributes_for(conn, "file", fid),
                                         attributes.get(caseid, {})),
        })
    return segments


def build_segments(conn, file_ids: Optional[list] = None, case_ids: Optional[list] = None,
                   code_ids: Optional[list] = None, owner: Optional[str] = None,
                   owners: Optional[list] = None, include_documents: bool = False) -> list:
    """Constitute the analysable corpus (equivalent of an IRaMuTeQ corpus).

    Args:
        conn: sqlite connection of the App object (self.app.conn)
        file_ids, case_ids, code_ids, owner, owners: selection filters, None = no filter
        include_documents: also include the whole documents as segments
    Returns:
        List of segment dicts (coded segments, plus whole documents if requested).
    """

    segments = build_coded_segments(conn, file_ids=file_ids, case_ids=case_ids, code_ids=code_ids,
                                    owner=owner, owners=owners)
    if include_documents:
        segments += build_document_segments(conn, file_ids=file_ids, case_ids=case_ids)
    return segments


def build_corpus_segments(conn, file_ids: Optional[list] = None, case_ids: Optional[list] = None,
                          code_ids: Optional[list] = None, owners: Optional[list] = None,
                          variables: tuple = ()) -> list:
    """Segments of the current selection, cut for the partition variables of an analysis.

    Specific codes: their coded texts. Selected cases: the texts assigned to them.
    Otherwise the whole documents. No text is taken twice, except to compare codes
    or cases, as each of them keeps all its text: "code" gives the segments of each
    code apart (of all codes when none is selected), and a case variable gives the
    text of each case.
    """

    by_code = "code" in variables
    by_case = any(variable == "case" or variable.startswith("case:") for variable in variables)
    if code_ids or by_code:
        return build_coded_segments(conn, file_ids=file_ids, case_ids=case_ids, code_ids=code_ids, owners=owners,
                                    by_code=by_code, by_case=by_case)
    if case_ids or by_case:
        return build_case_segments(conn, case_ids=case_ids or None, file_ids=file_ids, by_case=by_case)
    return build_document_segments(conn, file_ids=file_ids)


def project_variables(conn) -> list:
    """Partition variables of the project: document, code, case and every file or case attribute. """

    variables = {"case", "code", "document"}
    cur = conn.cursor()
    cur.execute("select name, caseOrFile from attribute_type")
    for name, attribute_kind in cur.fetchall():
        if attribute_kind in ("file", "case"):
            variables.add(f"{attribute_kind}:{name}")
    return sorted(variables)


def variable_values(segments: list, variable: str) -> list:
    """Value of an analysis variable for each segment, in segment order.

    Args:
        segments: list of segment dicts from build_segments
        variable: key of the segment "variables" dict, e.g. "code", "case",
            "document", "file:<name>", "case:<name>"
    Returns:
        List of strings, "" when the variable is not set for a segment.
    """

    return [str(segment["variables"].get(variable, "")) for segment in segments]


def available_variables(segments: list) -> list:
    """Sorted list of the variable keys present in the corpus. """

    keys = set()
    for segment in segments:
        keys.update(segment["variables"].keys())
    return sorted(keys)


def iramuteq_token(text) -> str:
    """ IRaMuTeQ separates starred variables by spaces, so none can contain whitespace. """

    return re.sub(r"\s+", "_", str(text).strip())


IRAMUTEQ_VAR_RE = re.compile(r"[^\w\-]+")
IRAMUTEQ_MARK_RE = re.compile(r"^[ \t]*(?:\*{4}|-\*)", re.MULTILINE)
IRAMUTEQ_RESERVED_NAMES = ("code", "cas", "doc")
# letters written with two in plain Latin; ñ is one of them because año is not ano
LETTER_PAIRS = str.maketrans({"ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O",
                              "ñ": "ni", "Ñ": "Ni"})


def _without_accents(text: str) -> str:
    """Latin letters without accents. Other writing systems are left as they are. """

    letters = []
    for letter in unicodedata.normalize("NFC", text).translate(LETTER_PAIRS):
        base = unicodedata.normalize("NFD", letter)[0]
        letters.append(base if base.isascii() else letter)
    return "".join(letters)


def _iramuteq_var_token(text) -> str:
    """ Token for the IRaMuTeQ native variable format (*variable_modality):
    no whitespace, accents or special characters (official documentation restricts
    the charset of variable names and values). """

    return IRAMUTEQ_VAR_RE.sub("_", _without_accents(iramuteq_token(text)))


def _iramuteq_variable_names(segments: list) -> dict:
    """IRaMuTeQ name of each attribute variable. IRaMuTeQ reads the name up to the
    first "_", so names have none: "case:Lugar de origen" becomes lugarDeOrigen.
    The attribute kind is added only to names used twice or reserved. """

    keys = sorted({key for segment in segments for key in segment.get("variables", {}) if ":" in key})
    names = {}
    for key in keys:
        words = [word for word in re.split(r"[_\-]+", _iramuteq_var_token(key.partition(":")[2])) if word]
        names[key] = "".join([words[0].lower()] + [word[:1].upper() + word[1:] for word in words[1:]]) if words \
            else "attribute"
    repeated = Counter(names.values())
    for key, name in names.items():
        if repeated[name] > 1 or name in IRAMUTEQ_RESERVED_NAMES:
            names[key] = key.partition(":")[0] + name[:1].upper() + name[1:]
    return names


def segment_to_iramuteq(segment: dict, names: Optional[dict] = None) -> str:
    """One corpus segment in the IRaMuTeQ native text format: a "****" line
    followed by the starred variables (*code_<modality>, *cas_<modality>,
    *doc_<modality>, and one *<attribute>_<modality> per file/case attribute
    with a value), then the segment text.
    """

    names = names if names is not None else _iramuteq_variable_names([segment])
    parts = [f"*code_{_iramuteq_var_token(code)}" for code in sorted(set(segment.get("codes") or []))]
    if segment.get("case"):
        parts.append(f"*cas_{_iramuteq_var_token(segment['case'])}")
    if segment.get("document"):
        parts.append(f"*doc_{_iramuteq_var_token(segment['document'])}")
    for key, value in sorted(segment.get("variables", {}).items()):
        if key in names and str(value).strip():
            parts.append(f"*{names[key]}_{_iramuteq_var_token(value)}")
    header = "**** " + " ".join(parts) if parts else "****"
    # a line of the text starting with **** or -* would start another text or theme
    return header + "\n" + IRAMUTEQ_MARK_RE.sub(" ", segment.get("text", "")) + "\n"


def format_iramuteq(segments: list) -> str:
    """Whole corpus as IRaMuTeQ-formatted text (one "****" block per segment). """

    names = _iramuteq_variable_names(segments)
    return "\n".join(segment_to_iramuteq(segment, names) for segment in segments)


def export_iramuteq(segments: list, filepath: str) -> int:
    """Write the corpus to filepath in the IRaMuTeQ text format.

    Returns:
        The number of segments written.
    """

    with open(filepath, "w", encoding="utf-8") as file_:
        file_.write(format_iramuteq(segments))
    return len(segments)


def parse_iramuteq(text: str) -> list:
    """Parse a corpus in the IRaMuTeQ native text format into segment dicts.

    Each text starts with a "****" line followed by starred variables
    (*variable_modality, name and modality separated on the first "_"), then
    the text body up to the next "****" line. The reserved variables *doc_<name>
    and *cas_<name> give the document and case names; every other variable
    becomes an entry of the segment "variables" dict (a repeated variable name
    is joined with " + ", as for the codes of segment_to_iramuteq).

    Returns:
        List of {"text", "document", "case", "variables"} dicts, in file order.
        Empty list when the text has no "****" header line (not an IRaMuTeQ file).
    """

    text = text.lstrip("\ufeff")
    segments = []
    current = None
    for line in text.splitlines():
        if line.startswith("****"):
            if current is not None:
                segments.append(current)
            variables = {}
            document = ""
            case = ""
            for token in line[4:].split():
                if not token.startswith("*"):
                    continue
                name, sep, value = token[1:].partition("_")
                if not sep:
                    value = ""
                if name == "doc":
                    document = value
                elif name == "cas":
                    case = value
                elif name in variables:
                    variables[name] = variables[name] + " + " + value
                else:
                    variables[name] = value
            current = {"text_lines": [], "document": document, "case": case, "variables": variables}
        elif current is not None:
            current["text_lines"].append(line)
    if current is not None:
        segments.append(current)
    for segment in segments:
        segment["text"] = "\n".join(segment.pop("text_lines")).strip()
    return segments


def iramuteq_to_rows(segments: list) -> tuple:
    """Convert parsed IRaMuTeQ segments to (columns, rows) for a table-like import
    (e.g. the survey import of Manage Files): one row per text, a "doc" column with
    the document name (*doc_, else *cas_, else Text_N), a "text" column with the
    segment text, and one column per variable (the IRaMuTeQ variables become
    attributes).
    """

    var_names = set()
    has_case = False
    for segment in segments:
        var_names.update(segment["variables"])
        if segment["case"]:
            has_case = True
    var_names.discard("doc")
    var_names.discard("text")
    columns = ["doc", "text"]
    if has_case:
        columns.append("cas")
    columns += sorted(var_names)
    rows = []
    for i, segment in enumerate(segments):
        row = dict(segment["variables"])
        if segment["case"]:
            row["cas"] = segment["case"]
        row["doc"] = segment["document"] or segment["case"] or f"Text_{i + 1}"
        row["text"] = segment["text"]
        rows.append({col: row.get(col, "") for col in columns})
    return columns, rows
