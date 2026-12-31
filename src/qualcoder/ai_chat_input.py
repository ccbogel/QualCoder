# -*- coding: utf-8 -*-

"""
Auto-growing plain-text input for the AI chat.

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

import math

from PyQt6 import QtCore, QtWidgets


class ChatPromptEdit(QtWidgets.QPlainTextEdit):
    """Fit the wrapped prompt up to a height set by the chat window."""

    def __init__(self, parent: QtWidgets.QWidget):
        super().__init__(parent)
        self._height_limit = 0
        self._prompt_height = self._one_line_height()
        self._height_timer = QtCore.QTimer(self)
        self._height_timer.setSingleShot(True)
        self._height_timer.timeout.connect(self._fit_prompt)
        self.textChanged.connect(self._schedule_fit)
        self.viewport().installEventFilter(self)
        self._schedule_fit()

    def sizeHint(self) -> QtCore.QSize:
        hint = super().sizeHint()
        hint.setHeight(self._prompt_height)
        return hint

    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()
        hint.setHeight(self._one_line_height())
        return hint

    def _one_line_height(self) -> int:
        margins = 2 * (self.document().documentMargin() + self.frameWidth())
        return math.ceil(self.fontMetrics().lineSpacing() + margins + 1)

    def set_height_limit(self, height: int) -> None:
        """Set the editor's height budget in logical pixels."""
        if self._height_limit != height:
            self._height_limit = height
            self._schedule_fit()

    def _schedule_fit(self) -> None:
        self._height_timer.start(0)

    def eventFilter(self, source, event):
        if source is self.viewport() and event.type() == QtCore.QEvent.Type.Resize:
            if event.oldSize().width() != event.size().width():
                self._schedule_fit()
        return super().eventFilter(source, event)

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QtCore.QEvent.Type.FontChange and hasattr(self, "_height_timer"):
            self._schedule_fit()

    def _fit_prompt(self) -> None:
        document = self.document()
        frame_height = 2 * self.frameWidth()
        minimum_height = self._one_line_height()
        height_limit = max(minimum_height, self._height_limit)
        # Block heights include wrapped lines and the final document margin.
        height = document.documentMargin() + frame_height + 1
        block = document.begin()
        while block.isValid() and height < height_limit:
            height += self.blockBoundingRect(block).height()
            block = block.next()
        scroll_policy = (
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
            if block.isValid() or height > height_limit
            else QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        if self.verticalScrollBarPolicy() != scroll_policy:
            self.setVerticalScrollBarPolicy(scroll_policy)
        height = max(minimum_height, min(math.ceil(height), height_limit))
        if self._prompt_height != height:
            self._prompt_height = height
            self.updateGeometry()
