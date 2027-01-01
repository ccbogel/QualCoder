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

Authors: Colin Curtain C, Kai Dröge, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder.org/

What is behind each mark of the Charts report, and the viewer that shows it.
"""

from dataclasses import dataclass, field
import html

from PyQt6 import QtCore, QtGui, QtWidgets

from .code_in_all_files import DialogCodeInAllFiles
from .helpers import DialogCodeInText, doc_end_position, Message, msecs_to_mins_and_secs, select_file_to_save
from .report_relations import code_relation_type
from .select_linked_coded import load_coded_segments, segment_context_data
from .simple_wordcloud import Wordcloud

# Coding table and file id column of each segment type
CODING_TABLES = {"ctid": ("code_text", "fid"), "imid": ("code_image", "id"), "avid": ("code_av", "id")}


@dataclass
class SegmentBlock:
    """Segments, or a note without segments, shown together. A block with a heading counts as one item."""

    segments: list
    heading: str = ""
    text: str = ""

    def item_count(self):
        return 1 if self.heading else len(self.segments)


def ids_sql(ids):
    return "(" + ",".join(str(int(id_)) for id_ in ids) + ")"


def _file_and_position(segment):
    start = (segment["y1"], segment["x1"]) if segment["kind"] == "image" else (segment["pos0"], segment["pos1"])
    return segment["file_name"].casefold(), segment["kind"], segment.get("pdf_page") or 0, start


# --- what the marks of each kind of chart stand for ---

@dataclass
class ChartSegmentSource:
    """Codings behind a mark, with the filters the chart was drawn with, even if the options change later."""

    cids_of_name: dict  # Code or category name to the cids its mark adds up
    owner: str = "*"  # Sql glob pattern
    segment_types: tuple = ("ctid", "imid", "avid")
    file_filter: str = ""  # Sql condition on the file id, e.g. " in (1,2)"
    text_filter: str = ""  # Sql condition that keeps the text codings inside the selected cases
    case_filter: str = ""  # Sql condition on case_text that leaves out the cases that are not selected
    grouper: str = ""  # "file", "case", or empty when the marks stand for codes alone
    group_ids: dict = field(default_factory=dict)  # File or case name to id
    code_is_first: bool = True  # Codes are the category axis, the rows or the source nodes
    links: tuple = ()  # (code name, file or case name) of each link of a sankey

    def label(self):
        return _("Coded segments")

    def code_and_group(self, names):
        """Code name and file or case name of a mark."""

        code_name, group_name = names if self.code_is_first else (names[1], names[0])
        if not self.grouper:
            return code_name or group_name, ""
        return code_name, group_name

    def mark_name(self, names):
        return " | ".join(name for name in self.code_and_group(names) if name)

    def load_blocks(self, app, names):
        """SegmentBlocks of a mark.

        Args:
            app: App class
            names: names of the mark, from ChartFigure.names_at
        """

        return [SegmentBlock(self.load_segments(app, names))]

    def load_segments(self, app, names):
        """Segment dictionaries of a mark, ordered by file and position.
        In the charts by case each segment has the name of its case, and it is listed with each case it belongs to,
        as it counts in each one."""

        code_name, group_name = self.code_and_group(names)
        code_names, group_names = [code_name], [group_name]
        if self.links and not group_name:
            group_names = [group for code, group in self.links if code == code_name]
        elif self.links and not code_name:
            code_names = [code for code, group in self.links if group == group_name]
        cids = set().union(*(self.cids_of_name.get(name, ()) for name in code_names))
        group_ids = [self.group_ids[name] for name in group_names if name in self.group_ids]
        if not cids or (self.grouper and not group_ids):
            return []
        if self.grouper != "case":
            return self.load_codings(app, f"cid in {ids_sql(cids)}", group_ids)
        segments = []
        for case_name in sorted(set(group_names).intersection(self.group_ids), key=str.casefold):
            codings = self.load_codings(app, f"cid in {ids_sql(cids)}", [self.group_ids[case_name]])
            segments += [dict(coding, case_name=case_name) for coding in codings]
        return segments

    def load_codings(self, app, code_condition="1", group_ids=()):
        cur = app.conn.cursor()
        wanted = {}
        for segment_type in self.segment_types:
            table, file_column = CODING_TABLES[segment_type]
            sql = f"select {segment_type} from {table} where {code_condition} and owner glob ?"
            if self.file_filter:
                sql += f" and {file_column}{self.file_filter}"
            if segment_type == "ctid":
                sql += self.text_filter
            if self.grouper == "file":
                sql += f" and {file_column} in {ids_sql(group_ids)}"
            elif self.grouper == "case":
                sql += f" and exists (select 1 from case_text where case_text.caseid in {ids_sql(group_ids)} " \
                       f"and case_text.fid={table}.{file_column}"
                if segment_type == "ctid":
                    sql += " and code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1"
                sql += self.case_filter + ")"
            cur.execute(sql, [self.owner])
            wanted[segment_type] = {row[0] for row in cur.fetchall()}
        return sorted(load_coded_segments(app, wanted).values(), key=_file_and_position)


@dataclass
class HistorySource(ChartSegmentSource):
    """Coding history: a point is one coding, or the creation of a code, which shows the codings of the code."""

    def mark_name(self, names):
        return " | ".join(dict.fromkeys(f"{code}, {event}" for code, event, _key in names))

    def load_blocks(self, app, names):
        wanted = {}
        for _code, _event, key in names:
            if key:
                segment_type, _separator, id_ = key.partition(":")
                wanted.setdefault(segment_type, set()).add(int(id_))
        if wanted:
            return [SegmentBlock(sorted(load_coded_segments(app, wanted).values(), key=_file_and_position))]
        cids = set().union(*(self.cids_of_name.get(code, ()) for code, _event, _key in names))
        return [SegmentBlock(self.load_codings(app, f"cid in {ids_sql(cids)}"))]


@dataclass
class SegmentPairSource(ChartSegmentSource):
    """Pairs of related text segments of two codes: co-occurrence and code relations."""

    segment_types: tuple = ("ctid",)
    relations: frozenset = frozenset("EIO")
    largest_gap: int = 0  # Characters between two segments in Proximity, 0 for no limit

    def label(self):
        return _("Coded segment pairs")

    def mark_name(self, names):
        return " | ".join(name for name in names if name)

    def load_blocks(self, app, names):
        code_pairs = [names]
        if not all(names):
            side = 0 if names[0] else 1
            code_pairs = [link for link in self.links if link[side] == names[side]]
        relation_names = {"E": _("Exact"), "I": _("Inclusion"), "O": _("Overlap"), "P": _("Proximity")}
        blocks = []
        for code_pair in code_pairs:
            first, second = (self._segments_by_file(app, name) for name in code_pair)
            for fid, segments in first.items():
                for segment in segments:
                    for other, relation in self._related_segments(segment, second.get(fid, ())):
                        heading = f"{len(blocks) + 1}. {relation_names[relation]}"
                        blocks.append(SegmentBlock([segment, other], heading))
        return blocks

    def _segments_by_file(self, app, code_name):
        cids = self.cids_of_name.get(code_name, ())
        by_file = {}
        for segment in self.load_codings(app, f"cid in {ids_sql(cids)}"):
            by_file.setdefault(segment["fid"], []).append(segment)
        return by_file

    def _related_segments(self, segment, others):
        """Others are ordered by position, so the search stops at the first one too far to be related."""

        window = self.largest_gap if "P" in self.relations else 0
        unlimited = "P" in self.relations and self.largest_gap == 0
        for other in others:
            if not unlimited and other["pos0"] > segment["pos1"] + window:
                break
            relation, gap = code_relation_type(segment["pos0"], segment["pos1"], other["pos0"], other["pos1"])
            if relation in self.relations and not (relation == "P" and 0 < self.largest_gap < gap):
                yield other, relation


@dataclass
class AttributeSource(ChartSegmentSource):
    """Files or cases with an attribute value, each one with its coded segments."""

    attribute: str = ""

    def label(self):
        return _("Files") if self.grouper == "file" else _("Cases")

    def mark_name(self, names):
        return f"{self.attribute} | {names[0]}"

    def load_blocks(self, app, names):
        sql = "select distinct id from attribute where attr_type=? and name=?"
        parameters = [self.grouper, self.attribute]
        if isinstance(names[1], tuple):  # Bin of a histogram
            low, high, includes_high = names[1]
            sql += " and trim(ifnull(value,'')) != '' and cast(value as real) >= ? and cast(value as real) " \
                   + ("<= ?" if includes_high else "< ?")
            parameters += [low, high]
        else:
            sql += " and value=?"
            parameters.append(names[0])
        cur = app.conn.cursor()
        cur.execute(sql, parameters)
        ids = {row[0] for row in cur.fetchall()}
        blocks = []
        for name, id_ in self.group_ids.items():
            if id_ in ids:
                segments = self.load_codings(app, group_ids=[id_])
                blocks.append(SegmentBlock(segments, name, "" if segments else _("No coded segments")))
        return blocks


@dataclass
class WordSource(ChartSegmentSource):
    """Coded segments and memos that contain a word of the word cloud."""

    texts: str = "coded_text"  # Data option of the word cloud
    notes: tuple = ()  # (heading, sql or list of (name, text)) read when a word is clicked

    def label(self):
        return _("Coded segments") if self.texts == "coded_text" else _("Memos")

    def mark_name(self, names):
        return names[0]

    def load_blocks(self, app, names):
        phrase = f" {names[0]} "

        def has_phrase(text):
            return phrase in f" {' '.join(Wordcloud.words_of_text(text or ''))} "

        blocks = []
        for heading, named_texts in self.notes:
            if isinstance(named_texts, str):
                cur = app.conn.cursor()
                cur.execute(named_texts, [self.owner] * named_texts.count("?"))
                named_texts = cur.fetchall()
            blocks += [SegmentBlock([], f"{heading}: {name}", text) for name, text in named_texts if has_phrase(text)]
        if self.texts != "code_memos":
            cids = set().union(*self.cids_of_name.values())
            searched = "text" if self.texts == "coded_text" else "memo"
            segments = self.load_codings(app, f"cid in {ids_sql(cids)}")
            blocks.append(SegmentBlock([segment for segment in segments if has_phrase(segment[searched])]))
        return blocks


# --- viewer ---

class ChartSegmentsPanel(DialogCodeInAllFiles):
    """Viewer of Coded in all files, working on the side pane of the Charts report, for what is behind one mark.
    The dialog itself is never shown."""

    def __init__(self, app, text_edit, title_label, parent):
        """Args:
            app: App class
            text_edit: QTextEdit of the side pane
            title_label: QLabel that names the mark and its number of segments
            parent: the Charts report
        """

        QtWidgets.QDialog.__init__(self, parent)
        self.app = app
        self.te = text_edit
        self.title_label = title_label
        self.source = None
        self.names = None
        self.case_or_file = "File"
        self.codes = []
        self.text_results, self.image_results, self.av_results = [], [], []
        self.shown_rows = []  # (heading, segment data or None, note) in the order of the viewer
        self._instructions_end = 0
        self._filling = False
        self._fill_again = False  # Something changed while the segments were loading
        self.te.customContextMenuRequested.connect(self.text_edit_menu)
        self.te.cursorPositionChanged.connect(self.show_context_of_clicked_heading)

    def show_segments_of_mark(self, source, names):
        """Args:
            source: ChartSegmentSource of the chart
            names: names of the mark, from ChartFigure.names_at
        """

        self.source, self.names = source, names
        self.get_coded_segments_all_files()
        self.te.verticalScrollBar().setValue(0)

    def clear_segments(self):
        self.source = self.names = None
        self.title_label.setText(_("Coded segments"))
        self.get_coded_segments_all_files()

    def get_coded_segments_all_files(self):
        """Fill the viewer again with the segments of the mark. Also called after each action of its menu."""

        self._fill_again = True
        if self._filling:  # The progress dialog lets other events in, the loading starts again
            return
        self._filling = True
        scroll_position = self.te.verticalScrollBar().value()
        self.te.blockSignals(True)
        try:
            while self._fill_again:
                self._fill_again = False
                self.te.clear()
                self.te.setCurrentCharFormat(QtGui.QTextCharFormat())
                self.text_results, self.image_results, self.av_results = [], [], []
                self.shown_rows = []
                if self.source is not None:
                    self._insert_blocks(self.source.load_blocks(self.app, self.names))
        finally:
            self.te.moveCursor(QtGui.QTextCursor.MoveOperation.Start)
            self.te.blockSignals(False)
            self._filling = False
        self.te.verticalScrollBar().setValue(scroll_position)

    def _insert_blocks(self, blocks):
        self.codes = self.app.get_codes_categories()[0]
        by_case = any("case_name" in segment for block in blocks for segment in block.segments)
        self.case_or_file = "Case" if by_case else "File"
        self.te.append(_("Left click on heading for coding in context") + "\n"
                       + _("Right click on heading to unmark or to add codes") + "\n\n")
        self._instructions_end = doc_end_position(self.te)
        total = sum(block.item_count() for block in blocks)
        progress = QtWidgets.QProgressDialog(_("Loading coded segments"), _("Cancel"), 0,
                                             sum(len(block.segments) for block in blocks), self.te.window())
        progress.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(1500)
        shown = 0
        try:
            for block in blocks:
                if self._loading_stopped(progress):
                    break
                if block.heading:
                    self._insert_block_heading(block)
                    self._insert_segments(block.segments, block.heading, progress)
                    shown += not self._loading_stopped(progress)
                    continue
                for kind, heading in (("text", _("Coded text")), ("image", _("Coded images")),
                                      ("av", _("Coded audio / video"))):
                    segments = [segment for segment in block.segments if segment["kind"] == kind]
                    if segments:
                        self.te.insertHtml(f"<h3>{heading}</h3><br />")
                        shown += self._insert_segments(segments, "", progress)
        finally:
            progress.close()
            progress.deleteLater()
        if self._fill_again:
            return
        count = str(total) if shown == total else f"{shown} / {total}"
        self.title_label.setText(f"{self.source.label()} ({count}): {self.source.mark_name(self.names)}")

    def _loading_stopped(self, progress):
        """The user cancelled, or the segments have to be loaded again."""

        return progress.wasCanceled() or self._fill_again

    def _insert_block_heading(self, block):
        self.te.insertHtml(f"<h3>{html.escape(block.heading)}</h3><br />")
        if block.text:
            self.te.append(f"{block.text}\n")
            self.te.append("")
        if not block.segments:
            self.shown_rows.append((block.heading, None, block.text))

    def _insert_segments(self, segments, heading, progress):
        """Returns: number of segments shown, fewer than given when the user cancels"""

        rows = [segment_context_data(segment) for segment in segments]
        if isinstance(self.source, SegmentPairSource):
            rows[0]["paired_with"], rows[1]["paired_with"] = rows[1], rows[0]
        for number, row in enumerate(rows):
            if self._loading_stopped(progress):
                return number
            if "case_name" in segments[number]:
                row.update({"file_or_case": "Case", "file_or_casename": segments[number]["case_name"]})
            self._insert_segment(row)
            self.shown_rows.append((heading, row, ""))
            progress.setValue(progress.value() + 1 if progress.value() > 0 else 1)
        return len(rows)

    def _insert_segment(self, row):
        results = {"text": self.text_results, "image": self.image_results, "av": self.av_results}[row["result_type"]]
        row["textedit_start"] = doc_end_position(self.te)
        self.insert_title(row)
        if row["result_type"] == "av":
            start, end = msecs_to_mins_and_secs(row["pos0"]), msecs_to_mins_and_secs(row["pos1"])
            self.te.insertHtml(f"<br />Time: [{start} - {end}] ")
        row["textedit_end"] = doc_end_position(self.te)
        if row["result_type"] == "text":
            self.te.append(f"{row['text']}\n")
        elif row["result_type"] == "image":
            self.put_image_into_textedit(row, len(results), self.te)
        if row["memo"]:
            self.te.append(_("Memo: ") + row["memo"] + "\n")
        elif row["result_type"] != "text":
            self.te.append("")
        self.te.append("")  # Empty line before the heading of the next segment
        results.append(row)

    def show_context_of_clicked_heading(self):
        """A segment of a pair is shown with the other one. The rest, as in Coded in all files."""

        position = self.te.textCursor().position()
        for row in self.text_results + self.image_results + self.av_results:
            if not row["textedit_start"] <= position < row["textedit_end"]:
                continue
            if row["source_name"] == "":  # Damaged project, the coding outlived its file
                Message(self.app, _("Context"), _("The file of this segment is not in the project"), "warning").exec()
                return
            if "paired_with" in row:
                ui = DialogCodeInText(self.app, row)
                ui.add_coded_text(row["paired_with"])
                ui.exec()
                return
            break
        super().show_context_of_clicked_heading()

    # --- export ---

    def export_odt(self):
        """Export the viewer to an ODT file, with the title of the panel in place of the mouse instructions."""

        file_path = select_file_to_save(self.app, "Coded_segments.odt")
        if not file_path:
            return
        document = self.te.document().clone()
        cursor = QtGui.QTextCursor(document)
        cursor.setPosition(self._instructions_end, QtGui.QTextCursor.MoveMode.KeepAnchor)
        cursor.insertHtml(f"<h2>{html.escape(self.title_label.text())}</h2><br />")
        writer = QtGui.QTextDocumentWriter(file_path, b"ODF")
        if not writer.write(document):
            Message(self.app, _("Error"), _("Could not save the file: ") + file_path, "warning").exec()
            return
        Message(self.app, _("Coded segments exported"), file_path).exec()

    def spreadsheet_table(self):
        """The viewer as a (sheet name, headers, rows) table. Columns without any value are left out."""

        kinds = {"text": _("Text"), "image": _("Image"), "av": _("Audio / video")}
        headers = [_("Group"), _("Case"), _("File"), _("Code"), _("Coder"), _("Type"), _("Start"), _("End"), _("Page"),
                   _("Area"), _("Text"), _("Memo"), _("Important")]
        rows = []
        for heading, data, note in self.shown_rows:
            if data is None:
                rows.append([heading] + [None] * 9 + [note, None, None])
                continue
            kind = data["result_type"]
            page = area = None
            if kind == "image":
                area = ", ".join(f"{data[key]:g}" for key in ("x1", "y1", "width", "height"))
                page = data["pdf_page"] + 1 if data["pdf_page"] is not None else None
            rows.append([heading, data["file_or_casename"] if data["file_or_case"] == "Case" else None,
                         data["source_name"], data["codename"], data["owner"], kinds[kind], data.get("pos0"),
                         data.get("pos1"), page, area, data.get("text"), data["memo"],
                         _("Yes") if data["important"] else None])
        used = [index for index in range(len(headers)) if any(row[index] not in (None, "") for row in rows)]
        return ("Data", [headers[index] for index in used], [[row[index] for index in used] for row in rows])
