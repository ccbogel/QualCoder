# -*- coding: utf-8 -*-

"""
Native Qt widgets for the AI chat transcript.

---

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

from dataclasses import dataclass
from html import escape
import math

from PyQt6 import QtCore, QtGui, QtWidgets


TextPosition = tuple[int, int]
Key = QtGui.QKeySequence.StandardKey
Move = QtGui.QTextCursor.MoveOperation
_CURSOR_KEYS = (
    (Key.MoveToNextChar, Key.SelectNextChar, Move.NextCharacter),
    (Key.MoveToPreviousChar, Key.SelectPreviousChar, Move.PreviousCharacter),
    (Key.MoveToNextWord, Key.SelectNextWord, Move.NextWord),
    (Key.MoveToPreviousWord, Key.SelectPreviousWord, Move.PreviousWord),
    (Key.MoveToNextLine, Key.SelectNextLine, Move.Down),
    (Key.MoveToPreviousLine, Key.SelectPreviousLine, Move.Up),
    (Key.MoveToStartOfLine, Key.SelectStartOfLine, Move.StartOfLine),
    (Key.MoveToEndOfLine, Key.SelectEndOfLine, Move.EndOfLine),
    (Key.MoveToStartOfBlock, Key.SelectStartOfBlock, Move.StartOfBlock),
    (Key.MoveToEndOfBlock, Key.SelectEndOfBlock, Move.EndOfBlock),
    (Key.MoveToStartOfDocument, Key.SelectStartOfDocument, Move.Start),
    (Key.MoveToEndOfDocument, Key.SelectEndOfDocument, Move.End),
)


@dataclass(frozen=True)
class AgentWork:
    """Work steps and their heading for one agent response."""

    message_id: int
    heading_html: str
    caption: str
    caption_color: str
    running: bool


class ChatMessageLabel(QtWidgets.QLabel):
    """A rich-text label that can wrap within a narrow chat column."""

    def text_document(self) -> QtGui.QTextDocument:
        """Return a document laid out at the label's current text width."""

        width = max(1, self.contentsRect().width() - 2 * self.margin())
        key = (self.text(), self.font(), width)
        if getattr(self, "_document_key", None) != key:
            doc = QtGui.QTextDocument()
            doc.setDefaultFont(self.font())
            doc.setDocumentMargin(0)
            doc.setHtml(self.text())
            doc.setTextWidth(width)
            self._document = doc
            self._document_key = key
        return self._document

    def text_origin(self) -> QtCore.QPoint:
        return self.contentsRect().topLeft() + QtCore.QPoint(self.margin(), self.margin())

    def selected_fragment(self) -> QtGui.QTextDocumentFragment:
        """Return the rich text covered by the label's current selection."""

        cursor = QtGui.QTextCursor(self.text_document())
        if self.hasSelectedText():
            start = self.selectionStart()
            # Qt cursor offsets count UTF-16 code units, including surrogate pairs.
            length = len(self.selectedText().encode("utf-16-le", errors="surrogatepass")) // 2
            cursor.setPosition(start)
            cursor.setPosition(start + length, QtGui.QTextCursor.MoveMode.KeepAnchor)
        return QtGui.QTextDocumentFragment(cursor)

    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()
        hint.setWidth(0)
        return hint

    def sizeHint(self) -> QtCore.QSize:
        hint = super().sizeHint()
        if self.property("chatRole") != "user":
            return hint
        # QLabel's default wrap estimate can split a short prompt that fits on one line.
        document = QtGui.QTextDocument()
        document.setDefaultFont(self.font())
        document.setDocumentMargin(0)
        document.setHtml(self.text())
        margins = self.contentsMargins()
        width = math.ceil(document.idealWidth()) + margins.left() + margins.right()
        hint.setWidth(min(max(width, self.minimumWidth()), self.maximumWidth()))
        hint.setHeight(self.heightForWidth(hint.width()))
        return hint

    def set_bubble_width_limit(self, maximum_width: int) -> None:
        """Keep short prompts at least 150 pixels wide when space permits."""
        self.setMinimumWidth(min(150, maximum_width))
        self.setMaximumWidth(maximum_width)


class ChatTranscript(QtWidgets.QWidget):
    """Lay out selectable rich-text messages in a centered column."""

    link_activated = QtCore.pyqtSignal(str)
    link_hovered = QtCore.pyqtSignal(str)
    work_toggled = QtCore.pyqtSignal()
    column_maximum_width = 860
    column_margin = 12

    def __init__(self, parent: QtWidgets.QWidget, scroll_area: QtWidgets.QScrollArea | None = None):
        super().__init__(parent)
        self.message_layout = QtWidgets.QVBoxLayout(self)
        self.message_layout.setContentsMargins(0, 0, 0, 0)
        self.message_layout.setSpacing(0)
        self.message_layout.addStretch()
        self.labels: list[ChatMessageLabel] = []
        self._agent_work: dict[int, AgentWork] = {}
        self._work_html: dict[int, str] = {}
        self._work_expanded: dict[int, bool] = {}
        self._chat_id: int | None = None
        self._search_highlight: tuple[int, str] | None = None
        self._selection: tuple[TextPosition, TextPosition] | None = None
        self._anchor: TextPosition | None = None
        self._caret: TextPosition | None = None
        self._vertical_x: int | None = None
        self._pressed_at: QtCore.QPoint | None = None
        self._dragging = False
        self._drag_position = QtCore.QPoint()
        self._scroll_area = scroll_area
        self._scroll_timer = QtCore.QTimer(self)
        self._scroll_timer.setInterval(30)
        self._scroll_timer.timeout.connect(self._scroll_selection)

    def set_messages(
        self, chat_id: int | None, messages: list[tuple[str, str]], *,
        agent_work: dict[int, AgentWork] | None = None,
    ) -> None:
        """Display ordered (role, HTML) messages, reusing labels in the same chat.

        Args:
            chat_id: Database ID of the chat, or None for the empty view.
            messages: Visible messages and other transcript entries in display order.
            agent_work: Work step metadata keyed by transcript row.
        """
        if chat_id != self._chat_id:
            self._remove_rows(0)
            self._work_expanded.clear()
            self._chat_id = chat_id
        self._agent_work = agent_work or {}
        self._work_html.clear()
        self._remove_rows(len(messages))
        for index, (role, html_string) in enumerate(messages):
            if index < len(self.labels) and self.labels[index].property("chatRole") != role:
                self._remove_rows(index)
            if index == len(self.labels):
                self._add_message(role)
            if index in self._agent_work:
                work = self._agent_work[index]
                self._work_html[index] = html_string
                if not work.running:
                    self._work_expanded.setdefault(work.message_id, False)
                self._render_work_steps(index)
            else:
                self._set_label_html(index, html_string)

            row_layout = self.message_layout.itemAt(index).widget().layout()
            joins_work = role == "ai" and index - 1 in self._agent_work
            spacing = 10 if joins_work else 14 if index else 0
            row_layout.setContentsMargins(self.column_margin, spacing, self.column_margin, 0)

    def html_content(self) -> str:
        """Return the combined rich text for chat export."""
        parts = [
            self._agent_work[index].heading_html + self._work_html[index]
            if index in self._agent_work else label.text()
            for index, label in enumerate(self.labels)
        ]
        if self._search_highlight is not None:
            index, original_html = self._search_highlight
            parts[index] = original_html
        return "".join(parts)

    def highlight_search_match(self, index: int, start: int, end: int) -> None:
        """Mark a search result independently of the user's text selection.

        Args:
            index: Row of the message containing the match.
            start: Start of the match in Qt UTF-16 document positions.
            end: Exclusive end of the match in the same positions.
        """
        self.clear_search_highlight()
        label = self.labels[index]
        document = label.text_document().clone()
        cursor = QtGui.QTextCursor(document)
        cursor.setPosition(start)
        cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
        match_format = QtGui.QTextCharFormat()
        palette = label.palette()
        match_format.setBackground(palette.brush(QtGui.QPalette.ColorRole.Highlight))
        match_format.setForeground(palette.brush(QtGui.QPalette.ColorRole.HighlightedText))
        cursor.mergeCharFormat(match_format)
        self._search_highlight = (index, label.text())
        label.setText(document.toHtml())
        self._apply_label_selection(index)

    def clear_search_highlight(self) -> None:
        """Restore the original rich text for the marked message."""
        if self._search_highlight is not None:
            index, original_html = self._search_highlight
            self._search_highlight = None
            self._set_label_html(index, original_html)

    def _set_label_html(self, index: int, html_string: str) -> None:
        if self._search_highlight is not None and self._search_highlight[0] == index:
            if self._search_highlight[1] == html_string:
                return
            self._search_highlight = None
        label = self.labels[index]
        if label.text() != html_string:
            label.setText(html_string)
            self._apply_label_selection(index)

    def _render_work_steps(self, index: int) -> None:
        work = self._agent_work[index]
        expanded = self._work_expanded.get(work.message_id, True)
        arrow = "↓" if expanded else "›"
        color = work.caption_color
        caption = f"{arrow} {escape(work.caption)}"
        if work.message_id in self._work_expanded:
            caption = (f'<a href="chat-work:{work.message_id}" '
                       f'style="color: {color}; text-decoration: none;">{caption}</a>')
        steps = self._work_html[index] if expanded else ""
        self._set_label_html(
            index,
            f'{work.heading_html}<p style="margin: 6px 0; color: {color};">{caption}</p>{steps}',
        )

    def _activate_link(self, link: str) -> None:
        if not link.startswith("chat-work:"):
            self.link_activated.emit(link)
            return
        for index, work in self._agent_work.items():
            if link == f"chat-work:{work.message_id}" and work.message_id in self._work_expanded:
                self.work_toggled.emit()
                self._clear_selection()
                self._work_expanded[work.message_id] = not self._work_expanded[work.message_id]
                self._render_work_steps(index)
                return

    def _remove_rows(self, first: int) -> None:
        if self._search_highlight is not None and self._search_highlight[0] >= first:
            self._search_highlight = None
        if first < len(self.labels) and (
            self._pressed_at is not None
            or any(point is not None and point[0] >= first for point in (self._anchor, self._caret))
        ):
            self._clear_selection()
        while len(self.labels) > first:
            index = len(self.labels) - 1
            row = self.message_layout.takeAt(index).widget()
            row.hide()
            row.deleteLater()
            self.labels.pop()

    def _add_message(self, role: str) -> None:
        row = QtWidgets.QWidget(self)
        column = QtWidgets.QWidget(row)
        column.setMaximumWidth(self.column_maximum_width)
        centered_layout = QtWidgets.QHBoxLayout(row)
        centered_layout.setSpacing(0)
        centered_layout.addStretch()
        centered_layout.addWidget(column, 1)
        centered_layout.addStretch()
        if role == "header":
            row_layout = QtWidgets.QVBoxLayout(column)
            row_layout.setSpacing(16)
        else:
            row_layout = QtWidgets.QHBoxLayout(column)
            row_layout.setSpacing(0)
        row_layout.setContentsMargins(0, 0, 0, 0)
        label = ChatMessageLabel(column)
        label.setObjectName("chatMessage")
        label.setProperty("chatRole", role)
        label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        label.setWordWrap(True)
        label.setIndent(0)
        label.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeading)
        label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextBrowserInteraction
            | QtCore.Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        label.linkActivated.connect(self._activate_link)
        label.linkHovered.connect(self.link_hovered)
        label.installEventFilter(self)
        if role == "user":
            row_layout.setContentsMargins(0, 10, 0, 10)
            row_layout.addStretch()
            label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Maximum, QtWidgets.QSizePolicy.Policy.Preferred)
            label.set_bubble_width_limit(self._user_message_width())
        row_layout.addWidget(label)
        if role == "header":
            line = QtWidgets.QFrame(column)
            line.setObjectName("chatHeaderDivider")
            line.setFixedHeight(1)
            row_layout.addWidget(line)
        self.message_layout.insertWidget(len(self.labels), row)
        self.labels.append(label)

    def eventFilter(self, source: QtCore.QObject, event: QtCore.QEvent) -> bool:
        """Route transcript selection and leave ordinary link clicks to the label."""

        if not isinstance(source, ChatMessageLabel):
            return super().eventFilter(source, event)

        if event.type() == QtCore.QEvent.Type.MouseButtonPress and event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._pressed_at = event.globalPosition().toPoint()
            point = self._text_position(self._pressed_at)
            self._vertical_x = None
            if event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
                self._dragging = True
                self._set_caret(point, extend=True)
                source.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)
                return True
            self._set_caret(point)
        elif (event.type() == QtCore.QEvent.Type.MouseMove and self._pressed_at is not None
              and event.buttons() & QtCore.Qt.MouseButton.LeftButton):
            position = event.globalPosition().toPoint()
            if not self._dragging:
                if (position - self._pressed_at).manhattanLength() < QtWidgets.QApplication.startDragDistance():
                    return True
                self._dragging = True
            self._drag_position = position
            self._set_caret(self._text_position(position), extend=True)
            if self._scroll_area is not None and not self._scroll_timer.isActive():
                self._scroll_timer.start()
            return True
        elif (event.type() == QtCore.QEvent.Type.MouseButtonRelease
              and event.button() == QtCore.Qt.MouseButton.LeftButton):
            dragged = self._dragging
            if dragged:
                self._set_caret(self._text_position(event.globalPosition().toPoint()), extend=True)
            self._end_drag()
            return dragged
        elif event.type() == QtCore.QEvent.Type.UngrabMouse:
            self._end_drag()
        elif event.type() == QtCore.QEvent.Type.ContextMenu:
            self._show_context_menu(source, event)
            return True
        elif event.type() in (QtCore.QEvent.Type.ShortcutOverride, QtCore.QEvent.Type.KeyPress):
            if self._handle_selection_key(source, event):
                event.accept()
                return True
        return super().eventFilter(source, event)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._clear_selection()
        super().mousePressEvent(event)

    def _show_context_menu(self, label: ChatMessageLabel, event: QtGui.QContextMenuEvent) -> None:
        menu = QtWidgets.QMenu(label)
        translate = QtCore.QCoreApplication.translate
        point = event.pos() - label.text_origin()
        link = label.text_document().documentLayout().anchorAt(QtCore.QPointF(point))
        if link:
            menu.addAction(translate("QWidgetTextControl", "Open Link"), lambda: self._activate_link(link))
            if not link.startswith("chat-work:"):
                menu.addAction(translate("QWidgetTextControl", "Copy Link Location"),
                               lambda: QtWidgets.QApplication.clipboard().setText(link))
            menu.addSeparator()
        copy = menu.addAction(translate("QWidgetTextControl", "&Copy"), lambda: self._copy_selection(label))
        copy.setShortcut(QtGui.QKeySequence(Key.Copy))
        copy.setEnabled(self._selection is not None or label.hasSelectedText())
        select_all = menu.addAction(translate("QWidgetTextControl", "Select All"), self._select_all)
        select_all.setShortcut(QtGui.QKeySequence(Key.SelectAll))
        menu.exec(event.globalPos())
        menu.deleteLater()

    def _copy_selection(self, label: ChatMessageLabel) -> None:
        labels = self._selected_labels() or [label]
        document = QtGui.QTextDocument()
        cursor = QtGui.QTextCursor(document)
        for index, selected_label in enumerate(labels):
            if index:
                # The next contribution starts a new paragraph, even after a list.
                cursor.insertBlock(QtGui.QTextBlockFormat(), QtGui.QTextCharFormat())
            cursor.insertFragment(selected_label.selected_fragment())

        mime_data = QtCore.QMimeData()
        mime_data.setText(self._plain_selection(labels))
        mime_data.setHtml(document.toHtml())
        QtWidgets.QApplication.clipboard().setMimeData(mime_data)

    def _select_all(self) -> None:
        self._anchor = (0, 0)
        self._vertical_x = None
        index = len(self.labels) - 1
        self._set_caret((index, self.labels[index].text_document().characterCount() - 1), extend=True)

    def _handle_selection_key(self, label: ChatMessageLabel, event: QtGui.QKeyEvent) -> bool:
        pressed = event.type() == QtCore.QEvent.Type.KeyPress
        if event.matches(Key.SelectAll):
            if pressed:
                self._select_all()
            return True
        if event.matches(Key.Copy) and (self._selection is not None or label.hasSelectedText()):
            if pressed:
                self._copy_selection(label)
            return True
        for move_key, select_key, operation in _CURSOR_KEYS:
            extend = event.matches(select_key)
            if extend or event.matches(move_key):
                if pressed:
                    self._move_caret(label, operation, extend=extend)
                return True
        for move_key, select_key, direction in (
            (Key.MoveToNextPage, Key.SelectNextPage, 1),
            (Key.MoveToPreviousPage, Key.SelectPreviousPage, -1),
        ):
            extend = event.matches(select_key)
            if extend or event.matches(move_key):
                if pressed:
                    caret = self._caret or (self.labels.index(label), 0)
                    if self._anchor is None:
                        self._anchor = caret
                    point = self._point_for_caret(caret)
                    if self._vertical_x is None:
                        self._vertical_x = point.x()
                    height = self._scroll_area.viewport().height() if self._scroll_area else self.height()
                    target = QtCore.QPoint(self._vertical_x, point.y() + direction * height)
                    self._set_caret(self._text_position(target), extend=extend)
                    self._show_caret()
                return True
        return False

    def _move_caret(self, label: ChatMessageLabel, operation: Move, *, extend: bool) -> None:
        point = self._caret or (self.labels.index(label), 0)
        if self._anchor is None:
            self._anchor = point
        index, offset = point
        # A plain horizontal arrow collapses the selection to the corresponding edge.
        if not extend and self._selection and operation in (Move.NextCharacter, Move.PreviousCharacter):
            first, last = self._selection
            target = last if operation == Move.NextCharacter else first
            self._vertical_x = None
        elif operation in (Move.Start, Move.End):
            index = len(self.labels) - 1 if operation == Move.End else 0
            target = index, self.labels[index].text_document().characterCount() - 1 if operation == Move.End else 0
            self._vertical_x = None
        else:
            target = self._move_in_transcript(index, offset, operation)
        self._set_caret(target, extend=extend)
        self._show_caret()

    def _move_in_transcript(self, index: int, offset: int, operation: Move) -> TextPosition:
        label = self.labels[index]
        doc = label.text_document()
        cursor = QtGui.QTextCursor(doc)
        cursor.setPosition(min(offset, doc.characterCount() - 1))
        vertical = operation in (Move.Up, Move.Down)
        if vertical:
            if self._vertical_x is None:
                self._vertical_x = self._point_for_caret((index, cursor.position())).x()
            cursor.setVerticalMovementX(self._vertical_x - label.mapToGlobal(label.text_origin()).x())
        else:
            self._vertical_x = None
        if cursor.movePosition(operation):
            return index, cursor.position()
        if operation in (Move.NextCharacter, Move.NextWord, Move.Down) and index + 1 < len(self.labels):
            neighbour = index + 1, 0
        elif operation in (Move.PreviousCharacter, Move.PreviousWord, Move.Up) and index > 0:
            neighbour = index - 1, self.labels[index - 1].text_document().characterCount() - 1
        else:
            return index, cursor.position()
        if vertical:
            point = self._point_for_caret(neighbour)
            point.setX(self._vertical_x)
            return self._position_in_label(neighbour[0], point)
        return neighbour

    def _point_for_caret(self, position: TextPosition) -> QtCore.QPoint:
        index, offset = position
        label = self.labels[index]
        doc = label.text_document()
        offset = min(offset, doc.characterCount() - 1)
        block = doc.findBlock(offset)
        top = doc.documentLayout().blockBoundingRect(block).top()
        relative = offset - block.position()
        line = block.layout().lineForTextPosition(relative)
        origin = label.mapToGlobal(label.text_origin())
        if not line.isValid():
            return origin
        x, _ = line.cursorToX(relative)
        return origin + QtCore.QPoint(round(x), round(top + line.y() + line.height() / 2))

    def _show_caret(self) -> None:
        if self._scroll_area is not None and self._caret is not None:
            widget = self._scroll_area.widget()
            point = widget.mapFromGlobal(self._point_for_caret(self._caret))
            self._scroll_area.ensureVisible(point.x(), point.y(), 0, 12)

    def selected_text(self) -> str:
        """Return the selected excerpts in transcript order as plain text."""

        return self._plain_selection(self._selected_labels())

    def _selected_labels(self) -> list[ChatMessageLabel]:
        if self._selection is None:
            return []
        first, last = self._selection
        return self.labels[first[0]:last[0] + 1]

    @staticmethod
    def _plain_selection(labels: list[ChatMessageLabel]) -> str:
        text = "\n\n".join(label.selectedText() for label in labels)
        return text.replace("\u2029", "\n").replace("\u2028", "\n")

    @property
    def selecting(self) -> bool:
        """Return whether the user is currently dragging a selection."""

        return self._dragging

    def _text_position(self, global_position: QtCore.QPoint) -> TextPosition:
        for index, label in enumerate(self.labels):
            point = label.mapFromGlobal(global_position) - label.text_origin()
            if point.y() < 0:
                if index == 0:
                    return 0, 0
                return index - 1, self.labels[index - 1].text_document().characterCount() - 1
            if point.y() < label.contentsRect().height():
                return self._position_in_label(index, global_position)
        return len(self.labels) - 1, self.labels[-1].text_document().characterCount() - 1

    def _position_in_label(self, index: int, global_position: QtCore.QPoint) -> TextPosition:
        label = self.labels[index]
        point = label.mapFromGlobal(global_position) - label.text_origin()
        doc = label.text_document()
        position = doc.documentLayout().hitTest(QtCore.QPointF(point), QtCore.Qt.HitTestAccuracy.FuzzyHit)
        return index, max(0, min(position, doc.characterCount() - 1))

    def _set_caret(self, point: TextPosition, *, extend: bool = False) -> None:
        self._caret = point
        if not extend or self._anchor is None:
            self._anchor = point
        first, last = sorted((self._anchor, point))
        previous = self._selection
        self._selection = (first, last) if first != last else None
        if previous == self._selection:
            return
        start = min(previous[0][0], first[0]) if previous else first[0]
        end = max(previous[1][0], last[0]) if previous else last[0]
        for index in range(start, end + 1):
            self._apply_label_selection(index)

    def _apply_label_selection(self, index: int) -> None:
        label = self.labels[index]
        if self._selection is not None:
            (first_index, first_offset), (last_index, last_offset) = self._selection
            if first_index <= index <= last_index:
                last_char = label.text_document().characterCount() - 1
                start = min(first_offset, last_char) if index == first_index else 0
                end = min(last_offset, last_char) if index == last_index else last_char
                if end > start:
                    label.setSelection(start, end - start)
                    return
        if label.hasSelectedText():
            label.setSelection(0, 0)

    def _end_drag(self) -> None:
        self._pressed_at = None
        self._dragging = False
        self._scroll_timer.stop()

    def _clear_selection(self) -> None:
        self._end_drag()
        self._selection = None
        self._anchor = self._caret = None
        self._vertical_x = None
        for label in self.labels:
            if label.hasSelectedText():
                label.setSelection(0, 0)

    def _scroll_selection(self) -> None:
        scroll_area = self._scroll_area
        if scroll_area is None or not self._dragging:
            return
        viewport = scroll_area.viewport()
        edge = min(24, viewport.height() // 3)
        y = viewport.mapFromGlobal(self._drag_position).y()
        delta = min(0, y - edge) + max(0, y - (viewport.height() - edge))
        if delta:
            bar = scroll_area.verticalScrollBar()
            previous = bar.value()
            bar.setValue(previous + max(-32, min(32, delta)))
            if bar.value() != previous:
                self._set_caret(self._text_position(self._drag_position), extend=True)

    def _user_message_width(self) -> int:
        width = min(self.column_maximum_width, self.width() - 2 * self.column_margin)
        return max(1, width - min(150, width // 8))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        maximum_width = self._user_message_width()
        for label in self.labels:
            if label.property("chatRole") == "user":
                label.set_bubble_width_limit(maximum_width)
