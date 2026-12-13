"""Native Qt widgets for the AI chat transcript."""

import math

from PyQt6 import QtCore, QtGui, QtWidgets


class ChatMessageLabel(QtWidgets.QLabel):
    """A rich-text label that can wrap within a narrow chat column."""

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
    column_maximum_width = 860
    column_margin = 12

    def __init__(self, parent: QtWidgets.QWidget):
        super().__init__(parent)
        self.message_layout = QtWidgets.QVBoxLayout(self)
        self.message_layout.setContentsMargins(0, 0, 0, 0)
        self.message_layout.setSpacing(14)
        self.message_layout.addStretch()
        self.labels: list[ChatMessageLabel] = []
        self._chat_id: int | None = None

    def set_messages(self, chat_id: int | None, messages: list[tuple[str, str]]) -> None:
        """Display ordered (role, HTML) messages, reusing labels in the same chat.

        Args:
            chat_id: Database ID of the chat, or None for the empty view.
            messages: Visible messages and other transcript entries in display order.
        """
        if chat_id != self._chat_id:
            self._remove_rows(0)
            self._chat_id = chat_id
        self._remove_rows(len(messages))
        for index, (role, html_string) in enumerate(messages):
            if index < len(self.labels) and self.labels[index].property("chatRole") != role:
                self._remove_rows(index)
            if index == len(self.labels):
                self._add_message(role)
            label = self.labels[index]
            if label.text() != html_string:
                label.setText(html_string)

    def html_content(self) -> str:
        """Return the combined rich text for chat export."""
        return "".join(label.text() for label in self.labels)

    def _remove_rows(self, first: int) -> None:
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
        centered_layout = QtWidgets.QHBoxLayout()
        centered_layout.setContentsMargins(self.column_margin, 0, self.column_margin, 0)
        centered_layout.setSpacing(0)
        centered_layout.addStretch()
        centered_layout.addWidget(column, 1)
        centered_layout.addStretch()
        if role == "header":
            header_layout = QtWidgets.QVBoxLayout(row)
            header_layout.setContentsMargins(0, 0, 0, 0)
            header_layout.setSpacing(16)
            header_layout.addLayout(centered_layout)
            line = QtWidgets.QFrame(row)
            line.setObjectName("chatHeaderDivider")
            line.setFixedHeight(1)
            header_layout.addWidget(line)
        else:
            row.setLayout(centered_layout)

        row_layout = QtWidgets.QHBoxLayout(column)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(0)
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
        label.linkActivated.connect(self.link_activated)
        label.linkHovered.connect(self.link_hovered)
        if role == "user":
            row_layout.setContentsMargins(0, 10, 0, 10)
            row_layout.addStretch()
            label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Maximum, QtWidgets.QSizePolicy.Policy.Preferred)
            label.set_bubble_width_limit(self._user_message_width())
        row_layout.addWidget(label)
        self.message_layout.insertWidget(len(self.labels), row)
        self.labels.append(label)

    def _user_message_width(self) -> int:
        width = min(self.column_maximum_width, self.width() - 2 * self.column_margin)
        return max(1, width - min(150, width // 8))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        maximum_width = self._user_message_width()
        for label in self.labels:
            if label.property("chatRole") == "user":
                label.set_bubble_width_limit(maximum_width)
