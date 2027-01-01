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
https://qualcoder-org.github.io
https://qualcoder.org/
"""

import datetime
import hashlib
import html
import inspect
import logging
import os
import re
import sqlite3
import tempfile
import unicodedata
import weakref

import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
from PyQt6 import QtWidgets, QtCore, QtGui
from odf.opendocument import OpenDocumentText  # For ODT export
from odf.style import Style, TextProperties  # For ODT export
from odf.text import H as OdfHeading, P as OdfParagraph, Span as OdfSpan  # For ODT export

from .GUI.ui_dialog_memo import Ui_Dialog_memo
from .GUI.ui_dialog_select_quote import Ui_Dialog_select_quote
from .helpers import ExportDirectoryPathDialog, MarkdownHighlighter, Message, msecs_to_hours_mins_secs, \
    setup_search_shortcuts
from .segment_navigation import go_to_coded_segment, media_file_path, segment_is_pdf
from .select_linked_coded import load_coded_segments


logger = logging.getLogger(__name__)

# Coded segment links in memos: {quote:fid_start_length}, {imquote:imid}, {avquote:avid}, ids that fit an integer
SEGMENT_LINK_RE = re.compile(r'\{(quote):(\d{1,18})_(\d{1,18})_(\d{1,18})\}|\{(imquote|avquote):(\d{1,18})\}', re.ASCII)
SEGMENT_LINK_URL_RE = re.compile(r'^qualcoder://segment/(quote|imquote|avquote)/(\d{1,18}(?:_\d{1,18}_\d{1,18})?)$',
                                 re.ASCII)
SEGMENT_LINK_TYPES = {'imquote': 'imid', 'avquote': 'avid'}
# Link to a deleted segment: {imquote:12 deleted}, revived on undo, or {imquote deleted} once the id is reused
DELETED_LINK_SUFFIX = " deleted"
DELETED_SEGMENT_LINK_RE = re.compile(r'\{(imquote|avquote):(\d{1,18}) deleted\}', re.ASCII)
NUMBERED_DELETED_LINK_RE = re.compile(r'\{(quote|imquote|avquote):[\d_]+ deleted\}', re.ASCII)
SEGMENT_TABLES = {"source", "code_image", "code_av"}  # Tables holding what coded segment links point to
MEMO_TEXT_COLUMNS = (("project", "memo"), ("source", "memo"), ("cases", "memo"), ("code_name", "memo"),
                     ("code_cat", "memo"), ("attribute_type", "memo"), ("code_text", "memo"), ("code_image", "memo"),
                     ("code_av", "memo"), ("annotation", "memo"), ("coded_links", "memo"), ("journal", "jentry"))
THUMBNAIL_SIZE = 200


def get_code_descendant_ids(codes, cid):
    """ A code plus all its sub-code (supercid) descendants. Cycle safe.
    codes: rows (cid, name, catid, supercid) """

    code_ids = {cid}
    for _i in range(50):
        added = {c[0] for c in codes if c[3] in code_ids and c[0] not in code_ids}
        if not added:
            break
        code_ids |= added
    return code_ids


def get_category_code_ids(cats, codes, catid):
    """ Code ids under a category: sub-categories recursively, their codes,
    and sub-code descendants. cats: rows (catid, name, supercatid) """

    cat_ids = {catid}
    for _i in range(50):
        added = {c[0] for c in cats if c[2] in cat_ids and c[0] not in cat_ids}
        if not added:
            break
        cat_ids |= added
    code_ids = {c[0] for c in codes if c[2] in cat_ids}
    for _i in range(50):
        added = {c[0] for c in codes if c[3] in code_ids and c[0] not in code_ids}
        if not added:
            break
        code_ids |= added
    return code_ids


UNDERLINED_TEXT_RE = re.compile(r'(?<![\w_])_[^_\n]+_(?![\w_])')  # _underline_, not snake_case names
ODT_MARKED_TEXT_RE = re.compile(r'(\*\*\*[^*]+\*\*\*|\*\*[^*]+\*\*|\*[^*]+\*|' + UNDERLINED_TEXT_RE.pattern + ')')


def save_memo_odt(app, doc, filepath):
    """ Save an ODT export. A file that cannot be written, as one open in another program, is reported.
    Returns True when saved. """

    try:
        doc.save(filepath)
        return True
    except OSError as err:
        logger.warning(f"Memo export: {err}")
        Message(app, _("Memo export"), str(err), "warning").exec()
        return False


def _is_underlined(text_):
    """ Text wrapped in single underline markers, as _text_ or _{quote:1_26_10}_. """

    return len(text_) > 2 and text_[0] == text_[-1] == "_" and text_[1] != "_" and text_[-2] != "_"


def _odt_style_key(bold, italic, underline):
    """ Name of the ODT text style for this emphasis, as 'bold_underline'. """
    return "_".join(name for name, used in (("bold", bold), ("italic", italic), ("underline", underline)) if used)


def new_memo_odt():
    """ ODT document with the text styles used for memo markdown.
    Returns: (document, styles) where styles maps 'bold', 'italic', 'underline' and their combinations,
    as 'bold_italic_underline', to ODT styles """

    doc = OpenDocumentText()
    styles = {}
    for bold in (False, True):
        for italic in (False, True):
            for underline in (False, True):
                key = _odt_style_key(bold, italic, underline)
                if key == "":
                    continue
                properties = {}
                if bold:
                    properties['fontweight'] = "bold"
                if italic:
                    properties['fontstyle'] = "italic"
                if underline:
                    properties.update(textunderlinestyle="solid", textunderlinewidth="auto",
                                      textunderlinecolor="font-color")
                style = Style(name="Memo_" + key, family="text")
                style.addElement(TextProperties(**properties))
                doc.automaticstyles.addElement(style)
                styles[key] = style
    return doc, styles


def _add_marked_text_to_odt(paragraph, text_, styles, bold=False, italic=False, underline=False):
    """ Add text with markdown emphasis to an ODT paragraph; marked parts can be nested, as **_both_**. """

    for token in ODT_MARKED_TEXT_RE.split(text_):
        if token == "":
            continue
        stars = len(token) - len(token.lstrip("*"))
        if stars and token.endswith("*" * stars) and len(token) > 2 * stars:
            _add_marked_text_to_odt(paragraph, token[stars:-stars], styles, bold or stars >= 2,
                                    italic or stars != 2, underline)
        elif UNDERLINED_TEXT_RE.fullmatch(token):
            _add_marked_text_to_odt(paragraph, token[1:-1], styles, bold, italic, True)
        elif bold or italic or underline:
            paragraph.addElement(OdfSpan(stylename=styles[_odt_style_key(bold, italic, underline)], text=token))
        else:
            paragraph.addText(token)


def add_memo_text_to_odt(doc, text, styles):
    """ Add memo text to an ODT document, converting markdown conventions:
    #, ##, ### headings; ***bold italic***; **bold**; *italic*; _underline_.
    styles: as returned by new_memo_odt """

    for line in text.split("\n"):
        heading = re.match(r'^(#{1,3}) +(.*)$', line)
        if heading:
            doc.text.addElement(OdfHeading(outlinelevel=len(heading.group(1)), text=heading.group(2)))
            continue
        p = OdfParagraph()
        _add_marked_text_to_odt(p, line, styles)
        doc.text.addElement(p)


# --- markdown formatting buttons ---

def _selected_blocks(text_edit):
    """ Text blocks (lines) touched by the selection, or the cursor line. """

    cursor = text_edit.textCursor()
    document = text_edit.document()
    first = document.findBlock(cursor.selectionStart())
    last = document.findBlock(cursor.selectionEnd())
    if last != first and cursor.selectionEnd() == last.position():  # Selection ends at the start of a line
        last = last.previous()
    blocks = [first]
    while blocks[-1] != last and blocks[-1].next().isValid():
        blocks.append(blocks[-1].next())
    return blocks


def _asterisks_next_to(document, position, forward, limit=3):
    """ Number of asterisks right before or after a position, up to limit. """

    cursor = QtGui.QTextCursor(document)
    cursor.setPosition(position)
    move = QtGui.QTextCursor.MoveOperation.NextCharacter if forward else \
        QtGui.QTextCursor.MoveOperation.PreviousCharacter
    count = 0
    while count < limit:
        if not cursor.movePosition(move, QtGui.QTextCursor.MoveMode.KeepAnchor) or cursor.selectedText() != "*":
            break
        count += 1
        cursor.setPosition(cursor.position())
    return count


MARKED_TEXT_RE = re.compile(r'(\*{1,3})(?=\S)([^*]+?)(?<=\S)\1')  # *italic*, **bold** or ***both***


def _toggle_emphasis_in_line(document, start, end, style):
    """ Toggle bold or italic markers around the text between two positions of one line.
    Markers already inside or right around the text are recognized: *italic*, **bold**, ***both***.
    A text with several marked parts is marked as a whole, without the inner markers.
    Returns (start, end, length change, shift of the text inside the markers), or None for blank text. """

    cursor = QtGui.QTextCursor(document)
    cursor.setPosition(start)
    cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
    text_ = cursor.selectedText()
    core = text_.strip()
    if core == "":
        return None
    start += len(text_) - len(text_.lstrip())  # Markers go around the words, not around the spaces
    end -= len(text_) - len(text_.rstrip())
    if _is_underlined(core):  # Underlined text: bold and italic go inside the underline markers
        result = _toggle_emphasis_in_line(document, start + 1, end - 1, style)
        return None if result is None else (result[0] - 1, result[1] + 1, result[2], result[3])
    inside = min(len(core) - len(core.lstrip("*")), len(core) - len(core.rstrip("*")), 3)
    if inside and (len(core) <= 2 * inside or "*" in core[inside:-inside]):
        inside = 0  # Only asterisks, or several marked parts
    outside = 0
    if inside == 0:
        outside = min(_asterisks_next_to(document, start, False), _asterisks_next_to(document, end, True))
    content = core[inside:len(core) - inside] if inside else core
    if inside == 0 and outside == 0:
        content = MARKED_TEXT_RE.sub(r'\2', core)
    level = inside or outside
    bold = (level in (2, 3)) != (style == "bold")
    italic = (level in (1, 3)) != (style == "italic")
    markers = "*" * (2 * bold + italic)
    cursor.setPosition(start - outside)
    cursor.setPosition(end + outside, QtGui.QTextCursor.MoveMode.KeepAnchor)
    cursor.insertText(markers + content + markers)
    removed = len(core) - len(content)  # Only asterisks were removed, one position each
    new_start = start - outside
    new_end = new_start + (end - start) - removed + 2 * len(markers)
    return new_start, new_end, 2 * len(markers) - removed - 2 * outside, len(markers) - outside - inside


def _toggle_underline_in_line(document, start, end):
    """ Toggle underline markers around the text between two positions of one line: _text_.
    Underline markers go inside bold or italic markers.
    Returns (start, end, length change, shift of the text inside the markers), or None for blank text. """

    cursor = QtGui.QTextCursor(document)
    cursor.setPosition(start)
    cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
    text_ = cursor.selectedText()
    core = text_.strip()
    if core == "":
        return None
    start += len(text_) - len(text_.lstrip())
    end -= len(text_) - len(text_.rstrip())
    stars = min(len(core) - len(core.lstrip("*")), len(core) - len(core.rstrip("*")), 3)
    if stars and (len(core) <= 2 * stars or "*" in core[stars:-stars]):
        stars = 0
    content = core[stars:len(core) - stars]
    outside = 0
    if _is_underlined(content):
        new_content = content[1:-1]
    else:
        before = document.characterAt(start - 1) if start > 0 else ""
        if stars == 0 and before == "_" and document.characterAt(end) == "_":
            outside = 1  # The selection is the text between the markers
            new_content = content
        else:
            new_content = "_" + content + "_"
    cursor.setPosition(start - outside + stars)
    cursor.setPosition(end + outside - stars, QtGui.QTextCursor.MoveMode.KeepAnchor)
    cursor.insertText(new_content)
    change = len(new_content) - len(content) - 2 * outside
    return start - outside, end + outside + change, change, change // 2


def toggle_markdown_emphasis(text_edit, style):
    """ Bold, italic or underline on the selection, or on the word at the cursor; pressing again removes it.
    Each selected line is marked on its own, as markdown emphasis does not cross lines.
    style: "bold", "italic" or "underline" """

    if text_edit.isReadOnly():
        return
    document = text_edit.document()
    cursor = text_edit.textCursor()
    caret = None
    if not cursor.hasSelection():
        caret = cursor.position()
        word = _word_or_link_at(document, caret)
        if word is not None:
            cursor.setPosition(word[0])
            cursor.setPosition(word[1], QtGui.QTextCursor.MoveMode.KeepAnchor)
        else:  # No word: leave the cursor between empty markers
            markers = {"bold": "**", "italic": "*", "underline": "_"}[style]
            cursor = text_edit.textCursor()
            cursor.insertText(markers + markers)
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.PreviousCharacter,
                                QtGui.QTextCursor.MoveMode.MoveAnchor, len(markers))
            text_edit.setTextCursor(cursor)
            return
    start, end = _widen_to_whole_links(document, cursor.selectionStart(), cursor.selectionEnd())
    ranges = []
    block = document.findBlock(start)
    while block.isValid() and block.position() <= end:
        line_start = max(start, block.position())
        line_end = min(end, block.position() + block.length() - 1)
        if line_end > line_start:
            ranges.append((line_start, line_end))
        block = block.next()
    cursor.beginEditBlock()  # One undo step
    if style == "underline":
        results = [_toggle_underline_in_line(document, line_start, line_end)
                   for line_start, line_end in reversed(ranges)][::-1]
    else:
        results = [_toggle_emphasis_in_line(document, line_start, line_end, style)
                   for line_start, line_end in reversed(ranges)][::-1]
    cursor.endEditBlock()
    results = [result for result in results if result is not None]
    if not results:
        return
    if caret is not None:  # Formatting the word at the cursor does not select it: typing goes on at the same place
        cursor.setPosition(min(max(caret + results[0][3], results[0][0]), results[0][1]))
        text_edit.setTextCursor(cursor)
        return
    shift = sum(result[2] for result in results[:-1])  # Earlier lines moved the last one
    cursor.setPosition(results[0][0])
    cursor.setPosition(results[-1][1] + shift, QtGui.QTextCursor.MoveMode.KeepAnchor)
    text_edit.setTextCursor(cursor)


def _is_word_character(text_, index):
    """ Letters, digits, underscores, combining marks, and an apostrophe between letters, as in "don't". """

    character = text_[index]
    if character.isalnum() or character == "_" or unicodedata.category(character).startswith("M"):
        return True
    return character in "'\u2019" and 0 < index < len(text_) - 1 and text_[index - 1].isalnum() \
        and text_[index + 1].isalnum()


def _word_or_link_at(document, position):
    """ (start, end) of the word at the cursor or ending at it, or of a coded segment link the cursor touches.
    None when there is neither. Unlike Qt's word under the cursor, a word followed by punctuation is found
    from its end, so "word." gives "word" and not the full stop. """

    block = document.findBlock(position)
    text_ = block.text()
    index = len(text_.encode('utf-16-le', 'surrogatepass')[:2 * (position - block.position())]
                .decode('utf-16-le', 'surrogatepass'))
    start = end = index
    while start > 0 and _is_word_character(text_, start - 1):
        start -= 1
    while end < len(text_) and _is_word_character(text_, end):
        end += 1
    if start < end:
        return block.position() + _utf16_length(text_[:start]), block.position() + _utf16_length(text_[:end])
    for link_start, link_end, _kind, _values in _links_with_positions(block):
        if position in (link_start, link_end):
            return link_start, link_end
    return None


def _replace_line_prefix(block, old_prefix, new_prefix):
    """ Replace the first characters of a line. """

    edit = QtGui.QTextCursor(block)
    edit.movePosition(QtGui.QTextCursor.MoveOperation.NextCharacter, QtGui.QTextCursor.MoveMode.KeepAnchor,
                      len(old_prefix))
    edit.insertText(new_prefix)


def set_markdown_heading(text_edit, level):
    """ Heading of this level (1 or 2) on the selected lines; pressing again on such a heading removes it. """

    if text_edit.isReadOnly():
        return
    blocks = _selected_blocks(text_edit)
    if len(blocks) > 1:
        blocks = [block for block in blocks if block.text().strip() != ""] or blocks[:1]
    same_level = all(re.match(r'^#{%d} +' % level, block.text()) for block in blocks)
    cursor = text_edit.textCursor()
    cursor.beginEditBlock()
    for block in blocks:
        old = re.match(r'^#{1,3} +', block.text())
        _replace_line_prefix(block, old.group(0) if old else "", "" if same_level else "#" * level + " ")
    cursor.endEditBlock()


LIST_ITEM_RE = re.compile(r'^(?:[-*]|\d+\.) ')


def toggle_markdown_list(text_edit, numbered=False):
    """ Bulleted or numbered list on the selected lines; pressing again removes it.
    A list of the other kind is changed to this kind. """

    if text_edit.isReadOnly():
        return
    blocks = [block for block in _selected_blocks(text_edit) if block.text().strip() != ""]
    if not blocks:  # Empty line: start a list item
        cursor = text_edit.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.StartOfBlock)
        cursor.insertText("1. " if numbered else "- ")
        text_edit.setTextCursor(cursor)
        return
    item_re = re.compile(r'^\d+\. ' if numbered else r'^[-*] ')
    listed = all(item_re.match(block.text()) for block in blocks)
    cursor = text_edit.textCursor()
    cursor.beginEditBlock()
    for number, block in enumerate(blocks, start=1):
        old = LIST_ITEM_RE.match(block.text())
        new_prefix = "" if listed else f"{number}. " if numbered else "- "
        _replace_line_prefix(block, old.group(0) if old else "", new_prefix)
    cursor.endEditBlock()


MARKDOWN_FORMAT_BUTTONS = ("pushButton_heading1", "pushButton_heading2", "pushButton_bold", "pushButton_italic",
                           "pushButton_underline", "pushButton_list", "pushButton_numbered_list")


def setup_markdown_format_buttons(text_edit, ui):
    """ Icons and actions of the markdown formatting buttons of a memo or journal editor, named in ui as in
    MARKDOWN_FORMAT_BUTTONS. Ctrl+B, Ctrl+I and Ctrl+U work while the editor has the focus and the button
    is shown and enabled. """

    for name, icon_name, slot in (
            ("pushButton_heading1", 'mdi6.format-header-1', lambda: set_markdown_heading(text_edit, 1)),
            ("pushButton_heading2", 'mdi6.format-header-2', lambda: set_markdown_heading(text_edit, 2)),
            ("pushButton_bold", 'mdi6.format-bold', lambda: toggle_markdown_emphasis(text_edit, "bold")),
            ("pushButton_italic", 'mdi6.format-italic', lambda: toggle_markdown_emphasis(text_edit, "italic")),
            ("pushButton_underline", 'mdi6.format-underline',
             lambda: toggle_markdown_emphasis(text_edit, "underline")),
            ("pushButton_list", 'mdi6.format-list-bulleted', lambda: toggle_markdown_list(text_edit)),
            ("pushButton_numbered_list", 'mdi6.format-list-numbered',
             lambda: toggle_markdown_list(text_edit, numbered=True))):
        button = getattr(ui, name)
        button.setIcon(qta.icon(icon_name, options=[{'scale_factor': 1.4}]))
        button.setAutoDefault(False)
        button.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)  # A click leaves the typing cursor in the text
        button.clicked.connect(lambda _checked=False, action=slot: (action(), text_edit.setFocus()))
    for key, button in ((QtGui.QKeySequence.StandardKey.Bold, ui.pushButton_bold),
                        (QtGui.QKeySequence.StandardKey.Italic, ui.pushButton_italic),
                        (QtGui.QKeySequence.StandardKey.Underline, ui.pushButton_underline)):
        sequence = QtGui.QKeySequence(key)
        shortcut = QtGui.QShortcut(sequence, text_edit)
        shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        shortcut.activated.connect(
            lambda button_=button: button_.click() if button_.isVisible() and button_.isEnabled() else None)
        button.setToolTip(f"{button.toolTip()} ({sequence.toString(QtGui.QKeySequence.SequenceFormat.NativeText)})")


# --- links to coded segments ---

def _links_with_positions(block):
    """ (start, end, kind, values) of the coded segment links in a line, as document positions. """

    text_ = block.text()
    found = []
    position = block.position()
    last = 0
    for start, end, kind, values in segment_link_matches(text_):  # Positions counted once, also in very long lines
        position += _utf16_length(text_[last:start])
        link_start = position
        position += _utf16_length(text_[start:end])
        found.append((link_start, position, kind, values))
        last = end
    return found


def _widen_to_whole_links(document, start, end):
    """ Widen a range of document positions so it does not cut a coded segment link in two. """

    block = document.findBlock(start)
    while block.isValid() and block.position() <= end:
        for link_start, link_end, _kind, _values in _links_with_positions(block):
            if link_start < end and link_end > start:
                start, end = min(start, link_start), max(end, link_end)
        block = block.next()
    return start, end


def segment_link_matches(text_):
    """ Coded segment links in a text: (start, end, kind, values) with kind 'quote', 'imquote' or 'avquote'.
    values are (fid, start, length) for quote and (imid,) or (avid,) for the others. Python string indexes. """

    found = []
    for match in SEGMENT_LINK_RE.finditer(text_):
        if match.group(1):
            found.append((match.start(), match.end(), "quote",
                          (int(match.group(2)), int(match.group(3)), int(match.group(4)))))
        else:
            found.append((match.start(), match.end(), match.group(5), (int(match.group(6)),)))
    return found


def parse_segment_link_url(url):
    """ (kind, values) of a coded segment link in the formatted view, or None. """

    match = SEGMENT_LINK_URL_RE.match(url)
    if match is None:
        return None
    values = tuple(int(value) for value in match.group(2).split("_"))
    if (match.group(1) == "quote") != (len(values) == 3):
        return None
    return match.group(1), values


def _segment_link_url(match):
    """ URL of a coded segment link match, for the formatted view. """

    if match.group(1):
        return f"qualcoder://segment/quote/{match.group(2)}_{match.group(3)}_{match.group(4)}"
    return f"qualcoder://segment/{match.group(5)}/{match.group(6)}"


def segment_links_as_markdown(text_):
    """ Memo text with each coded segment link made a markdown link, for the formatted view. """

    return SEGMENT_LINK_RE.sub(lambda match: f"[{match.group(0)}]({_segment_link_url(match)})", text_)


def _quoted_text_segment(app, fid, start, length):
    """ Text segment dictionary of a quote link, or None when the file or position no longer exists. """

    cur = app.conn.cursor()
    cur.execute("select name, ifnull(fulltext,''), ifnull(mediapath,'') from source where id=?", [fid])
    res = cur.fetchone()
    if res is None or start >= len(res[1]):
        return None
    end = min(start + length, len(res[1]))
    return {'kind': 'text', 'fid': fid, 'pos0': start, 'pos1': end, 'file_name': res[0],
            'text': res[1][start:end], 'mediapath': res[2]}


def _linked_segment(app, kind, values):
    """ Segment dictionary of a coded segment link, or None when it no longer exists. """

    if kind == "quote":
        return _quoted_text_segment(app, *values)
    segment_type = SEGMENT_LINK_TYPES[kind]
    return load_coded_segments(app, {segment_type: {values[0]}}).get((segment_type, values[0]))


def go_to_segment_link(app, kind, values, main_window=None):
    """ Open the coding dialog at a linked coded segment. Returns False when it cannot be shown. """

    main_window = main_window or _qualcoder_main_window()
    if main_window is None:
        return False
    segment = _linked_segment(app, kind, values)
    if segment is None:
        Message(app, _("Go to segment"), _("This coded segment no longer exists.")).exec()
        return False
    go_to_coded_segment(app, main_window, segment)
    return True


def _rewrite_texts_with_segment_links(app, rewrite):
    """ Apply rewrite(text) to every memo and journal text with coded segment links. Does not commit.
    Returns the names of the changed tables. """

    cur = app.conn.cursor()
    changed = set()
    for table, column in MEMO_TEXT_COLUMNS:
        cur.execute(f"select rowid, {column} from {table} where {column} like '%quote:%'")
        for rowid, text_ in cur.fetchall():
            new_text = rewrite(text_)
            if new_text != text_:
                cur.execute(f"update {table} set {column}=? where rowid=?", [new_text, rowid])
                changed.add(table)
    return changed


def _existing_segment_ids(app):
    """ Ids that coded segment links can point to: {'quote': file ids, 'imquote': imids, 'avquote': avids}. """

    cur = app.conn.cursor()
    existing = {}
    for kind, sql in (("quote", "select id from source"), ("imquote", "select imid from code_image"),
                      ("avquote", "select avid from code_av")):
        cur.execute(sql)
        existing[kind] = {row[0] for row in cur.fetchall()}
    return existing


def _deleted_link_without_id(kind):
    """ Mark of a link to a deleted segment that cannot be made a link again, as {imquote deleted}. """

    return "{" + kind + DELETED_LINK_SUFFIX + "}"


def remap_segment_links(text_, new_ids):
    """ Coded segment links of a memo copied from another project, pointing to the ids of this project.
    Links to segments that were not copied, and marks of deleted segments, become marks without id.
    Args:
        new_ids : {'quote': {old file id: new}, 'imquote': {old imid: new}, 'avquote': {old avid: new}}
    """

    def remap(match):
        kind = match.group(1) or match.group(5)
        old_id = int(match.group(2) if match.group(1) else match.group(6))
        new_id = new_ids.get(kind, {}).get(old_id)
        if new_id is None:
            return _deleted_link_without_id(kind)
        if kind == "quote":
            return f"{{quote:{new_id}_{match.group(3)}_{match.group(4)}}}"
        return f"{{{kind}:{new_id}}}"

    text_ = NUMBERED_DELETED_LINK_RE.sub(lambda match: _deleted_link_without_id(match.group(1)), text_)
    return SEGMENT_LINK_RE.sub(remap, text_)


def mark_links_to_deleted_segments(app, tables=None):
    """ Mark the coded segment links of memos and journals whose segment or file was deleted:
    {imquote:12} becomes {imquote:12 deleted}. They stop being links and stay visible, and a new segment
    that gets the same id cannot inherit them. Marks whose id was given to a new segment lose the id.
    Args:
        app : App class
        tables : changed tables; nothing is checked unless files or image/A-V codings changed. None checks all.
    Returns:
        the names of the changed tables
    """

    if tables is not None and SEGMENT_TABLES.isdisjoint(tables):
        return set()
    try:
        existing = {}

        def existing_ids(kind):
            if not existing:  # Read once, and only when some memo has links
                existing.update(_existing_segment_ids(app))
            return existing[kind]

        def mark(match):
            kind = match.group(1) or match.group(5)
            item_id = int(match.group(2) if match.group(1) else match.group(6))
            if item_id in existing_ids(kind):
                return match.group(0)
            return match.group(0)[:-1] + DELETED_LINK_SUFFIX + "}"

        def drop_reused_id(match):
            return _deleted_link_without_id(match.group(1)) if int(match.group(2)) in existing_ids(match.group(1)) \
                else match.group(0)

        changed = _rewrite_texts_with_segment_links(
            app, lambda text_: DELETED_SEGMENT_LINK_RE.sub(drop_reused_id, SEGMENT_LINK_RE.sub(mark, text_)))
        if changed:
            app.conn.commit()
        return changed
    except (sqlite3.Error, AttributeError) as err:  # e.g. no project open
        logger.debug(f"Mark links to deleted segments: {err}")
        return set()


def restore_links_of_restored_segments(app, new_ids):
    """ Undoing a deletion: the links marked deleted point again to the restored segment, with its new id.
    Does not commit; open dialogs are told after the caller commits.
    Args:
        new_ids : {(type, old id): new id}, type 'imid' or 'avid'
    Returns:
        the names of the changed tables
    """

    kinds = {'imid': 'imquote', 'avid': 'avquote'}
    restored = {(kinds[segment_type], old_id): new_id for (segment_type, old_id), new_id in new_ids.items()
                if segment_type in kinds}
    if not restored:
        return set()

    def restore(match):
        new_id = restored.get((match.group(1), int(match.group(2))))
        return match.group(0) if new_id is None else f"{{{match.group(1)}:{new_id}}}"

    changed = _rewrite_texts_with_segment_links(app, lambda text_: DELETED_SEGMENT_LINK_RE.sub(restore, text_))
    if changed and getattr(app, "project_events", None) is not None:
        app.project_events.emit_table_changes(sorted(changed))  # Delivered after the current callback
    return changed


def _area_thumbnail_url(app, segment):
    """ File URL of a thumbnail of a coded image or PDF area, made once per area; empty when it fails. """

    key = f"{app.project_path}|{segment['mediapath']}|{segment['pdf_page']}|{segment['x1']}|{segment['y1']}|" \
          f"{segment['width']}|{segment['height']}"
    digest = hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]  # Same name in every session
    path = os.path.join(tempfile.gettempdir(), f"qualcoder_area_{digest}.png")
    if not os.path.exists(path):
        rect = QtCore.QRect(int(segment['x1']), int(segment['y1']), int(segment['width']), int(segment['height']))
        image = QtGui.QImage()
        try:
            if segment_is_pdf(segment):
                import pymupdf
                with pymupdf.open(media_file_path(app, segment['mediapath'])) as pdf:
                    page = pdf.load_page(segment['pdf_page'] or 0)
                    clip = pymupdf.Rect(rect.x(), rect.y(), rect.x() + rect.width(), rect.y() + rect.height())
                    pix = page.get_pixmap(clip=clip, alpha=False, annots=False)
                    image = QtGui.QImage(pix.samples, pix.width, pix.height, pix.stride,
                                         QtGui.QImage.Format.Format_RGB888).copy()
            else:  # Only the coded area is decoded, so large photos do not fill the memory
                reader = QtGui.QImageReader(media_file_path(app, segment['mediapath']))
                reader.setClipRect(rect)
                image = reader.read()
        except Exception as err:
            logger.debug(f"Area thumbnail: {err}")
        if image.isNull():
            return ""
        if image.width() > THUMBNAIL_SIZE or image.height() > THUMBNAIL_SIZE:
            image = image.scaled(THUMBNAIL_SIZE, THUMBNAIL_SIZE, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                 QtCore.Qt.TransformationMode.SmoothTransformation)
        if not image.save(path, "PNG"):
            return ""
    return QtCore.QUrl.fromLocalFile(path).toString()


def segment_link_tooltip(app, kind, values):
    """ Rich text tooltip of a coded segment link: quoted text, area thumbnail or A/V times. """

    segment = _linked_segment(app, kind, values)
    if segment is None:
        return _("This coded segment no longer exists.")
    hint = f"<i>{html.escape(_('Ctrl+click to go to the coded segment'))}</i>"
    title = html.escape(segment['file_name'])
    if kind == "quote":
        return f"<b>{title}</b><br>{html.escape(segment['text'][:400])}<br>{hint}"
    title = f"{html.escape(segment['codename'])} | {title}"
    if kind == "imquote":
        url = _area_thumbnail_url(app, segment)
        picture = f'<br><img src="{url}">' if url else ""
        return f"<b>{title}</b>{picture}<br>{hint}"
    times = f"{msecs_to_hours_mins_secs(segment['pos0'])} - {msecs_to_hours_mins_secs(segment['pos1'])}"
    memo = f"<br>{html.escape(segment['memo'][:400])}" if segment['memo'] else ""
    return f"<b>{title}</b><br>{times}{memo}<br>{hint}"


def text_without_broken_characters(text_):
    """ Text that can be stored: a lone half of an emoji, as in some pasted text, becomes the replacement mark. """

    return text_.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')


def _utf16_length(text_):
    """ Length in Qt text positions: characters outside the basic plane, as emoji, count twice.
    A lone half of such a character, as in some pasted text, counts once. """

    return len(text_.encode('utf-16-le', 'surrogatepass')) // 2


class SegmentLinksInEditor(QtCore.QObject):
    """ Coded segment links in a memo or journal editor. Ctrl+click calls on_link(kind, values), hovering shows
    what the link points to, and each link behaves as one piece: the cursor steps over it and deleting or
    typing over part of it removes it whole, so editing the memo cannot break it. """

    def __init__(self, text_edit, on_link, app):
        super().__init__(text_edit)
        self.text_edit = text_edit
        # A bound method is held weakly so the editor does not keep its closed dialog alive
        self._on_link_ref = weakref.WeakMethod(on_link) if inspect.ismethod(on_link) else (lambda: on_link)
        self.app = app
        self._last_position = 0
        self._moving_cursor = False
        text_edit.installEventFilter(self)
        text_edit.viewport().installEventFilter(self)
        text_edit.cursorPositionChanged.connect(self._keep_cursor_out_of_links)
        if getattr(app, "project_events", None) is not None:
            app.project_events.project_data_changed.connect(self._mark_links_to_deleted_segments)

    def _mark_links_to_deleted_segments(self, tables, source=None):
        """ Links in the editor to a segment or file just deleted are marked, and marks whose id was given
        to a new segment lose the id, as in the database, so saving the editor does not undo it. """

        try:
            if not isinstance(tables, list) or SEGMENT_TABLES.isdisjoint(tables) or self.text_edit.isReadOnly() \
                    or self.text_edit.document().find("quote:").isNull():
                return
            existing = _existing_segment_ids(self.app)
            edits = []  # (start, end, new text) in document positions
            block = self.text_edit.document().begin()
            while block.isValid():
                for _start, end, kind, values in self._links_in_block(block):
                    if values[0] not in existing[kind]:
                        edits.append((end - 1, end - 1, DELETED_LINK_SUFFIX))  # Before the closing brace
                text_ = block.text()
                for match in DELETED_SEGMENT_LINK_RE.finditer(text_):
                    if int(match.group(2)) in existing[match.group(1)]:
                        edits.append((block.position() + _utf16_length(text_[:match.start()]),
                                      block.position() + _utf16_length(text_[:match.end()]),
                                      _deleted_link_without_id(match.group(1))))
                block = block.next()
            if not edits:
                return
            cursor = QtGui.QTextCursor(self.text_edit.document())
            cursor.beginEditBlock()
            for start, end, new_text in sorted(edits, reverse=True):
                cursor.setPosition(start)
                cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
                cursor.insertText(new_text)
            cursor.endEditBlock()
        except RuntimeError:  # The editor was closed
            pass
        except (sqlite3.Error, AttributeError) as err:
            logger.debug(f"Mark links to deleted segments in editor: {err}")

    @staticmethod
    def _links_in_block(block):
        """ (start, end, kind, values) of the links in a line, as document positions. """

        return _links_with_positions(block)

    def _link_around(self, position):
        """ (start, end) of the link with this position strictly inside it, or None. """

        for start, end, _kind, _values in self._links_in_block(self.text_edit.document().findBlock(position)):
            if start < position < end:
                return start, end
        return None

    def _widen_to_whole_links(self, start, end):
        """ Widen a range so it does not cut a link in two. """

        return _widen_to_whole_links(self.text_edit.document(), start, end)

    def _set_cursor(self, anchor, position):
        cursor = self.text_edit.textCursor()
        cursor.setPosition(anchor)
        cursor.setPosition(position, QtGui.QTextCursor.MoveMode.KeepAnchor)
        self._moving_cursor = True
        try:
            self.text_edit.setTextCursor(cursor)
        finally:
            self._moving_cursor = False

    def _keep_cursor_out_of_links(self):
        """ The cursor never rests inside a link: it moves to the side it was heading to.
        A selection that cuts a link grows to include it whole. """

        if self._moving_cursor:
            return
        cursor = self.text_edit.textCursor()
        anchor, position = cursor.anchor(), cursor.position()
        if cursor.hasSelection():
            low, high = sorted((anchor, position))
            new_low, new_high = low, high
            if self._link_around(low):
                new_low = self._link_around(low)[0]
            if self._link_around(high):
                new_high = self._link_around(high)[1]
            if (new_low, new_high) != (low, high):
                anchor, position = (new_low, new_high) if anchor <= position else (new_high, new_low)
                self._set_cursor(anchor, position)
        else:
            around = self._link_around(position)
            if around is not None:
                position = around[1] if position >= self._last_position else around[0]
                self._set_cursor(position, position)
        self._last_position = position

    def _key_keeps_links_whole(self, event):
        """ Deleting next to a link, or typing over a selection that cuts one, takes the whole link.
        Returns True when the deletion was done here. """

        keys = QtGui.QKeySequence.StandardKey
        cursor = self.text_edit.textCursor()
        deleting = event.key() in (QtCore.Qt.Key.Key_Backspace, QtCore.Qt.Key.Key_Delete) or \
            event.matches(keys.DeleteStartOfWord) or event.matches(keys.DeleteEndOfWord)
        if cursor.hasSelection():
            typing = event.text() != "" and (event.text().isprintable() or event.key() in (
                QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter, QtCore.Qt.Key.Key_Tab))
            if deleting or typing or event.matches(keys.Cut) or event.matches(keys.Paste):
                start, end = self._widen_to_whole_links(cursor.selectionStart(), cursor.selectionEnd())
                if (start, end) != (cursor.selectionStart(), cursor.selectionEnd()):
                    self._set_cursor(start, end)
            return False  # Qt edits the widened selection
        if not deleting:
            return False
        probe = QtGui.QTextCursor(cursor)  # What Qt would delete: a character or a word
        move = QtGui.QTextCursor.MoveOperation
        if event.matches(keys.DeleteStartOfWord):
            probe.movePosition(move.PreviousWord, QtGui.QTextCursor.MoveMode.KeepAnchor)
        elif event.matches(keys.DeleteEndOfWord):
            probe.movePosition(move.NextWord, QtGui.QTextCursor.MoveMode.KeepAnchor)
        elif event.key() == QtCore.Qt.Key.Key_Backspace:
            probe.movePosition(move.PreviousCharacter, QtGui.QTextCursor.MoveMode.KeepAnchor)
        else:
            probe.movePosition(move.NextCharacter, QtGui.QTextCursor.MoveMode.KeepAnchor)
        start, end = probe.selectionStart(), probe.selectionEnd()
        new_start, new_end = self._widen_to_whole_links(start, end)
        if start == end or (new_start, new_end) == (start, end):
            return False
        self._set_cursor(new_start, new_end)
        self.text_edit.textCursor().removeSelectedText()
        return True

    def link_at(self, position):
        """ (kind, values) of the link at a viewport position, or None. """

        cursor = self.text_edit.cursorForPosition(position)
        for start, end, kind, values in self._links_in_block(cursor.block()):
            if start <= cursor.position() < end:
                return kind, values
        return None

    def _follow_link(self, kind, values):
        """ Runs from a timer, where an exception would end QualCoder. """

        try:
            on_link = self._on_link_ref()
            if on_link is not None:
                on_link(kind, values)
        except Exception as err:
            logger.exception(f"Segment link: {err}")

    def eventFilter(self, obj, event):
        """ Runs inside Qt event handling, where an exception would end QualCoder. """

        try:
            event_type = event.type()
            if obj is self.text_edit and event_type == QtCore.QEvent.Type.KeyPress:
                return self._key_keeps_links_whole(event)
            if obj is not self.text_edit.viewport():
                return False
            if event_type == QtCore.QEvent.Type.MouseButtonRelease and \
                    event.button() == QtCore.Qt.MouseButton.LeftButton and \
                    event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
                link = self.link_at(event.position().toPoint())
                if link is not None:  # After the click is handled: following a link can close or hide this editor
                    QtCore.QTimer.singleShot(0, lambda: self._follow_link(*link))
            elif event_type == QtCore.QEvent.Type.ToolTip:
                link = self.link_at(event.pos())
                if link is not None:
                    QtWidgets.QToolTip.showText(event.globalPos(), segment_link_tooltip(self.app, *link),
                                                self.text_edit)
                    return True
            elif event_type in (QtCore.QEvent.Type.DragMove, QtCore.QEvent.Type.Drop):
                position = self.text_edit.cursorForPosition(event.position().toPoint()).position()
                if self._link_around(position) is not None:  # Dropping text inside a link would break it
                    event.ignore()
                    return True
        except RuntimeError:  # Events while the editor is being destroyed
            return False
        except Exception as err:
            logger.exception(f"Segment link: {err}")
        return False


def _qualcoder_main_window():
    """ The QualCoder main window, or None when a memo dialog is used outside it. """

    for widget in QtWidgets.QApplication.topLevelWidgets():
        if isinstance(widget, QtWidgets.QMainWindow) and hasattr(widget, 'manage_memos') \
                and hasattr(widget, 'text_coding'):
            return widget
    return None


def _run_when_no_modal_dialog(task, attempts=40):
    """ Run a task once no modal dialog is active, so a closed memo dialog and its caller have finished.
    Runs from a timer, where an exception would end QualCoder. """

    if QtWidgets.QApplication.activeModalWidget() is not None and attempts > 0:
        QtCore.QTimer.singleShot(50, lambda: _run_when_no_modal_dialog(task, attempts - 1))
        return
    try:
        task()
    except Exception as err:
        logger.exception(f"Memo dialog follow-up: {err}")


class DialogMemo(QtWidgets.QDialog):

    """ Dialog to view and edit memo text.
    entity_type / entity_id identify the memo owner ('project', 'file', 'case',
    'code', 'category') and enable the Insert quotes and Open in memo manager buttons. """


    def __init__(self, app, title:str="", memo:str="", clear_button:str="show", tooltip:str="",
                 entity_type:str="", entity_id=None):
        super(DialogMemo, self).__init__(parent=None)  # Overrride accept method

        self.app = app
        self.memo = memo
        self.entity_type = entity_type
        self.entity_id = entity_id
        self.ui = Ui_Dialog_memo()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.setWindowTitle(title)
        self.ui.textEdit.setPlainText(self.memo)
        self.ui.textEdit.setFocus()
        if tooltip != "":
            self.ui.textEdit.setToolTip(tooltip)
        if clear_button == "hide":
            self.ui.pushButton_clear.hide()
            # Reused as a bare container (e.g. date selector), hide the toolbar
            self.ui.groupBox_toolbar.hide()
        self.ui.pushButton_clear.pressed.connect(self.clear_contents)
        self.ui.pushButton_insert_datetime.setIcon(qta.icon('mdi6.clock-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_insert_datetime.pressed.connect(self.insert_date)
        self.ui.pushButton_insert_coded_segment.setIcon(
            qta.icon('mdi6.format-quote-close', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_insert_reference.setIcon(
            qta.icon('mdi6.book-open-variant', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_export_odt.setIcon(qta.icon('mdi6.export', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_export_odt.pressed.connect(self.export_odt)
        setup_markdown_format_buttons(self.ui.textEdit, self.ui)
        self.ui.pushButton_open_in_memo_manager.setIcon(
            qta.icon('mdi6.note-multiple-outline', options=[{'scale_factor': 1.4}]))
        self.main_window = _qualcoder_main_window()
        SegmentLinksInEditor(self.ui.textEdit, self.open_segment_link, self.app)
        if self.main_window is None or self.entity_type == "":
            self.ui.pushButton_open_in_memo_manager.hide()
        else:
            # clicked, not pressed: the dialog closes, the mouse release must not reach the window below
            self.ui.pushButton_open_in_memo_manager.clicked.connect(self.open_in_memo_manager)
        if self.entity_type == "":
            self.ui.pushButton_insert_coded_segment.hide()
            self.ui.pushButton_insert_reference.hide()
        else:
            self.ui.pushButton_insert_coded_segment.pressed.connect(self.insert_quote)
            self.ui.pushButton_insert_reference.pressed.connect(self.insert_reference)
        highlighter = MarkdownHighlighter(self.ui.textEdit, self.app)

    def clear_contents(self):
        """ Clear all text """
        self.ui.textEdit.setPlainText("")

    def insert_date(self):
        """ Insert current date and time at the cursor position. """

        now = f'**{datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")}**'
        cursor = self.ui.textEdit.textCursor()
        if cursor.positionInBlock() > 0:
            cursor.insertText("\n")
        cursor.insertText(now + "\n")
        self.ui.textEdit.setFocus()

    def insert_quote(self):
        """ Select coded segments scoped to the memo owner and insert them at the cursor. """

        ui = DialogSelectQuote(self.app, self.entity_type, self.entity_id)
        if not ui.quotes:
            QtWidgets.QMessageBox.information(self, _("Insert quotes"),
                                              _("No coded segments found for this item."))
            return
        if ui.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self.insert_lines(ui.get_selected())

    def insert_reference(self):
        """ Select bibliographic references (scoped to the memo owner, or all
        for cross-referencing) and insert them at the cursor. """

        ui = DialogSelectReference(self.app, self.entity_type, self.entity_id)
        if not ui.all_refs:
            QtWidgets.QMessageBox.information(self, _("Insert reference"),
                                              _("No references found in this project."))
            return
        if ui.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self.insert_lines(ui.get_selected())

    def insert_lines(self, selected):
        """ Insert lines at the cursor: own line, blank line between items,
        cursor left on the next line. """

        if not selected:
            return
        cursor = self.ui.textEdit.textCursor()
        if cursor.positionInBlock() > 0:
            cursor.insertText("\n")
        cursor.insertText("\n\n".join(selected) + "\n")
        self.ui.textEdit.setFocus()

    def export_odt(self):
        """ Export the memo as ODT, converting markdown conventions:
        #, ##, ### headings; **bold**; *italic*. """

        title = self.windowTitle() if self.windowTitle() != "" else _("Memo")
        filename = re.sub(r'[^\w \-]', '', title).strip().replace(' ', '_')[:100] or "Memo"
        export_dlg = ExportDirectoryPathDialog(self.app, filename + ".odt")
        filepath = export_dlg.filepath
        if filepath is None:
            return
        doc, styles = new_memo_odt()
        add_memo_text_to_odt(doc, self.ui.textEdit.toPlainText(), styles)
        if not save_memo_odt(self.app, doc, filepath):
            return
        Message(self.app, _("Memo export"), f'{_("Memo exported to:")} {filepath}', "information").exec()

    def _close_asking_to_save(self, title):
        """ Close this dialog, asking first to save changes. Returns False when cancelled. """

        if self.ui.textEdit.toPlainText() != self.memo:
            buttons = QtWidgets.QMessageBox.StandardButton
            reply = QtWidgets.QMessageBox.question(self, title, _("Save changes to this memo?"),
                                                   buttons.Save | buttons.Discard | buttons.Cancel, buttons.Cancel)
            if reply == buttons.Cancel:
                return False
            if reply == buttons.Save:
                self.accept()
                return True
        self.reject()
        return True

    def open_in_memo_manager(self):
        """ Close this dialog, asking to save changes, then show this memo in the memo manager.
        Linked memos are browsed there, in one window, instead of opening dialogs over dialogs. """

        if not self._close_asking_to_save(_("Open in memo manager")):
            return
        memo_id = 0 if self.entity_type == "project" else self.entity_id
        main_window, memo_type = self.main_window, self.entity_type
        QtCore.QTimer.singleShot(0, lambda: _run_when_no_modal_dialog(
            lambda: main_window.manage_memos(memo_type, memo_id)))

    def open_segment_link(self, kind, values):
        """ Close this dialog, asking to save changes, then open the linked coded segment in its file.
        Going to a segment can replace the coding dialog this memo was opened from, so it waits for the
        dialog and its caller to finish. """

        if self.main_window is None or not self._close_asking_to_save(_("Go to segment")):
            return
        app, main_window = self.app, self.main_window
        QtCore.QTimer.singleShot(0, lambda: _run_when_no_modal_dialog(
            lambda: go_to_segment_link(app, kind, values, main_window)))

    def accept(self):
        """ Accepted button overridden method. """

        self.memo = text_without_broken_characters(self.ui.textEdit.toPlainText())
        super(DialogMemo, self).accept()


class DialogSelectQuote(QtWidgets.QDialog):

    """ List coded segments (text, image, A/V) filtered by the memo owner entity,
    for insertion into a memo. Multi-selection allowed. """

    TYPE_COL = 0
    CODE_COL = 1
    FILE_COL = 2
    POS_COL = 3
    TEXT_COL = 4

    def __init__(self, app, entity_type:str, entity_id=None):
        super(DialogSelectQuote, self).__init__(parent=None)

        self.app = app
        self.entity_type = entity_type
        self.entity_id = entity_id
        self.quotes = []
        self.ui = Ui_Dialog_select_quote()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        scope = {"project": _("Project"), "file": _("File"), "case": _("Case"),
                 "code": _("Code"), "category": _("Category")}
        self.ui.label_scope.setText(_("Coded segments") + " - " + scope.get(entity_type, entity_type))
        self.ui.lineEdit_filter.textChanged.connect(self.apply_filters)
        setup_search_shortcuts(self.ui.lineEdit_filter, parent_widget=self)
        self.ui.tableWidget.doubleClicked.connect(self.accept)
        self.load_quotes()
        self.fill_table()
        self.fill_type_combobox()
        self.ui.comboBox_type.currentIndexChanged.connect(self.apply_filters)

    def category_code_ids(self):
        return get_category_code_ids(self.cats, self.codes, self.entity_id)

    def code_descendant_ids(self, cid):
        return get_code_descendant_ids(self.codes, cid)

    def code_path(self, cid):
        """ Full hierarchy path: Category > ... > Code > ... > Sub-code. Cycle safe. """

        code_map = {c[0]: c for c in self.codes}  # cid: (cid, name, catid, supercid)
        cat_map = {c[0]: c for c in self.cats}  # catid: (catid, name, supercatid)
        chain = []
        node = code_map.get(cid)
        seen = set()
        while node is not None and node[0] not in seen:
            seen.add(node[0])
            chain.insert(0, node[1])
            top = node
            node = code_map.get(node[3])
        catid = top[2] if chain else None
        seen = set()
        while catid is not None and catid not in seen and catid in cat_map:
            seen.add(catid)
            chain.insert(0, cat_map[catid][1])
            catid = cat_map[catid][2]
        return " > ".join(chain)

    def segment_cases(self, fid, pos0=None, pos1=None):
        """ Names of cases containing this segment. Text by range overlap,
        image/AV (pos None) by file assignment to the case. """

        case_ids = set()
        for row in self.case_text:  # (caseid, fid, pos0, pos1)
            if row[1] != fid:
                continue
            if pos0 is None or (pos0 <= row[3] and pos1 >= row[2]):
                case_ids.add(row[0])
        names = sorted(self.case_names[i] for i in case_ids if i in self.case_names)
        return "; ".join(names)

    def load_quotes(self):
        """ Fill self.quotes with dictionaries: type, code, file, pos, text, insert.
        Insert pattern: "Quote" newline [position] Category path, Case:, File:, Coder. """

        cur = self.app.conn.cursor()
        cur.execute("select catid, name, supercatid from code_cat")
        self.cats = cur.fetchall()
        cur.execute("select cid, name, catid, supercid from code_name")
        self.codes = cur.fetchall()
        cur.execute("select caseid, fid, pos0, pos1 from case_text")
        self.case_text = cur.fetchall()
        cur.execute("select caseid, name from cases")
        self.case_names = dict(cur.fetchall())

        text_sql = "select code_name.name, source.name, code_text.pos0, code_text.pos1, code_text.seltext, " \
                   "code_text.cid, code_text.fid, ifnull(code_text.owner,''), ifnull(code_text.memo,'') " \
                   "from code_text join code_name on code_name.cid=code_text.cid " \
                   "join source on source.id=code_text.fid"
        image_sql = "select code_name.name, source.name, code_image.x1, code_image.y1, " \
                    "code_image.width, code_image.height, ifnull(code_image.memo,''), " \
                    "code_image.cid, code_image.id, ifnull(code_image.owner,''), code_image.imid " \
                    "from code_image join code_name on code_name.cid=code_image.cid " \
                    "join source on source.id=code_image.id"
        av_sql = "select code_name.name, source.name, code_av.pos0, code_av.pos1, ifnull(code_av.memo,''), " \
                 "code_av.cid, code_av.id, ifnull(code_av.owner,''), code_av.avid " \
                 "from code_av join code_name on code_name.cid=code_av.cid " \
                 "join source on source.id=code_av.id"
        order_t = " order by code_name.name, source.name, code_text.pos0"
        order_i = " order by code_name.name, source.name, code_image.imid"
        order_a = " order by code_name.name, source.name, code_av.pos0"
        params_t, params_i, params_a = [], [], []
        where_t = where_i = where_a = ""
        if self.entity_type == "file":
            where_t = " where code_text.fid=?"
            where_i = " where code_image.id=?"
            where_a = " where code_av.id=?"
            params_t = params_i = params_a = [self.entity_id]
        if self.entity_type == "case":
            # Text: overlap with case_text ranges. Image/AV: whole file assigned to case
            text_sql = "select distinct " + text_sql[len("select "):]
            where_t = " join case_text on case_text.fid=code_text.fid where case_text.caseid=? " \
                      "and code_text.pos0<=case_text.pos1 and code_text.pos1>=case_text.pos0"
            where_i = " where code_image.id in (select fid from case_text where caseid=?)"
            where_a = " where code_av.id in (select fid from case_text where caseid=?)"
            params_t = params_i = params_a = [self.entity_id]
        if self.entity_type in ("code", "category"):
            if self.entity_type == "code":
                ids = list(self.code_descendant_ids(self.entity_id))
            else:
                ids = list(self.category_code_ids())
                if not ids:
                    return
            placeholders = ",".join(["?"] * len(ids))
            where_t = f" where code_text.cid in ({placeholders})"
            where_i = f" where code_image.cid in ({placeholders})"
            where_a = f" where code_av.cid in ({placeholders})"
            params_t = params_i = params_a = ids
        cur.execute(text_sql + where_t + order_t, params_t)
        for r in cur.fetchall():
            pos = f"{r[2]}-{r[3]}"
            text_ = r[4] if r[4] is not None else ""
            insert = f'**{_("CODED SEGMENT")}:** "{text_}"\n'
            if r[8] != "":
                insert += f'**{_("CODED MEMO")}:** "{r[8]}"\n'
            insert += f"{{quote:{r[6]}_{r[2]}_{r[3] - r[2]}}}\n"
            insert += self.detail_line(f"[{pos}]", r[5], r[6], r[1], r[7],
                                       self.segment_cases(r[6], r[2], r[3]))
            self.quotes.append({"type": "text", "code": r[0], "file": r[1], "pos": pos,
                                "text": text_, "memo": r[8], "insert": insert})
        cur.execute(image_sql + where_i + order_i, params_i)
        for r in cur.fetchall():
            pos = f"x:{r[2]} y:{r[3]} w:{r[4]} h:{r[5]}"
            insert = f'**{_("CODED MEMO")}:** "{r[6]}"\n' if r[6] != "" else ""
            insert += f"{{imquote:{r[10]}}}\n"
            insert += self.detail_line(f'[{_("Image")} {pos}]', r[7], r[8], r[1], r[9],
                                       self.segment_cases(r[8]))
            self.quotes.append({"type": "image", "code": r[0], "file": r[1], "pos": pos,
                                "text": r[6], "memo": r[6], "insert": insert})
        cur.execute(av_sql + where_a + order_a, params_a)
        for r in cur.fetchall():
            pos = f"{msecs_to_hours_mins_secs(r[2])} - {msecs_to_hours_mins_secs(r[3])}"
            insert = f'**{_("CODED MEMO")}:** "{r[4]}"\n' if r[4] != "" else ""
            insert += f"{{avquote:{r[8]}}}\n"
            insert += self.detail_line(f"[A/V {pos}]", r[5], r[6], r[1], r[7],
                                       self.segment_cases(r[6]))
            self.quotes.append({"type": "av", "code": r[0], "file": r[1], "pos": pos,
                                "text": r[4], "memo": r[4], "insert": insert})

    def detail_line(self, pos_bracket, cid, fid, file_name, owner, cases_):
        """ Compose: [position] Category path, Case: x, File: y, Coder: z.
        Only parts that exist are added. """

        parts = [self.code_path(cid)]
        if cases_ != "":
            parts.append(_("Case: ") + cases_)
        parts.append(_("File: ") + file_name)
        if owner != "":
            parts.append(_("Coder: ") + owner)
        return f"{pos_bracket} " + ", ".join(parts) + "."

    @staticmethod
    def type_label(key):
        """ Translated label for a canonical segment type key. """
        return {"text": _("Text"), "image": _("Image"), "av": "A/V"}.get(key, key)

    def fill_table(self):
        """ Fill table rows from self.quotes. """

        tw = self.ui.tableWidget
        tw.setColumnCount(5)
        tw.setHorizontalHeaderLabels([_("Type"), _("Code"), _("File"), _("Position"), _("Text / Memo")])
        tw.setRowCount(len(self.quotes))
        for row, q in enumerate(self.quotes):
            tw.setItem(row, self.TYPE_COL, QtWidgets.QTableWidgetItem(self.type_label(q["type"])))
            tw.setItem(row, self.CODE_COL, QtWidgets.QTableWidgetItem(q["code"]))
            tw.setItem(row, self.FILE_COL, QtWidgets.QTableWidgetItem(q["file"]))
            tw.setItem(row, self.POS_COL, QtWidgets.QTableWidgetItem(q["pos"]))
            text_ = q["text"].replace("\n", " ")
            if len(text_) > 200:
                text_ = text_[:200] + "..."
            item = QtWidgets.QTableWidgetItem(text_)
            tip = q["text"]
            if q["type"] == "text" and q["memo"] != "":
                tip += "\n\n" + _("CODED MEMO") + ": " + q["memo"]
            item.setToolTip(tip)
            tw.setItem(row, self.TEXT_COL, item)
        tw.resizeColumnsToContents()
        if tw.columnWidth(self.TEXT_COL) > 450:
            tw.setColumnWidth(self.TEXT_COL, 450)

    def fill_type_combobox(self):
        """ Type filter: All plus the segment types present in the results.
        The last column header follows the selection: Text, Memo, or both. """

        types = []
        for q in self.quotes:
            if q["type"] not in types:
                types.append(q["type"])
        # Canonical keys in userData, labels translatable
        self.ui.comboBox_type.addItem(_("All"), "all")
        for t in types:
            self.ui.comboBox_type.addItem(self.type_label(t), t)
        if len(types) < 2:
            self.ui.comboBox_type.hide()

    def apply_filters(self):
        """ Hide rows not matching the type combobox and the filter text. """

        text_ = self.ui.lineEdit_filter.text().lower()
        type_ = self.ui.comboBox_type.currentData()  # canonical key, translation-safe
        tw = self.ui.tableWidget
        for row in range(tw.rowCount()):
            match = type_ in (None, "all", self.quotes[row]["type"])
            if match and text_ != "":
                match = any(text_ in tw.item(row, col).text().lower()
                            for col in range(tw.columnCount()))
            tw.setRowHidden(row, not match)
        # Header of the last column follows the selected type
        if type_ == "text":
            header = _("Text")
        elif type_ in ("image", "av"):
            header = _("Memo")
        else:
            header = _("Text / Memo")
        tw.setHorizontalHeaderItem(self.TEXT_COL, QtWidgets.QTableWidgetItem(header))

    def get_selected(self):
        """ Return the insert strings of the selected rows, in table order. """

        rows = sorted({i.row() for i in self.ui.tableWidget.selectedIndexes()})
        return [self.quotes[r]["insert"] for r in rows if r < len(self.quotes)]


class DialogSelectReference(QtWidgets.QDialog):

    """ List bibliographic references for insertion into a memo. The combobox
    switches between references linked to the memo owner ("This file", "This
    case", ...) and all project references, for cross-referencing. """

    ID_COL = 0
    REF_COL = 1
    FILES_COL = 2

    def __init__(self, app, entity_type:str, entity_id=None):
        super(DialogSelectReference, self).__init__(parent=None)

        self.app = app
        self.entity_type = entity_type
        self.entity_id = entity_id
        self.ui = Ui_Dialog_select_quote()
        self.ui.setupUi(self)
        self.setWindowTitle(_("Select references"))
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.ui.label_scope.setText(_("References"))
        from .ris import Ris
        ris = Ris(self.app)
        ris.get_references()
        self.all_refs = ris.refs
        cur = self.app.conn.cursor()
        cur.execute("select id, name, risid from source")
        self.sources = cur.fetchall()
        self.scoped_risids = self.get_scoped_risids()
        self.rows = []
        scope_labels = {"file": _("This file"), "case": _("This case"),
                        "code": _("This code"), "category": _("This category")}
        self.scope_label = scope_labels.get(entity_type, "")
        # Canonical keys in userData, labels translatable
        if self.scope_label != "":
            self.ui.comboBox_type.addItem(self.scope_label, "scoped")
        self.ui.comboBox_type.addItem(_("All references"), "all")
        if self.scope_label == "" or not self.scoped_risids:
            # Project memo, or owner without linked references: start at All
            self.ui.comboBox_type.setCurrentIndex(self.ui.comboBox_type.findData("all"))
        if self.ui.comboBox_type.count() < 2:
            self.ui.comboBox_type.hide()
        self.fill_table()
        self.ui.comboBox_type.currentIndexChanged.connect(self.fill_table)
        self.ui.lineEdit_filter.textChanged.connect(self.apply_filter)
        setup_search_shortcuts(self.ui.lineEdit_filter, parent_widget=self)
        self.ui.tableWidget.doubleClicked.connect(self.accept)

    def get_scoped_risids(self):
        """ risids linked to the memo owner: the file's reference, files of the
        case, or files with codings of the code/category (with descendants). """

        cur = self.app.conn.cursor()
        fids = set()
        if self.entity_type == "file":
            fids = {self.entity_id}
        if self.entity_type == "case":
            cur.execute("select distinct fid from case_text where caseid=?", [self.entity_id])
            fids = {r[0] for r in cur.fetchall()}
        if self.entity_type in ("code", "category"):
            cur.execute("select catid, name, supercatid from code_cat")
            cats = cur.fetchall()
            cur.execute("select cid, name, catid, supercid from code_name")
            codes = cur.fetchall()
            if self.entity_type == "code":
                ids = list(get_code_descendant_ids(codes, self.entity_id))
            else:
                ids = list(get_category_code_ids(cats, codes, self.entity_id))
            if not ids:
                return set()
            placeholders = ",".join(["?"] * len(ids))
            fids = set()
            for table, col in (("code_text", "fid"), ("code_image", "id"), ("code_av", "id")):
                cur.execute(f"select distinct {col} from {table} where cid in ({placeholders})", ids)
                fids |= {r[0] for r in cur.fetchall()}
        return {s[2] for s in self.sources if s[0] in fids and s[2] is not None}

    def fill_table(self):
        """ Fill rows: scoped references or all, per the combobox. """

        scoped = self.ui.comboBox_type.currentData() == "scoped"  # canonical key, translation-safe
        self.rows = []
        for ref in self.all_refs:
            if scoped and ref['risid'] not in self.scoped_risids:
                continue
            files_ = "; ".join(sorted(s[1] for s in self.sources if s[2] == ref['risid']))
            self.rows.append({"risid": ref['risid'], "apa": ref['apa'], "files": files_,
                              "insert": f"**{_('REFERENCE')}:** {ref['apa']}"})
        tw = self.ui.tableWidget
        tw.setRowCount(0)
        tw.setColumnCount(3)
        tw.setHorizontalHeaderLabels([_("Ref id"), _("Reference (APA)"), _("Files")])
        tw.setRowCount(len(self.rows))
        for row, r in enumerate(self.rows):
            tw.setItem(row, self.ID_COL, QtWidgets.QTableWidgetItem(str(r["risid"])))
            item = QtWidgets.QTableWidgetItem(r["apa"])
            item.setToolTip(r["apa"])
            tw.setItem(row, self.REF_COL, item)
            tw.setItem(row, self.FILES_COL, QtWidgets.QTableWidgetItem(r["files"]))
        tw.resizeColumnsToContents()
        if tw.columnWidth(self.REF_COL) > 500:
            tw.setColumnWidth(self.REF_COL, 500)
        self.apply_filter()

    def apply_filter(self):
        """ Hide rows not matching the filter text in any column. """

        text_ = self.ui.lineEdit_filter.text().lower()
        tw = self.ui.tableWidget
        for row in range(tw.rowCount()):
            match = text_ == "" or any(text_ in tw.item(row, col).text().lower()
                                       for col in range(tw.columnCount()))
            tw.setRowHidden(row, not match)

    def get_selected(self):
        """ Return the insert strings of the selected rows, in table order. """

        rows = sorted({i.row() for i in self.ui.tableWidget.selectedIndexes()})
        return [self.rows[r]["insert"] for r in rows if r < len(self.rows)]
