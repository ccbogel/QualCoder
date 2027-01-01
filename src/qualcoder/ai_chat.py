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

from dataclasses import dataclass
from datetime import datetime
import html as html_lib
import json
import logging
import math
import os
import platform
import re
import sqlite3
import threading
import time
import traceback
import unicodedata
from typing import List, Dict, Any, Optional, Tuple
from urllib.parse import urlencode, quote, unquote, urlparse, parse_qs, urlunparse
import webbrowser

from langchain_core.documents.base import Document
from langchain_core.messages.ai import AIMessage
from langchain_core.messages.human import HumanMessage
from langchain_core.messages.system import SystemMessage
from markdown_it import MarkdownIt
from PyQt6 import QtWidgets, QtCore, QtGui
from PyQt6.QtCore import Qt, QEvent, pyqtSignal
from PyQt6.QtGui import QCursor, QGuiApplication, QAction, QPalette, QShortcut, QKeySequence, QStandardItemModel, QStandardItem
from PyQt6.QtWidgets import QTextEdit
import qtawesome as qta

from .ai_agent_prompts import (
    AiAgentPromptsCatalog,
    AgentPromptRecord,
    prompt_name_and_scope,
    prompt_name_key,
)
from .ai_chat_transcript import AgentWork, ChatTranscript
from .ai_llm import (
    AICancelled,
    ai_quote_search,
    extract_ai_memo,
    is_ai_profile_configured,
    llm_content_to_text,
    strip_think_blocks,
)
from .ai_mcp_schema import (
    MCP_CONTROL_FORMAT_INSTRUCTIONS,
    MCP_CONTROL_SCHEMA_NAMES,
    mcp_call_json_schema,
    mcp_control_json_schema,
    parse_mcp_control_response,
)
from .ai_runtime import (
    ensure_ai_ready,
    runtime_status_bar_text,
)
from .ai_search_dialog import DialogAiSearch
from .ai_ui import (
    ai_chat_signal_emitter,
    code_analysis_icon,
    general_chat_icon,
    text_analysis_icon,
    topic_exploration_icon,
)
from .confirm_delete import DialogConfirmDelete
from .error_dlg import qt_exception_hook
from .GUI.ui_ai_chat import Ui_Dialog_ai_chat
from .GUI.ui_ai_chat_search import Ui_Dialog_ai_chat_search
from .helpers import Message, select_file_to_save
from .html_parser import html_to_text
from .information import ai_agent_tab_info, render_tab_info_markdown
from .ribbon_bar import RibbonBar, card_colours
from .themes import AI_RESPONSE_COLORS, blend_colors, palette_is_dark

path = os.path.abspath(os.path.dirname(__file__))
logger = logging.getLogger(__name__)


def N_(message: str) -> str:
    """Mark a string for gettext extraction, deferring translation until display."""
    return message


UNKNOWN_REFERENCE_LABEL = N_("(unknown reference)")
# Mark generated references so display translation cannot alter quoted text.
UNKNOWN_REFERENCE = f'<span class="qc-unknown-reference">{UNKNOWN_REFERENCE_LABEL}</span>'

topic_analysis_max_chunks = 30
code_analysis_max_segments_total = 200
code_analysis_min_segment_coverage = 0.30
AI_CONTEXT_COMPACTION_TRIGGER_RATIO = 0.80
AI_CONTEXT_COMPACTION_TARGET_RATIO = 0.50
AI_CONTEXT_COMPACTION_PROTECTED_TURNS = 6
AI_CONTEXT_ESTIMATE_CHARS_PER_TOKEN = 3.2
AI_CONTEXT_ESTIMATE_MESSAGE_OVERHEAD_TOKENS = 10
AI_CONTEXT_ESTIMATE_SAFETY_RATIO = 1.12
AI_AGENT_MAX_CALLS_PER_ROUND = 12
AI_AGENT_MAX_REFLECTION_ROUNDS = 8
AI_AGENT_MAX_QUEUED_CALLS = 100

MARKDOWN_RENDERER = MarkdownIt(
    "commonmark",
    options_update={
        "breaks": True,
        "html": True,
        "typographer": True,
    },
).enable(["table", "strikethrough"])
PROMPT_SLASH_REF_PATTERN = re.compile(r"(?:(?<=^)|(?<=[\s`(\[{]))/(?!/)[^\s`<>\[\]{}\"']+")


def render_markdown_to_html(text: str) -> str:
    """Render Markdown for the chat's rich-text labels."""

    source_text = str(text if text is not None else "")

    rendered_html = MARKDOWN_RENDERER.render(source_text).strip()
    if rendered_html == "":
        rendered_html = "<p></p>"

    rendered_html = re.sub(
        r"<code([^>]*)>",
        r"""<code\1 style="font-family: Consolas, 'Courier New', monospace;">""",
        rendered_html,
    )
    for old, new in (
            ("<p>", '<p style="margin: 0 0 8px 0;">'),
            ("<h1>", '<h1 style="margin: 10px 0 8px 0; font-weight: normal; font-size: 1.6em;">'),
            ("<h2>", '<h2 style="margin: 8px 0 8px 0; font-weight: normal; font-size: 1.45em;">'),
            ("<h3>", '<h3 style="margin: 8px 0 8px 0; font-weight: normal; font-size: 1.3em;">'),
            ("<h4>", '<h4 style="margin: 8px 0 8px 0; font-weight: normal; font-size: 1.15em;">'),
            ("<h5>", '<h5 style="margin: 8px 0 8px 0; font-weight: normal; font-size: 1.05em;">'),
            ("<h6>", '<h6 style="margin: 8px 0 8px 0; font-weight: normal; font-size: 1em;">'),
            ("<ul>", '<ul style="margin: 0 0 8px 0;">'),
            ("<ol>", '<ol style="margin: 0 0 8px 0;">'),
            ("<blockquote>", '<blockquote style="margin: 0 0 8px 12px; padding-left: 8px; border-left: 3px solid #999999;">'),
            ("<pre>", '<pre style="margin: 0 0 8px 0; padding: 8px; border: 1px solid #999999; white-space: pre-wrap;">'),
            ("<table>", '<table cellspacing="0" cellpadding="6" style="margin: 0 0 8px 0; border-collapse: collapse;">'),
            ("<th>", '<th style="border: 1px solid #999999; text-align: left;">'),
            ("<td>", '<td style="border: 1px solid #999999;">'),
    ):
        rendered_html = rendered_html.replace(old, new)

    return f'<div style="margin-top: 4px;">{rendered_html}</div>'

class TreePopupComboBox(QtWidgets.QWidget):
    """Combo-like selector that uses a dedicated popup QTreeView instead of QComboBox internals."""

    currentIndexChanged = pyqtSignal(int)
    currentModelIndexChanged = pyqtSignal(QtCore.QModelIndex)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None, *, placeholder_text: str = ""):
        super().__init__(parent)
        self._placeholder_text = placeholder_text
        self._model = None
        self._model_column = 0
        self._current_index = -1
        self._minimum_contents_length = 0
        self._size_adjust_policy = None
        self._popup = QtWidgets.QFrame(None, Qt.WindowType.Popup)
        self._popup.setFrameShape(QtWidgets.QFrame.Shape.Box)
        self._popup.setLineWidth(1)
        popup_layout = QtWidgets.QVBoxLayout(self._popup)
        popup_layout.setContentsMargins(0, 0, 0, 0)
        popup_layout.setSpacing(0)
        self._view = QtWidgets.QTreeView(self._popup)
        self._configure_view(self._view)
        popup_layout.addWidget(self._view)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hierarchy_indent = 18

    def _configure_view(self, view: QtWidgets.QTreeView) -> None:
        """Apply the standard popup tree settings and wire activation handlers."""

        try:
            view.clicked.disconnect(self._handle_view_clicked)
        except Exception:
            pass
        try:
            view.activated.disconnect(self._handle_view_activated)
        except Exception:
            pass
        view.setUniformRowHeights(True)
        view.setHeaderHidden(True)
        view.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        view.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        view.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        view.clicked.connect(self._handle_view_clicked)
        view.activated.connect(self._handle_view_activated)
        self._update_view_hierarchy_mode()

    def setModel(self, model) -> None:
        """Assign the shared item model."""

        if self._model is model:
            return
        if self._model is not None:
            for signal_name in ("dataChanged", "layoutChanged", "modelReset", "rowsInserted", "rowsRemoved"):
                try:
                    getattr(self._model, signal_name).disconnect(self._model_changed)
                except Exception:
                    pass
        self._model = model
        self._view.setModel(model)
        if self._model is not None:
            for signal_name in ("dataChanged", "layoutChanged", "modelReset", "rowsInserted", "rowsRemoved"):
                try:
                    getattr(self._model, signal_name).connect(self._model_changed)
                except Exception:
                    pass
        self._update_view_hierarchy_mode()
        self._sync_current_index_to_model()
        self.update()

    def model(self):
        return self._model

    def setModelColumn(self, column: int) -> None:
        self._model_column = max(0, int(column))
        self._sync_current_index_to_model()
        self.update()

    def modelColumn(self) -> int:
        return self._model_column

    def setMinimumContentsLength(self, length: int) -> None:
        self._minimum_contents_length = max(0, int(length))
        self.updateGeometry()

    def minimumContentsLength(self) -> int:
        return self._minimum_contents_length

    def setSizeAdjustPolicy(self, policy) -> None:
        self._size_adjust_policy = policy
        self.updateGeometry()

    def sizeAdjustPolicy(self):
        return self._size_adjust_policy

    def view(self) -> QtWidgets.QTreeView:
        return self._view

    def setView(self, view: QtWidgets.QTreeView) -> None:
        """Replace the popup tree view while preserving the popup container."""

        if view is self._view:
            return
        old_view = self._view
        if old_view is not None:
            old_view.hide()
            old_view.setParent(None)
        self._view = view
        self._view.setParent(self._popup)
        self._configure_view(self._view)
        self._popup.layout().addWidget(self._view)
        if self._model is not None:
            self._view.setModel(self._model)
        self._update_view_hierarchy_mode()
        self._sync_current_index_to_model()

    def currentIndex(self) -> int:
        return self._current_index

    def currentModelIndex(self) -> QtCore.QModelIndex:
        return self._model_index_from_row(self._current_index)

    def setCurrentIndex(self, index: int) -> None:
        try:
            new_index = int(index)
        except (TypeError, ValueError):
            new_index = -1
        row_count = self._root_row_count()
        if row_count <= 0 or new_index < 0 or new_index >= row_count:
            new_index = -1
        previous = self._current_index
        self._current_index = new_index
        self._sync_current_index_to_model()
        self.update()
        if previous != self._current_index:
            model_index = self.currentModelIndex()
            self.currentIndexChanged.emit(self._current_index)
            self.currentModelIndexChanged.emit(model_index)

    def showPopup(self) -> None:
        if self._model is None or self._root_row_count() <= 0:
            return
        self._prepare_popup_geometry()
        self._view.show()
        current_index = self.currentModelIndex()
        if current_index.isValid():
            self._view.setCurrentIndex(current_index)
            self._view.scrollTo(current_index, QtWidgets.QAbstractItemView.ScrollHint.PositionAtCenter)
        self._popup.show()
        self._popup.raise_()
        self._view.setFocus(Qt.FocusReason.PopupFocusReason)

    def hidePopup(self) -> None:
        self._popup.hide()

    def _root_row_count(self) -> int:
        if self._model is None:
            return 0
        try:
            return max(0, int(self._model.rowCount(QtCore.QModelIndex())))
        except Exception:
            return 0

    def _model_index_from_row(self, row: int) -> QtCore.QModelIndex:
        if self._model is None or row is None or row < 0:
            return QtCore.QModelIndex()
        try:
            return self._model.index(int(row), self._model_column, QtCore.QModelIndex())
        except Exception:
            return QtCore.QModelIndex()

    def _sync_current_index_to_model(self) -> None:
        current_index = self._model_index_from_row(self._current_index)
        if current_index.isValid():
            self._view.setCurrentIndex(current_index)
        else:
            self._view.setCurrentIndex(QtCore.QModelIndex())
            self._view.clearSelection()

    def _model_changed(self, *args) -> None:
        self._update_view_hierarchy_mode()
        if self._current_index >= self._root_row_count():
            self._current_index = -1
            self._sync_current_index_to_model()
        self.update()

    def _popup_width_hint(self) -> int:
        frame_width = self._popup.frameWidth() * 2 + 2
        return max(self.width(), 120) + frame_width

    def _popup_height_hint(self) -> int:
        row_count = self._root_row_count()
        visible_rows = min(max(1, row_count), 12)
        row_height = self._view.sizeHintForRow(0)
        if row_height <= 0:
            row_height = self.fontMetrics().height() + 8
        frame_width = self._popup.frameWidth() * 2 + 2
        return visible_rows * row_height + frame_width

    def _prepare_popup_geometry(self) -> None:
        anchor = self.mapToGlobal(QtCore.QPoint(0, self.height()))
        screen = QGuiApplication.screenAt(anchor) or self.screen() or QGuiApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else QtCore.QRect(anchor.x(), anchor.y(), 1000, 800)
        width = min(self._popup_width_hint(), available.width())
        height = min(self._popup_height_hint(), max(120, available.height()))
        x_pos = max(available.left(), min(anchor.x(), available.right() - width + 1))
        y_pos = anchor.y()
        if y_pos + height > available.bottom() + 1:
            y_pos = self.mapToGlobal(QtCore.QPoint(0, 0)).y() - height
        if y_pos < available.top():
            y_pos = available.top()
        self._popup.setGeometry(x_pos, y_pos, width, height)

    def _has_hierarchical_rows(self) -> bool:
        """Return True when the current model contains expandable top-level items."""

        if self._model is None:
            return False
        root = QtCore.QModelIndex()
        try:
            row_count = int(self._model.rowCount(root))
        except Exception:
            return False
        for row in range(row_count):
            index = self._model.index(row, self._model_column, root)
            if index.isValid() and self._model.hasChildren(index):
                return True
        return False

    def _update_view_hierarchy_mode(self) -> None:
        """Switch between flat list mode and expandable tree mode based on the model."""

        if not hasattr(self, "_view") or self._view is None:
            return
        has_hierarchy = self._has_hierarchical_rows()
        self._view.setRootIsDecorated(has_hierarchy)
        self._view.setItemsExpandable(has_hierarchy)
        self._view.setExpandsOnDoubleClick(has_hierarchy)
        self._view.setIndentation(self._hierarchy_indent if has_hierarchy else 0)

    def _activate_index(self, index: QtCore.QModelIndex) -> None:
        if not index.isValid():
            return
        if self._model is not None and self._model.hasChildren(index):
            self._view.setExpanded(index, not self._view.isExpanded(index))
            return
        root_index = index.sibling(index.row(), self._model_column)
        self.hidePopup()
        self.setCurrentIndex(root_index.row())

    def _handle_view_clicked(self, index: QtCore.QModelIndex) -> None:
        self._activate_index(index)

    def _handle_view_activated(self, index: QtCore.QModelIndex) -> None:
        self._activate_index(index)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._popup.isVisible():
                self.hidePopup()
            else:
                self.showPopup()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Down, Qt.Key.Key_F4):
            self.showPopup()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self._popup.isVisible():
            self.hidePopup()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event: QtGui.QFocusEvent) -> None:
        super().focusOutEvent(event)
        self.update()

    def sizeHint(self) -> QtCore.QSize:
        option = QtWidgets.QStyleOptionComboBox()
        option.initFrom(self)
        option.editable = False
        text_length = max(8, self._minimum_contents_length, len(self._current_text()))
        text = "M" * text_length
        contents = QtCore.QSize(self.fontMetrics().horizontalAdvance(text) + 28, self.fontMetrics().height() + 10)
        return self.style().sizeFromContents(QtWidgets.QStyle.ContentsType.CT_ComboBox, option, contents, self)

    def minimumSizeHint(self) -> QtCore.QSize:
        return self.sizeHint()

    def _current_text(self) -> str:
        current_index = self.currentModelIndex()
        if not current_index.isValid():
            return ""
        return str(current_index.data(Qt.ItemDataRole.DisplayRole) or "")

    def _current_icon(self) -> QtGui.QIcon:
        current_index = self.currentModelIndex()
        if not current_index.isValid():
            return QtGui.QIcon()
        data = current_index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(data, QtGui.QIcon):
            return data
        return QtGui.QIcon()

    def paintEvent(self, event) -> None:
        painter = QtWidgets.QStylePainter(self)
        option = QtWidgets.QStyleOptionComboBox()
        option.initFrom(self)
        option.editable = False
        option.frame = True
        option.currentText = self._placeholder_text if self.currentIndex() < 0 else self._current_text()
        option.currentIcon = self._current_icon()
        option.iconSize = QtCore.QSize(16, 16)
        if self.hasFocus():
            option.state |= QtWidgets.QStyle.StateFlag.State_HasFocus
        if self._popup.isVisible():
            option.state |= QtWidgets.QStyle.StateFlag.State_On
        painter.drawComplexControl(QtWidgets.QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QtWidgets.QStyle.ControlElement.CE_ComboBoxLabel, option)


class PromptCompletionListWidget(QtWidgets.QListWidget):
    """Popup list for inline `/prompt` completion in the AI chat input."""

    popupHidden = pyqtSignal()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.popupHidden.emit()


class PromptSlashReferenceHighlighter(QtGui.QSyntaxHighlighter):
    """Highlight `/prompt` references in the AI chat input."""

    def __init__(self, document, records_provider, enabled_provider, style_provider):
        super().__init__(document)
        self.records_provider = records_provider
        self.enabled_provider = enabled_provider
        self.style_provider = style_provider

    def highlightBlock(self, text: str) -> None:
        try:
            if not self.enabled_provider():
                return
            prompt_names = {
                prompt_name_key(str(prompt.name if prompt.name is not None else '').strip('/'))
                for prompt in self.records_provider()
            }
            prompt_names.discard('')
            styles = self.style_provider()
        except Exception:
            return

        for match in PROMPT_SLASH_REF_PATTERN.finditer(text):
            token = match.group(0).strip()
            prompt_name = prompt_name_key(token[1:].rstrip('/.,;:!?'))
            if prompt_name not in prompt_names:
                continue
            fmt = QtGui.QTextCharFormat()
            valid_style = styles.get("valid", {})
            fmt.setBackground(QtGui.QBrush(valid_style.get("background", QtGui.QColor())))
            self.setFormat(match.start(), match.end() - match.start(), fmt)


@dataclass(frozen=True)
class ChatSearchMatch:
    chat_id: int
    message_id: int | None
    text: str
    start: int
    end: int

    def excerpt(self) -> tuple[str, str, str]:
        """Return the text before, inside, and after the highlighted match."""
        start = max(0, self.start - 32)
        end = min(len(self.text), self.end + 65)
        before = re.sub(r"\s+", " ", self.text[start:self.start])
        after = re.sub(r"\s+", " ", self.text[self.end:end])
        if start > 0:
            before = "…" + before
        if self.message_id is None:
            before = _("Chat title") + " · " + before
        if end < len(self.text):
            after += "…"
        return before, re.sub(r"\s+", " ", self.text[self.start:self.end]), after


class ChatSearchExcerptDelegate(QtWidgets.QStyledItemDelegate):
    """Draw the matched span in bold using the result row's palette."""

    def paint(self, painter, option, index) -> None:
        item_option = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(item_option, index)
        widget = item_option.widget
        style = widget.style()
        text_rect = style.subElementRect(QtWidgets.QStyle.SubElement.SE_ItemViewItemText, item_option, widget)
        layout = QtGui.QTextLayout(item_option.text, item_option.font)
        text_option = QtGui.QTextOption()
        text_option.setWrapMode(QtGui.QTextOption.WrapMode.NoWrap)
        layout.setTextOption(text_option)
        start, length = index.data(Qt.ItemDataRole.UserRole)
        match_format = QtGui.QTextLayout.FormatRange()
        match_format.start = start
        match_format.length = length
        char_format = QtGui.QTextCharFormat()
        char_format.setFontWeight(QtGui.QFont.Weight.Bold)
        match_format.format = char_format
        layout.setFormats([match_format])
        layout.beginLayout()
        line = layout.createLine()
        line.setLineWidth(max(1, text_rect.width()))
        layout.endLayout()
        item_option.text = ""
        style.drawControl(QtWidgets.QStyle.ControlElement.CE_ItemViewItem, item_option, painter, widget)
        color_role = (QPalette.ColorRole.HighlightedText if item_option.state & QtWidgets.QStyle.StateFlag.State_Selected
                      else QPalette.ColorRole.Text)
        painter.save()
        painter.setClipRect(text_rect, Qt.ClipOperation.IntersectClip)
        painter.setPen(item_option.palette.color(color_role))
        layout.draw(painter, QtCore.QPointF(
            text_rect.left() + 3, text_rect.top() + (text_rect.height() - line.height()) / 2
        ))
        painter.restore()


class DialogAIChat(QtWidgets.QDialog):
    """ AI chat window
    """    
    app = None
    parent_textEdit = None
    chat_history_conn = None
    current_chat_idx = -1
    current_streaming_chat_idx = -1
    chat_msg_list = [] 
    is_updating_chat_window = False
    ai_semantic_search_chunks = []
    # filenames = []

    def _analysis_prompt_display_name_and_scope(self, prompt: AgentPromptRecord, analysis_type: str) -> str:
        """Return the prompt label shown in analysis chat summaries."""

        prompt_label = prompt_name_and_scope(prompt)
        prefixes = {
            "code_analysis": "code-analysis/",
            "topic_exploration": "topic-exploration/",
            "text_analysis": "text-analysis/",
        }
        prefix = prefixes.get(analysis_type, "")
        if prefix != "" and prompt_label.startswith(prefix):
            prompt_label = prompt_label[len(prefix):]
        if not prompt_label.startswith('/'):
            prompt_label = '/' + prompt_label
        return prompt_label

    def __init__(self, app, parent_text_edit: QTextEdit, main_window: QtWidgets.QMainWindow):

        self.app = app
        self.parent_textEdit = parent_text_edit
        self.main_window = main_window
        # Set up the user interface from Designer.
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_ai_chat()
        self.ui.setupUi(self)
        self._setup_chat_splitter()
        self.transcript = ChatTranscript(
            self.ui.scrollArea_ai_output_contents, scroll_area=self.ui.scrollArea_ai_output
        )
        self.ui.chat_output_layout.addWidget(self.transcript)
        self.ui.widget_chat_composer.setMaximumWidth(self.transcript.column_maximum_width)
        composer_layout = self.ui.chat_composer_layout
        margin = self.transcript.column_margin
        composer_layout.setContentsMargins(margin, 8, margin, 0)
        composer_layout.insertStretch(0)
        composer_layout.setStretch(1, 1)
        composer_layout.addStretch()
        self._ai_link_tooltip = None
        self._new_chat_popup_menu = None
        self._transcript_message_rows: dict[int, int] = {}
        self.setup_chat_selector_widget()
        self._setup_question_menus()
        self.ui.comboBox_ai_permissions.currentIndexChanged.connect(self.ai_permissions_changed)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        self.ui.plainTextEdit_question.installEventFilter(self)
        self.ui.plainTextEdit_question.viewport().installEventFilter(self)
        self.ui.widget_chat.installEventFilter(self)
        self.ui.widget_chat_composer.installEventFilter(self)
        output_viewport = self.ui.scrollArea_ai_output.viewport()
        output_viewport.setObjectName("chat_output_viewport")
        output_viewport.installEventFilter(self)
        for surface in (output_viewport, self.ui.scrollArea_ai_output_contents):
            surface.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.ui.pushButton_question.pressed.connect(self.button_question_clicked)
        self.ui.progressBar_ai.setMaximum(100)
        self.ui.plainTextEdit_question.setPlaceholderText(_('<your question>'))
        self.chat_list_model = QStandardItemModel(self)
        self.ui.listView_chats.setModel(self.chat_list_model)
        self.ui.listView_chats.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.ui.listView_chats.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.shortcut_delete_chat = QShortcut(QKeySequence("Delete"), self.ui.listView_chats)
        self.shortcut_delete_chat.setContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        self.shortcut_delete_chat.activated.connect(self.delete_chat)
        self.shortcut_select_all_chats = QShortcut(QKeySequence("Ctrl+A"), self.ui.listView_chats)
        self.shortcut_select_all_chats.setContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        self.shortcut_select_all_chats.activated.connect(self.select_all_chats)
        # Enable editing of items on double click and when pressing F2
        self.ui.listView_chats.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked |
            QtWidgets.QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.ui.listView_chats.selectionModel().selectionChanged.connect(self.chat_list_selection_changed)
        self.chat_list_model.itemChanged.connect(self.chat_list_item_changed)
        self.ui.listView_chats.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.listView_chats.customContextMenuRequested.connect(self.open_context_menu)
        self.ui.comboBox_ai_chats.setModel(self.chat_list_model)
        self.ui.comboBox_ai_chats.setModelColumn(0)
        self.ui.comboBox_ai_chats.setMinimumContentsLength(1)
        self.ui.comboBox_ai_chats.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo_size_policy = self.ui.comboBox_ai_chats.sizePolicy()
        combo_size_policy.setHorizontalPolicy(QtWidgets.QSizePolicy.Policy.Ignored)
        self.ui.comboBox_ai_chats.setSizePolicy(combo_size_policy)
        self.ui.comboBox_ai_chats.setMinimumWidth(0)
        self.ui.comboBox_ai_chats.view().setRootIsDecorated(True)
        self.ui.comboBox_ai_chats.view().setHeaderHidden(True)
        self.ui.comboBox_ai_chats.currentIndexChanged.connect(self.combo_chat_selection_changed)
        self.ui.toolButton_close_sidebar.pressed.connect(self.close_sidebar_view)
        self.ui.toolButton_new_analysis.clicked.connect(self.button_new_clicked)
        self.ui.toolButton_edit_title.pressed.connect(self.edit_title)
        self.ui.toolButton_sidebar_undo.clicked.connect(self._undo_ai_changes_shortcut)
        self.transcript.link_hovered.connect(self.on_linkHovered)
        self.transcript.link_activated.connect(self.on_linkActivated)
        self.transcript.work_toggled.connect(self._pause_ai_output_follow)
        self.shortcut_undo_ai_changes = QShortcut(QKeySequence("Ctrl+Shift+U"), self)
        self.shortcut_undo_ai_changes.activated.connect(self._undo_ai_changes_shortcut)
        ai_chat_signal_emitter.newTextChatSignal.connect(self.new_text_chat)
        self.agent_prompts_catalog = AiAgentPromptsCatalog(self.app)
        self.ai_mcp_server = self.app.ai_mcp_server
        self.ai_prompt = None
        self._multi_chat_selection_active = False
        self._rendered_stream_preview = ''
        self._setup_prompt_completion()
        ai_chat_signal_emitter.promptLibraryChanged.connect(self._on_prompt_library_changed)
        self.init_styles()
        self._setup_ribbon()
        self.ai_busy_timer = QtCore.QTimer(self)
        self.ai_busy_timer.timeout.connect(self.update_ai_busy)
        self.ai_busy_timer.start(100)
        self.current_streaming_run_id = ''
        self.ai_stream_render_pending = False
        self.ai_stream_render_timer = QtCore.QTimer(self)
        self.ai_stream_render_timer.setSingleShot(True)
        self.ai_stream_render_timer.timeout.connect(self._flush_stream_render)
        self.curr_codings = None
        self.ai_search_code_name = None
        self.ai_search_code_memo = None
        self.chat_list = []
        self._is_updating_chat_title_item = False
        self.ai_search_file_ids = []
        self.ai_search_code_ids = []
        self.ai_text_doc_id = None
        self.ai_text_doc_name = ''
        self.ai_text_text = ''
        self.ai_text_start_pos = -1
        self._chat_ai_profile_snapshots: Dict[int, str] = {}
        self.ai_output_autoscroll = True
        self._chat_window_refresh_pending = False
        self._chat_window_refresh_timer = QtCore.QTimer(self)
        self._chat_window_refresh_timer.setSingleShot(True)
        self._chat_window_refresh_timer.timeout.connect(self._flush_chat_window_refresh)
        self.setMinimumWidth(0)
        self.ui.widget_chat.setMinimumWidth(0)
        self.ui.scrollArea_ai_output.setMinimumWidth(0)
        output_scrollbar = self.ui.scrollArea_ai_output.verticalScrollBar()
        output_scrollbar.valueChanged.connect(self.on_ai_output_scroll)
        output_scrollbar.rangeChanged.connect(self._follow_ai_output_bottom)
        self.ui.scrollArea_ai_output.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.set_sidebar_mode(False)
        QtCore.QTimer.singleShot(0, self._hide_transient_chat_overlays)
        project_events = getattr(self.app, "project_events", None)
        project_data_changed = getattr(project_events, "project_data_changed", None)
        if project_data_changed is not None and hasattr(project_data_changed, "connect"):
            project_data_changed.connect(self._on_project_data_changed)
        self._update_undo_button_state()

    def _setup_ribbon(self) -> None:
        """Connect the tab ribbon to the existing chat actions."""
        ui = self.ui
        new_buttons = (ui.toolButton_new_chat, ui.toolButton_new_topic, ui.toolButton_new_text, ui.toolButton_new_code)
        for button, (target, label, tooltip) in zip(new_buttons, self._new_chat_menu_target_specs()):
            button.setIcon(self._new_chat_menu_icon(target, highlighted=False))
            button.setToolTip(tooltip)
            if button is not ui.toolButton_new_chat:
                button.setText(label)
            button.clicked.connect(lambda checked=False, target_id=target: self._trigger_new_chat_menu_target(target_id))

        ui.toolButton_rename_chat.setText(_('Edit Title'))
        ui.toolButton_export_chat.setText(_('Export Chat'))
        ui.toolButton_delete_chat.setText(_('Delete Chat'))
        ui.toolButton_sidebar_view.setToolTip(_('Move AI Agent to sidebar view'))
        for button, icon_name, callback in (
            (ui.toolButton_search_chats, 'mdi6.magnify', self.search_chat),
            (ui.toolButton_rename_chat, 'mdi6.pencil-outline', self.edit_title),
            (ui.toolButton_export_chat, 'mdi6.export', self.export_chat),
            (ui.toolButton_delete_chat, 'mdi6.delete-outline', self.delete_chat),
            (ui.toolButton_undo_changes, 'mdi6.undo', self._undo_ai_changes_shortcut),
            (ui.toolButton_prompt_library, 'mdi6.book-open-variant', lambda: self.main_window.ai_prompts()),
            (ui.toolButton_sidebar_view, 'mdi6.dock-right', lambda: self.main_window.open_ai_chat_sidebar_from_tab_button()),
        ):
            button.setIcon(qta.icon(icon_name))
            button.clicked.connect(callback)
        ui.checkBox_show_chat_list.clicked.connect(self._set_chat_list_visible)
        self.ribbon = RibbonBar(ui.groupBox_ai_ribbon)

    def _setup_prompt_completion(self) -> None:
        """Create the prompt completion popup and initialize transient state."""

        self._prompt_completion_popup = PromptCompletionListWidget(self)
        self._prompt_completion_popup.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.SubWindow
        )
        self._prompt_completion_popup.setAttribute(
            Qt.WidgetAttribute.WA_ShowWithoutActivating,
            True,
        )
        self._prompt_completion_popup.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._prompt_completion_popup.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        self._prompt_completion_popup.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self._prompt_completion_popup.setMouseTracking(True)
        self._prompt_completion_popup.viewport().setMouseTracking(True)
        self._prompt_completion_popup.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._prompt_completion_records: List[AgentPromptRecord] = []
        self._prompt_inline_completion: Optional[Dict[str, Any]] = None
        self._prompt_completion_guard = False
        self._prompt_completion_accepting = False
        self._prompt_completion_temporarily_disabled = False
        self._prompt_reference_styles: Dict[str, Dict[str, Any]] = {}
        self._prompt_reference_highlighter = PromptSlashReferenceHighlighter(
            self.ui.plainTextEdit_question.document(),
            lambda: self._prompt_completion_records,
            self._prompt_completion_enabled,
            lambda: self._prompt_reference_styles,
        )
        self._prompt_completion_popup.currentItemChanged.connect(
            self._prompt_completion_current_item_changed
        )
        self._prompt_completion_popup.itemClicked.connect(
            self._prompt_completion_item_clicked
        )
        self._prompt_completion_popup.itemEntered.connect(
            self._prompt_completion_item_entered
        )
        self._prompt_completion_popup.popupHidden.connect(
            self._prompt_completion_popup_hidden
        )
        self._prompt_completion_popup.hide()
        self.ui.plainTextEdit_question.textChanged.connect(self._sync_prompt_completion)
        self.ui.plainTextEdit_question.cursorPositionChanged.connect(self._sync_prompt_completion)
        self._refresh_prompt_completion_records()

    def _suspend_prompt_completion_temporarily(self) -> None:
        """Pause completion refreshes briefly so editor navigation can finish."""

        if self._prompt_completion_temporarily_disabled:
            return
        self._prompt_completion_temporarily_disabled = True
        QtCore.QTimer.singleShot(0, self._resume_prompt_completion)

    def _resume_prompt_completion(self) -> None:
        """Re-enable completion refreshes after a temporary navigation pause."""

        self._prompt_completion_temporarily_disabled = False

    def _refresh_prompt_completion_records(self) -> None:
        """Reload user-callable prompt names for the completion popup."""

        self._prompt_completion_records = [
            prompt for prompt in self.agent_prompts_catalog.list_prompts(include_internal=False)
            if self.agent_prompts_catalog.prompt_type_from_name(prompt.name) != "search"
        ]
        if hasattr(self, "_prompt_reference_highlighter"):
            self._prompt_reference_highlighter.rehighlight()

    def _on_prompt_library_changed(self) -> None:
        """Refresh prompt references after the library has been saved."""

        self._refresh_prompt_completion_records()
        if self.current_chat_idx >= 0:
            self.update_chat_window(scroll_to_bottom=False, focus_input=False)

    def _prompt_completion_enabled(self) -> bool:
        """Return whether `/prompt` completion should be active in the current chat."""

        if self.current_chat_idx < 0 or self.current_chat_idx >= len(self.chat_list):
            return False
        analysis_type = str(self.chat_list[self.current_chat_idx][2] if self.chat_list[self.current_chat_idx][2] is not None else '')
        return self._is_agent_chat_type(analysis_type)

    def _current_prompt_completion_context(self) -> Optional[Dict[str, Any]]:
        """Describe the active `/prompt` token at the caret, if any."""

        if not self._prompt_completion_enabled():
            return None
        editor = self.ui.plainTextEdit_question
        cursor = editor.textCursor()
        caret_pos = cursor.position()
        text = editor.toPlainText()
        if caret_pos < 0 or caret_pos > len(text):
            return None

        token_start = caret_pos
        while token_start > 0 and not text[token_start - 1].isspace():
            token_start -= 1

        token_end = caret_pos
        while token_end < len(text) and not text[token_end].isspace():
            token_end += 1

        if caret_pos != token_end:
            return None

        typed_token = text[token_start:caret_pos]
        full_token = text[token_start:token_end]
        if not typed_token.startswith('/') or not full_token.startswith('/'):
            return None
        if token_start > 0 and not text[token_start - 1].isspace():
            return None

        return {
            "start": token_start,
            "end": token_end,
            "typed": typed_token,
        }

    def _split_prompt_completion_query(self, typed: str) -> Tuple[str, str]:
        """Split one `/prompt/path` token into parent path and typed leaf prefix."""

        query = str(typed if typed is not None else '')
        if query.startswith('/'):
            query = query[1:]
        query = query.replace('\\', '/')
        if query.endswith('/'):
            return query.rstrip('/'), ''
        if '/' not in query:
            return '', query
        parent, leaf = query.rsplit('/', 1)
        return parent, leaf

    def _iter_prompt_completion_categories(self) -> List[str]:
        """Return all category paths derived from the currently resolved prompts."""

        categories: set[str] = set()
        for prompt in self._prompt_completion_records:
            parts = [part for part in prompt.name.split('/') if part != '']
            for idx in range(1, len(parts)):
                categories.add('/'.join(parts[:idx]))
        return sorted(categories, key=lambda item: item.casefold())

    def _is_direct_prompt_completion_child(self, full_name: str, parent: str) -> Optional[str]:
        """Return the direct child name relative to `parent`, if any."""

        normalized_full = str(full_name if full_name is not None else '').strip('/')
        normalized_parent = str(parent if parent is not None else '').strip('/')
        if normalized_full == '':
            return None
        full_parts = normalized_full.split('/')
        parent_parts = normalized_parent.split('/') if normalized_parent != '' else []
        if len(full_parts) != len(parent_parts) + 1:
            return None
        for index, parent_part in enumerate(parent_parts):
            if prompt_name_key(full_parts[index]) != prompt_name_key(parent_part):
                return None
        return full_parts[-1]

    def _matching_prompt_completion_items(self, prefix: str) -> List[Dict[str, Any]]:
        """Return direct matching categories and prompts for the current token."""

        self._refresh_prompt_completion_records()
        parent, leaf = self._split_prompt_completion_query(prefix)
        normalized_leaf = prompt_name_key(leaf)
        items: List[Dict[str, Any]] = []

        for category in self._iter_prompt_completion_categories():
            child_name = self._is_direct_prompt_completion_child(category, parent)
            if child_name is None or not prompt_name_key(child_name).startswith(normalized_leaf):
                continue
            full_insert = '/' + category + '/'
            items.append(
                {
                    "kind": "category",
                    "display_text": child_name + '/',
                    "insert_text": full_insert,
                    "category_path": category,
                    "sort_text": child_name.casefold(),
                    "tooltip": _('Prompt category: ') + full_insert,
                }
            )

        for prompt in self._prompt_completion_records:
            child_name = self._is_direct_prompt_completion_child(prompt.name, parent)
            if child_name is None or not prompt_name_key(child_name).startswith(normalized_leaf):
                continue
            tooltip_lines = []
            if prompt.description != '':
                tooltip_lines.append(_('Prompt description: ') + prompt.description)
            tooltip_lines.append(f'/{prompt.name}')
            tooltip_lines.append(f'[{prompt.scope}]')
            items.append(
                {
                    "kind": "prompt",
                    "display_text": child_name,
                    "insert_text": '/' + prompt.name,
                    "prompt_path": prompt.name,
                    "sort_text": child_name.casefold(),
                    "tooltip": '\n'.join(tooltip_lines),
                    "record": prompt,
                }
            )

        if parent == '':
            items.sort(
                key=lambda item: (
                    0 if item.get("kind") == "prompt" else 1,
                    item.get("sort_text", '') if item.get("kind") == "prompt" else str(item.get("category_path", '')).casefold(),
                    0 if item.get("kind") == "category" else 1,
                    str(item.get("prompt_path", '')).casefold(),
                )
            )
        else:
            items.sort(
                key=lambda item: (
                    0 if item.get("kind") == "prompt" else 1 if item.get("kind") == "category" else 2,
                    item.get("sort_text", ''),
                )
            )
        return items

    def _completion_item_data(self, item: Optional[QtWidgets.QListWidgetItem]) -> Dict[str, Any]:
        if item is None:
            return {}
        data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(data, dict):
            return data
        text = str(item.text() if item.text() is not None else '')
        return {"display_text": text, "insert_text": text, "kind": "prompt"}

    def _show_prompt_completion_popup(self, matches: List[Dict[str, Any]]) -> None:
        """Render the current match list above the input field."""

        popup = self._prompt_completion_popup
        with QtCore.QSignalBlocker(popup):
            popup.clear()
            for match in matches:
                item = QtWidgets.QListWidgetItem(str(match.get("display_text", "")))
                item.setData(Qt.ItemDataRole.UserRole, match)
                item.setToolTip(str(match.get("tooltip", "")))
                popup.addItem(item)
            if popup.count() > 0:
                popup.setCurrentRow(0)

        self._position_prompt_completion_popup()
        popup.show()
        popup.raise_()
        self.ui.plainTextEdit_question.setFocus(Qt.FocusReason.OtherFocusReason)

    def _position_prompt_completion_popup(self) -> None:
        """Keep prompt suggestions visible as the input field moves or grows."""
        popup = self._prompt_completion_popup
        editor = self.ui.plainTextEdit_question
        caret_x = editor.viewport().mapTo(self, editor.cursorRect().topLeft()).x()
        composer_top = self.ui.widget_question.mapTo(self, QtCore.QPoint()).y()
        visible_rows = min(max(1, popup.count()), 8)
        width = min(self.width(), max(240, popup.sizeHintForColumn(0) + popup.frameWidth() * 2 + 24))
        row_height = popup.sizeHintForRow(0)
        if row_height <= 0:
            row_height = popup.fontMetrics().height() + 8
        available_height = max(1, composer_top - 4)
        height = min(available_height, popup.frameWidth() * 2 + row_height * visible_rows + 4)
        popup.resize(width, height)
        popup.move(max(0, min(caret_x, self.width() - width)), available_height - height)

    def _hide_prompt_completion_popup(self, accept: bool = False) -> None:
        """Hide the completion popup without changing inline state."""

        popup = self._prompt_completion_popup
        if popup.isVisible():
            self._prompt_completion_accepting = accept
            popup.hide()
            self._prompt_completion_accepting = False
        with QtCore.QSignalBlocker(popup):
            popup.clear()

    def _hide_transient_chat_overlays(self) -> None:
        """Hide popup widgets that can otherwise linger after tab initialization."""

        if hasattr(self, "_prompt_completion_popup"):
            self._hide_prompt_completion_popup(accept=False)
        try:
            self.ui.comboBox_ai_chats.hidePopup()
        except Exception:
            pass

    def _focus_chat_input(self) -> None:
        """Move focus to the chat input so typing can continue immediately."""

        if not hasattr(self.ui, "plainTextEdit_question"):
            return
        if not self.ui.plainTextEdit_question.isEnabled():
            return
        self.ui.plainTextEdit_question.setFocus(Qt.FocusReason.OtherFocusReason)

    def _discard_inline_prompt_completion(self) -> bool:
        """Remove the transient inline completion suffix if it is still present."""

        state = self._prompt_inline_completion
        self._prompt_inline_completion = None
        if not state:
            return False

        suffix = str(state.get("suffix", ""))
        start = int(state.get("start", -1))
        end = int(state.get("end", -1))
        editor = self.ui.plainTextEdit_question
        current_text = editor.toPlainText()
        if suffix == '' or start < 0 or end < start or end > len(current_text):
            return False
        if current_text[start:end] != suffix:
            return False

        cursor = editor.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
        if cursor.selectedText() != suffix:
            return False
        cursor.removeSelectedText()
        editor.setTextCursor(cursor)
        return True

    def _preview_prompt_completion(self, completion_text: str, context: Dict[str, Any]) -> None:
        """Insert the suggested suffix as selected text so typing can overwrite it."""

        typed = str(context.get("typed", ""))
        if len(typed) <= 1:
            self._prompt_inline_completion = None
            return
        if not completion_text.startswith(typed):
            self._prompt_inline_completion = None
            return

        suffix = completion_text[len(typed):]
        if suffix == '':
            self._prompt_inline_completion = None
            return

        editor = self.ui.plainTextEdit_question
        cursor = editor.textCursor()
        insert_start = cursor.position()
        cursor.insertText(suffix)
        cursor.setPosition(insert_start)
        cursor.setPosition(insert_start + len(suffix), QtGui.QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        self._prompt_inline_completion = {
            "start": insert_start,
            "end": insert_start + len(suffix),
            "suffix": suffix,
        }

    def _accept_prompt_completion(self) -> bool:
        """Commit the current completion selection into the editor."""

        item = self._prompt_completion_popup.currentItem()
        completion_data = self._completion_item_data(item)
        completion_text = str(completion_data.get("insert_text", ""))
        if completion_text == '':
            return False

        context = self._current_prompt_completion_context()
        if self._prompt_inline_completion is not None:
            state = self._prompt_inline_completion
            self._prompt_inline_completion = None
            cursor = self.ui.plainTextEdit_question.textCursor()
            cursor.setPosition(int(state.get("end", cursor.position())))
            cursor.clearSelection()
            self.ui.plainTextEdit_question.setTextCursor(cursor)
            self._hide_prompt_completion_popup(accept=True)
            if completion_data.get("kind") == "category":
                QtCore.QTimer.singleShot(0, self._sync_prompt_completion)
            return True

        if context is None:
            return False

        cursor = self.ui.plainTextEdit_question.textCursor()
        cursor.setPosition(int(context["start"]))
        cursor.setPosition(int(context["end"]), QtGui.QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(completion_text)
        self.ui.plainTextEdit_question.setTextCursor(cursor)
        self._hide_prompt_completion_popup(accept=True)
        if completion_data.get("kind") == "category":
            QtCore.QTimer.singleShot(0, self._sync_prompt_completion)
        return True

    def _dismiss_prompt_completion(self, accept: bool = False) -> None:
        """Close prompt completion and either keep or discard the inline suggestion."""

        if accept:
            self._accept_prompt_completion()
            return
        if self._prompt_completion_guard:
            return
        self._prompt_completion_guard = True
        try:
            self._hide_prompt_completion_popup(accept=False)
            self._discard_inline_prompt_completion()
        finally:
            self._prompt_completion_guard = False

    def _move_prompt_completion_selection(self, step: int) -> bool:
        """Move the highlighted completion popup row."""

        popup = self._prompt_completion_popup
        if not popup.isVisible() or popup.count() == 0:
            return False
        current_row = popup.currentRow()
        if current_row < 0:
            current_row = 0
        new_row = max(0, min(popup.count() - 1, current_row + step))
        if new_row == current_row:
            return True
        popup.setCurrentRow(new_row)
        return True

    def _sync_prompt_completion(self) -> None:
        """Refresh popup filtering and inline preview after text/caret changes."""

        if self._prompt_completion_guard:
            return
        if self._prompt_completion_temporarily_disabled:
            return
        if not self._prompt_completion_enabled():
            self._dismiss_prompt_completion(accept=False)
            return

        self._prompt_completion_guard = True
        try:
            self._discard_inline_prompt_completion()
            context = self._current_prompt_completion_context()
            if context is None:
                self._hide_prompt_completion_popup(accept=False)
                return

            matches = self._matching_prompt_completion_items(context.get("typed", ""))
            if len(matches) == 0:
                self._hide_prompt_completion_popup(accept=False)
                return

            self._show_prompt_completion_popup(matches)
            self._preview_prompt_completion(str(matches[0].get("insert_text", "")), context)
        finally:
            self._prompt_completion_guard = False

    def _prompt_completion_current_item_changed(self, current, previous) -> None:
        """Update the inline preview when the highlighted popup row changes."""

        del previous
        if self._prompt_completion_guard or current is None:
            return
        context = self._current_prompt_completion_context()
        completion_text = str(self._completion_item_data(current).get("insert_text", ""))
        if context is None or completion_text == '':
            return

        self._prompt_completion_guard = True
        try:
            self._discard_inline_prompt_completion()
            context = self._current_prompt_completion_context()
            if context is None:
                return
            self._preview_prompt_completion(completion_text, context)
        finally:
            self._prompt_completion_guard = False

    def _prompt_completion_item_clicked(self, item) -> None:
        del item
        self._accept_prompt_completion()

    def _prompt_completion_item_entered(self, item) -> None:
        if item is not None:
            self._prompt_completion_popup.setCurrentItem(item)

    def _prompt_completion_popup_hidden(self) -> None:
        """Discard transient inline text when the popup disappears unexpectedly."""

        if (
                getattr(self, "_prompt_completion_accepting", False) or
                getattr(self, "_prompt_completion_guard", False)
        ):
            return
        self._dismiss_prompt_completion(accept=False)

    def _blend_colors(self, foreground: QtGui.QColor, background: QtGui.QColor, amount: float) -> QtGui.QColor:
        """Blend foreground into background by amount in the 0..1 range."""

        amount = max(0.0, min(1.0, float(amount)))
        if not foreground.isValid():
            foreground = self.palette().color(QPalette.ColorRole.Highlight)
        if not background.isValid():
            background = QtGui.QColor("#ffffff")
        red = round(foreground.red() * amount + background.red() * (1.0 - amount))
        green = round(foreground.green() * amount + background.green() * (1.0 - amount))
        blue = round(foreground.blue() * amount + background.blue() * (1.0 - amount))
        return QtGui.QColor(red, green, blue)

    def _update_prompt_reference_styles(
        self, accent: QtGui.QColor, text_color: QtGui.QColor,
        composer_color: QtGui.QColor, bubble_color: QtGui.QColor,
    ) -> None:
        """Tint prompt references against the composer and message bubble backgrounds."""
        def tint(background_color: QtGui.QColor) -> QtGui.QColor:
            amount = 0.22 if background_color.lightness() < 128 else 0.16
            return self._blend_colors(accent, background_color, amount)

        self._prompt_reference_background_color = composer_color
        self._prompt_reference_styles = {"valid": {"background": tint(composer_color)}}
        self._user_prompt_reference_style = text_color.name(), tint(bubble_color).name()
        if hasattr(self, "_prompt_reference_highlighter"):
            self._prompt_reference_highlighter.rehighlight()

    def _prompt_reference_html_style(self, style_role: str = "user") -> Tuple[str, str]:
        """Return foreground/background HTML colors for a prompt reference in one UI context."""

        role = str(style_role if style_role is not None else "user").strip().lower()
        if role == "ai":
            foreground_color = QtGui.QColor(str(getattr(self, "ai_response_color", "#356399")))
        elif role == "status":
            foreground_color = QtGui.QColor(str(getattr(self, "ai_status_color", "#808080")))
        elif role == "info":
            foreground_color = self.transcript.palette().color(QPalette.ColorRole.Text)
        else:
            return self._user_prompt_reference_style
        if not foreground_color.isValid():
            foreground_color = self.transcript.palette().color(QPalette.ColorRole.Text)
        background_color = self._prompt_reference_background_color
        highlight_amount = 0.22 if background_color.lightness() < 128 else 0.10
        highlight_color = self._blend_colors(foreground_color, background_color, highlight_amount)
        return foreground_color.name(), highlight_color.name()

    def _prompt_reference_prompt_names(self) -> set[str]:
        """Return known slash-callable prompt names for the current chat."""

        return {
            prompt_name_key(str(prompt.name if prompt.name is not None else '').strip('/'))
            for prompt in self._prompt_completion_records
            if str(prompt.name if prompt.name is not None else '').strip('/') != ''
        }

    def _prompt_reference_records_by_name(self) -> Dict[str, AgentPromptRecord]:
        """Return prompt records keyed by normalized slash reference name."""

        return {
            prompt_name_key(str(prompt.name if prompt.name is not None else '').strip('/')): prompt
            for prompt in self._prompt_completion_records
            if str(prompt.name if prompt.name is not None else '').strip('/') != ''
        }

    def _resolve_prompt_reference_name(self, prompt_name: str) -> Optional[AgentPromptRecord]:
        """Resolve a slash prompt reference, with chat-type-local fallback for analysis prompts."""

        normalized = prompt_name_key(str(prompt_name if prompt_name is not None else '').strip('/'))
        if normalized == '':
            return None
        records_by_name = self._prompt_reference_records_by_name()
        direct = records_by_name.get(normalized)
        if direct is not None:
            return direct
        if not (0 <= self.current_chat_idx < len(self.chat_list)):
            return None
        analysis_type = str(self.chat_list[self.current_chat_idx][2] if self.chat_list[self.current_chat_idx][2] is not None else '')
        prefix_map = {
            'code_analysis': 'code-analysis/',
            'topic_exploration': 'topic-exploration/',
            'text_analysis': 'text-analysis/',
        }
        prefix = prefix_map.get(analysis_type, '')
        if prefix == '':
            return None
        if normalized.startswith(prompt_name_key(prefix)):
            return None
        return records_by_name.get(prompt_name_key(prefix + normalized))

    def _prompt_reference_tooltip(self, prompt: AgentPromptRecord) -> str:
        """Build tooltip text for a recognized slash prompt reference."""

        tooltip_lines = [f'/{prompt.name}']
        scope = str(prompt.scope if prompt.scope is not None else '').strip()
        if scope != '':
            tooltip_lines.append(f'[{scope}]')
        description = str(prompt.description if prompt.description is not None else '').strip()
        if description != '':
            tooltip_lines.append(description)
        return '\n'.join(tooltip_lines)

    def _prompt_reference_record_at_position(self, pos: QtCore.QPoint) -> Optional[AgentPromptRecord]:
        """Return the prompt record under a viewport position in the input editor."""

        if not self._prompt_completion_enabled():
            return None
        self._refresh_prompt_completion_records()
        editor = self.ui.plainTextEdit_question
        cursor = editor.cursorForPosition(pos)
        char_pos = cursor.position()
        text = editor.toPlainText()
        if char_pos < 0 or char_pos > len(text) or len(self._prompt_completion_records) == 0:
            return None
        for match in PROMPT_SLASH_REF_PATTERN.finditer(text):
            if match.start() <= char_pos <= match.end():
                prompt_name = match.group(0)[1:].rstrip('/.,;:!?')
                return self._resolve_prompt_reference_name(prompt_name)
        return None

    def _decode_prompt_reference_href(self, href: str) -> Tuple[str, str]:
        """Decode a promptref href into prompt name and optional scope."""

        payload = str(href if href is not None else '')
        if payload.startswith('promptref:'):
            payload = payload[len('promptref:'):]
        name_part, _, query_part = payload.partition('?')
        prompt_name = unquote(name_part).strip('/').rstrip('/.,;:!?')
        prompt_scope = ''
        if query_part != '':
            params = parse_qs(query_part)
            prompt_scope = str(params.get('scope', [''])[0] if params.get('scope') else '').strip()
        return prompt_name, prompt_scope

    def _prompt_reference_href(self, prompt: AgentPromptRecord) -> str:
        """Build the internal promptref href for one prompt record."""

        href = 'promptref:' + quote(str(prompt.name if prompt.name is not None else '').strip('/'), safe='')
        scope = str(prompt.scope if prompt.scope is not None else '').strip()
        if scope != '':
            href += '?scope=' + quote(scope, safe='')
        return href

    def _prompt_reference_records_by_label(self) -> Dict[str, AgentPromptRecord]:
        """Return known prompts keyed by alternative labels.

        Only explicit slash-notation prompt references are linked to avoid
        ambiguous matches for generic prompt names in plain prose.
        """

        return {}

    def _prompt_reference_html_span(self, display_text: str, prompt: Optional[AgentPromptRecord], style_role: str = "user") -> str:
        """Render one prompt reference token or label as styled HTML."""

        escaped_text = html_lib.escape(str(display_text if display_text is not None else ''))
        if prompt is None:
            return escaped_text
        foreground_color, background_color = self._prompt_reference_html_style(style_role=style_role)
        background = html_lib.escape(background_color)
        foreground = html_lib.escape(foreground_color)
        href = self._prompt_reference_href(prompt)
        return (
            f'<a href="{href}" style="color: {foreground}; text-decoration: none;">'
            '<span style="'
            f'background-color: {background};'
            f'">{escaped_text}</span>'
            '</a>'
        )

    def _prompt_reference_placeholders_for_text(
        self,
        text: str,
        include_prompt_labels: bool = False,
        require_enabled: bool = True,
        style_role: str = "user",
    ) -> Tuple[str, Dict[str, str]]:
        """Replace known prompt references in plain text with placeholders."""

        if require_enabled and not self._prompt_completion_enabled():
            return str(text if text is not None else ''), {}

        source_text = str(text if text is not None else '')
        replacements: Dict[str, str] = {}

        def replace_prompt_ref(match: re.Match) -> str:
            token = match.group(0)
            prompt_name = token[1:].rstrip('/.,;:!?')
            placeholder = f"QUALCODER_PROMPT_REF_{len(replacements)}_TOKEN"
            replacements[placeholder] = self._prompt_reference_html_span(
                token,
                self._resolve_prompt_reference_name(prompt_name),
                style_role=style_role,
            )
            return placeholder

        marked_text = PROMPT_SLASH_REF_PATTERN.sub(replace_prompt_ref, source_text)
        if include_prompt_labels:
            records_by_label = self._prompt_reference_records_by_label()
            known_labels = sorted(
                (label for label in records_by_label.keys() if label != ''),
                key=len,
                reverse=True,
            )
            if known_labels:
                label_pattern = re.compile("|".join(re.escape(label) for label in known_labels))

                def replace_prompt_label(match: re.Match) -> str:
                    matched_label = match.group(0)
                    placeholder = f"QUALCODER_PROMPT_REF_{len(replacements)}_TOKEN"
                    replacements[placeholder] = self._prompt_reference_html_span(
                        matched_label,
                        records_by_label.get(prompt_name_key(matched_label)),
                        style_role=style_role,
                    )
                    return placeholder

                marked_text = label_pattern.sub(replace_prompt_label, marked_text)
        return marked_text, replacements

    def _render_markdown_with_prompt_refs(self, text: str, style_role: str = "user") -> str:
        """Render Markdown and highlight known prompt references without altering stored text."""

        if style_role == "ai":
            text = str(text if text is not None else "").replace(UNKNOWN_REFERENCE, _(UNKNOWN_REFERENCE_LABEL))
        marked_text, replacements = self._prompt_reference_placeholders_for_text(
            text,
            require_enabled=False,
            style_role=style_role,
        )
        rendered_html = render_markdown_to_html(marked_text)
        for placeholder, replacement in replacements.items():
            rendered_html = rendered_html.replace(placeholder, replacement)
        return rendered_html

    def _render_plain_text_with_prompt_refs(self, text: str, include_prompt_labels: bool = False, style_role: str = "user") -> str:
        """Render plain text as raw Qt rich text while preserving line breaks."""

        marked_text, replacements = self._prompt_reference_placeholders_for_text(
            text,
            include_prompt_labels=include_prompt_labels,
            require_enabled=False,
            style_role=style_role,
        )
        rendered_html = str(marked_text if marked_text is not None else '').replace('\n', '<br />')
        for placeholder, replacement in replacements.items():
            rendered_html = rendered_html.replace(placeholder, replacement)
        return rendered_html

    def _render_chat_header(
        self, name: str, analysis_type: str, summary: str, date_text: str, analysis_prompt: str
    ) -> str:
        """Render the chat title and compact metadata in the application language."""
        date_text = str(date_text or "").strip()
        try:
            chat_date = datetime.fromisoformat(date_text).date()
        except ValueError:
            pass
        else:
            locale = QtCore.QLocale(self.app.settings.get("language", "en"))
            date_format = locale.dateFormat(QtCore.QLocale.FormatType.LongFormat)
            date_format = re.sub(r"^d{3,4}[ ,،]*|[ ,،]*d{3,4}$", "", date_format)
            if "ddd" in date_format:
                date_format = locale.dateFormat(QtCore.QLocale.FormatType.ShortFormat)
            date_text = locale.toString(QtCore.QDate(chat_date.year, chat_date.month, chat_date.day), date_format)

        title = html_lib.escape(self._display_chat_name(name, analysis_type))
        title_size = self.app.settings["docfontsize"] + 3
        heading = f'<h1 style="font-size: {title_size}pt; margin: 0 0 6px;">{title}</h1>'
        display_type = self._display_chat_type_label(analysis_type, preserve_legacy_general=True)
        metadata = " · ".join(html_lib.escape(value) for value in (date_text, display_type) if value)
        summary_html = self._render_plain_text_with_prompt_refs(str(summary or "").strip(), style_role="info")
        lines = [line for line in (metadata, summary_html) if line]
        if analysis_prompt and not self._is_agent_chat_type(analysis_type):
            prompt = self._render_plain_text_with_prompt_refs(analysis_prompt, style_role="info")
            lines.append(f"{_('Prompt:')} {prompt}")
        details = "<br />".join(lines)
        return f'<div>{heading}<div style={self.ai_status_style}>{details}</div></div>'

    def _open_prompt_record_in_library(self, prompt: AgentPromptRecord):
        """Open one prompt record in the prompt library dialog."""

        self.main_window.ai_prompts(
            initial_prompt_name=prompt.name,
            initial_prompt_scope=prompt.scope,
        )

    def init_styles(self):
        """Style the chat controls and transcript for the selected theme."""
        self.load_ai_permissions()
        self._update_ai_profile_button()
        self.font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(self.font)
        sidebar_title_size = self.app.settings["fontsize"] + 2
        self.ui.label.setStyleSheet(f"font-size: {sidebar_title_size}pt; font-weight: bold;")
        highlight_color = self.app.highlight_color()
        # Set progressBar color to default highlight color
        self.ui.progressBar_ai.setStyleSheet(f"""
            QProgressBar {{
                background: transparent;
                border: none;
            }}
            QProgressBar::chunk {{
                background-color: {highlight_color};
                border-radius: 2px;
            }}
        """)
        self._prompt_completion_popup.setFont(self.ui.plainTextEdit_question.font())
        self.ui.toolButton_close_sidebar.setIcon(qta.icon('mdi6.arrow-left-bold-outline'))
        self.ui.toolButton_close_sidebar.setIconSize(QtCore.QSize(16, 16))
        sidebar_actions = (
            (self.ui.toolButton_new_analysis, 'mdi6.plus', _('New')),
            (self.ui.toolButton_edit_title, 'mdi6.pencil-outline', _('Edit Title')),
            (self.ui.toolButton_sidebar_undo, 'mdi6.undo', _('Undo AI changes')),
        )
        for button, icon_name, label in sidebar_actions:
            button.setIcon(qta.icon(icon_name))
            button.setIconSize(QtCore.QSize(16, 16))
            button.setText(label)
            button.setToolTip(label)
        menu_palette = self.ui.toolButton_add_to_question.palette()
        self.ui.toolButton_add_to_question.setIcon(qta.icon(
            'mdi6.menu',
            color=menu_palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText),
            color_disabled=menu_palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText),
        ))
        doc_font = f'font: {self.app.settings["docfontsize"]}pt \'{self.app.settings["font"]}\';'
        use_dark_colors = palette_is_dark(self.palette())
        self.ai_response_color = AI_RESPONSE_COLORS[1 if use_dark_colors else 0]
        self.ai_status_color = "#B5B5B5" if use_dark_colors else "#666666"
        output_palette = self.transcript.palette()
        text_color = output_palette.color(QPalette.ColorRole.Text)
        self.ai_message_style = f'"{doc_font} color: {text_color.name()};"'
        self.ai_info_style = f'"{doc_font}"'
        self.ai_status_style = f'"{doc_font} color: {self.ai_status_color};"'
        self.ai_actions_style = f'"{doc_font}"'
        default_bg_color = self._chat_base_color()
        accent = QtGui.QColor(highlight_color)
        composer_color = default_bg_color
        composer_border = blend_colors(text_color, composer_color, 0.25).name()
        send_background = blend_colors(accent, composer_color, 0.10).name()
        send_hover = blend_colors(accent, composer_color, 0.18).name()
        send_pressed = blend_colors(accent, composer_color, 0.26).name()
        self.ui.widget_question.setStyleSheet(f"""
            QFrame#widget_question {{
                background-color: {composer_color.name()};
                border: 1px solid {composer_border};
                border-radius: 8px;
            }}
            QPlainTextEdit#plainTextEdit_question {{
                {doc_font}
                background: transparent;
                border: none;
            }}
            QToolButton#toolButton_add_to_question::menu-indicator,
            QToolButton#toolButton_ai_profile::menu-indicator {{
                image: none;
                width: 0px;
            }}
            QComboBox#comboBox_ai_permissions {{
                background: transparent;
                border: 1px solid transparent;
                padding: 2px 4px;
            }}
            QComboBox#comboBox_ai_permissions:hover, QComboBox#comboBox_ai_permissions:focus {{
                border-color: palette(mid);
                border-radius: 4px;
            }}
            QComboBox#comboBox_ai_permissions::drop-down {{
                border: none;
                width: 0px;
            }}
            QComboBox#comboBox_ai_permissions::down-arrow {{
                image: none;
            }}
            QPushButton#pushButton_question {{
                background-color: {send_background};
                border: none;
                border-radius: 6px;
            }}
            QPushButton#pushButton_question:hover,
            QPushButton#pushButton_question:focus {{
                background-color: {send_hover};
            }}
            QPushButton#pushButton_question:pressed {{
                background-color: {send_pressed};
            }}
            QPushButton#pushButton_question:disabled {{
                background-color: transparent;
            }}
        """)
        permissions = self.ui.comboBox_ai_permissions
        permissions_palette = permissions.palette()
        key_icon = qta.icon(
            'mdi6.key-variant',
            color=permissions_palette.color(QPalette.ColorRole.ButtonText),
            color_disabled=permissions_palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText),
            color_selected=permissions_palette.color(QPalette.ColorRole.HighlightedText),
        )
        for index in range(permissions.count()):
            permissions.setItemIcon(index, key_icon)
        permissions_view = permissions.view()
        permissions_view.setMinimumWidth(permissions_view.sizeHintForColumn(0) + 8)

        bubble_color = self._blend_colors(text_color, default_bg_color, 0.09)
        self._update_prompt_reference_styles(accent, text_color, composer_color, bubble_color)
        divider_color = self._blend_colors(text_color, default_bg_color, 0.22).name()
        selection_background = self.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight).name()
        selection_text = self.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText).name()
        self.transcript.setStyleSheet(f"""
            QFrame#chatHeaderDivider {{
                background-color: {divider_color};
            }}
            QLabel#chatMessage {{
                {doc_font}
                color: {text_color.name()};
                selection-background-color: {selection_background};
                selection-color: {selection_text};
                border: none;
            }}
            QLabel#chatMessage[chatRole="user"] {{
                background-color: {bubble_color.name()};
                border-radius: 14px;
                padding: 8px 14px;
            }}
        """)
        self._style_chat_views(accent)
        self._update_chat_surface(self.ui.groupBox_ai_ribbon.isHidden())
        tree_font = QtGui.QFont(self.app.settings["font"], self.app.settings["treefontsize"], QtGui.QFont.Weight.Normal)
        self.ui.comboBox_ai_chats.view().setFont(tree_font)
        self.update_chat_window()

    def _style_chat_views(self, accent: QtGui.QColor) -> None:
        """Style the chat list and both vertical scrollbars."""
        palette = self.palette()
        background = palette.color(QPalette.ColorRole.Window)
        if self.app.settings.get("stylesheet") == "native" and palette_is_dark(palette):
            background = QtGui.QColor(card_colours()["card"])
        text_color = palette.color(QPalette.ColorRole.WindowText)
        scrollbar_thumb = blend_colors(text_color, background, 0.18).name()
        hover = blend_colors(text_color, background, 0.05).name()
        selected = blend_colors(accent, background, 0.16).name()
        self.ui.widget_left.setStyleSheet(f"""
            QWidget#widget_left {{ background-color: {background.name()}; }}
            QLabel#label_chat_list {{
                background: transparent;
                color: palette(window-text);
                font-weight: bold;
                padding-left: 8px;
            }}
            QListView#listView_chats {{
                background-color: {background.name()};
                outline: none;
                color: palette(window-text);
                selection-color: palette(window-text);
            }}
            QListView#listView_chats::item {{
                padding: 5px 7px;
                border: 1px solid transparent;
                border-radius: 6px;
                margin-bottom: 2px;
            }}
            QListView#listView_chats::item:hover {{ background: {hover}; }}
            QListView#listView_chats::item:selected {{ background: {selected}; }}
            QListView#listView_chats::item:focus {{ border-color: {accent.name()}; }}
        """)
        scrollbar_style = f"""
            QScrollBar:vertical {{
                background: transparent;
                width: 7px;
                margin-left: 2px;
            }}
            QScrollBar::handle:vertical {{
                background: {scrollbar_thumb};
                border-radius: 2px;
                min-height: 24px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: palette(mid);
            }}
            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical {{ height: 0px; }}
            QScrollBar::add-page:vertical,
            QScrollBar::sub-page:vertical {{ background: transparent; }}
        """
        self.ui.listView_chats.verticalScrollBar().setStyleSheet(scrollbar_style)
        self.ui.scrollArea_ai_output.verticalScrollBar().setStyleSheet(scrollbar_style)

    def _chat_base_color(self) -> QtGui.QColor:
        """Return the chat's reading and editing background color."""
        if self.app.settings.get("stylesheet") == "original":
            return QtGui.QColor(Qt.GlobalColor.white)
        return self.palette().color(QPalette.ColorRole.Base)

    def _update_chat_surface(self, sidebar_mode: bool) -> None:
        """Apply the reading background to the full conversation pane."""
        theme = self.app.settings.get("stylesheet")
        native_light = theme == "native" and not palette_is_dark(self.palette())
        if sidebar_mode or theme in ("original", "dark") or native_light:
            background = self._chat_base_color()
        else:
            background = self.palette().color(QPalette.ColorRole.Window)
        self.ui.widget_chat.setStyleSheet(f"""
            QWidget#widget_chat,
            QScrollArea#scrollArea_ai_output,
            QWidget#chat_output_viewport,
            QWidget#scrollArea_ai_output_contents {{
                background-color: {background.name()};
            }}
        """)

    def refresh_placeholder_if_visible(self) -> None:
        """Re-render the startup placeholder when no chat is selected and the widget is visible."""

        if self.current_chat_idx >= 0 or not self.isVisible():
            return
        self.update_chat_window(scroll_to_bottom=False)

    def _setup_question_menus(self) -> None:
        """Create the prompt and profile menus in the question field."""

        add_button = self.ui.toolButton_add_to_question
        add_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        add_button.setFixedWidth(30)
        add_button.setIconSize(QtCore.QSize(18, 18))
        add_button.setAccessibleName(_('Add to question'))
        add_button.setToolTip(add_button.accessibleName())
        add_menu = QtWidgets.QMenu(add_button)
        self._question_prompts_menu = add_menu.addMenu(_('Prompts'))
        self._question_prompts_menu.setToolTipsVisible(True)
        self._question_prompts_menu.triggered.connect(self._insert_question_prompt)
        add_menu.aboutToShow.connect(self._populate_question_prompts_menu)
        add_button.setMenu(add_menu)

        self.ui.comboBox_ai_permissions.setAccessibleName(_('AI permissions'))
        profile_button = self.ui.toolButton_ai_profile
        profile_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        profile_button.setAccessibleName(_('AI profile'))
        profile_button.setMinimumWidth(36)
        profile_menu = QtWidgets.QMenu(profile_button)
        profile_menu.aboutToShow.connect(self._populate_ai_profile_menu)
        profile_menu.triggered.connect(self._select_ai_profile)
        profile_button.setMenu(profile_menu)

    def _populate_question_prompts_menu(self) -> None:
        """List the available chat prompts in their folder hierarchy."""

        self._dismiss_prompt_completion()
        self._refresh_prompt_completion_records()
        menu = self._question_prompts_menu
        for action in menu.actions():
            submenu = action.menu()
            if submenu is not None:
                submenu.deleteLater()
        menu.clear()
        folder_menus: dict[tuple[str, ...], QtWidgets.QMenu] = {(): menu}
        for prompt in self._prompt_completion_records:
            *folders, name = prompt.name.split('/')
            folder_path: tuple[str, ...] = ()
            parent_menu = menu
            for folder in folders:
                folder_path += (prompt_name_key(folder),)
                if folder_path not in folder_menus:
                    submenu = parent_menu.addMenu(folder)
                    submenu.setToolTipsVisible(True)
                    folder_menus[folder_path] = submenu
                parent_menu = folder_menus[folder_path]
            reference = '/' + prompt.name
            action = parent_menu.addAction(name)
            action.setData(reference)
            action.setToolTip(prompt.description or reference)
        if not menu.actions():
            menu.addAction(_('No prompts available')).setEnabled(False)

    def _insert_question_prompt(self, action: QAction) -> None:
        """Insert a prompt reference at the caret and preserve the draft."""

        self._suspend_prompt_completion_temporarily()
        question = self.ui.plainTextEdit_question
        cursor = question.textCursor()
        cursor.clearSelection()
        before = QtGui.QTextCursor(cursor)
        after = QtGui.QTextCursor(cursor)
        move = QtGui.QTextCursor.MoveOperation
        keep_anchor = QtGui.QTextCursor.MoveMode.KeepAnchor
        before.movePosition(move.PreviousCharacter, keep_anchor)
        after.movePosition(move.NextCharacter, keep_anchor)
        prefix = ' ' if before.hasSelection() and not before.selectedText().isspace() else ''
        suffix = '' if after.selectedText().isspace() else ' '
        cursor.insertText(prefix + action.data() + suffix)
        question.setTextCursor(cursor)
        question.setFocus(Qt.FocusReason.OtherFocusReason)

    def _selected_ai_profile_index(self) -> int:
        """Return the index selected in the application settings."""

        try:
            return int(self.app.settings.get('ai_model_index', -1))
        except (TypeError, ValueError):
            return -1

    def _update_ai_profile_button(self) -> None:
        """Display the selected profile and expose its full name as a tooltip."""

        index = self._selected_ai_profile_index()
        profiles = getattr(self.app, 'ai_models', [])
        label = profiles[index]['name'] if 0 <= index < len(profiles) else _('AI profile')
        button = self.ui.toolButton_ai_profile
        button.setText(label)
        button.setToolTip(label)

    def _populate_ai_profile_menu(self) -> None:
        """List only profiles that have the required settings and credentials."""

        menu = self.ui.toolButton_ai_profile.menu()
        menu.clear()
        selected_index = self._selected_ai_profile_index()
        ai = self.app.ai
        can_switch = ai is None or (not ai.has_active_runs() and ai.get_status() not in ('starting', 'closing'))
        for index, profile in enumerate(self.app.ai_models):
            if is_ai_profile_configured(profile):
                action = menu.addAction(profile['name'].replace('&', '&&'))
                action.setData(index)
                action.setCheckable(True)
                action.setChecked(index == selected_index)
                action.setEnabled(can_switch)
        if not menu.actions():
            menu.addAction(_('No configured AI profiles')).setEnabled(False)

    def _select_ai_profile(self, action: QAction) -> None:
        """Apply the selected profile to subsequent requests and save it."""

        index = action.data()
        previous_index = self._selected_ai_profile_index()
        if not isinstance(index, int) or index == previous_index or not 0 <= index < len(self.app.ai_models):
            return
        ai = self.app.ai
        if ai is not None and (ai.has_active_runs() or ai.get_status() in ('starting', 'closing')):
            return
        self.app.settings['ai_model_index'] = index
        if ai is not None and self.app.settings['ai_enable'] == 'True':
            ai.init_llm(self.main_window)
            if self.app.settings['ai_enable'] != 'True':
                self.app.settings['ai_model_index'] = previous_index
                self.app.settings['ai_enable'] = 'True'
                ai.init_llm(self.main_window)
                return
        self._update_ai_profile_button()
        try:
            self.app.write_config_ini(self.app.settings, self.app.ai_models)
        except Exception:
            logger.exception("Could not save the selected AI profile")

    def setup_chat_selector_widget(self):
        """Replace the Designer combobox with a combo-like widget backed by a tree popup."""

        old_combo = self.ui.comboBox_ai_chats
        new_combo = TreePopupComboBox(old_combo.parentWidget(), placeholder_text=old_combo.placeholderText())
        new_combo.setObjectName(old_combo.objectName())
        new_combo.setEnabled(old_combo.isEnabled())
        new_combo.setToolTip(old_combo.toolTip())
        new_combo.setStatusTip(old_combo.statusTip())
        new_combo.setWhatsThis(old_combo.whatsThis())
        new_combo.setAccessibleName(old_combo.accessibleName())
        new_combo.setAccessibleDescription(old_combo.accessibleDescription())
        new_combo.setSizePolicy(old_combo.sizePolicy())
        new_combo.setMinimumSize(old_combo.minimumSize())
        new_combo.setMaximumSize(old_combo.maximumSize())
        new_combo.setFont(old_combo.font())
        new_combo.setStyleSheet(old_combo.styleSheet())
        layout = old_combo.parentWidget().layout()
        layout.replaceWidget(old_combo, new_combo)
        old_combo.deleteLater()
        self.ui.comboBox_ai_chats = new_combo

    def load_ai_permissions(self):
        ai_permissions = self.app.settings.get('ai_permissions', 1)
        if ai_permissions not in (0, 1, 2):
            ai_permissions = 1
            self.app.settings['ai_permissions'] = ai_permissions
        with QtCore.QSignalBlocker(self.ui.comboBox_ai_permissions):
            self.ui.comboBox_ai_permissions.setCurrentIndex(ai_permissions)

    def ai_permissions_changed(self, index=None):
        combo_index = self.ui.comboBox_ai_permissions.currentIndex()
        if combo_index not in (0, 1, 2):
            ai_permissions = 1
        else:
            ai_permissions = combo_index
        previous_permissions = self.app.settings.get('ai_permissions', 1)
        if previous_permissions == ai_permissions:
            return
        self.app.settings['ai_permissions'] = ai_permissions
        try:
            self.app.write_config_ini(self.app.settings, self.app.ai_models)
        except Exception as e_:
            logger.debug(f"Could not persist ai permissions setting: {e_}")
        self._log_ai_permissions_env_update(previous_permissions, ai_permissions)
        
    def init_ai_chat(self, app=None):
        if app is not None:
            if app is not self.app:
                self.agent_prompts_catalog = AiAgentPromptsCatalog(app)
            self.app = app
            self.agent_prompts_catalog = AiAgentPromptsCatalog(self.app)
            self.ai_mcp_server = self.app.ai_mcp_server
            self.load_ai_permissions()
            self._update_ai_profile_button()
        self._close_chat_history_connection()
        # init chat history
        self.chat_history_folder = self.app.project_path + '/ai_data'
        if not os.path.exists(self.chat_history_folder):
            os.makedirs(self.chat_history_folder)
        self.chat_history_path = self.chat_history_folder + '/chat_history.sqlite'            
        self.chat_history_conn = sqlite3.connect(self.chat_history_path)
        cursor = self.chat_history_conn.cursor()
        cursor.execute('''CREATE TABLE IF NOT EXISTS chats (
                                id INTEGER PRIMARY KEY,
                                name TEXT,
                                analysis_type TEXT,
                                summary TEXT,
                                date TEXT,
                                analysis_prompt TEXT,
                                compaction_frontier_msg_id INTEGER DEFAULT 0)''')

        cursor.execute('''CREATE TABLE IF NOT EXISTS chat_messages (
                                id INTEGER PRIMARY KEY,
                                chat_id INTEGER,
                                msg_type TEXT,
                                msg_author TEXT,
                                msg_content TEXT,
                                date TEXT,
                                FOREIGN KEY (chat_id) REFERENCES chats(id))''')
        
        cursor.execute('''CREATE TABLE IF NOT EXISTS topic_chat_embeddings (
                                id INTEGER PRIMARY KEY,
                                chat_id INTEGER,
                                docstore_id TEXT,
                                position INTEGER,
                                used_flag INTEGER,
                                FOREIGN KEY (chat_id) REFERENCES chats(id))''')
        cursor.execute("PRAGMA table_info(chats)")
        chat_columns = {str(row[1]).strip() for row in cursor.fetchall() if isinstance(row, tuple) and len(row) > 1}
        if 'compaction_frontier_msg_id' not in chat_columns:
            cursor.execute("ALTER TABLE chats ADD COLUMN compaction_frontier_msg_id INTEGER DEFAULT 0")
        cursor.execute("PRAGMA table_info(chat_messages)")
        message_columns = {row[1] for row in cursor.fetchall()}
        if 'date' not in message_columns:
            cursor.execute("ALTER TABLE chat_messages ADD COLUMN date TEXT")
        self.chat_history_conn.commit()
        self.current_chat_idx = -1
        self._refresh_prompt_completion_records()
        self.fill_chat_list()
        self._update_undo_button_state()

    def _close_chat_history_connection(self) -> None:
        """Close the project-bound chat history connection, if any."""

        if self.chat_history_conn is None:
            return
        try:
            self.chat_history_conn.close()
        except Exception as e_:
            logger.warning(e_)
        finally:
            self.chat_history_conn = None

    def reset_for_project_close(self) -> None:
        """Clear project-bound AI chat state after a project is closed."""

        self._dismiss_prompt_completion(accept=False)
        self._cancel_pending_stream_render()
        self.ai_stream_render_pending = False
        if self._chat_window_refresh_timer.isActive():
            self._chat_window_refresh_timer.stop()
        self._chat_window_refresh_pending = False
        self._close_chat_history_connection()
        self.chat_history_folder = ""
        self.chat_history_path = ""
        self.current_chat_idx = -1
        self.current_streaming_chat_idx = -1
        self.current_streaming_run_id = ''
        self._prompt_completion_records = []
        self.chat_list = []
        self.chat_msg_list = []
        self.ai_semantic_search_chunks = []
        self.curr_codings = None
        self.ai_search_code_name = None
        self.ai_search_code_memo = None
        self.ai_search_file_ids = []
        self.ai_search_code_ids = []
        self.ai_text_doc_id = None
        self.ai_text_doc_name = ''
        self.ai_text_text = ''
        self.ai_text_start_pos = -1
        self._chat_ai_profile_snapshots.clear()
        self._multi_chat_selection_active = False

        selection_model = self.ui.listView_chats.selectionModel()
        blockers = [QtCore.QSignalBlocker(self.ui.comboBox_ai_chats)]
        if selection_model is not None:
            blockers.append(QtCore.QSignalBlocker(selection_model))
        try:
            self.chat_list_model.clear()
            self.ui.listView_chats.setCurrentIndex(QtCore.QModelIndex())
            self.ui.comboBox_ai_chats.setCurrentIndex(-1)
        finally:
            del blockers

        self.ui.plainTextEdit_question.clear()
        self.ui.progressBar_ai.setRange(0, 100)
        self.ui.progressBar_ai.setValue(0)
        self._update_chat_management_buttons(0)
        self.ui.toolButton_sidebar_undo.setEnabled(False)
        self.ui.toolButton_undo_changes.setEnabled(False)
        self.update_chat_window(scroll_to_bottom=False)
        self._hide_transient_chat_overlays()

    def close(self):
        self.reset_for_project_close()
            
    def _undo_ai_changes_shortcut(self):
        ai = getattr(self.app, "ai", None)
        if ai is None:
            self._update_undo_button_state()
            return
        ai.undo_ai_agent_changes()
        self._update_undo_button_state()

    def _update_undo_button_state(self):
        """Enable undo only when the current AI session has undoable changes."""

        enabled = False
        ai = getattr(self.app, "ai", None)
        if ai is not None and hasattr(ai, "has_undoable_ai_changes"):
            try:
                enabled = bool(ai.has_undoable_ai_changes())
            except Exception:
                enabled = False
        self.ui.toolButton_sidebar_undo.setEnabled(enabled)
        self.ui.toolButton_undo_changes.setEnabled(enabled)

    def _on_project_data_changed(self, tables, source):
        """Refresh Undo after project writes, including external MCP writes."""

        self._update_undo_button_state()

    def _update_prompt_height_limit(self) -> None:
        """Leave room for the transcript in both the main chat and sidebar."""
        ui = self.ui
        layout_spacing = ui.verticalLayout_4.spacing()
        composer_gap = ui.chat_composer_layout.contentsMargins().top()
        reserved_height = (
            layout_spacing + composer_gap
            + ui.chat_composer_contents_layout.spacing() + ui.progressBar_ai.minimumHeight()
        )
        available_height = ui.widget_chat.height() - reserved_height
        screen_limit = self.screen().availableGeometry().height() // 3
        composer_height = min(screen_limit, available_height // 2)
        padding = ui.question_layout.contentsMargins()
        frame = ui.widget_question.contentsMargins()
        controls_height = ui.question_controls_layout.sizeHint().height() + ui.question_layout.spacing()
        self.ui.plainTextEdit_question.set_height_limit(
            composer_height - padding.top() - padding.bottom() - frame.top() - frame.bottom() - controls_height
        )

    def _setup_chat_splitter(self) -> None:
        """Put the chat list and transcript in a resizable horizontal layout."""
        self.chat_splitter = QtWidgets.QSplitter(Qt.Orientation.Horizontal, self)
        self.chat_splitter.setObjectName("chat_splitter")
        self.chat_splitter.setHandleWidth(8)
        self.ui.gridLayout.removeWidget(self.ui.widget_left)
        self.chat_splitter.addWidget(self.ui.widget_left)
        self.ui.widget_left.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.ui.widget_left.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Expanding
        )
        self.chat_splitter.setStyleSheet("""
            QSplitter#chat_splitter::handle { background: transparent; }
            QSplitter#chat_splitter::handle:hover,
            QSplitter#chat_splitter::handle:pressed { background: palette(mid); }
        """)

        self._chat_splitter_save_timer = QtCore.QTimer(self)
        self._chat_splitter_save_timer.setSingleShot(True)
        self._chat_splitter_save_timer.setInterval(400)
        self._chat_splitter_save_timer.timeout.connect(self._save_chat_list_width)
        self.chat_splitter.splitterMoved.connect(self._remember_chat_list_width)

    def _restore_chat_list_width(self) -> None:
        """Restore the saved width, including a fully collapsed list."""
        self._apply_chat_list_width(self._configured_chat_list_width("ai_chat_list_width"))

    def _configured_chat_list_width(self, setting: str) -> int:
        """Read a chat list width from config, using the default for invalid values."""
        try:
            return max(0, int(self.app.settings.get(setting, 260)))
        except (TypeError, ValueError):
            return 260

    def _apply_chat_list_width(self, width: int) -> None:
        self.chat_splitter.setSizes([min(width, self.chat_splitter.maximumWidth()), 1])
        self.ui.checkBox_show_chat_list.setChecked(self.chat_splitter.sizes()[0] > 0)

    def _set_chat_list_visible(self, visible: bool) -> None:
        """Switch between the collapsed list and its last visible width."""
        width = (self._configured_chat_list_width("ai_chat_list_expanded_width") or 260) if visible else 0
        self._apply_chat_list_width(width)
        self._remember_chat_list_width()

    def _remember_chat_list_width(self) -> None:
        """Sync the ribbon checkbox and remember both collapsed and expanded widths."""
        width = self.chat_splitter.sizes()[0]
        expanded_width = width or self._configured_chat_list_width("ai_chat_list_width")
        if expanded_width > 0:
            self.app.settings["ai_chat_list_expanded_width"] = expanded_width
        self.app.settings["ai_chat_list_width"] = width
        self.ui.checkBox_show_chat_list.setChecked(width > 0)
        self._chat_splitter_save_timer.start()

    def _save_chat_list_width(self) -> None:
        """Write the last chat list width to config.ini."""
        try:
            self.app.write_config_ini(self.app.settings, self.app.ai_models)
        except OSError:
            logger.debug("Could not save chat list width", exc_info=True)

    def set_sidebar_mode(self, enabled: bool) -> None:
        """Switch dialog internals between main view and sidebar view."""

        self.ui.groupBox_ai_ribbon.setVisible(not enabled)
        selected_rows = self._selected_chat_rows()
        self.ui.listView_chats.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
            if enabled else QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection
        )
        if enabled:
            target_row = self.current_chat_idx
            if len(selected_rows) > 0:
                target_row = selected_rows[0]
            self._multi_chat_selection_active = False
            self._set_chat_list_current_row(target_row)
            self.chat_splitter.hide()
            self.ui.gridLayout.removeWidget(self.chat_splitter)
            self.ui.gridLayout.addWidget(self.ui.widget_chat, 3, 0, 1, 2)
            self.ui.widget_chat.show()
            self.setMinimumWidth(0)
            self.ui.widget_chat.setMinimumWidth(0)
            self.ui.widget_top.setMinimumWidth(0)
            self.ui.comboBox_ai_chats.setMinimumWidth(0)
            self.ui.widget_top.setVisible(True)
        else:
            if self.chat_splitter.indexOf(self.ui.widget_chat) == -1:
                self.ui.gridLayout.removeWidget(self.ui.widget_chat)
                self.chat_splitter.addWidget(self.ui.widget_chat)
                self.chat_splitter.setCollapsible(1, False)
                self.chat_splitter.setStretchFactor(1, 1)
                self.chat_splitter.handle(1).setToolTip(_("Drag to resize the chat list"))
                self.ui.gridLayout.addWidget(self.chat_splitter, 3, 0, 1, 2)
            self.chat_splitter.show()
            self.ui.widget_chat.show()
            self._restore_chat_list_width()
            self.ui.widget_top.setVisible(False)
        self._update_chat_surface(enabled)
        self._hide_transient_chat_overlays()
        self.ui.gridLayout.invalidate()
        self.updateGeometry()

    def close_sidebar_view(self):
        """Close sidebar mode and return AI chat to the main tab."""

        self.main_window.close_ai_chat_sidebar()

    def combo_chat_selection_changed(self, index):
        """Select the current chat when chosen via sidebar combo box."""

        if index < 0:
            self._set_chat_list_current_row(-1)
            return
        self._set_chat_list_current_row(index)

    def get_chat_list(self):
        """Load the current chat list from the database into self.chat_list
        """
        cursor = self.chat_history_conn.cursor()
        cursor.execute('SELECT id, name, analysis_type, summary, date, analysis_prompt FROM chats ORDER BY date DESC')
        self.chat_list = cursor.fetchall()
        if self.current_chat_idx >= len(self.chat_list):
            self.current_chat_idx = len(self.chat_list) - 1    

    @staticmethod
    def _new_chat_menu_target_specs() -> tuple[tuple[str, str, str], ...]:
        """Return target ids, labels, and tooltips for the New menu entries."""

        return (
            (
                'new_general_chat',
                _('New Chat with the AI Agent'),
                _('Analyze your data together with an AI Agent.'),
            ),
            (
                'new_topic_exploration',
                _('New topic exploration'),
                _('Explore a free-search topic together with the AI agent.'),
            ),
            (
                'new_text_analysis',
                _('New text analysis'),
                _('Analyse a piece of text from your empirical data together with the AI.'),
            ),
            (
                'new_code_analysis',
                _('New code analysis'),
                _('Analyze the data collected under a certain code together with the AI agent.'),
            ),
        )

    def _new_chat_menu_icon(self, target: str, *, highlighted: bool = True) -> QtGui.QIcon:
        """Return the icon for one New-menu target."""

        if target == 'new_general_chat':
            return general_chat_icon(self.app, highlighted=highlighted)
        if target == 'new_topic_exploration':
            return topic_exploration_icon(self.app, highlighted=highlighted)
        if target == 'new_text_analysis':
            return text_analysis_icon(self.app, highlighted=highlighted)
        if target == 'new_code_analysis':
            return code_analysis_icon(self.app, highlighted=highlighted)
        return QtGui.QIcon()

    def _create_new_chat_menu(self) -> tuple[QtWidgets.QMenu, dict[str, QtGui.QAction]]:
        """Build the New-session popup menu and return its actions by target id."""

        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(self.font)
        menu.setToolTipsVisible(True)
        action_map: dict[str, QtGui.QAction] = {}
        for target, label, tooltip in self._new_chat_menu_target_specs():
            action = menu.addAction(label)
            action.setIcon(self._new_chat_menu_icon(target))
            action.setToolTip(tooltip)
            action.setData(target)
            action_map[target] = action
        return menu, action_map

    def _new_chat_menu_global_pos(self) -> QtCore.QPoint:
        """Return the popup position for the New-session menu."""

        if self.ui.groupBox_ai_ribbon.isHidden():
            anchor = self.ui.toolButton_new_analysis
        elif self.ui.toolButton_new_chat.isVisible():
            anchor = self.ui.toolButton_new_chat
        else:
            anchor = self.ui.groupBox_ai_ribbon
        return anchor.mapToGlobal(anchor.rect().bottomLeft())

    def _trigger_new_chat_menu_target(self, target: str) -> bool:
        """Execute one New-session target by its link/menu id."""

        if target == 'new_text_analysis':
            self.new_text_analysis()
            return True
        if target == 'new_code_analysis':
            self.new_code_analysis()
            return True
        if target == 'new_topic_exploration':
            self.new_topic_exploration()
            return True
        if target == 'new_general_chat':
            self.new_general_chat('', '')
            return True
        return False

    def _trigger_new_chat_menu_action(self, action: QtGui.QAction) -> None:
        """Dispatch one clicked New-session menu action after the popup closes."""

        target = str(action.data() if action is not None and action.data() is not None else '').strip()
        if target == '':
            return
        QtCore.QTimer.singleShot(0, lambda t=target: self._trigger_new_chat_menu_target(t))

    def _popup_new_chat_menu(self, highlight_target: Optional[str] = None) -> None:
        """Show the New-session menu below the button and optionally highlight one entry."""

        if not ensure_ai_ready(self.app, _("AI Agent")):
            return
        if self._new_chat_popup_menu is not None:
            self._new_chat_popup_menu.close()
        menu, action_map = self._create_new_chat_menu()
        if highlight_target is not None and highlight_target not in action_map:
            raise ValueError(_('Unknown AI Agent New-menu target: ') + highlight_target)
        self._new_chat_popup_menu = menu
        menu.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        menu.installEventFilter(self)
        menu.triggered.connect(self._trigger_new_chat_menu_action)

        def cleanup_popup() -> None:
            if self._new_chat_popup_menu is menu:
                self._new_chat_popup_menu = None
            menu.deleteLater()

        menu.aboutToHide.connect(cleanup_popup)
        menu.popup(self._new_chat_menu_global_pos())
        if highlight_target is not None:
            menu.setActiveAction(action_map[highlight_target])
        elif len(action_map) > 0:
            menu.setActiveAction(next(iter(action_map.values())))
        menu.activateWindow()
        menu.setFocus(Qt.FocusReason.PopupFocusReason)

    def _show_ai_agent_link_error(self, link: str, details: str) -> None:
        """Show a visible warning when one AI-tab placeholder link cannot be handled."""

        msg = _('Cannot open link: ') + link + "\n\n" + details
        logger.warning(msg)
        Message(self.app, _('AI Agent'), msg, icon='warning').exec()

    def _use_ai_agent_tab_menu_links_as_actions(self) -> bool:
        """Return True when teaching popups should be replaced by direct actions."""

        menubar = getattr(getattr(self.main_window, 'ui', None), 'menubar', None)
        return platform.system() == "Darwin" and menubar is not None and menubar.isNativeMenuBar()

    def _dispatch_ai_agent_tab_link(self, link: str) -> bool:
        """Handle AI-tab-local qualcoder://ai_agent_tab/... links."""

        url = QtCore.QUrl(link)
        if not url.isValid() or url.scheme().casefold() != 'qualcoder':
            return False
        if url.host().casefold() != 'ai_agent_tab':
            return False

        link_path = [segment for segment in url.path().split('/') if segment]
        try:
            if len(link_path) == 1 and link_path[0] == 'new':
                if self._use_ai_agent_tab_menu_links_as_actions():
                    if self.ui.groupBox_ai_ribbon.isHidden():
                        raise ValueError(_('This menu is shown from the New button. Please use the New button at the bottom left.'))
                    raise ValueError(_('Choose an action in the New group on the ribbon.'))
                self._popup_new_chat_menu()
                return True
            if len(link_path) == 1 and link_path[0] == 'permissions':
                self.ui.comboBox_ai_permissions.showPopup()
                self.ui.comboBox_ai_permissions.setFocus(Qt.FocusReason.OtherFocusReason)
                return True
            if len(link_path) == 2 and link_path[0] == 'new':
                if self._use_ai_agent_tab_menu_links_as_actions():
                    if not self._trigger_new_chat_menu_target(link_path[1]):
                        raise ValueError(_('Unknown AI Agent New-menu target: ') + link_path[1])
                    return True
                self._popup_new_chat_menu(link_path[1])
                return True
            raise ValueError(_('Unsupported AI Agent tab link target.'))
        except ValueError as err:
            self._show_ai_agent_link_error(link, str(err))
            return True

    def _render_ai_agent_placeholder_html(self) -> str:
        """Render the AI Agent startup placeholder with current theme colors."""

        text_color = self.transcript.palette().color(QPalette.ColorRole.Text).name()
        doc_font_size = self.app.settings["docfontsize"]
        doc_font_family = self.app.settings.get("docfont", self.app.settings["font"])
        ai_enabled = self.app.settings.get("ai_enable", "False") == "True"
        return render_tab_info_markdown(
            ai_agent_tab_info(ai_enabled=ai_enabled),
            self.app.highlight_color(),
            text_color,
            doc_font_size,
            doc_font_family,
            heading_icon_name="mdi6.message-processing-outline",
            link_text_color=text_color,
        )

    def _is_agent_chat_type(self, analysis_type: str) -> bool:
        normalized = str(analysis_type if analysis_type is not None else '').strip().lower()
        return normalized in ('general chat', 'agent chat', 'topic_exploration', 'code_analysis', 'text_analysis')

    def _display_chat_type_label(self, analysis_type: str, preserve_legacy_general: bool = False) -> str:
        normalized = str(analysis_type if analysis_type is not None else '').strip().lower()
        raw_value = str(analysis_type if analysis_type is not None else '').strip()
        if normalized == 'general chat' and preserve_legacy_general:
            return raw_value or 'general chat'
        if normalized == 'agent chat':
            return _('AI Agent Chat')
        if normalized == 'code_analysis':
            return _('Code analysis')
        if normalized == 'code chat':
            return _('Code analysis (legacy)')
        if normalized == 'text_analysis':
            return _('Text analysis')
        if normalized == 'text chat':
            return _('Text analysis (legacy)')
        if normalized == 'topic_exploration':
            return _('Topic exploration')
        if normalized == 'topic chat':
            return _('Topic exploration (legacy)')
        return raw_value

    def _empty_agent_chat_alias(self) -> str:
        return _('New Agent Chat')

    def _display_chat_name(self, name: str, analysis_type: str) -> str:
        clean_name = str(name if name is not None else '').strip()
        if clean_name == '' and self._is_agent_chat_type(analysis_type):
            return self._empty_agent_chat_alias()
        return clean_name

    def _current_ai_profile_name(self) -> str:
        try:
            author = str(self.app.ai_models[int(self.app.settings['ai_model_index'])]['name']).strip()
        except Exception:
            author = ''
        return author or 'unknown'

    def _normalize_ai_profile_author(self, author: str = '', chat_idx: Optional[int] = None,
                                     fallback_to_current: bool = False) -> str:
        """Resolve display/storage author names for AI messages."""

        raw_author = str(author if author is not None else '').strip()
        if raw_author != '' and raw_author not in ('ai_agent', 'mcp_server', 'system_event'):
            return raw_author

        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx is not None and chat_idx >= 0:
            snapshot = str(self._chat_ai_profile_snapshots.get(int(chat_idx), '')).strip()
            if snapshot != '':
                return snapshot

        if fallback_to_current:
            return self._current_ai_profile_name()
        return 'unknown'

    def _capture_chat_ai_profile_snapshot(self, chat_idx: Optional[int] = None) -> str:
        """Freeze the currently selected AI profile for one chat run."""

        if chat_idx is None:
            chat_idx = self.current_chat_idx
        author = self._current_ai_profile_name()
        if chat_idx is not None and chat_idx >= 0:
            self._chat_ai_profile_snapshots[int(chat_idx)] = author
        return author

    def _clear_chat_ai_profile_snapshot(self, chat_idx: Optional[int] = None) -> None:
        """Remove a previously frozen AI profile snapshot for one chat."""

        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx is None or chat_idx < 0:
            return
        self._chat_ai_profile_snapshots.pop(int(chat_idx), None)

    def _message_heading_html(self, heading_text: str) -> str:
        safe_heading = html_lib.escape(str(heading_text if heading_text is not None else ""))
        return f'<div style="margin-top: 6px;">⦿ <b>{safe_heading}</b></div>'

    def _ai_agent_heading_html(self, author: str = '', chat_idx: Optional[int] = None,
                               fallback_to_current: bool = False) -> str:
        display_author = self._normalize_ai_profile_author(
            author,
            chat_idx=chat_idx,
            fallback_to_current=fallback_to_current,
        )
        return self._message_heading_html(f'{_("AI Agent")} ({display_author}):')
            
    def fill_chat_list(self):
        self.chat_list_model.clear()
        self.get_chat_list()
        for i in range(len(self.chat_list)):
            chat = self.chat_list[i]
            id_, name, analysis_type, summary, date, analysis_prompt = chat
            tooltip_text = self._chat_tooltip_text(chat)

            icon = self._chat_list_icon(analysis_type)
            if icon is None:
                continue

            item = QStandardItem(icon, self._display_chat_name(name, analysis_type))
            item.setToolTip(tooltip_text)
            item.setEditable(True)
            self.chat_list_model.appendRow(item)
        if self.current_chat_idx >= len(self.chat_list):
            self.current_chat_idx = len(self.chat_list) - 1
        self._set_chat_list_current_row(self.current_chat_idx)
        self.chat_list_selection_changed(force_update=True)

    def _chat_list_icon(self, analysis_type: str | None) -> QtGui.QIcon | None:
        """Return the chat icon for a current or legacy analysis type."""
        normalized_type = str(analysis_type).strip().lower()
        if normalized_type == 'code_analysis' or analysis_type == 'code chat':
            return code_analysis_icon(self.app, highlighted=False)
        if normalized_type == 'text_analysis' or analysis_type == 'text chat':
            return text_analysis_icon(self.app, highlighted=False)
        if normalized_type == 'topic_exploration' or analysis_type == 'topic chat':
            return topic_exploration_icon(self.app, highlighted=False)
        if self._is_agent_chat_type(analysis_type):
            return general_chat_icon(self.app, highlighted=False)
        return None

    def _chat_tooltip_text(self, chat):
        """Build tooltip text for a chat list item."""

        id_, name, analysis_type, summary, date, analysis_prompt = chat
        display_name = self._display_chat_name(name, analysis_type)
        display_type = self._display_chat_type_label(analysis_type, preserve_legacy_general=True)
        if not self._is_agent_chat_type(analysis_type):
            return f"{display_name}\nType: {display_type}\nSummary: {summary}\nDate: {date}\nPrompt: {analysis_prompt}"
        return f"{display_name}\nType: {display_type}\nSummary: {summary}\nDate: {date}"

    def _refresh_chat_list_item(self, row: int) -> None:
        """Refresh one visible chat-list entry from self.chat_list."""

        if row < 0 or row >= len(self.chat_list):
            return
        item = self.chat_list_model.item(row)
        if item is None:
            return
        chat = self.chat_list[row]
        display_name = self._display_chat_name(chat[1], chat[2])
        self._is_updating_chat_title_item = True
        try:
            item.setText(display_name)
            item.setToolTip(self._chat_tooltip_text(chat))
        finally:
            self._is_updating_chat_title_item = False

    def _refresh_chat_name_views(self):
        """Force visible chat-title widgets to repaint after a model update."""

        self.ui.listView_chats.viewport().update()
        self.ui.listView_chats.update()
        self.ui.comboBox_ai_chats.view().viewport().update()
        self.ui.comboBox_ai_chats.view().update()
        self.ui.comboBox_ai_chats.update()

    def _create_text_input_dialog(self, title: str, label: str, text: str) -> QtWidgets.QInputDialog:
        """Create the standard styled text input dialog for embedded AI chat usage."""

        dialog = QtWidgets.QInputDialog(self.main_window)
        dialog.setStyleSheet(f"* {{font-size:{self.app.settings['fontsize']}pt}} ")
        dialog.setWindowTitle(title)
        dialog.setWindowFlags(dialog.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        dialog.setWindowModality(QtCore.Qt.WindowModality.ApplicationModal)
        dialog.setModal(True)
        dialog.setInputMode(QtWidgets.QInputDialog.InputMode.TextInput)
        dialog.setLabelText(label)
        dialog.setTextValue(text)
        dialog.resize(320, 20)
        return dialog

    def _rename_chat_at_row(self, row: int, new_name: str) -> bool:
        """Persist a new title for the chat at the given row."""

        if row < 0 or row >= len(self.chat_list):
            return False
        clean_name = str(new_name).strip()
        if clean_name == '':
            Message(self.app, _('AI Agent'), _('Please enter a chat title.'), icon='warning').exec()
            return False
        chat = self.chat_list[row]
        chat_id = chat[0]
        if clean_name == chat[1]:
            return False
        cursor = self.chat_history_conn.cursor()
        cursor.execute('UPDATE chats SET name = ? WHERE id = ?', (clean_name, chat_id))
        self.chat_history_conn.commit()
        self._emit_project_table_changes(["chats"])
        updated_chat = (chat[0], clean_name, chat[2], chat[3], chat[4], chat[5])
        self.chat_list[row] = updated_chat
        self._refresh_chat_list_item(row)
        self._refresh_chat_name_views()
        self.update_chat_window()
        return True

    def _clear_stream_preview_buffers(self):
        """Clear transient streamed-preview text without touching persisted chat history."""

        self._cancel_pending_stream_render()
        run_id = str(getattr(self, 'current_streaming_run_id', '')).strip()
        self.current_streaming_run_id = ''
        ai = getattr(self.app, 'ai', None)
        if ai is not None:
            try:
                if run_id != '':
                    ai.clear_streaming_output(run_id)
            except Exception:
                pass

    def _schedule_stream_render(self):
        """Coalesce streaming UI refreshes to avoid re-rendering on every chunk."""

        self.ai_stream_render_pending = True
        if not self.ai_stream_render_timer.isActive():
            self.ai_stream_render_timer.start(300)

    def _cancel_pending_stream_render(self):
        """Cancel any deferred streaming UI refresh."""

        self.ai_stream_render_pending = False
        self._rendered_stream_preview = ''
        if self.ai_stream_render_timer.isActive():
            self.ai_stream_render_timer.stop()

    def _flush_stream_render(self):
        """Apply one deferred streaming UI refresh."""

        if not self.ai_stream_render_pending:
            return
        if self.is_updating_chat_window:
            self.ai_stream_render_timer.start(300)
            return
        self.ai_stream_render_pending = False
        preview = self._stream_preview_text()
        if preview != self._rendered_stream_preview:
            self.update_chat_window(focus_input=False, stream_preview=preview)

    def _stream_preview_text(self) -> str:
        """Return the visible preview for the active chat."""

        run_id = getattr(self, 'current_streaming_run_id', '')
        if not run_id or self.current_chat_idx != self.current_streaming_chat_idx:
            return ''
        output = self.app.ai.get_streaming_output(run_id)
        if not output:
            return ''
        text = strip_think_blocks(output)
        if text != output and not text.strip():
            return _('Thinking...')
        return self.replace_references(text, streaming=True)

    def _schedule_chat_window_refresh(self):
        """Coalesce chat-window refreshes for MCP progress updates."""

        self._chat_window_refresh_pending = True
        if not self._chat_window_refresh_timer.isActive():
            self._chat_window_refresh_timer.start(150)

    def _flush_chat_window_refresh(self):
        """Apply one deferred chat-window refresh."""

        if not self._chat_window_refresh_pending:
            return
        if self.is_updating_chat_window:
            self._chat_window_refresh_timer.start(150)
            return
        self._chat_window_refresh_pending = False
        self.history_update_message_list()
        self.update_chat_window(focus_input=False)

    def _flush_user_message_before_ai_start(self, chat_idx: Optional[int] = None) -> None:
        """Render a freshly added user message before starting AI work."""

        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx != self.current_chat_idx or chat_idx < 0:
            return
        self.update_chat_window()
        self.transcript.repaint()
        self.ui.scrollArea_ai_output.viewport().repaint()
        QtWidgets.QApplication.processEvents()

    def _chat_scope_active(self, chat_idx=None) -> bool:
        if chat_idx is None:
            chat_idx = self.current_chat_idx
        ai = getattr(self.app, 'ai', None)
        if ai is None or chat_idx is None or chat_idx < 0:
            return False
        if hasattr(ai, 'has_active_runs'):
            try:
                return bool(ai.has_active_runs('chat', chat_idx))
            except Exception:
                return False
        return False

    def _chat_scope_status(self, chat_idx=None) -> str:
        if chat_idx is None:
            chat_idx = self.current_chat_idx
        ai = getattr(self.app, 'ai', None)
        if ai is None or chat_idx is None or chat_idx < 0:
            return 'idle'
        if hasattr(ai, 'get_scope_status'):
            try:
                return str(ai.get_scope_status('chat', chat_idx)).strip() or 'idle'
            except Exception:
                return 'idle'
        return 'idle'

    def _cancel_chat_scope(self, chat_idx=None, ask: bool = False) -> bool:
        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx is None or chat_idx < 0:
            return True
        ai = getattr(self.app, 'ai', None)
        if ai is None:
            return True
        if not self._chat_scope_active(chat_idx):
            return True
        if ask:
            msg = _('Do you really want to cancel the AI operation?')
            msg_box = Message(self.app, 'AI Cancel', msg)
            msg_box.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No)
            reply = msg_box.exec()
            if reply == QtWidgets.QMessageBox.StandardButton.No:
                return False
        if hasattr(ai, 'cancel_scope'):
            success = bool(ai.cancel_scope('chat', chat_idx, wait_ms=5000))
        else:
            success = bool(ai.cancel(ask=False))
        if ask and not success:
            msg = _('The AI operation could not be aborted immediately. It may take a moment for the AI to be ready again.')
            Message(self.app, 'AI Cancel', msg).exec()
        self._clear_stream_preview_buffers()
        return success

    def new_chat(self, name: str, analysis_type: str, summary: str, analysis_prompt: str) -> None:
        if self.chat_history_conn is None:
            if self.app.project_path == "":
                Message(self.app, _('AI Agent'), _('No project open.'), "warning").exec()
                return
            self.init_ai_chat()
        self._clear_stream_preview_buffers()
        if analysis_type in ("text_analysis", "topic_exploration", "code_analysis"):
            # Store a single paragraph for new analyses. Existing summaries keep their original structure.
            summary = " ".join(line.strip() for line in summary.splitlines() if line.strip())
        date = datetime.now()
        date_text = date.strftime('%Y-%m-%d %H:%M:%S')
        cursor = self.chat_history_conn.cursor()
        cursor.execute('''INSERT INTO chats (name, analysis_type, summary, date, analysis_prompt)
                            VALUES (?, ?, ?, ?, ?)''', (name, analysis_type, summary, date_text, analysis_prompt))
        self.chat_history_conn.commit()
        self._emit_project_table_changes(["chats"])
        self.current_chat_idx = -1
        self.fill_chat_list()
        # select new chat
        self.current_chat_idx = self.find_chat_idx(cursor.lastrowid)
        self._set_chat_list_current_row(self.current_chat_idx)
        self.ai_output_autoscroll = True
        self.chat_list_selection_changed()

    def _can_start_general_chat(self) -> bool:
        """Return whether a general AI chat session can be started now."""

        if not ensure_ai_ready(self.app, _("AI Agent")):
            return False
        if self.app.project_name == "":
            msg = _('No project open.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return False
        if self.app.settings['ai_enable'] != 'True':
            msg = _('The AI is disabled. Go to "AI > Setup Wizard" first.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return False
        return True

    def _start_general_chat_session(self, name='', summary='') -> Optional[int]:
        """Create one base AI agent session and return its chat index."""

        self.new_chat(str(name if name is not None else ''), 'agent chat', summary, '')
        system_prompt = self._general_chat_base_system_prompt()
        self.ai_text_doc_id = None
        self.process_message('system', system_prompt)
        self.update_chat_window()
        return self.current_chat_idx

    def new_general_chat(self, name='', summary=''):
        """Start one plain AI agent chat without extra bootstrap prompts."""

        if not self._can_start_general_chat():
            return
        self._start_general_chat_session(name, summary)

    def new_project_ai_readiness_chat(self) -> None:
        """Start an MCP-backed agent chat using the project AI-readiness prompt."""

        if not self._can_start_general_chat():
            return
        prompt_name = "Check-project-AI-readiness"
        readiness_prompt = self.agent_prompts_catalog.get_prompt(prompt_name)
        if readiness_prompt is None:
            msg = _('The AI-readiness prompt "Check-project-AI-readiness.md" could not be found.')
            Message(self.app, _('AI Agent'), msg, "warning").exec()
            return

        chat_idx = self._start_general_chat_session(_('Project AI readiness check'), '')
        if chat_idx is None or chat_idx < 0:
            return

        self._persist_agent_prompt_record(chat_idx, readiness_prompt, activation_source='bootstrap')
        self.history_add_message(
            'instruct',
            '',
            'Perform the activated project AI-readiness assessment now.',
            chat_idx,
        )
        messages = self.history_get_ai_messages_compacted()
        self._start_mcp_agent_worker(messages, chat_idx, self._mcp_general_chat_worker)
        self.update_chat_window()

    def _support_chat_prompt_name(self) -> str:
        """Return the internal prompt name for Help-menu support sessions."""

        return "_help"

    def _support_chat_opening_instruction(self) -> str:
        """Return the one-shot instruction that triggers the opening support question."""

        current_language = str(self.app.ai.get_curr_language()).strip()
        if current_language == "":
            current_language = "English"
        return (
            "This is a QualCoder support conversation started from the Help menu. "
            f'The current conversation language is "{current_language}". '
            "Ask exactly one short opening question equivalent to "
            '"How can I help you with QualCoder?" in that language. '
            'Use a direct, informal form of address.'
            "Do not add anything else."
        )

    def new_help_support_chat(self):
        """Start one Help-menu AI support session with support-specific bootstrap context."""

        if not self._can_start_general_chat():
            return
        support_prompt = self.agent_prompts_catalog.get_internal_prompt(self._support_chat_prompt_name())
        if support_prompt is None:
            msg = _('The internal AI support prompt "_help.md" could not be found.')
            Message(self.app, _('AI Agent'), msg, "warning").exec()
            return

        chat_idx = self._start_general_chat_session('', '')
        if chat_idx is None or chat_idx < 0:
            return

        self._persist_agent_prompt_record(chat_idx, support_prompt, activation_source='bootstrap')
        self.process_message('instruct', self._support_chat_opening_instruction(), chat_idx)

    def _agent_base_prompt_name(self) -> str:
        return "_agent"

    def _ai_permissions_label(self) -> str:
        """Return the current AI permissions label used in agent instructions."""

        ai_permissions = self.app.settings.get('ai_permissions', 1)
        return self._ai_permissions_label_for_value(ai_permissions)

    def _ai_permissions_label_for_value(self, ai_permissions: int) -> str:
        """Return the display label for one AI permissions value."""

        labels = {
            0: 'Read-only',
            1: 'Sandboxed',
            2: 'Full access',
        }
        return labels.get(ai_permissions, 'Sandboxed')

    def _log_ai_permissions_env_update(self, old_value: int, new_value: int) -> None:
        """Persist one hidden synthetic chat event for an AI permissions change."""

        if self.current_chat_idx < 0 or self.current_chat_idx >= len(self.chat_list):
            return
        analysis_type = str(self.chat_list[self.current_chat_idx][2])
        if not self._is_agent_chat_type(analysis_type):
            return
        old_label = self._ai_permissions_label_for_value(old_value)
        new_label = self._ai_permissions_label_for_value(new_value)
        if old_label == new_label:
            return
        content = 'System event: AI Permissions changed from "{old}" to "{new}".'.format(
            old=old_label,
            new=new_label,
        )
        self.process_message('env_update', content, self.current_chat_idx)

    def _log_agent_env_update(self, content: str, chat_idx=None) -> None:
        """Persist one hidden synthetic environment event for agent chats."""

        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx is None or chat_idx < 0 or chat_idx >= len(self.chat_list):
            return
        analysis_type = str(self.chat_list[chat_idx][2])
        if not self._is_agent_chat_type(analysis_type):
            return
        event_text = str(content if content is not None else '').strip()
        if event_text == '':
            return

        curr_chat_id = self.chat_list[chat_idx][0]
        cursor = self.chat_history_conn.cursor()
        cursor.execute(
            "SELECT msg_author, msg_content FROM chat_messages "
            "WHERE chat_id=? AND msg_type='env_update' ORDER BY id DESC LIMIT 1",
            (curr_chat_id,),
        )
        row = cursor.fetchone()
        if row is not None:
            prev_author = '' if row[0] is None else str(row[0])
            prev_content = '' if row[1] is None else str(row[1]).strip()
            if prev_author == 'system_event' and prev_content == event_text:
                return

        self.process_message('env_update', event_text, chat_idx)

    def _log_chat_canceled_env_update(self, chat_idx=None, partial_response: bool = False) -> None:
        """Persist one hidden event stating that the previous assistant turn was canceled."""

        if partial_response:
            content = (
                'System event: The previous assistant turn was canceled by the user before completion. '
                'If a partial assistant response is present in the conversation, treat it as unfinished unless '
                'the user asks you to continue it.'
            )
        else:
            content = (
                'System event: The previous assistant turn was canceled by the user before completion and did not finish.'
            )
        self._log_agent_env_update(content, chat_idx)

    def _render_agent_prompt_content(self, content: str, extra_context: Optional[Dict[str, Any]] = None) -> str:
        """Replace supported runtime placeholders in one internal agent prompt."""

        if content == "":
            return ""

        template_context = {
            "CURRENT_DATE": datetime.now().date().isoformat(),
            "AI_PERMISSIONS": self._ai_permissions_label(),
            "AI_LANGUAGE": self.app.ai.get_curr_language(),
        }
        if isinstance(extra_context, dict):
            for key, value in extra_context.items():
                normalized_key = str(key if key is not None else "").strip()
                if normalized_key == "":
                    continue
                template_context[normalized_key] = str(value if value is not None else "")

        def replace_placeholder(match: re.Match) -> str:
            placeholder_key = match.group(1)
            return template_context.get(placeholder_key, match.group(0))

        return re.sub(r"\{\{([A-Z0-9_]+)\}\}", replace_placeholder, content)

    def _load_internal_prompt_text(self, name: str, extra_context: Optional[Dict[str, Any]] = None) -> str:
        """Load one required internal prompt file and render its placeholders."""

        prompt_name = str(name if name is not None else "").strip()
        prompt = self.agent_prompts_catalog.get_internal_prompt(prompt_name)
        if prompt is None:
            raise FileNotFoundError(f'Missing internal AI prompt file: "{prompt_name}.md"')
        return self._render_agent_prompt_content(
            str(prompt.content if prompt.content is not None else ""),
            extra_context=extra_context,
        )

    def _render_base_agent_prompt_record(self, prompt: AgentPromptRecord) -> str:
        """Render prompt content for inclusion in the rebuilt agent base system prompt."""

        content = str(prompt.content if prompt.content is not None else "").strip()
        if content == "":
            return ""
        if prompt.is_internal:
            return self._render_agent_prompt_content(content)
        return content

    def _collect_agent_base_prompt_context(self) -> Tuple[str, set[str]]:
        """Build the current agent base prompt and track which prompts it already includes."""

        sections: List[str] = []
        included_prompt_keys: set[str] = set()

        base_prompt = self.agent_prompts_catalog.get_internal_prompt(self._agent_base_prompt_name())
        if base_prompt is not None:
            for prompt in self.agent_prompts_catalog.expand_prompt_references([base_prompt], include_internal=True):
                prompt_key = prompt_name_key(prompt.name)
                if prompt_key == "" or prompt_key in included_prompt_keys:
                    continue
                included_prompt_keys.add(prompt_key)
                prompt_text = self._render_base_agent_prompt_record(prompt)
                if prompt_text != "":
                    sections.append(prompt_text)

        project_memo = extract_ai_memo(self.app.get_project_memo())
        if project_memo.strip() != "":
            for prompt in self.agent_prompts_catalog.resolve_prompt_references(project_memo):
                prompt_key = prompt_name_key(prompt.name)
                if prompt_key == "" or prompt_key in included_prompt_keys:
                    continue
                included_prompt_keys.add(prompt_key)
                prompt_text = self._render_base_agent_prompt_record(prompt)
                if prompt_text != "":
                    sections.append(prompt_text)

            sections.append(
                '# Project memo\n\n'
                'The following block is the current user-authored QualCoder project memo. '
                'It contains background information about the research project that you are working on.\n\n'
                '<project_memo>\n'
                + project_memo
                + '\n</project_memo>'
            )
        else:
            sections.append('# Project memo\n\nThe project memo is currently empty.')

        return '\n\n'.join(section for section in sections if section != ""), included_prompt_keys

    def _general_chat_base_system_prompt(self) -> str:
        """Build the base system prompt for the AI agent chat from _agent.md + project memo."""

        base_prompt, _ = self._collect_agent_base_prompt_context()
        if base_prompt == "":
            return self.app.ai.get_default_system_prompt()
        return base_prompt

    def _mcp_base_system_prompt(self) -> str:
        """Return the stable base system prompt for MCP-backed agent chats."""

        return self._general_chat_base_system_prompt().strip()

    def _build_mcp_combined_system_prompt(self, phase_prompt: str) -> str:
        """Format one phase-specific MCP task contract as a standalone system prompt."""

        phase_text = str(phase_prompt if phase_prompt is not None else "").strip()
        if phase_text == "":
            return ""
        return "# Current task contract\n\n" + phase_text

    def _resolve_turn_agent_prompts(self, user_message: str) -> List[AgentPromptRecord]:
        """Resolve explicit `/name` prompt references from one user message."""

        return [
            prompt for prompt in self.agent_prompts_catalog.resolve_prompt_references(user_message)
            if self.agent_prompts_catalog.prompt_type_from_name(prompt.name) != "search"
        ]

    def _build_persistent_agent_prompt_message(self, prompt: AgentPromptRecord, activation_source: str = 'user') -> str:
        """Format one persistent prompt message for replay in future agent turns."""

        prompt_label = '/' + str(prompt.name if prompt.name is not None else '').strip('/')
        if activation_source == 'bootstrap':
            header = (
                f'QualCoder activated the internal prompt "{prompt_label}" for this conversation. '
                "Treat the following text as supplemental instructions for the rest of this conversation."
            )
        else:
            header = (
                f'The user explicitly activated the prompt "{prompt_label}" in this conversation. '
                "Treat the following text as supplemental instructions for the rest of this conversation."
            )
        content = str(prompt.content if prompt.content is not None else "").strip()
        if prompt.is_internal:
            content = self._render_agent_prompt_content(content)
        if content == "":
            content = "(empty prompt)"
        return header + "\n\n" + content

    def _build_turn_prompt_message(self, prompt: AgentPromptRecord) -> str:
        """Format one user-loaded prompt as persistent supplemental instructions."""

        return self._build_persistent_agent_prompt_message(prompt, activation_source='user')

    def _persist_explicit_agent_prompts(self, chat_idx: int, user_message: str) -> List[AgentPromptRecord]:
        """Persist newly activated explicit prompts so they remain active in later turns."""

        prompts = self._resolve_turn_agent_prompts(user_message)
        if len(prompts) == 0:
            return []

        base_prompt_keys: set[str] = set()
        if 0 <= chat_idx < len(self.chat_list) and self._is_agent_chat_type(self.chat_list[chat_idx][2]):
            _, base_prompt_keys = self._collect_agent_base_prompt_context()

        latest_prompt_content: Dict[str, str] = {}
        for msg in reversed(self.chat_msg_list):
            if len(msg) < 5 or str(msg[2]) != 'prompt':
                continue
            prompt_name = str(msg[3] if msg[3] is not None else '').strip()
            if prompt_name == "" or prompt_name in latest_prompt_content:
                continue
            latest_prompt_content[prompt_name] = str(msg[4] if msg[4] is not None else '')

        loaded_prompts: List[AgentPromptRecord] = []
        for prompt in prompts:
            prompt_key = prompt_name_key(prompt.name)
            if prompt_key == '' or prompt_key in base_prompt_keys:
                continue
            prompt_message = self._build_turn_prompt_message(prompt)
            if latest_prompt_content.get(prompt.name, None) == prompt_message:
                continue
            self.history_add_message('prompt', prompt.name, prompt_message, chat_idx)
            loaded_prompts.append(prompt)
        return loaded_prompts

    def _persist_agent_prompt_record(self, chat_idx: int, prompt: AgentPromptRecord,
                                     activation_source: str = 'user') -> None:
        """Persist one selected prompt as active chat context for future agent turns."""

        if prompt is None or chat_idx < 0 or chat_idx >= len(self.chat_list):
            return
        prompt_name = str(prompt.name if prompt.name is not None else '').strip()
        if prompt_name == '':
            return
        prompt_message = self._build_persistent_agent_prompt_message(prompt, activation_source=activation_source)
        latest_prompt_content: Optional[str] = None
        for msg in reversed(self.chat_msg_list):
            if len(msg) < 5 or str(msg[2]) != 'prompt':
                continue
            if str(msg[3] if msg[3] is not None else '').strip() != prompt_name:
                continue
            latest_prompt_content = str(msg[4] if msg[4] is not None else '')
            break
        if latest_prompt_content == prompt_message:
            return
        self.history_add_message('prompt', prompt_name, prompt_message, chat_idx)

    def _selected_sources(self, file_ids: List[int]) -> List[Tuple[int, str]]:
        """Return ordered `(source_id, source_name)` tuples for the selected file ids."""

        normalized_ids: List[int] = []
        for raw in list(file_ids or []):
            try:
                file_id = int(raw)
            except Exception:
                continue
            if file_id > 0:
                normalized_ids.append(file_id)
        normalized_ids = list(dict.fromkeys(normalized_ids))
        if len(normalized_ids) == 0:
            return []
        placeholders = ",".join(["?"] * len(normalized_ids))
        db_path = os.path.join(self.app.project_path, 'data.qda')
        conn = sqlite3.connect(db_path)
        try:
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT id, name FROM source WHERE id IN ({placeholders}) ORDER BY CASE id "
                + " ".join(f"WHEN ? THEN {idx}" for idx in range(len(normalized_ids)))
                + " ELSE 999999 END",
                tuple(normalized_ids + normalized_ids),
            )
            rows = cursor.fetchall()
        except Exception:
            return []
        finally:
            conn.close()
        selected_sources: List[Tuple[int, str]] = []
        for row in rows:
            if row is None or len(row) < 2:
                continue
            try:
                source_id = int(row[0])
            except Exception:
                continue
            source_name = str(row[1] if row[1] is not None else '').strip()
            if source_id <= 0 or source_name == '':
                continue
            selected_sources.append((source_id, source_name))
        return selected_sources

    def _selected_source_names(self, file_ids: List[int]) -> List[str]:
        """Return ordered source names for the selected file ids."""

        return [source_name for _source_id, source_name in self._selected_sources(file_ids)]

    def _selected_cases(self, case_ids: List[int]) -> List[Tuple[int, str]]:
        """Return ordered `(case_id, case_name)` tuples for the selected case ids."""

        normalized_ids: List[int] = []
        for raw in list(case_ids or []):
            try:
                case_id = int(raw)
            except Exception:
                continue
            if case_id > 0:
                normalized_ids.append(case_id)
        normalized_ids = list(dict.fromkeys(normalized_ids))
        if len(normalized_ids) == 0:
            return []
        placeholders = ",".join(["?"] * len(normalized_ids))
        db_path = os.path.join(self.app.project_path, 'data.qda')
        conn = sqlite3.connect(db_path)
        try:
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT caseid, name FROM cases WHERE caseid IN ({placeholders}) ORDER BY CASE caseid "
                + " ".join(f"WHEN ? THEN {idx}" for idx in range(len(normalized_ids)))
                + " ELSE 999999 END",
                tuple(normalized_ids + normalized_ids),
            )
            rows = cursor.fetchall()
        except Exception:
            return []
        finally:
            conn.close()
        selected_cases: List[Tuple[int, str]] = []
        for row in rows:
            if row is None or len(row) < 2:
                continue
            try:
                case_id = int(row[0])
            except Exception:
                continue
            case_name = str(row[1] if row[1] is not None else '').strip()
            if case_id <= 0 or case_name == '':
                continue
            selected_cases.append((case_id, case_name))
        return selected_cases

    def _topic_exploration_scope_env_update(self, topic_name: str, topic_description: str,
                                            file_ids: List[int], filter_info: Optional[Dict[str, Any]] = None) -> str:
        """Build one durable scope note for topic exploration agent chats."""

        topic_text = str(topic_name if topic_name is not None else '').strip()
        description_text = str(topic_description if topic_description is not None else '').strip()
        normalized_file_ids: List[int] = []
        for raw in list(file_ids or []):
            try:
                file_id = int(raw)
            except Exception:
                continue
            if file_id > 0 and file_id not in normalized_file_ids:
                normalized_file_ids.append(file_id)
        selected_sources = self._selected_sources(normalized_file_ids)
        source_names = [source_name for _source_id, source_name in selected_sources]
        source_count = len(normalized_file_ids)
        filter_info = dict(filter_info) if isinstance(filter_info, dict) else {}
        no_file_filter = bool(filter_info.get("no_file_filter", False))
        no_case_filter = bool(filter_info.get("no_case_filter", False))
        has_attribute_filter = bool(filter_info.get("has_attribute_filter", False))
        selected_cases = self._selected_cases(list(filter_info.get("selected_case_ids", []) or []))
        case_names = [str(name).strip() for name in list(filter_info.get("selected_case_names", []) or []) if str(name).strip() != ""]
        no_filters = no_file_filter and no_case_filter and not has_attribute_filter

        lines = [
            'System event: This AI agent chat was started in topic exploration mode.',
            f'Focus topic: "{topic_text}".',
        ]
        if description_text != '':
            lines.append('User description: ' + description_text)
        if no_filters:
            lines.append('Selected material: The whole project text corpus is in scope. No file, case, or attribute filters were applied.')
        else:
            material_parts: List[str] = []
            if no_file_filter:
                material_parts.append('No explicit file filter.')
            else:
                material_parts.append('An explicit file filter is active.')
            if len(case_names) > 0:
                material_parts.append('Selected case(s): ' + ", ".join(case_names) + '.')
            elif no_case_filter:
                material_parts.append('No case filter.')
            if has_attribute_filter:
                material_parts.append('An attribute filter is active.')
            if len(source_names) == 0:
                material_parts.append('The resulting material selection is restricted to a subset of the project documents.')
            else:
                preview = ", ".join(source_names[:8])
                if len(source_names) > 8:
                    preview += ', ...'
                material_parts.append(f'Resulting documents ({source_count}): {preview}.')
            lines.append('Selected material: ' + " ".join(material_parts))
            if len(selected_sources) > 0:
                doc_scope_preview = "; ".join(
                    f'{source_name} [id={source_id}]'
                    for source_id, source_name in selected_sources[:40]
                )
                if len(selected_sources) > 40:
                    doc_scope_preview += f'; ... ({len(selected_sources) - 40} more)'
                lines.append('Document id map for the current material scope: ' + doc_scope_preview + '.')
            if len(selected_cases) > 0:
                case_scope_preview = "; ".join(
                    f'{case_name} [id={case_id}]'
                    for case_id, case_name in selected_cases[:40]
                )
                if len(selected_cases) > 40:
                    case_scope_preview += f'; ... ({len(selected_cases) - 40} more)'
                lines.append('Case id map for the current material scope: ' + case_scope_preview + '.')
        lines.append('For the initial exploration turn, keep retrieval within the user-selected material described above.')
        lines.append('After that first turn, the scope may be expanded if this seems helpful and the user agrees.')
        return "\n".join(lines)

    def _topic_exploration_filter_summary(self, file_ids: List[int],
                                          filter_info: Optional[Dict[str, Any]] = None,
                                          *, localize: bool = True) -> str:
        """Build a material/filter summary for display or model context."""
        translate = _ if localize else N_

        normalized_file_ids: List[int] = []
        for raw in list(file_ids or []):
            try:
                file_id = int(raw)
            except Exception:
                continue
            if file_id > 0 and file_id not in normalized_file_ids:
                normalized_file_ids.append(file_id)
        source_names = self._selected_source_names(normalized_file_ids)
        source_count = len(normalized_file_ids)
        filter_info = dict(filter_info) if isinstance(filter_info, dict) else {}
        no_file_filter = bool(filter_info.get("no_file_filter", False))
        no_case_filter = bool(filter_info.get("no_case_filter", False))
        has_attribute_filter = bool(filter_info.get("has_attribute_filter", False))
        case_names = [str(name).strip() for name in list(filter_info.get("selected_case_names", []) or []) if str(name).strip() != ""]

        if no_file_filter and no_case_filter and not has_attribute_filter:
            return translate(N_('Whole project corpus (no file, case, or attribute filters).'))

        parts: List[str] = []
        if not no_file_filter:
            parts.append(translate(N_('explicit file filter')))
        if len(case_names) > 0:
            parts.append(translate(N_('case(s): {}')).format(", ".join(case_names)))
        elif not no_case_filter:
            parts.append(translate(N_('case filter')))
        if has_attribute_filter:
            parts.append(translate(N_('attribute filter')))

        details = ", ".join(parts)
        if details == "":
            details = translate(N_('restricted material selection'))

        if len(source_names) == 0:
            return translate(N_('{}; resulting document subset.')).format(details[:1].upper() + details[1:])

        preview = ", ".join(source_names[:8])
        if len(source_names) > 8:
            preview += ', ...'
        return translate(N_('{}; documents ({}): {}')).format(
            details[:1].upper() + details[1:],
            source_count,
            preview,
        )

    def _topic_exploration_bootstrap_contract(self, topic_name: str, topic_description: str,
                                              prompt: AgentPromptRecord) -> str:
        """Build the task contract for the first topic-exploration turn before normal agent finalization."""

        topic_text = str(topic_name if topic_name is not None else '').strip()
        description_text = str(topic_description if topic_description is not None else '').strip()
        prompt_name = str(prompt.name if prompt is not None and prompt.name is not None else '').strip()
        if description_text == '':
            description_text = '(no description provided)'
        return self._load_internal_prompt_text(
            "topic-exploration/_bootstrap",
            {
                "TOPIC_NAME": topic_text,
                "DESCRIPTION_TEXT": description_text,
                "PROMPT_NAME": prompt_name,
            },
        )

    def _topic_exploration_vector_search_uri(self, topic_name: str, topic_description: str, file_ids: List[int],
                                             case_ids: Optional[List[int]] = None) -> str:
        """Build the MCP vector-search URI used to bootstrap one topic exploration chat."""

        query_variants = self.app.ai.generate_code_descriptions(topic_name, topic_description)
        normalized_queries: List[str] = []
        seen_queries: set[str] = set()
        for candidate in list(query_variants or []):
            text = str(candidate if candidate is not None else '').strip()
            if text == '':
                continue
            key = text.casefold()
            if key in seen_queries:
                continue
            seen_queries.add(key)
            normalized_queries.append(text)
        if len(normalized_queries) == 0:
            fallback_query = str(topic_name if topic_name is not None else '').strip()
            if fallback_query != '':
                normalized_queries.append(fallback_query)

        params: List[Tuple[str, str]] = []
        for query_text in normalized_queries:
            params.append(("q", query_text))
        for raw_file_id in list(file_ids or []):
            try:
                file_id = int(raw_file_id)
            except Exception:
                continue
            if file_id > 0:
                params.append(("file_ids", str(file_id)))
        for raw_case_id in list(case_ids or []):
            try:
                case_id = int(raw_case_id)
            except Exception:
                continue
            if case_id > 0:
                params.append(("case_ids", str(case_id)))
        query_string = urlencode(params, doseq=True)
        if query_string == '':
            return "qualcoder://vector/search"
        return "qualcoder://vector/search?" + query_string

    def _constrain_search_uri_to_material_scope(self, uri: str, allowed_file_ids: List[int],
                                                allowed_case_ids: Optional[List[int]] = None) -> str:
        """Restrict one MCP read URI to the allowed file/case scope for the initial turn."""

        normalized_allowed_files: List[int] = []
        seen_allowed_files: set[int] = set()
        for raw in list(allowed_file_ids or []):
            try:
                file_id = int(raw)
            except Exception:
                continue
            if file_id <= 0 or file_id in seen_allowed_files:
                continue
            seen_allowed_files.add(file_id)
            normalized_allowed_files.append(file_id)

        normalized_allowed_cases: List[int] = []
        seen_allowed_cases: set[int] = set()
        for raw in list(allowed_case_ids or []):
            try:
                case_id = int(raw)
            except Exception:
                continue
            if case_id <= 0 or case_id in seen_allowed_cases:
                continue
            seen_allowed_cases.add(case_id)
            normalized_allowed_cases.append(case_id)

        raw_uri = str(uri if uri is not None else "").strip()
        if raw_uri == "":
            return raw_uri
        if len(normalized_allowed_files) == 0 and len(normalized_allowed_cases) == 0:
            return raw_uri

        parsed = urlparse(raw_uri)
        base_uri = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        supports_scope_constraints = (
            base_uri in (
                "qualcoder://vector/search",
                "qualcoder://search/bm25",
                "qualcoder://search/regex",
            )
            or re.fullmatch(r"qualcoder://codes/segments/\d+", base_uri) is not None
        )
        if not supports_scope_constraints:
            return raw_uri

        query = parse_qs(parsed.query, keep_blank_values=True)

        def _constrain_positive_int_query_values(key: str, allowed_values: List[int]) -> None:
            if len(allowed_values) == 0:
                return
            existing_values: List[int] = []
            seen_existing: set[int] = set()
            for raw_value in list(query.get(key, []) or []):
                try:
                    value = int(raw_value)
                except Exception:
                    continue
                if value <= 0 or value in seen_existing:
                    continue
                seen_existing.add(value)
                existing_values.append(value)

            if len(existing_values) > 0:
                allowed_set = set(allowed_values)
                constrained_values = [value for value in existing_values if value in allowed_set]
                if len(constrained_values) == 0:
                    constrained_values = list(allowed_values)
            else:
                constrained_values = list(allowed_values)

            query[key] = [str(value) for value in constrained_values]

        _constrain_positive_int_query_values("file_ids", normalized_allowed_files)
        _constrain_positive_int_query_values("case_ids", normalized_allowed_cases)
        new_query = urlencode(query, doseq=True)
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment))

    def _start_mcp_agent_worker(self, messages: List[Any], chat_idx: int, worker_func,
                                *worker_args) -> None:
        """Start one MCP-backed agent worker with the standard callback wiring."""

        self.current_streaming_chat_idx = chat_idx
        self.current_streaming_run_id = ''
        self._capture_chat_ai_profile_snapshot(chat_idx)
        self.app.ai.start_query(
            worker_func,
            self.ai_mcp_message_callback,
            messages,
            chat_idx,
            *worker_args,
            progress_callback=self.ai_mcp_progress_callback,
            confirmation_callback=self._ai_internal_timeout_confirmation_callback,
            model_kind='large',
            scope_type='chat',
            scope_id=chat_idx,
            cancel_result={
                "chat_idx": chat_idx,
                "stream_messages": [],
                "tool_messages": [],
                "canceled": True,
                "direct_ai_message": "",
            },
        )

    def _mcp_topic_exploration_worker(self, messages: List[Any], chat_idx: int,
                                      bootstrap_spec: Dict[str, Any], signals=None) -> Dict[str, Any]:
        """Run the first topic exploration turn on top of the normal MCP agent flow."""

        result: Dict[str, Any] = {
            "chat_idx": chat_idx,
            "stream_messages": [],
            "tool_messages": [],
            "canceled": False,
            "direct_ai_message": "",
        }
        allowed_methods = {
            "initialize",
            "resources/list",
            "resources/templates/list",
            "resources/read",
            "tools/list",
            "tools/call",
        }
        spec = dict(bootstrap_spec) if isinstance(bootstrap_spec, dict) else {}
        topic_name = str(spec.get("topic_name", "")).strip()
        topic_description = str(spec.get("topic_description", "")).strip()
        file_ids = list(spec.get("file_ids", []) or [])
        filter_info = dict(spec.get("filter_info", {}) or {})
        selected_case_ids = list(filter_info.get("selected_case_ids", []) or [])
        prompt_name = str(spec.get("prompt_name", "")).strip()

        prompt_record = self.agent_prompts_catalog.find_prompt_variant(
            prompt_name,
            str(spec.get("prompt_scope", "")).strip(),
            prompt_type="topic_exploration",
            apply_init=False,
        )
        if prompt_record is None:
            raise ValueError(_("The selected topic exploration prompt could not be loaded."))

        history_messages: List[Any] = list(messages)
        agent_messages: List[Any] = [msg for msg in history_messages if not isinstance(msg, SystemMessage)]
        mcp_base_system_prompt = self._mcp_base_system_prompt()
        ai_change_set_id = self._begin_ai_change_set(history_messages, chat_idx)
        final_hint = ""
        tool_messages: List[Dict[str, str]] = []
        tool_messages_streamed = signals is not None and getattr(signals, "progress", None) is not None
        bootstrap_calls: List[Tuple[str, Dict[str, Any]]] = [
            ("initialize", {}),
            ("resources/list", {}),
            ("resources/templates/list", {}),
        ]
        planner_json_schema = self._mcp_planner_json_schema()
        reflection_json_schema = self._mcp_reflection_json_schema()
        max_calls_per_round = AI_AGENT_MAX_CALLS_PER_ROUND
        max_reflection_rounds = AI_AGENT_MAX_REFLECTION_ROUNDS
        max_queued_calls = AI_AGENT_MAX_QUEUED_CALLS
        stop_reason = ""
        latest_plan_summary = "Prepared the initial topic exploration evidence."
        latest_reflection_summary = ""
        methodology_gate = self._empty_methodology_gate()
        pending_user_decision = None
        deferred_calls_for_next_round: List[Dict[str, Any]] = []

        def _prepare_mcp_request(method_name: str, raw_params: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
            prepared_request_params = dict(raw_params) if isinstance(raw_params, dict) else {}
            prepared_display_params = dict(prepared_request_params)
            if method_name == "resources/read":
                raw_uri = str(prepared_request_params.get("uri", "")).strip()
                if raw_uri != "":
                    constrained_uri = self._constrain_search_uri_to_material_scope(
                        raw_uri,
                        file_ids,
                        selected_case_ids,
                    )
                    prepared_request_params["uri"] = constrained_uri
                    prepared_display_params["uri"] = constrained_uri
            if method_name == "tools/call" and ai_change_set_id != "":
                prepared_request_params["_ai_change_set_id"] = ai_change_set_id
            return prepared_request_params, prepared_display_params

        def append_tool_exchange(method_name: str, method_params: Dict[str, Any], rpc_response: Dict[str, Any]):
            call_content = json.dumps(
                {"action": "mcp_call", "method": method_name, "params": method_params},
                ensure_ascii=False,
            )
            result_content = self._compact_mcp_result_content(method_name, method_params, rpc_response)
            agent_messages.append(AIMessage(content=call_content))
            agent_messages.append(HumanMessage(content=result_content))
            if tool_messages_streamed:
                signals.progress.emit(json.dumps({
                    "chat_idx": chat_idx,
                    "msg_type": "tool_call",
                    "msg_author": "ai_agent",
                    "msg_content": call_content,
                }, ensure_ascii=False))
                signals.progress.emit(json.dumps({
                    "chat_idx": chat_idx,
                    "msg_type": "tool_result",
                    "msg_author": "mcp_server",
                    "msg_content": result_content,
                }, ensure_ascii=False))
            else:
                tool_messages.append({"msg_type": "tool_call", "msg_author": "ai_agent", "msg_content": call_content})
                tool_messages.append({"msg_type": "tool_result", "msg_author": "mcp_server", "msg_content": result_content})

        def append_single_instruct_log(phase: str, role: str, content: str):
            payload = json.dumps(
                {
                    "phase": str(phase if phase is not None else "").strip() or "topic_exploration",
                    "role": str(role if role is not None else "").strip() or "user",
                    "content": content,
                },
                ensure_ascii=False,
            )
            if tool_messages_streamed:
                signals.progress.emit(json.dumps({
                    "chat_idx": chat_idx,
                    "msg_type": "single_instruct",
                    "msg_author": "ai_agent",
                    "msg_content": payload,
                }, ensure_ascii=False))
            else:
                tool_messages.append({"msg_type": "single_instruct", "msg_author": "ai_agent", "msg_content": payload})

        def build_phase_request_message(phase_contract: str, trailing_instruction: str) -> HumanMessage:
            parts: List[str] = []
            phase_text = str(phase_contract if phase_contract is not None else "").strip()
            trailing_text = str(trailing_instruction if trailing_instruction is not None else "").strip()
            if phase_text != "":
                parts.append(phase_text)
            if trailing_text != "":
                parts.append(trailing_text)
            return HumanMessage(content="\n\n".join(parts).strip())

        def build_phase_messages(phase_contract: str, trailing_instruction: str) -> List[Any]:
            phase_messages: List[Any] = []
            if mcp_base_system_prompt != "":
                phase_messages.append(SystemMessage(content=mcp_base_system_prompt))
            phase_messages.extend(agent_messages)
            phase_messages.append(build_phase_request_message(phase_contract, trailing_instruction))
            return phase_messages

        try:
            self._emit_mcp_status_text(signals, chat_idx, _('Preparing topic exploration...'), status_kind="planning")
            for method, params in bootstrap_calls:
                if self.app.ai.is_current_run_canceled():
                    result["canceled"] = True
                    return result
                request_params, display_params = _prepare_mcp_request(method, params)
                status_text = self.ai_mcp_server.describe_status_event(method, request_params)
                self._emit_mcp_status(signals, chat_idx, status_text)
                _request, response = self._run_mcp_request(method, request_params)
                append_tool_exchange(method, display_params, response)

            planner_system_prompt = self._build_mcp_combined_system_prompt(
                self._topic_exploration_bootstrap_contract(topic_name, topic_description, prompt_record)
                + "\n\n"
                + self._mcp_topic_exploration_planner_system_prompt()
            )
            planner_user_prompt = "Create the initial MCP plan for this topic exploration now."
            append_single_instruct_log(
                "planning",
                "user",
                build_phase_request_message(planner_system_prompt, planner_user_prompt).content,
            )
            self._emit_mcp_status_text(signals, chat_idx, _("Working..."), status_kind="planning")
            planner_messages = build_phase_messages(planner_system_prompt, planner_user_prompt)
            try:
                plan_data = self._invoke_json_llm_with_step_timeout(
                    planner_messages,
                    schema_name='mcp_planner_control',
                    response_schema=planner_json_schema,
                    context='mcp_json_planner',
                    step_name=_("Internal planning"),
                    status_kind="planning",
                    signals=signals,
                    chat_idx=chat_idx,
                )
            except TimeoutError:
                timeout_msg = _('Internal planning timed out. Please try again.')
                self._emit_mcp_status_text(signals, chat_idx, timeout_msg, status_kind="planning")
                result["direct_ai_message"] = timeout_msg
                result["tool_messages"] = tool_messages
                result["stream_messages"] = []
                return result

            plan_state = self._parse_mcp_planner_response(
                plan_data,
                allowed_methods,
                max_queued_calls,
                max_calls_per_round,
            )
            planned_calls = plan_state["planned_calls"]
            proposed_plan_calls = plan_state["proposed_next_calls"]
            planner_action = plan_state["action"]
            plan_summary = plan_state["plan_summary"]
            if plan_summary != "":
                latest_plan_summary = plan_summary
                self._emit_mcp_status_text(signals, chat_idx, plan_summary, status_kind="planning")
            initial_brief = plan_state["answer_brief"]
            if initial_brief != "":
                final_hint = initial_brief
            planner_methodology_gate = plan_state["methodology_gate"]
            methodology_gate = self._merge_methodology_gate(methodology_gate, planner_methodology_gate)
            planner_user_decision_required = plan_state["user_decision_required"]
            planner_decision_question = plan_state["decision_question"]
            planner_decision_context = plan_state["decision_context"]
            if self._is_methodology_gate_blocking(planner_methodology_gate):
                planned_calls = []
                proposed_plan_calls = []
                planner_action = "final_answer"
                stop_reason = "methodology_" + planner_methodology_gate["decision"]
            else:
                if planner_action == "ask_user" and planner_decision_question != "":
                    pending_user_decision = {
                        "phase": "planning",
                        "question": planner_decision_question,
                        "context": planner_decision_context,
                        "proposed_next_calls": proposed_plan_calls,
                    }
                    result["direct_ai_message"] = planner_decision_question
                    stop_reason = "awaiting_user_decision"
            if self._planner_output_missing_calls(
                planner_action,
                planned_calls,
                stop_reason,
            ):
                repair_note = N_('The AI skipped the retrieval steps; retrying planning.')
                latest_plan_summary = repair_note
                self._emit_mcp_status_text(signals, chat_idx, _(repair_note), status_kind="planning")
                repair_user_prompt = (
                    "Your previous planner output was inconsistent: it used action=call_mcp but returned no executable calls. "
                    "Return corrected planner JSON now. If more project evidence is needed, set action=call_mcp and include at least one concrete MCP call. "
                    "If no MCP call is needed, set action=final_answer."
                )
                append_single_instruct_log(
                    "replanning",
                    "user",
                    build_phase_request_message(planner_system_prompt, repair_user_prompt).content,
                )
                repair_messages = build_phase_messages(planner_system_prompt, repair_user_prompt)
                try:
                    repair_plan_data = self._invoke_json_llm_with_step_timeout(
                        repair_messages,
                        schema_name='mcp_replanner_control',
                        response_schema=planner_json_schema,
                        context='mcp_json_replanner',
                        step_name=_("Internal replanning"),
                        status_kind="planning",
                        signals=signals,
                        chat_idx=chat_idx,
                    )
                except TimeoutError:
                    timeout_msg = _('Internal replanning timed out. Please try again.')
                    self._emit_mcp_status_text(signals, chat_idx, timeout_msg, status_kind="planning")
                    result["direct_ai_message"] = timeout_msg
                    result["tool_messages"] = tool_messages
                    result["stream_messages"] = []
                    return result
                plan_state = self._parse_mcp_planner_response(
                    repair_plan_data,
                    allowed_methods,
                    max_queued_calls,
                    max_calls_per_round,
                )
                planned_calls = plan_state["planned_calls"]
                proposed_plan_calls = plan_state["proposed_next_calls"]
                planner_action = plan_state["action"]
                plan_summary = plan_state["plan_summary"]
                pending_user_decision = None
                if plan_summary != "":
                    latest_plan_summary = plan_summary
                    self._emit_mcp_status_text(signals, chat_idx, plan_summary, status_kind="planning")
                initial_brief = plan_state["answer_brief"]
                if initial_brief != "":
                    final_hint = initial_brief
                planner_methodology_gate = plan_state["methodology_gate"]
                methodology_gate = self._merge_methodology_gate(methodology_gate, planner_methodology_gate)
                planner_user_decision_required = plan_state["user_decision_required"]
                planner_decision_question = plan_state["decision_question"]
                planner_decision_context = plan_state["decision_context"]
                if self._is_methodology_gate_blocking(planner_methodology_gate):
                    planned_calls = []
                    proposed_plan_calls = []
                    planner_action = "final_answer"
                    stop_reason = "methodology_" + planner_methodology_gate["decision"]
                else:
                    stop_reason = ""
                    if planner_action == "ask_user" and planner_decision_question != "":
                        pending_user_decision = {
                            "phase": "planning",
                            "question": planner_decision_question,
                            "context": planner_decision_context,
                            "proposed_next_calls": proposed_plan_calls,
                        }
                        result["direct_ai_message"] = planner_decision_question
                        stop_reason = "awaiting_user_decision"
                if self._planner_output_missing_calls(
                    planner_action,
                    planned_calls,
                    stop_reason,
                ):
                    invalid_msg = _(
                        'Error: The AI returned an inconsistent retrieval plan without executable steps. '
                        'Please try again or choose a different model.'
                    )
                    self._emit_mcp_status_text(signals, chat_idx, invalid_msg, status_kind="planning")
                    result["direct_ai_message"] = invalid_msg
                    result["tool_messages"] = tool_messages
                    result["stream_messages"] = []
                    return result
            if pending_user_decision is not None:
                agent_state_snapshot = {
                    "type": "mcp_agent_state",
                    "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                    "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                    "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                    "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                    "stop_reason": stop_reason,
                    "pending_calls": planned_calls if isinstance(planned_calls, list) else [],
                    "pending_user_decision": pending_user_decision,
                }
                agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
                if tool_messages_streamed:
                    progress_payload = {
                        "chat_idx": chat_idx,
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                    signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
                else:
                    tool_messages.append(
                        {
                            "msg_type": "agent_state",
                            "msg_author": "ai_agent",
                            "msg_content": agent_state_content,
                        }
                    )
                result["tool_messages"] = tool_messages
                result["stream_messages"] = []
                return result
            if planner_action != "call_mcp":
                planned_calls = []
            if len(planned_calls) == 0 and stop_reason == "":
                stop_reason = "final_answer"

            reflection_system_prompt = self._build_mcp_combined_system_prompt(
                self._mcp_reflection_system_prompt()
            )
            reflection_prompt = (
                "Reflect on whether the currently retrieved evidence is sufficient for this topic exploration and return JSON now. "
                "If not, propose only the minimal additional MCP calls needed."
            )

            for reflection_round in range(max_reflection_rounds) if len(planned_calls) > 0 else []:
                if self.app.ai.is_current_run_canceled():
                    result["canceled"] = True
                    return result

                current_round_calls, deferred_calls = self._split_mcp_call_queue(planned_calls, max_calls_per_round)
                executed_any_call = False
                round_failures: List[Dict[str, Any]] = []
                for call in current_round_calls:
                    if self.app.ai.is_current_run_canceled():
                        result["canceled"] = True
                        return result
                    method = str(call.get("method", "")).strip()
                    params = call.get("params", {})
                    if not isinstance(params, dict):
                        params = {}
                    display_params, response, executed_remotely = self._execute_validated_mcp_call(
                        method,
                        params,
                        allowed_methods,
                        _prepare_mcp_request,
                        signals,
                        chat_idx,
                    )
                    if executed_remotely:
                        executed_any_call = True
                    append_tool_exchange(method, display_params, response)
                    failure_summary = self._summarize_mcp_failure(method, display_params, response)
                    if failure_summary is not None:
                        round_failures.append(failure_summary)

                current_reflection_prompt = reflection_prompt
                if len(deferred_calls) > 0:
                    current_reflection_prompt += (
                        "\nDeferred calls from the previous execution queue "
                        f"(not yet executed because the round limit is {max_calls_per_round}):\n"
                        + json.dumps(deferred_calls, ensure_ascii=False)
                    )
                if len(round_failures) > 0:
                    current_reflection_prompt += self._mcp_failure_feedback_block(round_failures)
                append_single_instruct_log(
                    "reflection",
                    "user",
                    build_phase_request_message(reflection_system_prompt, current_reflection_prompt).content,
                )
                reflection_messages = build_phase_messages(reflection_system_prompt, current_reflection_prompt)
                try:
                    reflection_data = self._invoke_json_llm_with_step_timeout(
                        reflection_messages,
                        schema_name='mcp_reflection_control',
                        response_schema=reflection_json_schema,
                        context='mcp_json_reflection',
                        step_name=_("Internal reflection"),
                        status_kind="reflection",
                        signals=signals,
                        chat_idx=chat_idx,
                        has_deferred_calls=bool(deferred_calls),
                    )
                except TimeoutError:
                    latest_reflection_summary = N_('Internal reflection timed out; proceeding with the collected evidence.')
                    self._emit_mcp_status_text(
                        signals,
                        chat_idx,
                        _(latest_reflection_summary),
                        status_kind="reflection",
                    )
                    stop_reason = "reflection_timeout"
                    break

                reflection_state = self._parse_mcp_reflection_response(
                    reflection_data,
                    allowed_methods,
                    max_queued_calls,
                    max_calls_per_round,
                )
                reflection_summary = reflection_state["reflection_summary"]
                if reflection_summary != "":
                    latest_reflection_summary = reflection_summary
                reflection_brief = reflection_state["answer_brief"]
                if reflection_brief != "":
                    final_hint = reflection_brief
                reflection_methodology_gate = reflection_state["methodology_gate"]
                methodology_gate = self._merge_methodology_gate(methodology_gate, reflection_methodology_gate)
                reflection_action = reflection_state["action"]
                continue_deferred_calls = reflection_state["continue_deferred_calls"]
                revised_calls = reflection_state["revised_calls"]
                proposed_next_calls = reflection_state["proposed_next_calls"]
                short_reflection_note = self._short_reflection_note(reflection_summary)
                if short_reflection_note != "":
                    self._emit_mcp_status_text(signals, chat_idx, short_reflection_note, status_kind="reflection")
                if self._is_methodology_gate_blocking(reflection_methodology_gate):
                    planned_calls = []
                    stop_reason = "methodology_" + reflection_methodology_gate["decision"]
                    break
                user_decision_required = reflection_state["user_decision_required"]
                decision_question = reflection_state["decision_question"]
                decision_context = reflection_state["decision_context"]
                if user_decision_required and decision_question == "":
                    decision_question = short_reflection_note
                if user_decision_required and decision_question != "":
                    pending_user_decision = {
                        "phase": "reflection",
                        "question": decision_question,
                        "context": decision_context,
                        "proposed_next_calls": proposed_next_calls,
                    }
                    result["direct_ai_message"] = decision_question
                    stop_reason = "awaiting_user_decision"
                    break
                if reflection_action == "final_answer":
                    planned_calls = revised_calls
                    stop_reason = "final_answer"
                    break

                if continue_deferred_calls and len(deferred_calls) > 0:
                    revised_calls = self._merge_mcp_call_lists(revised_calls, deferred_calls, max_queued_calls)
                if len(revised_calls) == 0:
                    if executed_any_call:
                        replanner_system_prompt = self._build_mcp_combined_system_prompt(
                            self._mcp_topic_exploration_planner_system_prompt()
                        )
                        replanner_user_prompt = (
                            "The previous reflection said more evidence may be needed. "
                            "Propose a revised MCP plan now."
                        )
                        append_single_instruct_log(
                            "replanning",
                            "user",
                            build_phase_request_message(replanner_system_prompt, replanner_user_prompt).content,
                        )
                        replanner_messages = build_phase_messages(replanner_system_prompt, replanner_user_prompt)
                        try:
                            replan_data = self._invoke_json_llm_with_step_timeout(
                                replanner_messages,
                                schema_name='mcp_replanner_control',
                                response_schema=planner_json_schema,
                                context='mcp_json_replanner',
                                step_name=_("Internal replanning"),
                                status_kind="planning",
                                signals=signals,
                                chat_idx=chat_idx,
                            )
                        except TimeoutError:
                            latest_plan_summary = N_('Internal replanning timed out; proceeding with the current results.')
                            self._emit_mcp_status_text(
                                signals,
                                chat_idx,
                                _(latest_plan_summary),
                                status_kind="planning",
                            )
                            planned_calls = []
                            stop_reason = "replanner_timeout"
                            break
                        replan_state = self._parse_mcp_planner_response(
                            replan_data, allowed_methods, max_queued_calls, max_calls_per_round
                        )
                        replan_summary = replan_state["plan_summary"]
                        if replan_summary != "":
                            latest_plan_summary = replan_summary
                            self._emit_mcp_status_text(signals, chat_idx, replan_summary, status_kind="planning")
                        replan_methodology_gate = replan_state["methodology_gate"]
                        methodology_gate = self._merge_methodology_gate(methodology_gate, replan_methodology_gate)
                        if self._is_methodology_gate_blocking(replan_methodology_gate):
                            planned_calls = []
                            stop_reason = "methodology_" + replan_methodology_gate["decision"]
                            break
                        replan_question = replan_state["decision_question"]
                        if replan_state["action"] == "ask_user" and replan_question != "":
                            planned_calls = []
                            pending_user_decision = {
                                "phase": "planning",
                                "question": replan_question,
                                "context": replan_state["decision_context"],
                                "proposed_next_calls": replan_state["proposed_next_calls"],
                            }
                            result["direct_ai_message"] = replan_question
                            stop_reason = "awaiting_user_decision"
                            break
                        revised_calls = replan_state["planned_calls"]
                    if len(revised_calls) == 0:
                        stop_reason = "no_more_valid_calls"
                        break
                planned_calls = revised_calls
            else:
                if stop_reason == "":
                    stop_reason = "max_reflection_rounds_reached"

            if pending_user_decision is not None:
                agent_state_snapshot = {
                    "type": "mcp_agent_state",
                    "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                    "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                    "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                    "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                    "stop_reason": stop_reason,
                    "pending_calls": [],
                    "pending_user_decision": pending_user_decision,
                }
                agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
                if tool_messages_streamed:
                    progress_payload = {
                        "chat_idx": chat_idx,
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                    signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
                else:
                    tool_messages.append(
                        {
                            "msg_type": "agent_state",
                            "msg_author": "ai_agent",
                            "msg_content": agent_state_content,
                        }
                    )
                result["tool_messages"] = tool_messages
                result["stream_messages"] = []
                return result

            self._emit_mcp_status(signals, chat_idx, _('Preparing response...'))
            final_system_prompt, final_prompt = self._mcp_final_answer_phase_prompts(
                final_hint,
                stop_reason,
                methodology_gate,
            )

            agent_state_snapshot = {
                "type": "mcp_agent_state",
                "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                "stop_reason": stop_reason,
                "pending_calls": [],
                "pending_user_decision": None,
            }
            agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
            if tool_messages_streamed:
                progress_payload = {
                    "chat_idx": chat_idx,
                    "msg_type": "agent_state",
                    "msg_author": "ai_agent",
                    "msg_content": agent_state_content,
                }
                signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
            else:
                tool_messages.append(
                    {
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                )

            final_stream_messages = build_phase_messages(final_system_prompt, final_prompt)
            result["stream_messages"] = final_stream_messages
            result["tool_messages"] = tool_messages
            return result
        except Exception as err:
            result["error"] = _('Error during MCP-based topic exploration bootstrap: ') + self.app.ai._exception_summary(err)
            return result
        finally:
            if ai_change_set_id != "":
                self._discard_empty_ai_change_set(ai_change_set_id)

    def _selected_code_names(self, code_ids: List[int]) -> List[str]:
        """Return ordered code names for the selected code ids."""

        normalized_ids: List[int] = []
        for raw in list(code_ids or []):
            try:
                code_id = int(raw)
            except Exception:
                continue
            if code_id > 0 and code_id not in normalized_ids:
                normalized_ids.append(code_id)
        if len(normalized_ids) == 0:
            return []
        placeholders = ",".join(["?"] * len(normalized_ids))
        db_path = os.path.join(self.app.project_path, 'data.qda')
        conn = sqlite3.connect(db_path)
        try:
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT name FROM code_name WHERE cid IN ({placeholders}) ORDER BY CASE cid "
                + " ".join(f"WHEN ? THEN {idx}" for idx in range(len(normalized_ids)))
                + " ELSE 999999 END",
                tuple(normalized_ids + normalized_ids),
            )
            rows = cursor.fetchall()
        except Exception:
            return []
        finally:
            conn.close()
        return [str(row[0]).strip() for row in rows if row is not None and row[0] is not None]

    def _count_code_segments_for_selection(self, code_ids: List[int], file_ids: List[int], coder_names: List[str]) -> int:
        """Count matching coded text segments for a code analysis selection."""

        normalized_code_ids: List[int] = []
        for raw in list(code_ids or []):
            try:
                code_id = int(raw)
            except Exception:
                continue
            if code_id > 0 and code_id not in normalized_code_ids:
                normalized_code_ids.append(code_id)
        if len(normalized_code_ids) == 0:
            return 0

        normalized_file_ids: List[int] = []
        for raw in list(file_ids or []):
            try:
                file_id = int(raw)
            except Exception:
                continue
            if file_id > 0 and file_id not in normalized_file_ids:
                normalized_file_ids.append(file_id)

        normalized_coders: List[str] = []
        seen_coders: set[str] = set()
        for raw in list(coder_names or []):
            coder = str(raw if raw is not None else '').strip()
            if coder == '':
                continue
            key = coder.casefold()
            if key in seen_coders:
                continue
            seen_coders.add(key)
            normalized_coders.append(coder)

        table_name = "code_text" if len(normalized_coders) > 0 else "code_text_visible"
        if table_name == "code_text_visible" and not self.ai_mcp_server._view_exists("code_text_visible"):
            return 0

        where_parts = [f"cid IN ({','.join(['?'] * len(normalized_code_ids))})"]
        params: List[Any] = list(normalized_code_ids)
        if len(normalized_file_ids) > 0:
            where_parts.append(f"fid IN ({','.join(['?'] * len(normalized_file_ids))})")
            params.extend(normalized_file_ids)
        if len(normalized_coders) > 0:
            where_parts.append(f"owner IN ({','.join(['?'] * len(normalized_coders))})")
            params.extend(normalized_coders)

        db_path = os.path.join(self.app.project_path, 'data.qda')
        conn = sqlite3.connect(db_path)
        try:
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT COUNT(*) FROM {table_name} WHERE " + " AND ".join(where_parts),
                tuple(params),
            )
            row = cursor.fetchone()
            if row is None or row[0] is None:
                return 0
            return int(row[0])
        finally:
            conn.close()

    def _distribute_integer_budget(self, total_budget: int, item_count: int) -> List[int]:
        """Distribute a positive integer budget across items, preserving at least one per item."""

        if item_count <= 0:
            return []
        if total_budget <= 0:
            return [1] * item_count
        if item_count >= total_budget:
            return [1] * item_count
        base = total_budget // item_count
        remainder = total_budget % item_count
        budgets = [base] * item_count
        for idx in range(remainder):
            budgets[idx] += 1
        return [max(1, value) for value in budgets]

    def _code_analysis_segments_uri(self, cid: int, file_ids: List[int], coder_names: List[str],
                                    max_segments: int, max_chars: int,
                                    case_ids: Optional[List[int]] = None) -> str:
        """Build the MCP coded-segments URI used to bootstrap one code analysis chat."""

        params: List[Tuple[str, str]] = [
            ("strategy", "diverse_by_document"),
            ("max_segments", str(max(1, int(max_segments)))),
            ("max_chars", str(max(1, int(max_chars)))),
        ]
        for raw_file_id in list(file_ids or []):
            try:
                file_id = int(raw_file_id)
            except Exception:
                continue
            if file_id > 0:
                params.append(("file_ids", str(file_id)))
        for raw_case_id in list(case_ids or []):
            try:
                case_id = int(raw_case_id)
            except Exception:
                continue
            if case_id > 0:
                params.append(("case_ids", str(case_id)))
        seen_coders: set[str] = set()
        for raw in list(coder_names or []):
            coder = str(raw if raw is not None else '').strip()
            if coder == '':
                continue
            key = coder.casefold()
            if key in seen_coders:
                continue
            seen_coders.add(key)
            params.append(("owner", coder))
        return f"qualcoder://codes/segments/{int(cid)}?" + urlencode(params, doseq=True)

    def _code_analysis_filter_summary(self, file_ids: List[int], coder_names: List[str],
                                      filter_info: Optional[Dict[str, Any]] = None,
                                      *, localize: bool = True) -> str:
        """Build a coder/material summary for display or model context."""
        translate = _ if localize else N_

        material_summary = self._topic_exploration_filter_summary(file_ids, filter_info, localize=localize)
        custom_coder_filter = (
            isinstance(filter_info, dict)
            and bool(filter_info.get("custom_coder_filter", False))
        )
        normalized_coders: List[str] = []
        seen_coders: set[str] = set()
        for raw in list(coder_names or []):
            coder = str(raw if raw is not None else '').strip()
            if coder == '':
                continue
            key = coder.casefold()
            if key in seen_coders:
                continue
            seen_coders.add(key)
            normalized_coders.append(coder)
        if len(normalized_coders) == 0 or not custom_coder_filter:
            return translate(N_('Visible coders; ')) + material_summary
        return translate(N_('Coders: {}; ')).format(", ".join(normalized_coders)) + material_summary

    def _code_analysis_scope_env_update(self, code_name: str, code_memo: str, code_ids: List[int],
                                        coder_names: List[str], file_ids: List[int],
                                        filter_info: Optional[Dict[str, Any]] = None,
                                        code_scope: Optional[List[Dict[str, Any]]] = None) -> str:
        """Build one durable scope note for code analysis agent chats."""

        focus_name = str(code_name if code_name is not None else '').strip()
        memo_text = str(code_memo if code_memo is not None else '').strip()
        selected_codes = self._selected_code_names(code_ids)
        coder_summary = self._code_analysis_filter_summary(file_ids, coder_names, filter_info, localize=False)
        structured_scope = self._format_code_analysis_selection_scope(code_scope)
        selected_sources = self._selected_sources(file_ids)
        selected_cases = self._selected_cases(list((filter_info or {}).get("selected_case_ids", []) or []))

        lines = [
            'System event: This AI agent chat was started in code analysis mode.',
            f'Focus code or category: "{focus_name}".',
        ]
        if structured_scope != '':
            lines.append('Structured user selection:')
            lines.append(structured_scope)
        elif memo_text != '':
            lines.append('Code memo: ' + memo_text)
        if structured_scope == '' and len(selected_codes) > 1:
            preview = ", ".join(selected_codes[:8])
            if len(selected_codes) > 8:
                preview += ', ...'
            lines.append(f'Selected subcodes ({len(selected_codes)}): {preview}')
        elif structured_scope == '' and len(selected_codes) == 1:
            lines.append('Selected code: ' + selected_codes[0])
        lines.append('Selected coding scope: ' + coder_summary)
        if len(selected_sources) > 0:
            doc_scope_preview = "; ".join(
                f'{source_name} [id={source_id}]'
                for source_id, source_name in selected_sources[:40]
            )
            if len(selected_sources) > 40:
                doc_scope_preview += f'; ... ({len(selected_sources) - 40} more)'
            lines.append('Document id map for the current material scope: ' + doc_scope_preview + '.')
        if len(selected_cases) > 0:
            case_scope_preview = "; ".join(
                f'{case_name} [id={case_id}]'
                for case_id, case_name in selected_cases[:40]
            )
            if len(selected_cases) > 40:
                case_scope_preview += f'; ... ({len(selected_cases) - 40} more)'
            lines.append('Case id map for the current material scope: ' + case_scope_preview + '.')
        lines.append('Base the analysis primarily on the selected coded segments.')
        lines.append('If narrowly targeted additional project material would directly help to fulfill the active analysis prompt, you may retrieve and use it.')
        lines.append('Keep any such expansion tightly focused, such as immediate same-document context, a small number of comparison passages, or directly relevant additional evidence for the selected codes.')
        lines.append('If a broader scope expansion would be helpful, ask the user for permission first.')
        return "\n".join(lines)

    def _format_code_analysis_selection_scope(self, code_scope: Optional[List[Dict[str, Any]]]) -> str:
        """Format the user's structured code/category selection for the AI context."""

        if not isinstance(code_scope, list) or len(code_scope) == 0:
            return ''
        lines: List[str] = []
        max_codes_per_scope = 60
        for idx, raw_scope in enumerate(code_scope, start=1):
            if not isinstance(raw_scope, dict):
                continue
            scope_type = str(raw_scope.get("type", "")).strip()
            label = "Category branch" if scope_type == "category" else "Code"
            path = str(raw_scope.get("path", "")).strip()
            if path == "":
                path = str(raw_scope.get("name", "")).strip()
            lines.append(f"{idx}. {label}: {path}")
            memo = str(raw_scope.get("memo", "")).strip()
            if memo != "":
                lines.append(f"   Memo: {memo}")
            included_codes = list(raw_scope.get("included_codes", []) or [])
            should_describe_included_codes = scope_type == "category" or len(included_codes) > 1
            if should_describe_included_codes:
                if scope_type == "category":
                    lines.append(f"   Includes {len(included_codes)} descendant code(s).")
                else:
                    lines.append(f"   Includes {len(included_codes)} code(s) in this selected code tree.")
                for code_scope_item in included_codes[:max_codes_per_scope]:
                    if not isinstance(code_scope_item, dict):
                        continue
                    code_path = str(code_scope_item.get("path", "")).strip()
                    if code_path == "":
                        code_path = str(code_scope_item.get("name", "")).strip()
                    if code_path == "":
                        continue
                    lines.append(f"   - {code_path}")
                    code_memo = str(code_scope_item.get("memo", "")).strip()
                    if code_memo != "":
                        lines.append(f"     Memo: {code_memo}")
                if len(included_codes) > max_codes_per_scope:
                    omitted = len(included_codes) - max_codes_per_scope
                    lines.append(f"   - ... {omitted} additional descendant code(s) omitted from this summary.")
        return "\n".join(lines).strip()

    def _code_analysis_bootstrap_contract(self, code_name: str, code_memo: str, prompt: AgentPromptRecord,
                                          code_ids: List[int],
                                          code_scope: Optional[List[Dict[str, Any]]] = None) -> str:
        """Build the task contract for the first code-analysis turn before normal agent finalization."""

        focus_name = str(code_name if code_name is not None else '').strip()
        memo_text = str(code_memo if code_memo is not None else '').strip()
        prompt_name = str(prompt.name if prompt is not None and prompt.name is not None else '').strip()
        selected_codes = self._selected_code_names(code_ids)
        structured_scope = self._format_code_analysis_selection_scope(code_scope)
        if memo_text == '':
            memo_text = '(no memo provided)'
        code_scope_text = 'one selected code'
        if len(selected_codes) > 1:
            code_scope_text = '{} selected codes'.format(len(selected_codes))
        scope_instruction = ''
        if structured_scope != '':
            scope_instruction = (
                "The user selection is structured as follows. Preserve these selected groups in your analysis, "
                "especially when comparing sibling codes or separate category branches:\n"
                f"{structured_scope}\n"
            )
        return self._load_internal_prompt_text(
            "code-analysis/_bootstrap",
            {
                "FOCUS_NAME": focus_name,
                "MEMO_TEXT": memo_text,
                "SCOPE_INSTRUCTION": scope_instruction,
                "PROMPT_NAME": prompt_name,
                "CODE_SCOPE_TEXT": code_scope_text,
            },
        )

    def _mcp_code_analysis_worker(self, messages: List[Any], chat_idx: int,
                                  bootstrap_spec: Dict[str, Any], signals=None) -> Dict[str, Any]:
        """Run the first code analysis turn on top of the normal MCP agent flow."""

        result: Dict[str, Any] = {
            "chat_idx": chat_idx,
            "stream_messages": [],
            "tool_messages": [],
            "canceled": False,
            "direct_ai_message": "",
            "direct_info_message": "",
        }
        allowed_methods = {
            "initialize",
            "resources/list",
            "resources/templates/list",
            "resources/read",
            "tools/list",
            "tools/call",
        }
        spec = dict(bootstrap_spec) if isinstance(bootstrap_spec, dict) else {}
        focus_name = str(spec.get("code_name", "")).strip()
        code_memo = str(spec.get("code_memo", "")).strip()
        file_ids = list(spec.get("file_ids", []) or [])
        code_ids = list(spec.get("code_ids", []) or [])
        code_scope = list(spec.get("code_scope", []) or [])
        coder_names = list(spec.get("coder_names", []) or [])
        filter_info = dict(spec.get("filter_info", {}) or {})
        selected_case_ids = list(filter_info.get("selected_case_ids", []) or [])
        prompt_name = str(spec.get("prompt_name", "")).strip()

        prompt_record = self.agent_prompts_catalog.find_prompt_variant(
            prompt_name,
            str(spec.get("prompt_scope", "")).strip(),
            prompt_type="code_analysis",
            apply_init=False,
        )
        if prompt_record is None:
            raise ValueError(_("The selected code analysis prompt could not be loaded."))

        normalized_code_ids: List[int] = []
        for raw in code_ids:
            try:
                code_id = int(raw)
            except Exception:
                continue
            if code_id > 0 and code_id not in normalized_code_ids:
                normalized_code_ids.append(code_id)
        if len(normalized_code_ids) == 0:
            raise ValueError(_("No codes are available for this code analysis."))

        history_messages: List[Any] = list(messages)
        agent_messages: List[Any] = [msg for msg in history_messages if not isinstance(msg, SystemMessage)]
        mcp_base_system_prompt = self._mcp_base_system_prompt()
        ai_change_set_id = self._begin_ai_change_set(history_messages, chat_idx)
        final_hint = ""
        tool_messages: List[Dict[str, str]] = []
        tool_messages_streamed = signals is not None and getattr(signals, "progress", None) is not None
        coverage_total_segments = 0
        coverage_loaded_segments = 0
        coverage_hit_max_char_limit = False
        segment_budgets = self._distribute_integer_budget(code_analysis_max_segments_total, len(normalized_code_ids))
        max_chars_total = max(4000, round(0.5 * (self.app.ai.large_llm_context_window * 4)))
        char_budgets = self._distribute_integer_budget(max_chars_total, len(normalized_code_ids))
        bootstrap_calls: List[Tuple[str, Dict[str, Any]]] = [
            ("initialize", {}),
            ("resources/list", {}),
            ("resources/templates/list", {}),
        ]
        for idx, code_id in enumerate(normalized_code_ids):
            bootstrap_calls.append(
                (
                    "resources/read",
                    {
                        "uri": self._code_analysis_segments_uri(
                            code_id,
                            file_ids,
                            coder_names,
                            segment_budgets[idx],
                            char_budgets[idx],
                            selected_case_ids,
                        )
                    },
                )
            )
        reflection_json_schema = self._mcp_reflection_json_schema()
        max_calls_per_round = AI_AGENT_MAX_CALLS_PER_ROUND
        max_reflection_rounds = AI_AGENT_MAX_REFLECTION_ROUNDS
        max_queued_calls = AI_AGENT_MAX_QUEUED_CALLS
        stop_reason = ""
        latest_plan_summary = "Prepared the selected coded segments for analysis."
        latest_reflection_summary = ""
        methodology_gate = self._empty_methodology_gate()
        pending_user_decision = None
        deferred_calls_for_next_round: List[Dict[str, Any]] = []
        previous_round_failures: List[Dict[str, Any]] = []

        def _prepare_mcp_request(method_name: str, raw_params: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
            prepared_request_params = dict(raw_params) if isinstance(raw_params, dict) else {}
            prepared_display_params = dict(prepared_request_params)
            if method_name == "resources/read":
                raw_uri = str(prepared_request_params.get("uri", "")).strip()
                if raw_uri != "":
                    constrained_uri = self._constrain_search_uri_to_material_scope(
                        raw_uri,
                        file_ids,
                        selected_case_ids,
                    )
                    prepared_request_params["uri"] = constrained_uri
                    prepared_display_params["uri"] = constrained_uri
            if method_name == "tools/call" and ai_change_set_id != "":
                prepared_request_params["_ai_change_set_id"] = ai_change_set_id
            return prepared_request_params, prepared_display_params

        def append_tool_exchange(method_name: str, method_params: Dict[str, Any], rpc_response: Dict[str, Any]):
            call_content = json.dumps(
                {"action": "mcp_call", "method": method_name, "params": method_params},
                ensure_ascii=False,
            )
            result_content = self._compact_mcp_result_content(method_name, method_params, rpc_response)
            agent_messages.append(AIMessage(content=call_content))
            agent_messages.append(HumanMessage(content=result_content))
            if tool_messages_streamed:
                signals.progress.emit(json.dumps({
                    "chat_idx": chat_idx,
                    "msg_type": "tool_call",
                    "msg_author": "ai_agent",
                    "msg_content": call_content,
                }, ensure_ascii=False))
                signals.progress.emit(json.dumps({
                    "chat_idx": chat_idx,
                    "msg_type": "tool_result",
                    "msg_author": "mcp_server",
                    "msg_content": result_content,
                }, ensure_ascii=False))
            else:
                tool_messages.append({"msg_type": "tool_call", "msg_author": "ai_agent", "msg_content": call_content})
                tool_messages.append({"msg_type": "tool_result", "msg_author": "mcp_server", "msg_content": result_content})

        def append_single_instruct_log(phase: str, role: str, content: str):
            payload = json.dumps(
                {
                    "phase": str(phase if phase is not None else "").strip() or "code_analysis",
                    "role": str(role if role is not None else "").strip() or "user",
                    "content": content,
                },
                ensure_ascii=False,
            )
            if tool_messages_streamed:
                signals.progress.emit(json.dumps({
                    "chat_idx": chat_idx,
                    "msg_type": "single_instruct",
                    "msg_author": "ai_agent",
                    "msg_content": payload,
                }, ensure_ascii=False))
            else:
                tool_messages.append({"msg_type": "single_instruct", "msg_author": "ai_agent", "msg_content": payload})

        def accumulate_code_segment_coverage(rpc_response: Dict[str, Any]) -> None:
            nonlocal coverage_total_segments, coverage_loaded_segments, coverage_hit_max_char_limit

            if not isinstance(rpc_response, dict):
                return
            result_payload = rpc_response.get("result", None)
            if not isinstance(result_payload, dict):
                return
            contents = result_payload.get("contents", [])
            if not isinstance(contents, list):
                return
            for item in contents:
                if not isinstance(item, dict):
                    continue
                uri = str(item.get("uri", "")).split("?", 1)[0].strip()
                if re.fullmatch(r"qualcoder://codes/segments/\d+", uri) is None:
                    continue
                payload: Optional[Dict[str, Any]] = None
                text_blob = item.get("text", None)
                if isinstance(text_blob, str) and text_blob.strip() != "":
                    try:
                        parsed = json.loads(text_blob)
                    except Exception:
                        parsed = None
                    if isinstance(parsed, dict):
                        payload = parsed
                if payload is None:
                    raw_payload = item.get("payload", None)
                    if isinstance(raw_payload, dict):
                        payload = raw_payload
                if not isinstance(payload, dict):
                    continue
                selection = payload.get("selection", {})
                segments = payload.get("segments", [])
                if isinstance(selection, dict):
                    coverage_total_segments += max(0, int(selection.get("total_segments", 0) or 0))
                    coverage_hit_max_char_limit = (
                        coverage_hit_max_char_limit or bool(selection.get("hit_max_char_limit", False))
                    )
                if isinstance(segments, list):
                    coverage_loaded_segments += len(segments)

        try:
            self._emit_mcp_status_text(signals, chat_idx, _('Preparing coded segments...'), status_kind="planning")
            for method, params in bootstrap_calls:
                if self.app.ai.is_current_run_canceled():
                    result["canceled"] = True
                    return result
                request_params, display_params = _prepare_mcp_request(method, params)
                status_text = self.ai_mcp_server.describe_status_event(method, request_params)
                self._emit_mcp_status(signals, chat_idx, status_text)
                _request, response = self._run_mcp_request(method, request_params)
                append_tool_exchange(method, display_params, response)
                if method == "resources/read":
                    accumulate_code_segment_coverage(response)

            coverage_ratio = 1.0
            if coverage_total_segments > 0:
                coverage_ratio = coverage_loaded_segments / coverage_total_segments
            if coverage_hit_max_char_limit and coverage_ratio < code_analysis_min_segment_coverage:
                result["tool_messages"] = tool_messages
                result["direct_info_message"] = _(
                    'The selected coded material is too large for a meaningful first-pass code analysis in one bootstrap step. '
                    'Only {loaded} of {total} coded segments ({coverage:.1f}%) could be loaded before the character limit was reached. '
                    'Please narrow the scope by code, files, cases, attributes, or coders. '
                    'If you still want to continue, send a follow-up message such as "Analyze anyway".'
                ).format(
                    loaded=coverage_loaded_segments,
                    total=coverage_total_segments,
                    coverage=coverage_ratio * 100.0,
                )
                return result

            reflection_system_prompt = self._build_mcp_combined_system_prompt(
                self._code_analysis_bootstrap_contract(
                    focus_name,
                    code_memo,
                    prompt_record,
                    normalized_code_ids,
                    code_scope,
                )
                + "\n\n"
                + self._mcp_reflection_system_prompt()
            )
            reflection_prompt = (
                "Reflect on whether the currently retrieved evidence is sufficient for this code analysis and return JSON now. "
                "If not, propose only the minimal additional MCP calls needed."
            )

            def build_phase_request_message(phase_contract: str, trailing_instruction: str) -> HumanMessage:
                parts: List[str] = []
                phase_text = str(phase_contract if phase_contract is not None else "").strip()
                trailing_text = str(trailing_instruction if trailing_instruction is not None else "").strip()
                if phase_text != "":
                    parts.append(phase_text)
                if trailing_text != "":
                    parts.append(trailing_text)
                return HumanMessage(content="\n\n".join(parts).strip())

            def build_phase_messages(phase_contract: str, trailing_instruction: str) -> List[Any]:
                phase_messages: List[Any] = []
                if mcp_base_system_prompt != "":
                    phase_messages.append(SystemMessage(content=mcp_base_system_prompt))
                phase_messages.extend(agent_messages)
                phase_messages.append(build_phase_request_message(phase_contract, trailing_instruction))
                return phase_messages

            for reflection_round in range(max_reflection_rounds):
                if self.app.ai.is_current_run_canceled():
                    result["canceled"] = True
                    return result

                current_reflection_prompt = reflection_prompt
                if len(deferred_calls_for_next_round) > 0:
                    current_reflection_prompt += (
                        "\nDeferred calls from the previous execution queue "
                        f"(not yet executed because the round limit is {max_calls_per_round}):\n"
                        + json.dumps(deferred_calls_for_next_round, ensure_ascii=False)
                    )
                if len(previous_round_failures) > 0:
                    current_reflection_prompt += self._mcp_failure_feedback_block(previous_round_failures)
                append_single_instruct_log(
                    "reflection",
                    "user",
                    build_phase_request_message(reflection_system_prompt, current_reflection_prompt).content,
                )
                reflection_messages = build_phase_messages(reflection_system_prompt, current_reflection_prompt)
                try:
                    reflection_data = self._invoke_json_llm_with_step_timeout(
                        reflection_messages,
                        schema_name='mcp_reflection_control',
                        response_schema=reflection_json_schema,
                        context='mcp_json_reflection',
                        step_name=_("Internal reflection"),
                        status_kind="reflection",
                        signals=signals,
                        chat_idx=chat_idx,
                        has_deferred_calls=bool(deferred_calls_for_next_round),
                    )
                except TimeoutError:
                    latest_reflection_summary = N_('Internal reflection timed out; proceeding with the collected evidence.')
                    self._emit_mcp_status_text(
                        signals,
                        chat_idx,
                        _(latest_reflection_summary),
                        status_kind="reflection",
                    )
                    stop_reason = "reflection_timeout"
                    break

                reflection_state = self._parse_mcp_reflection_response(
                    reflection_data,
                    allowed_methods,
                    max_queued_calls,
                    max_calls_per_round,
                )
                reflection_summary = reflection_state["reflection_summary"]
                if reflection_summary != "":
                    latest_reflection_summary = reflection_summary
                reflection_brief = reflection_state["answer_brief"]
                if reflection_brief != "":
                    final_hint = reflection_brief
                reflection_methodology_gate = reflection_state["methodology_gate"]
                methodology_gate = self._merge_methodology_gate(methodology_gate, reflection_methodology_gate)
                reflection_action = reflection_state["action"]
                continue_deferred_calls = reflection_state["continue_deferred_calls"]
                revised_calls = reflection_state["revised_calls"]
                proposed_next_calls = reflection_state["proposed_next_calls"]
                short_reflection_note = self._short_reflection_note(reflection_summary)
                if short_reflection_note != "":
                    self._emit_mcp_status_text(signals, chat_idx, short_reflection_note, status_kind="reflection")
                if self._is_methodology_gate_blocking(reflection_methodology_gate):
                    stop_reason = "methodology_" + reflection_methodology_gate["decision"]
                    break
                user_decision_required = reflection_state["user_decision_required"]
                decision_question = reflection_state["decision_question"]
                decision_context = reflection_state["decision_context"]
                if user_decision_required and decision_question == "":
                    decision_question = short_reflection_note
                if user_decision_required and decision_question != "":
                    pending_user_decision = {
                        "phase": "reflection",
                        "question": decision_question,
                        "context": decision_context,
                        "proposed_next_calls": proposed_next_calls,
                    }
                    result["direct_ai_message"] = decision_question
                    stop_reason = "awaiting_user_decision"
                    break
                if reflection_action == "final_answer":
                    stop_reason = "final_answer"
                    break

                if continue_deferred_calls and deferred_calls_for_next_round:
                    revised_calls = self._merge_mcp_call_lists(
                        revised_calls, deferred_calls_for_next_round, max_queued_calls
                    )
                current_round_calls, deferred_calls = self._split_mcp_call_queue(revised_calls, max_calls_per_round)
                deferred_calls_for_next_round = list(deferred_calls)
                if len(current_round_calls) == 0:
                    stop_reason = "no_more_valid_calls"
                    break

                current_round_failures: List[Dict[str, Any]] = []
                for call in current_round_calls:
                    if self.app.ai.is_current_run_canceled():
                        result["canceled"] = True
                        return result
                    method = str(call.get("method", "")).strip()
                    params = call.get("params", {})
                    if not isinstance(params, dict):
                        params = {}
                    display_params, response, executed_remotely = self._execute_validated_mcp_call(
                        method,
                        params,
                        allowed_methods,
                        _prepare_mcp_request,
                        signals,
                        chat_idx,
                    )
                    append_tool_exchange(method, display_params, response)
                    failure_summary = self._summarize_mcp_failure(method, display_params, response)
                    if failure_summary is not None:
                        current_round_failures.append(failure_summary)
                previous_round_failures = current_round_failures
            else:
                if stop_reason == "":
                    stop_reason = "max_reflection_rounds_reached"

            if pending_user_decision is not None:
                agent_state_snapshot = {
                    "type": "mcp_agent_state",
                    "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                    "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                    "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                    "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                    "stop_reason": stop_reason,
                    "pending_calls": [],
                    "pending_user_decision": pending_user_decision,
                }
                agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
                if tool_messages_streamed:
                    progress_payload = {
                        "chat_idx": chat_idx,
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                    signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
                else:
                    tool_messages.append(
                        {
                            "msg_type": "agent_state",
                            "msg_author": "ai_agent",
                            "msg_content": agent_state_content,
                        }
                    )
                result["tool_messages"] = tool_messages
                result["stream_messages"] = []
                return result

            self._emit_mcp_status(signals, chat_idx, _('Preparing response...'))
            final_system_prompt, final_prompt = self._mcp_final_answer_phase_prompts(
                final_hint,
                stop_reason,
                methodology_gate,
            )

            agent_state_snapshot = {
                "type": "mcp_agent_state",
                "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                "stop_reason": stop_reason,
                "pending_calls": [],
                "pending_user_decision": None,
            }
            agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
            if tool_messages_streamed:
                progress_payload = {
                    "chat_idx": chat_idx,
                    "msg_type": "agent_state",
                    "msg_author": "ai_agent",
                    "msg_content": agent_state_content,
                }
                signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
            else:
                tool_messages.append(
                    {
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                )

            final_stream_messages = build_phase_messages(final_system_prompt, final_prompt)
            result["stream_messages"] = final_stream_messages
            result["tool_messages"] = tool_messages
            return result
        except Exception as err:
            result["error"] = _('Error during MCP-based code analysis bootstrap: ') + self.app.ai._exception_summary(err)
            return result
        finally:
            if ai_change_set_id != "":
                self._discard_empty_ai_change_set(ai_change_set_id)

    def new_text_analysis(self):
        """analyze a piece of text from an empirical document"""
        if not ensure_ai_ready(self.app, _("AI Text Analysis")):
            return
        if self.app.project_name == "":
            msg = _('No project open.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return
        if self.app.settings['ai_enable'] != 'True':
            msg = _('The AI is disabled. Go to "AI > Setup Wizard" first.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return

        msg = _('We will now switch to the text coding workspace.\n There you can open a document, select a piece of text, right click on it and choose "AI Text Analysis" from the context menu.')
        msg_box = QtWidgets.QMessageBox(self)
        msg_box.setStyleSheet("* {font-size:" + str(self.app.settings['fontsize']) + "pt} ")
        reply = msg_box.question(
            self,
            _('AI Text Analysis'),
            msg,
            QtWidgets.QMessageBox.StandardButton.Ok | QtWidgets.QMessageBox.StandardButton.Cancel,
            QtWidgets.QMessageBox.StandardButton.Ok  # <--- Default button
        )
        if reply == QtWidgets.QMessageBox.StandardButton.Ok:
            self.main_window.text_coding(task='documents')
        else:
            return

    def new_code_analysis(self):
        """Start a new code analysis as an MCP-backed AI agent chat."""
        if not ensure_ai_ready(self.app, _("Code analysis")):
            return
        if self.app.project_name == "":
            msg = _('No project open.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return
        if self.app.settings['ai_enable'] != 'True':
            msg = _('The AI is disabled. Go to "AI > Setup Wizard" first.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return
       
        ui = DialogAiSearch(self.app, 'code_analysis')
        ret = ui.exec()
        if ret == QtWidgets.QDialog.DialogCode.Accepted:
            code_name = str(ui.selected_code_name if ui.selected_code_name is not None else '').strip()
            code_memo = str(ui.selected_code_memo if ui.selected_code_memo is not None else '').strip()
            file_ids = list(ui.selected_file_ids or [])
            code_ids = list(ui.selected_code_ids or [])
            code_scope = list(getattr(ui, 'selected_code_scope', []) or [])
            coder_names = list(ui.coder_names or [])
            filter_info = dict(ui.selected_filter_info) if isinstance(ui.selected_filter_info, dict) else {}
            prompt_record = ui.current_prompt
            if prompt_record is None:
                msg = _('The selected code analysis prompt could not be loaded.')
                Message(self.app, _('AI prompts'), msg, "warning").exec()
                return

            segment_count = self._count_code_segments_for_selection(code_ids, file_ids, coder_names)
            if segment_count == 0:
                msg = _('No codings found for this particuar combination of coder, document filter, and code.')
                Message(self.app, _('Code analysis'), msg, 'warning').exec()
                return

            summary = _('Analyzing the data coded as "{}" ({} matching segments in scope.)').format(code_name, segment_count)
            prompt_label = self._analysis_prompt_display_name_and_scope(prompt_record, 'code_analysis')
            summary += _('\nPrompt:') + f' {prompt_label}'
            summary += ' · ' + _('\nMaterial:').lstrip() + ' ' + self._code_analysis_filter_summary(
                file_ids, coder_names, filter_info
            )
            logger.debug('New code analysis chat.')
            self.new_chat(_('Code analysis') + f' "{code_name}"', 'code_analysis', summary, prompt_label)
            # warn if project memo empty 
            project_memo = extract_ai_memo(self.app.get_project_memo())
            if len(project_memo) == 0:
                msg = _('Note that it is highly recommended to use the project memo (Menu "Project > Project Memo") \
to include a short description of your project\'s research topics, questions, objectives, and the empirical \
data collected. This information will accompany every prompt sent to the AI, resulting in much more targeted results.')
                self.process_message('info', msg)

            chat_idx = self.current_chat_idx
            self._persist_agent_prompt_record(chat_idx, prompt_record)
            self.process_message(
                'env_update',
                self._code_analysis_scope_env_update(
                    code_name, code_memo, code_ids, coder_names, file_ids, filter_info, code_scope
                ),
                chat_idx,
            )
            bootstrap_spec = {
                "code_name": code_name,
                "code_memo": code_memo,
                "code_ids": code_ids,
                "code_scope": code_scope,
                "coder_names": coder_names,
                "file_ids": file_ids,
                "filter_info": filter_info,
                "prompt_name": prompt_record.name,
                "prompt_scope": prompt_record.scope,
            }
            messages = self.history_get_ai_messages_compacted()
            self._start_mcp_agent_worker(messages, chat_idx, self._mcp_code_analysis_worker, bootstrap_spec)

    def new_code_chat(self):
        """Legacy alias for starting a new code analysis chat."""

        self.new_code_analysis()
 
    def new_topic_exploration(self):
        """Start a new topic exploration as an MCP-backed AI agent chat."""
        if not ensure_ai_ready(self.app, _("Topic exploration")):
            return
        if self.app.project_name == "":
            msg = _('No project open.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return
        if self.app.settings['ai_enable'] != 'True':
            msg = _('The AI is disabled. Go to "AI > Setup Wizard" first.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return
       
        ui = DialogAiSearch(self.app, 'topic_exploration')
        ret = ui.exec()
        if ret == QtWidgets.QDialog.DialogCode.Accepted:
            topic_name = str(ui.selected_code_name if ui.selected_code_name is not None else '').strip()
            topic_description = str(ui.selected_code_memo if ui.selected_code_memo is not None else '').strip()
            file_ids = list(ui.selected_file_ids or [])
            filter_info = dict(ui.selected_filter_info) if isinstance(ui.selected_filter_info, dict) else {}
            prompt_record = ui.current_prompt
            if prompt_record is None:
                msg = _('The selected topic exploration prompt could not be loaded.')
                Message(self.app, _('AI prompts'), msg, "warning").exec()
                return

            summary = _('Exploring the free topic "{}" in the data.').format(topic_name)
            if topic_description != '':
                summary += _('\nDescription:') + f' {topic_description}'
            prompt_label = self._analysis_prompt_display_name_and_scope(prompt_record, 'topic_exploration')
            summary += _('\nPrompt:') + f' {prompt_label}'
            summary += ' · ' + _('\nMaterial:').lstrip() + ' ' + self._topic_exploration_filter_summary(
                file_ids, filter_info
            )
            logger.debug('New topic exploration chat.')
            self.new_chat(_('Topic exploration') + f' "{topic_name}"', 'topic_exploration', summary, prompt_label)
            # warn if project memo empty 
            project_memo = extract_ai_memo(self.app.get_project_memo())
            if len(project_memo) == 0:
                msg = _('Note that it is highly recommended to use the project memo (Menu "Project > Project Memo") \
to include a short description of your project\'s research topics, questions, objectives, and the empirical \
data collected. This information will accompany every prompt sent to the AI, resulting in much more targeted results.')
                self.process_message('info', msg)

            chat_idx = self.current_chat_idx
            self._persist_agent_prompt_record(chat_idx, prompt_record)
            self.process_message(
                'env_update',
                self._topic_exploration_scope_env_update(topic_name, topic_description, file_ids, filter_info),
                chat_idx,
            )
            bootstrap_spec = {
                "topic_name": topic_name,
                "topic_description": topic_description,
                "file_ids": file_ids,
                "filter_info": filter_info,
                "prompt_name": prompt_record.name,
                "prompt_scope": prompt_record.scope,
            }
            messages = self.history_get_ai_messages_compacted()
            self._start_mcp_agent_worker(messages, chat_idx, self._mcp_topic_exploration_worker, bootstrap_spec)

    def new_topic_chat(self):
        """Legacy alias for starting a new topic exploration chat."""

        self.new_topic_exploration()

    def get_filename(self, id_) -> str:
        """Return the filename for a source id
        Args:
            id_: source id
        Returns:
            str: name | '' if nothing found
        """
        # This might be called from a different thread (ai asynch operations), so have to create a new database connection
        conn = sqlite3.connect(os.path.join(self.app.project_path, 'data.qda'))
        cur = conn.cursor()
        cur.execute(f'select name from source where id = {id_}')
        res = cur.fetchone()[0]
        if res is not None:
            return res
        else:
            return ''

    def new_topic_chat_callback(self, chunks: List[Document], chat_idx: Optional[int] = None):
        # Analyze the data found
        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if self._chat_scope_status(chat_idx) == 'canceled':
            self._log_chat_canceled_env_update(chat_idx, partial_response=False)
            self.process_message('info', _('Chat has been canceled by the user.'), chat_idx)
            if chat_idx == self.current_chat_idx:
                self.update_chat_window()
            return
        if chunks is None or len(chunks) == 0:
            msg = _('Sorry, the AI could could not find any data related to "') + self.ai_search_code_name + '".'
            self.process_message('info', msg, chat_idx)
            if chat_idx == self.current_chat_idx:
                self.update_chat_window()
            return
        
        self.ai_semantic_search_chunks = chunks                
        msg = _('Found related data. Analyzing the most relevant segments closer.')
        self.process_message('info', msg)
        self.update_chat_window()
        
        # store the found chunks in the table "topic_chat_embeddings" for later
        cursor = self.chat_history_conn.cursor()
        chat_id = int(self.chat_list[chat_idx][0])
        for i in range(len(chunks)):
            cursor.execute('''
                INSERT INTO topic_chat_embeddings (chat_id, docstore_id, position, used_flag)
                VALUES (?, ?, ?, ?)
            ''', (chat_id, chunks[i].id, i, (1 if i < topic_analysis_max_chunks else 0)))
        self.chat_history_conn.commit()                                

        ai_data = []
        max_ai_data_length = round(0.5 * (self.app.ai.large_llm_context_window * 4)) 
        max_ai_data_length_reached = False  # TODO varaible not used
        ai_data_length = 0
        for i in range(0, topic_analysis_max_chunks):
            if i >= len(chunks): 
                break
            if ai_data_length >= max_ai_data_length:
                max_ai_data_length_reached = True  # TODO variable not used
                break
            chunk = chunks[i]
            fulltext = self.app.get_text_fulltext(chunk.metadata["id"])
            line_start, line_end = self.app.get_line_numbers(fulltext, 
                                                             chunk.metadata["start_index"], 
                                                             chunk.metadata["start_index"] + len(chunk.page_content))
            ai_data.append({
                'source_id': f'{chunk.metadata["id"]}_{chunk.metadata["start_index"]}_{len(chunk.page_content)}_{line_start}_{line_end}',
                'source_name': self.get_filename(int(chunk.metadata['id'])),
                'quote': chunk.page_content,
                'line_start': line_start,
                'line_end': line_end
            })
            ai_data_length += len(chunk.page_content)
        
        ai_data_json = json.dumps(ai_data)
            
        ai_instruction = (
            f'You are exploring the topic "{self.ai_search_code_name}" with the following description: "{self.ai_search_code_memo}". \n'
            f'A semantic search in the empirical data resulted in the the following list of chunks of empirical data which might be relevant '
            f'for the exploration of the given topic:\n'   
            f'{ai_data_json}\n'
            f'Your task is to analyze the given empirical data following these instructions: {self.ai_prompt.content}\n'
            f'The whole discussion should be based updon the the empirical data provided and its proper interpretation. '
            f'Do not make any assumptions which are not supported by the data. '
            f'Please mention the sources that your refer to from the given empirical data, using an html anchor tag of the following form: '
            '(<a href="chunk:{source_id}">{source_name}: {line_start} - {line_end}</a>)\n' 
            f'Always answer in the following language: "{self.app.ai.get_curr_language()}".'
        )    
        logger.debug(f'Topic chat prompt:\n{ai_instruction}')
        self.process_message('instruct', ai_instruction)
        self.update_chat_window()   
                
    def topic_chat_get_actions(self) -> List[str]:
        # Analyze more data found in the semantic search
        cursor = self.chat_history_conn.cursor()
        chat_id = int(self.chat_list[self.current_chat_idx][0])
        cursor.execute(f'''
            SELECT id, docstore_id
            FROM topic_chat_embeddings
            WHERE chat_id = {chat_id} AND used_flag = 0
            ORDER BY position
            LIMIT 1
        ''')
        if cursor.fetchone() is None: # no data left
            return []
        
        msg = '<a href="action:topic_chat_analyze_more">' + _('Analyze more data...') + '</a>'
        return [msg]
            
    def topic_chat_analyze_more(self): 
        # Analyze more data found in the semantic search
        self.ai_output_autoscroll = True
        cursor = self.chat_history_conn.cursor()
        chat_id = int(self.chat_list[self.current_chat_idx][0])
        cursor.execute(f'''
            SELECT id, docstore_id
            FROM topic_chat_embeddings
            WHERE chat_id = {chat_id} AND used_flag = 0
            ORDER BY position
            LIMIT 30
        ''')
        res = cursor.fetchall()
        
        if res and len(res) > 0:
            topic_chat_embeddings_ids = [row[0] for row in res]
            docstore_ids = [row[1] for row in res]
            chunks = self.app.ai.sources_vectorstore.faiss_db_retrieve_documents(docstore_ids)  
        else:
            chunks = None   
        
        if chunks is None or len(chunks) == 0:
            msg = _('Error: There is no more data to analyze.')
            self.process_message('info', msg)
            self.update_chat_window()  
            return
        
        msg = _('Expanding the analysis with more data.')
        self.process_message('info', msg)
        self.update_chat_window()  
                        
        # self.ai_semantic_search_chunks = chunks
        ai_data = []
        max_ai_data_length = round(0.5 * (self.app.ai.large_llm_context_window * 4)) 
        max_ai_data_length_reached = False  # TODO varaible not used
        ai_data_length = 0
        for i in range(0, len(chunks)):
            if ai_data_length >= max_ai_data_length:
                max_ai_data_length_reached = True  # TODO variable not used
                break
            chunk = chunks[i]
            fulltext = self.app.get_text_fulltext(chunk.metadata["id"])
            line_start, line_end = self.app.get_line_numbers(fulltext, 
                                                             chunk.metadata["start_index"], 
                                                             chunk.metadata["start_index"] + len(chunk.page_content))
            ai_data.append({
                'source_id': f'{chunk.metadata["id"]}_{chunk.metadata["start_index"]}_{len(chunk.page_content)}_{line_start}_{line_end}',
                'source_name': self.get_filename(int(chunk.metadata['id'])),
                'quote': chunk.page_content,
                'line_start': line_start,
                'line_end': line_end
            })
            ai_data_length += len(chunk.page_content)
        
        ai_data_json = json.dumps(ai_data)
            
        ai_instruction = (
            f'Here are more chunks of empirical data from the semantic search described at the beginning '
            'of this conversation: \n'
            f'{ai_data_json}\n\n'
            f'Considering this data, are there any important aspects we must add to the analysis above '
            f'or do we need to revise our conclusions? Make sure to not digress. Ignore any data that is '
            f'not related to the topic of this analysis. Keep your answer short. '
            f'(Do not refer to these instructions in your answer, as they are not visible to the user.)'
        )    
        
        logger.debug(f'Topic chat analyze more prompt:\n{ai_instruction}')
        self.process_message('instruct', ai_instruction)
        self.update_chat_window()
        
        # mark all newly analyzed chunks of data as 'used':
        placeholders = ','.join(['?'] * len(topic_chat_embeddings_ids))
        query = f'''
            UPDATE topic_chat_embeddings
            SET used_flag = 1
            WHERE id IN ({placeholders})
        '''
        cursor.execute(query, topic_chat_embeddings_ids)
        self.chat_history_conn.commit()

    def _text_analysis_document_uri(self, doc_id: int, start_pos: int, text_length: int) -> str:
        """Build the MCP document URI for one selected text passage."""

        params = [
            ("start", str(max(0, int(start_pos)))),
            ("length", str(max(1, int(text_length)))),
        ]
        return f"qualcoder://documents/text/{int(doc_id)}?" + urlencode(params, doseq=True)

    def _text_analysis_scope_env_update(self, doc_id: int, doc_name: str, start_pos: int, text_length: int) -> str:
        """Build one durable scope note for text analysis agent chats."""

        return "\n".join(
            [
                'System event: This AI agent chat was started in text analysis mode.',
                f'Source document: "{str(doc_name).strip()}".',
                f'Selected passage: quote:{int(doc_id)}_{int(start_pos)}_{int(text_length)} ({int(text_length)} characters).',
                'Base the analysis primarily on the selected text passage.',
                'If narrowly targeted additional material would directly help to fulfill the active analysis prompt, you may retrieve and use it.',
                'Keep any expansion tightly focused, such as immediate context from the same document or a small number of closely relevant comparison passages.',
                'If a broader scope expansion would be helpful, ask the user for permission first.',
            ]
        )

    def _text_analysis_bootstrap_contract(self, doc_name: str, prompt: AgentPromptRecord,
                                          text_length: int) -> str:
        """Build the task contract for the first text-analysis turn before normal agent finalization."""

        prompt_name = str(prompt.name if prompt is not None and prompt.name is not None else '').strip()
        source_name = str(doc_name if doc_name is not None else '').strip()
        return self._load_internal_prompt_text(
            "text-analysis/_bootstrap",
            {
                "SOURCE_NAME": source_name,
                "TEXT_LENGTH": int(text_length),
                "PROMPT_NAME": prompt_name,
            },
        )

    def _resolve_text_analysis_prompt_payload(self, prompt_payload: Any) -> Optional[AgentPromptRecord]:
        """Resolve one text-analysis prompt from a menu payload or prompt record."""

        prompt_name = ""
        prompt_scope = ""

        if isinstance(prompt_payload, AgentPromptRecord):
            prompt_name = str(prompt_payload.name if prompt_payload.name is not None else "").strip()
            prompt_scope = str(prompt_payload.scope if prompt_payload.scope is not None else "").strip()
        elif isinstance(prompt_payload, dict):
            prompt_name = str(prompt_payload.get("name", "") if prompt_payload.get("name", "") is not None else "").strip()
            prompt_scope = str(prompt_payload.get("scope", "") if prompt_payload.get("scope", "") is not None else "").strip()
        elif isinstance(prompt_payload, (tuple, list)) and len(prompt_payload) > 0:
            prompt_name = str(prompt_payload[0] if prompt_payload[0] is not None else "").strip()
            if len(prompt_payload) > 1:
                prompt_scope = str(prompt_payload[1] if prompt_payload[1] is not None else "").strip()
        elif isinstance(prompt_payload, str):
            prompt_name = str(prompt_payload).strip()
        else:
            prompt_name = str(getattr(prompt_payload, 'name', '') if prompt_payload is not None else '').strip()
            prompt_scope = str(getattr(prompt_payload, 'scope', '') if prompt_payload is not None else '').strip()

        if prompt_name == "":
            return None
        if prompt_scope != "":
            return self.agent_prompts_catalog.find_prompt_variant(
                prompt_name,
                prompt_scope,
                prompt_type="text_analysis",
                apply_init=False,
            )

        prompt_record = self.agent_prompts_catalog.get_prompt(prompt_name)
        if prompt_record is None:
            return None
        if self.agent_prompts_catalog.prompt_type_from_name(prompt_record.name) != "text_analysis":
            return None
        return prompt_record

    def _mcp_text_analysis_worker(self, messages: List[Any], chat_idx: int,
                                  bootstrap_spec: Dict[str, Any], signals=None) -> Dict[str, Any]:
        """Run the first text analysis turn on top of the normal MCP agent flow."""

        result: Dict[str, Any] = {
            "chat_idx": chat_idx,
            "stream_messages": [],
            "tool_messages": [],
            "canceled": False,
            "direct_ai_message": "",
            "direct_info_message": "",
        }
        allowed_methods = {
            "initialize",
            "resources/list",
            "resources/templates/list",
            "resources/read",
            "tools/list",
            "tools/call",
        }
        spec = dict(bootstrap_spec) if isinstance(bootstrap_spec, dict) else {}
        doc_id = int(spec.get("doc_id", -1) or -1)
        doc_name = str(spec.get("doc_name", "")).strip()
        start_pos = int(spec.get("start_pos", 0) or 0)
        text_length = int(spec.get("text_length", 0) or 0)
        prompt_name = str(spec.get("prompt_name", "")).strip()
        prompt_scope = str(spec.get("prompt_scope", "")).strip()

        prompt_record = self.agent_prompts_catalog.find_prompt_variant(
            prompt_name,
            prompt_scope,
            prompt_type="text_analysis",
            apply_init=False,
        )
        if prompt_record is None:
            raise ValueError(_("The selected text analysis prompt could not be loaded."))
        if doc_id <= 0 or text_length <= 0:
            raise ValueError(_("No text passage is available for this text analysis."))

        history_messages: List[Any] = list(messages)
        agent_messages: List[Any] = [msg for msg in history_messages if not isinstance(msg, SystemMessage)]
        mcp_base_system_prompt = self._mcp_base_system_prompt()
        ai_change_set_id = self._begin_ai_change_set(history_messages, chat_idx)
        final_hint = ""
        tool_messages: List[Dict[str, str]] = []
        tool_messages_streamed = signals is not None and getattr(signals, "progress", None) is not None
        bootstrap_calls: List[Tuple[str, Dict[str, Any]]] = [
            ("initialize", {}),
            ("resources/list", {}),
            ("resources/templates/list", {}),
        ]
        read_length = int(getattr(self.ai_mcp_server, 'max_read_length', 12000))
        bootstrap_calls.extend(
            (
                "resources/read",
                {"uri": self._text_analysis_document_uri(
                    doc_id, start_pos + offset, min(read_length, text_length - offset)
                )},
            )
            for offset in range(0, text_length, read_length)
        )
        reflection_json_schema = self._mcp_reflection_json_schema()
        max_calls_per_round = AI_AGENT_MAX_CALLS_PER_ROUND
        max_reflection_rounds = AI_AGENT_MAX_REFLECTION_ROUNDS
        max_queued_calls = AI_AGENT_MAX_QUEUED_CALLS
        stop_reason = ""
        latest_plan_summary = "Prepared the selected text passage for analysis."
        latest_reflection_summary = ""
        methodology_gate = self._empty_methodology_gate()
        pending_user_decision = None
        deferred_calls_for_next_round: List[Dict[str, Any]] = []
        previous_round_failures: List[Dict[str, Any]] = []

        def _prepare_mcp_request(method_name: str, raw_params: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
            prepared_request_params = dict(raw_params) if isinstance(raw_params, dict) else {}
            prepared_display_params = dict(prepared_request_params)
            if method_name == "tools/call" and ai_change_set_id != "":
                prepared_request_params["_ai_change_set_id"] = ai_change_set_id
            return prepared_request_params, prepared_display_params

        def append_tool_exchange(method_name: str, method_params: Dict[str, Any], rpc_response: Dict[str, Any]):
            call_content = json.dumps(
                {"action": "mcp_call", "method": method_name, "params": method_params},
                ensure_ascii=False,
            )
            result_content = self._compact_mcp_result_content(method_name, method_params, rpc_response)
            agent_messages.append(AIMessage(content=call_content))
            agent_messages.append(HumanMessage(content=result_content))
            if tool_messages_streamed:
                signals.progress.emit(json.dumps({
                    "chat_idx": chat_idx,
                    "msg_type": "tool_call",
                    "msg_author": "ai_agent",
                    "msg_content": call_content,
                }, ensure_ascii=False))
                signals.progress.emit(json.dumps({
                    "chat_idx": chat_idx,
                    "msg_type": "tool_result",
                    "msg_author": "mcp_server",
                    "msg_content": result_content,
                }, ensure_ascii=False))
            else:
                tool_messages.append({"msg_type": "tool_call", "msg_author": "ai_agent", "msg_content": call_content})
                tool_messages.append({"msg_type": "tool_result", "msg_author": "mcp_server", "msg_content": result_content})

        def append_single_instruct_log(phase: str, role: str, content: str):
            payload = json.dumps(
                {
                    "phase": str(phase if phase is not None else "").strip() or "text_analysis",
                    "role": str(role if role is not None else "").strip() or "user",
                    "content": content,
                },
                ensure_ascii=False,
            )
            if tool_messages_streamed:
                signals.progress.emit(json.dumps({
                    "chat_idx": chat_idx,
                    "msg_type": "single_instruct",
                    "msg_author": "ai_agent",
                    "msg_content": payload,
                }, ensure_ascii=False))
            else:
                tool_messages.append({"msg_type": "single_instruct", "msg_author": "ai_agent", "msg_content": payload})

        try:
            self._emit_mcp_status_text(signals, chat_idx, _('Preparing selected text passage...'), status_kind="planning")
            for method, params in bootstrap_calls:
                if self.app.ai.is_current_run_canceled():
                    result["canceled"] = True
                    return result
                request_params, display_params = _prepare_mcp_request(method, params)
                status_text = self.ai_mcp_server.describe_status_event(method, request_params)
                self._emit_mcp_status(signals, chat_idx, status_text)
                _request, response = self._run_mcp_request(method, request_params)
                append_tool_exchange(method, display_params, response)

            reflection_system_prompt = self._build_mcp_combined_system_prompt(
                self._text_analysis_bootstrap_contract(doc_name, prompt_record, text_length)
                + "\n\n"
                + self._mcp_reflection_system_prompt()
            )
            reflection_prompt = (
                "Reflect on whether the currently retrieved evidence is sufficient for this text analysis and return JSON now. "
                "If not, propose only the minimal additional MCP calls needed."
            )

            def build_phase_request_message(phase_contract: str, trailing_instruction: str) -> HumanMessage:
                parts: List[str] = []
                phase_text = str(phase_contract if phase_contract is not None else "").strip()
                trailing_text = str(trailing_instruction if trailing_instruction is not None else "").strip()
                if phase_text != "":
                    parts.append(phase_text)
                if trailing_text != "":
                    parts.append(trailing_text)
                return HumanMessage(content="\n\n".join(parts).strip())

            def build_phase_messages(phase_contract: str, trailing_instruction: str) -> List[Any]:
                phase_messages: List[Any] = []
                if mcp_base_system_prompt != "":
                    phase_messages.append(SystemMessage(content=mcp_base_system_prompt))
                phase_messages.extend(agent_messages)
                phase_messages.append(build_phase_request_message(phase_contract, trailing_instruction))
                return phase_messages

            for reflection_round in range(max_reflection_rounds):
                if self.app.ai.is_current_run_canceled():
                    result["canceled"] = True
                    return result

                current_reflection_prompt = reflection_prompt
                if len(deferred_calls_for_next_round) > 0:
                    current_reflection_prompt += (
                        "\nDeferred calls from the previous execution queue "
                        f"(not yet executed because the round limit is {max_calls_per_round}):\n"
                        + json.dumps(deferred_calls_for_next_round, ensure_ascii=False)
                    )
                if len(previous_round_failures) > 0:
                    current_reflection_prompt += self._mcp_failure_feedback_block(previous_round_failures)
                append_single_instruct_log(
                    "reflection",
                    "user",
                    build_phase_request_message(reflection_system_prompt, current_reflection_prompt).content,
                )
                reflection_messages = build_phase_messages(reflection_system_prompt, current_reflection_prompt)
                try:
                    reflection_data = self._invoke_json_llm_with_step_timeout(
                        reflection_messages,
                        schema_name='mcp_reflection_control',
                        response_schema=reflection_json_schema,
                        context='mcp_json_reflection',
                        step_name=_("Internal reflection"),
                        status_kind="reflection",
                        signals=signals,
                        chat_idx=chat_idx,
                        has_deferred_calls=bool(deferred_calls_for_next_round),
                    )
                except TimeoutError:
                    latest_reflection_summary = N_('Internal reflection timed out; proceeding with the collected evidence.')
                    self._emit_mcp_status_text(
                        signals,
                        chat_idx,
                        _(latest_reflection_summary),
                        status_kind="reflection",
                    )
                    stop_reason = "reflection_timeout"
                    break

                reflection_state = self._parse_mcp_reflection_response(
                    reflection_data,
                    allowed_methods,
                    max_queued_calls,
                    max_calls_per_round,
                )
                reflection_summary = reflection_state["reflection_summary"]
                if reflection_summary != "":
                    latest_reflection_summary = reflection_summary
                reflection_brief = reflection_state["answer_brief"]
                if reflection_brief != "":
                    final_hint = reflection_brief
                reflection_methodology_gate = reflection_state["methodology_gate"]
                methodology_gate = self._merge_methodology_gate(methodology_gate, reflection_methodology_gate)
                reflection_action = reflection_state["action"]
                continue_deferred_calls = reflection_state["continue_deferred_calls"]
                revised_calls = reflection_state["revised_calls"]
                proposed_next_calls = reflection_state["proposed_next_calls"]
                short_reflection_note = self._short_reflection_note(reflection_summary)
                if short_reflection_note != "":
                    self._emit_mcp_status_text(signals, chat_idx, short_reflection_note, status_kind="reflection")
                if self._is_methodology_gate_blocking(reflection_methodology_gate):
                    stop_reason = "methodology_" + reflection_methodology_gate["decision"]
                    break
                user_decision_required = reflection_state["user_decision_required"]
                decision_question = reflection_state["decision_question"]
                decision_context = reflection_state["decision_context"]
                if user_decision_required and decision_question == "":
                    decision_question = short_reflection_note
                if user_decision_required and decision_question != "":
                    pending_user_decision = {
                        "phase": "reflection",
                        "question": decision_question,
                        "context": decision_context,
                        "proposed_next_calls": proposed_next_calls,
                    }
                    result["direct_ai_message"] = decision_question
                    stop_reason = "awaiting_user_decision"
                    break
                if reflection_action == "final_answer":
                    stop_reason = "final_answer"
                    break

                if continue_deferred_calls and deferred_calls_for_next_round:
                    revised_calls = self._merge_mcp_call_lists(
                        revised_calls, deferred_calls_for_next_round, max_queued_calls
                    )
                current_round_calls, deferred_calls = self._split_mcp_call_queue(revised_calls, max_calls_per_round)
                deferred_calls_for_next_round = list(deferred_calls)
                if len(current_round_calls) == 0:
                    stop_reason = "no_more_valid_calls"
                    break

                current_round_failures: List[Dict[str, Any]] = []
                for call in current_round_calls:
                    if self.app.ai.is_current_run_canceled():
                        result["canceled"] = True
                        return result
                    method = str(call.get("method", "")).strip()
                    params = call.get("params", {})
                    if not isinstance(params, dict):
                        params = {}
                    display_params, response, executed_remotely = self._execute_validated_mcp_call(
                        method,
                        params,
                        allowed_methods,
                        _prepare_mcp_request,
                        signals,
                        chat_idx,
                    )
                    append_tool_exchange(method, display_params, response)
                    failure_summary = self._summarize_mcp_failure(method, display_params, response)
                    if failure_summary is not None:
                        current_round_failures.append(failure_summary)
                previous_round_failures = current_round_failures
            else:
                if stop_reason == "":
                    stop_reason = "max_reflection_rounds_reached"

            if pending_user_decision is not None:
                agent_state_snapshot = {
                    "type": "mcp_agent_state",
                    "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                    "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                    "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                    "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                    "stop_reason": stop_reason,
                    "pending_calls": [],
                    "pending_user_decision": pending_user_decision,
                }
                agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
                if tool_messages_streamed:
                    progress_payload = {
                        "chat_idx": chat_idx,
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                    signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
                else:
                    tool_messages.append(
                        {
                            "msg_type": "agent_state",
                            "msg_author": "ai_agent",
                            "msg_content": agent_state_content,
                        }
                    )
                result["tool_messages"] = tool_messages
                result["stream_messages"] = []
                return result

            self._emit_mcp_status(signals, chat_idx, _('Preparing response...'))
            final_system_prompt, final_prompt = self._mcp_final_answer_phase_prompts(
                final_hint,
                stop_reason,
                methodology_gate,
            )

            agent_state_snapshot = {
                "type": "mcp_agent_state",
                "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                "stop_reason": stop_reason,
                "pending_calls": [],
                "pending_user_decision": None,
            }
            agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
            if tool_messages_streamed:
                progress_payload = {
                    "chat_idx": chat_idx,
                    "msg_type": "agent_state",
                    "msg_author": "ai_agent",
                    "msg_content": agent_state_content,
                }
                signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
            else:
                tool_messages.append(
                    {
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                )

            final_stream_messages = build_phase_messages(final_system_prompt, final_prompt)
            result["stream_messages"] = final_stream_messages
            result["tool_messages"] = tool_messages
            return result
        except Exception as err:
            result["error"] = _('Error during MCP-based text analysis bootstrap: ') + self.app.ai._exception_summary(err)
            return result
        finally:
            if ai_change_set_id != "":
                self._discard_empty_ai_change_set(ai_change_set_id)

    def new_text_chat(self, doc_id: int, doc_name: str, text: str, start_pos: int, prompt: Any) -> None:
        """Start one text analysis chat for the selected text passage."""

        if not ensure_ai_ready(self.app, _("AI Text Analysis")):
            return
        if self.app.project_name == "":
            msg = _('No project open.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return
        if self.app.settings['ai_enable'] != 'True':
            msg = _('The AI is disabled. Go to "AI > Setup Wizard" first.')
            Message(self.app, _('AI not enabled'), msg, "warning").exec()
            return
        prompt_record = self._resolve_text_analysis_prompt_payload(prompt)
        if prompt_record is None:
            msg = _('The selected text analysis prompt could not be loaded.')
            Message(self.app, _('AI prompts'), msg, "warning").exec()
            return

        max_ai_data_length = max(4000, round(0.5 * (self.app.ai.large_llm_context_window * 4)))
        if len(text) > max_ai_data_length:
            msg = _('The text is too long to be analyzed in one go. Please select a shorter passage.')
            Message(self.app, _('AI text analysis'), msg, "warning").exec()
            return

        self.main_window.ai_go_chat()  # show chat dialog

        text_length = len(text)
        summary = (
            _('Analyzing text from ')
            + f'<a href="quote:{doc_id}_{start_pos}_{text_length}">{doc_name}</a> ('
            + str(text_length)
            + _(' characters).')
        )
        summary += _('\nPrompt:') + f' {self._analysis_prompt_display_name_and_scope(prompt_record, "text_analysis")}'
        logger.debug('New text analysis chat.')
        self.new_chat(
            _('Text analysis') + f' "{doc_name}"',
            'text_analysis',
            summary,
            self._analysis_prompt_display_name_and_scope(prompt_record, "text_analysis"),
        )

        chat_idx = self.current_chat_idx
        self._persist_agent_prompt_record(chat_idx, prompt_record)
        self.process_message(
            'env_update',
            self._text_analysis_scope_env_update(int(doc_id), str(doc_name), int(start_pos), text_length),
            chat_idx,
        )
        bootstrap_spec = {
            "doc_id": int(doc_id),
            "doc_name": str(doc_name),
            "start_pos": int(start_pos),
            "text_length": text_length,
            "prompt_name": prompt_record.name,
            "prompt_scope": prompt_record.scope,
        }
        messages = self.history_get_ai_messages_compacted()
        self._start_mcp_agent_worker(messages, chat_idx, self._mcp_text_analysis_worker, bootstrap_spec)
        
    def delete_chat(self):
        """Delete the selected chats after confirmation."""
        selected_rows = self._selected_chat_rows()
        if len(selected_rows) == 0:
            return
        selected_chat_ids = [int(self.chat_list[row][0]) for row in selected_rows]
        if len(selected_rows) == 1:
            chat_row = selected_rows[0]
            chat_name = self._display_chat_name(
                self.chat_list[chat_row][1],
                self.chat_list[chat_row][2],
            )
            msg = _('Do you really want to delete ') + '"' + chat_name + '"?'
            title = _('Delete Chat')
        else:
            msg = _('Do you really want to delete {count} selected chats?').format(count=len(selected_rows))
            title = _('Delete Chats')
        ui = DialogConfirmDelete(self.app, msg, title)
        ok = ui.exec()
        if not ok:
            return
        cursor = self.chat_history_conn.cursor()
        try:
            cursor.executemany('DELETE from chat_messages WHERE chat_id = ?', [(chat_id,) for chat_id in selected_chat_ids])
            cursor.executemany('DELETE from chats WHERE id = ?', [(chat_id,) for chat_id in selected_chat_ids])
            self.chat_history_conn.commit()
        except Exception as e_:
            print(e_)
            self.chat_history_conn.rollback()
            raise
        self._emit_project_table_changes(["chats", "chat_messages"])
        self.current_chat_idx = selected_rows[0]
        self._multi_chat_selection_active = False
        self.fill_chat_list()

    def find_chat_idx(self, chat_id) -> int | None:
        """Returns the index of the chat with the id 'chat_id' in self.chat_list
        """
        if chat_id is None:
            return None 
        for i in range(len(self.chat_list)):
            if self.chat_list[i][0] == chat_id:
                return i
        return None    
    
    def update_ai_busy(self):
        """update question button + progress bar"""
        if self.app.ai is None or not self._chat_scope_active():
            self.ui.pushButton_question.setIcon(qta.icon('mdi6.message-fast-outline', color=self.app.highlight_color()))
            self.ui.pushButton_question.setToolTip(_('Send your question to the AI'))
            self.ui.progressBar_ai.setRange(0, 100)  # Stops the animation
        else:
            if self.ui.progressBar_ai.maximum() > 0: 
                spin_icon = qta.icon("mdi.loading", color=self.app.highlight_color(), animation=qta.Spin(self.ui.pushButton_question))
                self.ui.pushButton_question.setIcon(spin_icon)
                self.ui.pushButton_question.setToolTip(_('Cancel AI generation'))
                self.ui.progressBar_ai.setRange(0, 0)  # Starts the animation
        # Restore the runtime status after temporary menu status tips disappear.
        external_mcp = getattr(self.main_window, "external_mcp", None)
        mcp_active = bool(getattr(external_mcp, "is_running", False))
        self.main_window.statusBar().showMessage(
            runtime_status_bar_text(self.app, mcp_active)
        )

    def on_ai_output_scroll(self, value: int) -> None:
        """Resume following messages when the reader returns to the bottom."""
        self.ai_output_autoscroll = value == self.ui.scrollArea_ai_output.verticalScrollBar().maximum()

    def _follow_ai_output_bottom(self) -> None:
        """Keep the viewport at the bottom as the transcript layout grows."""
        if self._follow_ai_output_layout and self.ai_output_autoscroll and not self.transcript.selecting:
            scrollbar = self.ui.scrollArea_ai_output.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

    def _pause_ai_output_follow(self) -> None:
        """Keep the disclosure in place when work steps are opened or closed."""
        self._follow_ai_output_layout = False

    def _document_y_for_char_position(self, doc: QtGui.QTextDocument, char_pos: int) -> float:
        """Return vertical y-coordinate for a character position in a QTextDocument."""

        max_pos = max(0, int(doc.characterCount()) - 1)
        pos = max(0, min(int(char_pos), max_pos))
        block = doc.findBlock(pos)
        if not block.isValid():
            return 0.0
        block_top = float(doc.documentLayout().blockBoundingRect(block).top())
        layout = block.layout()
        if layout is None or layout.lineCount() == 0:
            return block_top
        rel_pos = max(0, pos - int(block.position()))
        line = layout.lineForTextPosition(rel_pos)
        if not line.isValid():
            line = layout.lineAt(max(0, layout.lineCount() - 1))
        return block_top + float(line.y())

    def _ai_output_label_top(self, label: QtWidgets.QLabel) -> int:
        """Return the document origin within the scrollable transcript."""
        return label.mapTo(self.ui.scrollArea_ai_output_contents, label.contentsRect().topLeft()).y()

    def capture_ai_output_top_anchor(self) -> dict[str, Any]:
        """Capture the top visible message and character before a width change."""
        bar = self.ui.scrollArea_ai_output.verticalScrollBar()
        scroll_value = bar.value()
        if bar.maximum() == 0 or scroll_value == 0:
            return {'mode': 'top'}
        if scroll_value >= bar.maximum() - 2:
            return {'mode': 'bottom'}
        for index, label in enumerate(self.transcript.labels):
            top = self._ai_output_label_top(label)
            if scroll_value >= top + label.contentsRect().height():
                continue
            doc = label.text_document()
            local_y = scroll_value - top
            pos = doc.documentLayout().hitTest(
                QtCore.QPointF(1.0, max(0, local_y)), Qt.HitTestAccuracy.FuzzyHit
            )
            pos = max(0, pos)
            offset = local_y - self._document_y_for_char_position(doc, pos)
            return {'mode': 'message', 'index': index, 'char_pos': pos, 'offset': offset}
        return {'mode': 'value', 'value': scroll_value}

    def restore_ai_output_top_anchor(self, anchor: dict[str, Any]) -> None:
        """Restore a transcript anchor after the chat is moved or resized."""

        if not isinstance(anchor, dict):
            return
        mode = str(anchor.get('mode', ''))
        bar = self.ui.scrollArea_ai_output.verticalScrollBar()
        if mode == 'bottom':
            bar.setValue(bar.maximum())
            return
        if mode == 'top':
            bar.setValue(0)
            return
        if mode == 'message' and anchor['index'] < len(self.transcript.labels):
            label = self.transcript.labels[anchor['index']]
            doc = label.text_document()
            y_pos = self._document_y_for_char_position(doc, anchor['char_pos'])
            bar.setValue(round(self._ai_output_label_top(label) + y_pos + anchor['offset']))
        if mode == 'value':
            bar.setValue(anchor['value'])

    def update_chat_window(self, scroll_to_bottom: bool = True, *, focus_input: bool = True,
                           stream_preview: Optional[str] = None) -> None:
        """Render the current conversation and refresh the chat controls."""
        self._transcript_message_rows.clear()
        multi_selection = getattr(self, '_multi_chat_selection_active', False)
        self.ui.toolButton_add_to_question.setEnabled(not multi_selection and self._prompt_completion_enabled())
        self._follow_ai_output_layout = scroll_to_bottom and self.current_chat_idx >= 0 and not multi_selection
        if multi_selection:
            self.transcript.set_messages(None, [])
            self.ui.plainTextEdit_question.setEnabled(False)
            self.ui.pushButton_question.setEnabled(False)
            self.ui.scrollArea_ai_output.verticalScrollBar().setValue(0)
            if hasattr(self, "_prompt_reference_highlighter"):
                self._prompt_reference_highlighter.rehighlight()
            return
        if self.current_chat_idx > -1:
            self.is_updating_chat_window = True
            try:
                messages: list[tuple[str, str]] = []
                self.ui.plainTextEdit_question.setEnabled(True)
                self.ui.pushButton_question.setEnabled(True)
                chat = self.chat_list[self.current_chat_idx]
                id_, name, analysis_type, summary, date, analysis_prompt = chat
                if hasattr(self, "_prompt_reference_highlighter"):
                    self._prompt_reference_highlighter.rehighlight()
                if analysis_type == 'text chat':
                    # Extract doc info from the summary field:
                    doc_info_pattern = r'<a href="quote:(\d+)_(\d+)_(\d+)">(.+?)</a>'
                    m = re.search(doc_info_pattern, summary)
                    if m:
                        try:
                            self.ai_text_doc_id = int(m.group(1))
                            self.ai_text_start_pos = int(m.group(2))
                            len_text = int(m.group(3))
                            cursor = self.app.conn.cursor()
                            sql = f'SELECT name, fulltext FROM source WHERE id = {self.ai_text_doc_id}'
                            cursor.execute(sql)
                            source = cursor.fetchone()
                            self.ai_text_doc_name = source[0]
                            self.ai_text_text = source[1][self.ai_text_start_pos:self.ai_text_start_pos + len_text] 
                        except:
                            self.ai_text_doc_id = None
                            self.ai_text_start_pos = None
                            self.ai_text_doc_name = None
                            self.ai_text_text = ''
                    else:
                        self.ai_text_doc_id = None
                        self.ai_text_start_pos = None
                        self.ai_text_doc_name = None   
                        self.ai_text_text = ''
                else:
                    self.ai_text_doc_id = None
                    self.ai_text_start_pos = None
                    self.ai_text_doc_name = None
                    self.ai_text_text = ''

                messages.append(("header", self._render_chat_header(name, analysis_type, summary, date, analysis_prompt)))
                # Show chat messages.
                agent_work: dict[int, AgentWork] = {}
                agent_status_lines: list[str] = []
                first_status_id = 0
                agent_status_author = ''

                def flush_agent_status_block(*, running: bool = False, answer_author: str | None = None) -> bool:
                    if not agent_status_lines:
                        return False
                    heading = self._ai_agent_heading_html(
                        answer_author or agent_status_author, chat_idx=self.current_chat_idx
                    )
                    agent_work[len(messages)] = AgentWork(
                        message_id=first_status_id,
                        heading_html=f'<div style={self.ai_message_style}>{heading}</div>',
                        caption=_("Work steps ({count})").format(count=len(agent_status_lines)),
                        caption_color=self.ai_status_color,
                        running=running,
                    )
                    body = "".join(agent_status_lines)
                    messages.append(("status", f'<div style={self.ai_status_style}><ul>{body}</ul></div>'))
                    agent_status_lines.clear()
                    return True

                for msg in self.chat_msg_list:
                    msg_type = str(msg[2])
                    if msg_type == 'agent_status':
                        raw_status = str(msg[4] if msg[4] is not None else '')
                        status_text = raw_status
                        try:
                            status_payload = json.loads(raw_status)
                        except ValueError:
                            status_payload = None
                        if isinstance(status_payload, dict):
                            status_text = str(status_payload.get("text", "")).strip()
                        status_line = self._render_plain_text_with_prompt_refs(status_text, include_prompt_labels=True, style_role="status")
                        if status_line.strip() == '':
                            continue
                        if not agent_status_lines:
                            first_status_id = msg[0]
                            agent_status_author = str(msg[3] or '').strip() or 'unknown'
                        agent_status_lines.append(f'<li>{status_line}</li>')
                        continue

                    # Only visible non-status message types flush the buffered status block.
                    joins_work = False
                    if msg_type in ('user', 'ai', 'info'):
                        joins_work = flush_agent_status_block(answer_author=msg[3] if msg_type == 'ai' else None)

                    if msg_type in ('user', 'ai'):
                        self._transcript_message_rows[msg[0]] = len(messages)

                    if msg_type == 'user':
                        txt = self._render_markdown_with_prompt_refs(msg[4])
                        author = msg[3] or _("User")
                        heading = self._message_heading_html(f'{author}:')
                        messages.append(("user", f'<div style={self.ai_message_style}>{heading}{txt}</div>'))
                    elif msg_type == 'ai':
                        txt = self._render_markdown_with_prompt_refs(msg[4], style_role="ai")
                        if not joins_work:
                            txt = self._ai_agent_heading_html(msg[3], chat_idx=self.current_chat_idx) + txt
                        messages.append(("ai", f'<div style={self.ai_message_style}>{txt}</div>'))
                    elif msg_type == 'info':
                        txt = self._message_heading_html(_("Info:"))
                        txt += self._render_markdown_with_prompt_refs(msg[4], style_role="info")
                        messages.append(("info", f'<div style={self.ai_info_style}>{txt}</div>'))
                # add partially streamed ai response if needed
                if stream_preview is None:
                    stream_preview = self._stream_preview_text()
                scope_active = self._chat_scope_active(self.current_chat_idx)
                thinking_preview = stream_preview == _('Thinking...')
                joins_work = flush_agent_status_block(
                    running=(scope_active or thinking_preview) and (not stream_preview or thinking_preview)
                )
                if stream_preview and not (joins_work and thinking_preview):
                    txt = self._render_markdown_with_prompt_refs(stream_preview, style_role="ai")
                    if not joins_work:
                        txt = self._ai_agent_heading_html(chat_idx=self.current_chat_idx, fallback_to_current=True) + txt
                    messages.append(("ai", f'<div style={self.ai_message_style}>{txt}</div>'))
                elif not stream_preview and not scope_active: # streaming finished, add actions
                    actions_list = []
                    if analysis_type == 'topic chat':
                        actions_list.extend(self.topic_chat_get_actions())                        
                    if len(actions_list):
                        button_color = self.ui.pushButton_question.palette().color(QPalette.ColorRole.Button).name()
                        actions_html = '<table border="0" cellspacing="3" cellpadding="10"><tr>'
                        for action in actions_list:
                            actions_html += f'<td style="background-color: {button_color}">{action}</td>'
                        actions_html += '</tr></table>' 
                        messages.append(("actions", f'<div style={self.ai_actions_style}>{actions_html}</div>'))
                self.transcript.set_messages(id_, messages, agent_work=agent_work)
                self._rendered_stream_preview = stream_preview
            finally:
                if scroll_to_bottom:
                    self._follow_ai_output_bottom()
                    if focus_input:
                        self.ui.plainTextEdit_question.setFocus()
                self.is_updating_chat_window = False
        else:
            self.transcript.set_messages(None, [("placeholder", self._render_ai_agent_placeholder_html())])
            history_open = self.chat_history_conn is not None
            self.ui.plainTextEdit_question.setEnabled(history_open)
            self.ui.pushButton_question.setEnabled(history_open)
            self.ui.scrollArea_ai_output.verticalScrollBar().setValue(0)
            if hasattr(self, "_prompt_reference_highlighter"):
                self._prompt_reference_highlighter.rehighlight()
            
    def _strip_ref_quotes(self, raw: Any) -> str:
        """Remove wrapping quote marks from a REF payload while preserving inner text."""

        text = str(raw if raw is not None else "").strip()
        while text and (text[0] in "\"'" or unicodedata.category(text[0]) in ("Pi", "Pf")):
            text = text[1:].lstrip()
        while text and (text[-1] in "\"'" or unicodedata.category(text[-1]) in ("Pi", "Pf")):
            text = text[:-1].rstrip()
        return text

    def _text_ref_candidates(self) -> List[Dict[str, Any]]:
        """Expose the active text-analysis excerpt as a single resolver candidate."""

        source_id = self._safe_int(self.ai_text_doc_id, -1)
        start = self._safe_int(self.ai_text_start_pos, -1)
        text = str(self.ai_text_text if self.ai_text_text is not None else "")
        if source_id <= 0 or start < 0 or text.strip() == "":
            return []
        source_name = str(self.ai_text_doc_name if self.ai_text_doc_name is not None else "").strip()
        if source_name == "":
            source_name = self.get_filename(source_id)
        return [{
            "source_id": source_id,
            "source_name": source_name,
            "start": start,
            "length": len(text),
            "text": text,
        }]

    def _replace_references_from_candidates(
            self,
            text: Any,
            candidates: List[Dict[str, Any]],
            streaming: bool = False,
            streaming_placeholder: Optional[str] = None) -> str:
        """Replace {REF: ...} tags using a prepared list of evidence candidates."""

        res = str(text)
        if streaming:
            placeholder = streaming_placeholder if streaming_placeholder is not None else _('(source reference)')
            res = re.sub(r'\{REF:[^\}]*\}', placeholder, res)
            incomplete_ref = re.search(r'\{REF:[^\}]*$', res)
            if incomplete_ref:
                res = res[:incomplete_ref.start()].rstrip()
            return res

        ref_pattern = r'\{REF:\s*(.+?)\s*\}'

        def replace_ref(match):
            ref_quote = self._strip_ref_quotes(match.group(1))
            return self._resolve_ref_quote_to_anchor(ref_quote, candidates)

        return re.sub(ref_pattern, replace_ref, res)

    def _replace_text_references(self, text, streaming=False):
        """Replace REF tags for legacy text-analysis chats using the saved excerpt context."""

        candidates = self._text_ref_candidates()
        if not candidates:
            return str(text)
        source_name = str(candidates[0].get("source_name", "")).strip()
        return self._replace_references_from_candidates(
            text,
            candidates,
            streaming=streaming,
            streaming_placeholder=f'({source_name})' if source_name != "" else _('(source reference)')
        )

    def replace_references(self, text, streaming=False, chat_idx=None):
        """Replace REF tags with clickable links using the active chat's evidence model."""

        res = str(text)
        analysis_type = str(self._chat_analysis_type(chat_idx)).strip().lower()
        if analysis_type == 'text chat' and self.ai_text_doc_id is not None:
            return self._replace_text_references(res, streaming=streaming)
        candidates = [] if streaming else self._collect_ref_candidates(chat_idx)
        return self._replace_references_from_candidates(
            res,
            candidates,
            streaming=streaming,
            streaming_placeholder=_('(source reference)')
        )

    def _chat_list_current_row(self):
        index = self.ui.listView_chats.currentIndex()
        if index.isValid():
            return index.row()
        return -1

    def _selected_chat_rows(self) -> list[int]:
        """Return sorted selected chat rows from the left chat list."""

        selection_model = self.ui.listView_chats.selectionModel()
        if selection_model is None:
            return []
        rows = {
            index.row()
            for index in selection_model.selectedRows()
            if index.isValid() and 0 <= index.row() < self.chat_list_model.rowCount()
        }
        return sorted(rows)

    def select_all_chats(self) -> None:
        """Select all chats in the full tab chat list."""

        if self.ui.listView_chats.selectionMode() != QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection:
            return
        if self.chat_list_model.rowCount() == 0:
            return
        self.ui.listView_chats.selectAll()

    def _set_chat_list_current_row(self, row):
        selection_model = self.ui.listView_chats.selectionModel()
        if row is None or row < 0 or row >= self.chat_list_model.rowCount():
            with QtCore.QSignalBlocker(self.ui.comboBox_ai_chats):
                self.ui.comboBox_ai_chats.setCurrentIndex(-1)
            if selection_model is not None:
                selection_model.clearSelection()
                selection_model.setCurrentIndex(
                    QtCore.QModelIndex(),
                    QtCore.QItemSelectionModel.SelectionFlag.NoUpdate
                )
            self.ui.listView_chats.setCurrentIndex(QtCore.QModelIndex())
            return
        with QtCore.QSignalBlocker(self.ui.comboBox_ai_chats):
            self.ui.comboBox_ai_chats.setCurrentIndex(row)
        index = self.chat_list_model.index(row, 0)
        if selection_model is not None:
            selection_model.setCurrentIndex(
                index,
                QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QtCore.QItemSelectionModel.SelectionFlag.Rows
            )
        else:
            self.ui.listView_chats.setCurrentIndex(index)

    def _update_chat_management_buttons(self, selection_count: int) -> None:
        """Match the ribbon actions to the chat list context menu."""
        self.ui.toolButton_search_chats.setEnabled(self.chat_history_conn is not None and bool(self.chat_list))
        self.ui.toolButton_rename_chat.setEnabled(selection_count == 1)
        self.ui.toolButton_export_chat.setEnabled(selection_count == 1)
        self.ui.toolButton_delete_chat.setEnabled(selection_count > 0)

    def chat_list_selection_changed(self, selected=None, deselected=None, force_update=False):
        self._dismiss_prompt_completion(accept=False)
        previous_multi_selection = self._multi_chat_selection_active
        selected_rows = self._selected_chat_rows()
        current_row = selected_rows[0] if len(selected_rows) == 1 else -1
        with QtCore.QSignalBlocker(self.ui.comboBox_ai_chats):
            self.ui.comboBox_ai_chats.setCurrentIndex(current_row)
        self._update_chat_management_buttons(len(selected_rows))
        self._multi_chat_selection_active = len(selected_rows) > 1
        if self._multi_chat_selection_active:
            self.chat_msg_list.clear()
            self.update_chat_window(scroll_to_bottom=False)
            return
        if (not force_update) and (self.current_chat_idx == current_row) and not previous_multi_selection:
            return
        if self._cancel_chat_scope(self.current_chat_idx, ask=True):
            # AI generation is either finished or canceled, we can change to another chat
            self.current_chat_idx = current_row
            self.history_update_message_list()
            self.update_chat_window(scroll_to_bottom=False)
            if self.current_chat_idx > -1:
                QtCore.QTimer.singleShot(0, self._focus_chat_input)
        else:  # return to previous chat
            self._set_chat_list_current_row(self.current_chat_idx)
        
    def chat_list_item_changed(self, item: QStandardItem):
        """This method is called whenever the name of a chat is edited in the list"""
        if self._is_updating_chat_title_item:
            return
        row = item.row()
        if row < 0 or row >= len(self.chat_list):
            return
        previous_name = self.chat_list[row][1]
        analysis_type = self.chat_list[row][2]
        proposed_name = str(item.text()).strip()
        if previous_name.strip() == '' and self._is_agent_chat_type(analysis_type) and proposed_name == self._empty_agent_chat_alias():
            self._refresh_chat_list_item(row)
            self._refresh_chat_name_views()
            return
        if not self._rename_chat_at_row(row, proposed_name):
            self._refresh_chat_list_item(row)
            self._refresh_chat_name_views()

    def open_context_menu(self, position):
        index = self.ui.listView_chats.indexAt(position)
        if index.isValid() and index.row() not in self._selected_chat_rows():
            self._set_chat_list_current_row(index.row())
        context_menu = QtWidgets.QMenu(self)
        selected_rows = self._selected_chat_rows()
        if self.chat_list_model.rowCount() > 0:
            select_all_action = QAction(_('Select all'), self)
            select_all_action.setShortcut(QKeySequence("Ctrl+A"))
            select_all_action.triggered.connect(self.select_all_chats)
            context_menu.addAction(select_all_action)
            if len(selected_rows) == 1 and self.current_chat_idx > -1:
                edit_action = QAction(_('Edit Title'), self)
                delete_action = QAction(_('Delete Chat'), self)
                export_action = QAction(_('Export Chat'), self)
                context_menu.addSeparator()
                context_menu.addAction(edit_action)
                context_menu.addAction(delete_action)
                context_menu.addAction(export_action)
                edit_action.triggered.connect(self.edit_title)
                delete_action.triggered.connect(self.delete_chat)
                export_action.triggered.connect(self.export_chat)
            elif len(selected_rows) > 1:
                delete_action = QAction(_('Delete Chats'), self)
                context_menu.addSeparator()
                context_menu.addAction(delete_action)
                delete_action.triggered.connect(self.delete_chat)

        if len(context_menu.actions()) > 0:
            context_menu.exec(self.ui.listView_chats.viewport().mapToGlobal(position))

    def edit_title(self):
        """Edit the title of the current chat"""
        row = self.current_chat_idx
        if row < 0 or row >= len(self.chat_list):
            return
        current_name = self.chat_list[row][1]
        dialog = self._create_text_input_dialog(_('Edit chat title'), _('Title:'), current_name)
        ok = dialog.exec()
        if not ok:
            return
        self._rename_chat_at_row(row, dialog.textValue())

    def export_chat(self):
        """Export the current chat into a html or txt file"""
        chat_content = self.transcript.html_content()
        default_file_name = self._display_chat_name(
            self.chat_list[self.current_chat_idx][1],
            self.chat_list[self.current_chat_idx][2],
        )
        default_file_name = default_file_name.replace('"', '')
        file_name = select_file_to_save(self.app, default_file_name, _("Export Chat"),
                                        "HTML (*.html);;Text only (*.txt)", self)
        if file_name:
            if file_name.lower().endswith(".html"):
                self._export_to_html(file_name, chat_content)
            elif file_name.lower().endswith(".txt"):
                self._export_to_txt(file_name, chat_content)

    def _export_to_html(self, file_name, content):
        # Write the chat content as HTML
        with open(file_name, 'w', encoding='utf-8') as file:
            file.write("<html><head><meta charset='utf-8'></head><body>")
            file.write(content)
            file.write("</body></html>")

    def _export_to_txt(self, file_name, content):
        # Strip tags for plain text export and write the content as plain text
        from PyQt6.QtGui import QTextDocument
        document = QTextDocument()
        document.setHtml(content)
        plain_text_content = document.toPlainText()
        with open(file_name, 'w', encoding='utf-8') as file:
            file.write(plain_text_content)        
    
    def search_chat(self) -> None:
        """Find text in saved chats and open the selected result."""
        if self.chat_history_conn is None:
            return

        dialog = QtWidgets.QDialog(self)
        ui = Ui_Dialog_ai_chat_search()
        ui.setupUi(dialog)
        dialog.setStyleSheet(self.font)
        results = ui.treeWidget_results
        results.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Interactive)
        results.setColumnWidth(0, 205)
        results.setItemDelegateForColumn(1, ChatSearchExcerptDelegate(results))
        current_chat_id = None if self._multi_chat_selection_active else self._chat_id_for_index()
        if current_chat_id is None:
            ui.checkBox_all_chats.setChecked(True)
            ui.checkBox_all_chats.setEnabled(False)
        open_button = ui.buttonBox.button(QtWidgets.QDialogButtonBox.StandardButton.Open)
        open_button.setEnabled(False)
        open_button.setAutoDefault(False)
        results.currentItemChanged.connect(lambda item, previous: open_button.setEnabled(item is not None))
        ui.buttonBox.accepted.connect(dialog.accept)
        ui.buttonBox.rejected.connect(dialog.reject)
        results.itemActivated.connect(dialog.accept)

        def clear_results() -> None:
            results.clear()
            ui.label_status.clear()
            ui.pushButton_search.setEnabled(bool(ui.lineEdit_query.text().strip()))

        def run_search() -> None:
            clear_results()
            words = ui.lineEdit_query.text().split()
            if not words:
                return
            expression = r'\s+'.join(re.escape(word) for word in words)
            if ui.checkBox_whole_words.isChecked():
                expression = rf'(?<!\w){expression}(?!\w)'
            flags = 0 if ui.checkBox_match_case.isChecked() else re.IGNORECASE
            pattern = re.compile(expression, flags)
            chat_id_filter = None if ui.checkBox_all_chats.isChecked() else current_chat_id
            QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                matches = self._find_chat_matches(pattern, chat_id_filter)
            except sqlite3.Error:
                logger.exception("Could not search chat history")
                ui.label_status.setText(_("Could not search chat history."))
                return
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
            chats = {chat_id: (self._display_chat_name(name, analysis_type), analysis_type)
                     for chat_id, name, analysis_type, *_ in self.chat_list}
            items = []
            previous_chat_id = None
            for match in matches:
                title, analysis_type = chats[match.chat_id]
                first_in_chat = match.chat_id != previous_chat_id
                before, matched_text, after = match.excerpt()
                item = QtWidgets.QTreeWidgetItem([title if first_in_chat else "", before + matched_text + after])
                item.setData(0, Qt.ItemDataRole.UserRole, match)
                # Qt's text layout uses UTF-16 offsets.
                item.setData(1, Qt.ItemDataRole.UserRole, (
                    len(before.encode("utf-16-le")) // 2, len(matched_text.encode("utf-16-le")) // 2
                ))
                if first_in_chat:
                    icon = self._chat_list_icon(analysis_type)
                    if icon is not None:
                        item.setIcon(0, icon)
                item.setToolTip(0, f"<qt>{html_lib.escape(title)}</qt>")
                item.setToolTip(1, f"<qt>{html_lib.escape(before)}<b>{html_lib.escape(matched_text)}</b>"
                                   f"{html_lib.escape(after)}</qt>")
                items.append(item)
                previous_chat_id = match.chat_id
            results.addTopLevelItems(items)
            if items:
                results.setCurrentItem(items[0])
                ui.label_status.setText(_("Matches found: {count}").format(count=len(items)))
            else:
                ui.label_status.setText(_("No matching chats or messages found."))

        ui.lineEdit_query.textChanged.connect(clear_results)
        for checkbox in (ui.checkBox_match_case, ui.checkBox_whole_words, ui.checkBox_all_chats):
            checkbox.toggled.connect(run_search)
        ui.pushButton_search.clicked.connect(run_search)
        ui.lineEdit_query.setFocus()
        if dialog.exec() and results.currentItem() is not None:
            self._open_chat_match(results.currentItem().data(0, Qt.ItemDataRole.UserRole))
        dialog.deleteLater()

    def _find_chat_matches(self, pattern: re.Pattern[str], current_chat_id: int | None) -> list[ChatSearchMatch]:
        """Find every title and message occurrence, grouped in chat list order."""
        titles = {chat_id: self._display_chat_name(name, analysis_type)
                  for chat_id, name, analysis_type, *_ in self.chat_list
                  if current_chat_id is None or chat_id == current_chat_id}
        message_matches: dict[int, list[ChatSearchMatch]] = {}
        document = QtGui.QTextDocument()
        sql = "SELECT chat_id, id, msg_type, msg_content FROM chat_messages WHERE msg_type IN ('user', 'ai')"
        params = ()
        if current_chat_id is not None:
            sql += " AND chat_id = ?"
            params = (current_chat_id,)
        rows = self.chat_history_conn.execute(sql + " ORDER BY id", params)
        for chat_id, message_id, role, content in rows:
            if chat_id not in titles:
                continue
            document.setHtml(self._render_markdown_with_prompt_refs(content, style_role=role))
            plain_text = document.toPlainText().strip()
            for match in pattern.finditer(plain_text):
                message_matches.setdefault(chat_id, []).append(
                    ChatSearchMatch(chat_id, message_id, plain_text, *match.span())
                )

        matches = []
        for chat_id, title in titles.items():
            for match in pattern.finditer(title):
                matches.append(ChatSearchMatch(chat_id, None, title, *match.span()))
            matches.extend(message_matches.get(chat_id, []))
        return matches

    def _open_chat_match(self, match: ChatSearchMatch) -> None:
        """Open a chat and reveal the exact matching span after layout."""
        row = self.find_chat_idx(match.chat_id)
        if row is None:
            return
        self._set_chat_list_current_row(row)
        if self.current_chat_idx != row or self._multi_chat_selection_active:
            return
        self.transcript.clear_search_highlight()
        if match.message_id is None:
            return

        def scroll_to_match() -> None:
            if self._chat_id_for_index() != match.chat_id or self._multi_chat_selection_active:
                return
            message_row = self._transcript_message_rows.get(match.message_id)
            if message_row is None or message_row >= len(self.transcript.labels):
                return
            label = self.transcript.labels[message_row]
            plain_text = label.text_document().toPlainText()
            # The rendered label may prepend the author's heading to the searchable body.
            body_start = plain_text.rfind(match.text)
            if body_start < 0:
                return
            start = len(plain_text[:body_start + match.start].encode("utf-16-le")) // 2
            end = start + len(match.text[match.start:match.end].encode("utf-16-le")) // 2
            self._follow_ai_output_layout = False
            self.transcript.highlight_search_match(message_row, start, end)
            # Refresh the scroll range when switching chats leaves the viewport size unchanged.
            self.transcript.message_layout.activate()
            self.ui.chat_output_layout.activate()
            QtCore.QCoreApplication.sendEvent(
                self.ui.scrollArea_ai_output, QtCore.QEvent(QtCore.QEvent.Type.LayoutRequest)
            )
            context = min(36, self.ui.scrollArea_ai_output.viewport().height() // 5)
            self.restore_ai_output_top_anchor(
                {"mode": "message", "index": message_row, "char_pos": start, "offset": -context}
            )

        QtCore.QTimer.singleShot(0, scroll_to_match)

    def button_new_clicked(self):
        """Open the shared New-session popup used by button and placeholder links."""

        self._popup_new_chat_menu()

    def history_update_message_list(self, db_conn: Optional[sqlite3.Connection] = None) -> None:
        """Update self.chat_msg_list from the database.

        Args:
            db_conn: Database connection; defaults to self.chat_history_conn.
        """
        if self.current_chat_idx > -1:
            curr_chat_id = self.chat_list[self.current_chat_idx][0]
            if db_conn is None:
                db_conn = self.chat_history_conn 
            cursor = db_conn.cursor()
            cursor.execute('SELECT id, chat_id, msg_type, msg_author, msg_content '
                           'FROM chat_messages WHERE chat_id=? ORDER BY id', (curr_chat_id,))
            self.chat_msg_list = cursor.fetchall()
        else:
            self.chat_msg_list.clear()

    def _chat_analysis_type(self, chat_idx: Optional[int] = None) -> str:
        """Return the analysis type for one chat index."""

        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx is None or chat_idx < 0 or chat_idx >= len(self.chat_list):
            return ''
        return str(self.chat_list[chat_idx][2] if self.chat_list[chat_idx][2] is not None else '')

    def _chat_id_for_index(self, chat_idx: Optional[int] = None) -> Optional[int]:
        """Return the persisted chat id for one chat index."""

        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx is None or chat_idx < 0 or chat_idx >= len(self.chat_list):
            return None
        try:
            return int(self.chat_list[chat_idx][0])
        except Exception:
            return None

    @staticmethod
    def _safe_message_id(msg_row: Any) -> int:
        """Return one persisted chat_messages.id value or -1."""

        if not isinstance(msg_row, tuple) or len(msg_row) == 0:
            return -1
        try:
            return int(msg_row[0])
        except Exception:
            return -1

    def _history_base_prompt_keys(self, chat_idx: Optional[int] = None) -> set[str]:
        """Return prompt keys already covered by the rebuilt base agent prompt."""

        analysis_type = self._chat_analysis_type(chat_idx)
        if not self._is_agent_chat_type(analysis_type):
            return set()
        _, base_prompt_keys = self._collect_agent_base_prompt_context()
        return base_prompt_keys

    def _history_replay_metadata(self, rows: List[Any], base_prompt_keys: set[str]) -> Tuple[int, Dict[str, int]]:
        """Collect replay metadata for latest compact state snapshots and prompts."""

        latest_agent_state_id = -1
        latest_prompt_ids: Dict[str, int] = {}
        for msg in rows:
            if msg[2] == 'agent_state':
                msg_id = self._safe_message_id(msg)
                if msg_id > latest_agent_state_id:
                    latest_agent_state_id = msg_id
            elif msg[2] == 'prompt':
                prompt_name = str(msg[3] if msg[3] is not None else '').strip()
                if prompt_name == '':
                    continue
                if prompt_name_key(prompt_name) in base_prompt_keys:
                    continue
                msg_id = self._safe_message_id(msg)
                prev_id = latest_prompt_ids.get(prompt_name, -1)
                if msg_id > prev_id:
                    latest_prompt_ids[prompt_name] = msg_id
        return latest_agent_state_id, latest_prompt_ids

    def _parse_mcp_result_payload(self, msg_content: str) -> Optional[Dict[str, Any]]:
        """Parse one persisted MCP tool_result payload."""

        raw_text = str(msg_content if msg_content is not None else "")
        if raw_text.startswith("MCP result:\n"):
            raw_text = raw_text[len("MCP result:\n"):]
        elif raw_text.startswith("MCP response:\n"):
            raw_text = raw_text[len("MCP response:\n"):]
        else:
            return None
        try:
            payload = json.loads(raw_text)
        except Exception:
            return None
        if not isinstance(payload, dict):
            return None
        return payload

    def _is_compactable_resource_uri(self, uri: str) -> bool:
        """Return whether one MCP read URI should be compacted when it gets old."""

        base_uri = str(uri if uri is not None else "").split("?", 1)[0].strip()
        if base_uri == "":
            return False
        if base_uri in (
            "qualcoder://codes/tree",
            "qualcoder://documents",
            "qualcoder://annotations",
            "qualcoder://vector/search",
            "qualcoder://search/bm25",
            "qualcoder://search/regex",
        ):
            return True
        if re.fullmatch(r"qualcoder://documents/text/\d+", base_uri):
            return True
        if re.fullmatch(r"qualcoder://codes/segments/\d+", base_uri):
            return True
        if re.fullmatch(r"qualcoder://annotations/\d+", base_uri):
            return True
        return False

    def _summarize_compacted_mcp_result(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Return a short structured summary for one compacted MCP result."""

        summary: Dict[str, Any] = {}
        method = str(payload.get("method", "")).strip()
        if method == "resources/read":
            requested_uri = str(payload.get("requested_uri", "")).strip()
            if requested_uri != "":
                summary["target"] = requested_uri
            contents = payload.get("contents", [])
            if isinstance(contents, list):
                summary["content_items"] = len(contents)
                if len(contents) == 1 and isinstance(contents[0], dict):
                    resource_payload = contents[0].get("payload", None)
                    if isinstance(resource_payload, dict):
                        if "segments" in resource_payload and isinstance(resource_payload.get("segments"), list):
                            summary["segments"] = len(resource_payload.get("segments", []))
                        elif "hits" in resource_payload and isinstance(resource_payload.get("hits"), list):
                            summary["hits"] = len(resource_payload.get("hits", []))
                        elif "documents" in resource_payload and isinstance(resource_payload.get("documents"), list):
                            summary["documents"] = len(resource_payload.get("documents", []))
                        elif "annotations" in resource_payload and isinstance(resource_payload.get("annotations"), list):
                            summary["annotations"] = len(resource_payload.get("annotations", []))
                        elif "annotation" in resource_payload and isinstance(resource_payload.get("annotation"), dict):
                            summary["annotations"] = 1
                        elif "text" in resource_payload:
                            summary["excerpt_chars"] = len(str(resource_payload.get("text", "")))
                            total_length = resource_payload.get("total_length", None)
                            if total_length is not None:
                                summary["total_length"] = total_length
                        selection = resource_payload.get("selection", None)
                        if isinstance(selection, dict):
                            if "total_hits" in selection:
                                summary["total_hits"] = selection.get("total_hits")
                            if "total_segments" in selection:
                                summary["total_segments"] = selection.get("total_segments")
                            if "total_annotations" in selection:
                                summary["total_annotations"] = selection.get("total_annotations")
                            if "truncated" in selection:
                                summary["truncated"] = bool(selection.get("truncated", False))
        elif method == "resources/list":
            result_payload = payload.get("result", {})
            if isinstance(result_payload, dict) and isinstance(result_payload.get("resources"), list):
                summary["resources"] = len(result_payload.get("resources", []))
        elif method == "resources/templates/list":
            result_payload = payload.get("result", {})
            templates = result_payload.get("resourceTemplates", result_payload.get("templates", []))
            if isinstance(templates, list):
                summary["resource_templates"] = len(templates)
        elif method == "tools/list":
            result_payload = payload.get("result", {})
            if isinstance(result_payload, dict) and isinstance(result_payload.get("tools"), list):
                summary["tools"] = len(result_payload.get("tools", []))
        return summary

    def _compacted_tool_result_placeholder(self, msg_content: str) -> Optional[str]:
        """Return one short replacement message for older compactable MCP results."""

        payload = self._parse_mcp_result_payload(msg_content)
        if payload is None:
            return None
        if str(payload.get("action", "")).strip() != "mcp_result":
            return None
        if "error" in payload:
            return None
        method = str(payload.get("method", "")).strip()
        compacted: Dict[str, Any] = {
            "action": "mcp_result_compacted",
            "method": method,
            "note": (
                "Older read/list result omitted from the active context to save space. "
                "Re-read if needed; current project data may differ."
            ),
        }
        if method == "resources/read":
            requested_uri = str(payload.get("requested_uri", "")).strip()
            if not self._is_compactable_resource_uri(requested_uri):
                return None
            compacted["summary"] = self._summarize_compacted_mcp_result(payload)
            return "Compacted MCP result:\n" + json.dumps(compacted, ensure_ascii=False)
        if method in ("resources/list", "resources/templates/list", "tools/list"):
            compacted["summary"] = self._summarize_compacted_mcp_result(payload)
            return "Compacted MCP result:\n" + json.dumps(compacted, ensure_ascii=False)
        return None

    def _history_rows_to_ai_messages(self, rows: List[Any], chat_idx: Optional[int] = None,
                                     compact_frontier_msg_id: int = 0) -> List[Any]:
        """Convert persisted chat rows into replayable LangChain message objects."""

        messages = []
        base_prompt_keys = self._history_base_prompt_keys(chat_idx)
        latest_agent_state_id, latest_prompt_ids = self._history_replay_metadata(rows, base_prompt_keys)
        for msg in rows:
            if msg[2] == 'system':
                messages.append(SystemMessage(content=msg[4]))
            elif msg[2] == 'instruct' or msg[2] == 'user':
                messages.append(HumanMessage(content=msg[4]))
            elif msg[2] == 'prompt':
                prompt_name = str(msg[3] if msg[3] is not None else '').strip()
                if prompt_name == '':
                    continue
                if prompt_name_key(prompt_name) in base_prompt_keys:
                    continue
                msg_id = self._safe_message_id(msg)
                if msg_id != latest_prompt_ids.get(prompt_name, -1):
                    continue
                messages.append(HumanMessage(content=msg[4]))
            elif msg[2] == 'env_update':
                messages.append(HumanMessage(content=msg[4]))
            elif msg[2] == 'ai':
                content = msg[4].replace(UNKNOWN_REFERENCE, UNKNOWN_REFERENCE_LABEL)
                messages.append(AIMessage(content=content))
            elif msg[2] == 'tool_call':
                messages.append(AIMessage(content=msg[4]))
            elif msg[2] == 'tool_result':
                msg_content = str(msg[4] if msg[4] is not None else '')
                msg_id = self._safe_message_id(msg)
                if compact_frontier_msg_id > 0 and 0 < msg_id <= compact_frontier_msg_id:
                    compacted = self._compacted_tool_result_placeholder(msg_content)
                    if compacted is not None and len(compacted) < len(msg_content):
                        msg_content = compacted
                messages.append(HumanMessage(content=msg_content))
            elif msg[2] == 'agent_state':
                # keep only the newest compact agent-state snapshot across turns
                msg_id = self._safe_message_id(msg)
                if msg_id != latest_agent_state_id:
                    continue
                state_payload = str(msg[4]).strip()
                if state_payload != '':
                    messages.append(HumanMessage(content='Agent state snapshot:\n' + state_payload))
            elif msg[2] == 'single_instruct':
                # one-shot instruction logs must not be replayed in later turns
                continue
        return messages

    def _message_char_count(self, messages: List[Any]) -> int:
        """Estimate total payload size in characters for one replayed message list."""

        total_chars = 0
        for msg in messages:
            total_chars += len(str(getattr(msg, "content", "")))
        return total_chars

    def _estimate_token_count_for_messages(self, messages: List[Any]) -> int:
        """Conservatively estimate token usage for one replayed message list."""

        total_chars = self._message_char_count(messages)
        base_tokens = (total_chars / AI_CONTEXT_ESTIMATE_CHARS_PER_TOKEN)
        base_tokens += len(messages) * AI_CONTEXT_ESTIMATE_MESSAGE_OVERHEAD_TOKENS
        return int(math.ceil(base_tokens * AI_CONTEXT_ESTIMATE_SAFETY_RATIO))

    def _target_char_budget_for_messages(self, message_count: int, target_tokens: int) -> int:
        """Convert a token target into a conservative character budget."""

        unscaled_token_budget = (float(target_tokens) / AI_CONTEXT_ESTIMATE_SAFETY_RATIO)
        unscaled_token_budget -= (message_count * AI_CONTEXT_ESTIMATE_MESSAGE_OVERHEAD_TOKENS)
        if unscaled_token_budget <= 0:
            return 0
        return max(0, int(math.floor(unscaled_token_budget * AI_CONTEXT_ESTIMATE_CHARS_PER_TOKEN)))

    def _large_model_context_window(self) -> int:
        """Return the configured context window of the large model."""

        ai = getattr(self.app, "ai", None)
        try:
            context_window = int(getattr(ai, "large_llm_context_window", 128000))
        except Exception:
            context_window = 128000
        if context_window <= 0:
            return 128000
        return context_window

    def _protected_turn_start_msg_id(self, rows: List[Any], keep_turns: int = AI_CONTEXT_COMPACTION_PROTECTED_TURNS) -> int:
        """Return the first message id of the protected recent-turn window."""

        turn_start_ids: List[int] = []
        for msg in rows:
            if not isinstance(msg, tuple) or len(msg) < 3:
                continue
            if msg[2] not in ('user', 'instruct'):
                continue
            msg_id = self._safe_message_id(msg)
            if msg_id > 0:
                turn_start_ids.append(msg_id)
        if len(turn_start_ids) == 0:
            return 0
        if len(turn_start_ids) <= keep_turns:
            return turn_start_ids[0]
        return turn_start_ids[-keep_turns]

    def _get_chat_compaction_frontier(self, chat_idx: Optional[int] = None, db_conn=None) -> int:
        """Return the persisted compaction frontier for one chat."""

        chat_id = self._chat_id_for_index(chat_idx)
        if chat_id is None:
            return 0
        if db_conn is None:
            db_conn = self.chat_history_conn
        cursor = db_conn.cursor()
        cursor.execute("SELECT compaction_frontier_msg_id FROM chats WHERE id=?", (chat_id,))
        row = cursor.fetchone()
        if not isinstance(row, tuple) or len(row) == 0 or row[0] is None:
            return 0
        try:
            return max(0, int(row[0]))
        except Exception:
            return 0

    def _set_chat_compaction_frontier(self, frontier_msg_id: int, chat_idx: Optional[int] = None, db_conn=None) -> None:
        """Persist a monotonically increasing compaction frontier for one chat."""

        chat_id = self._chat_id_for_index(chat_idx)
        if chat_id is None:
            return
        new_frontier = max(0, int(frontier_msg_id))
        if db_conn is None:
            db_conn = self.chat_history_conn
        current_frontier = self._get_chat_compaction_frontier(chat_idx, db_conn=db_conn)
        if new_frontier <= current_frontier:
            return
        cursor = db_conn.cursor()
        cursor.execute(
            "UPDATE chats SET compaction_frontier_msg_id=? WHERE id=?",
            (new_frontier, chat_id),
        )
        db_conn.commit()

    def history_get_ai_messages(self):
        rows = list(self.chat_msg_list if isinstance(self.chat_msg_list, list) else [])
        return self._history_rows_to_ai_messages(rows, chat_idx=self.current_chat_idx)

    def history_get_ai_messages_compacted(self):
        """Return replay messages with older MCP read/list results compacted on demand."""

        rows = list(self.chat_msg_list if isinstance(self.chat_msg_list, list) else [])
        analysis_type = self._chat_analysis_type(self.current_chat_idx)
        if not self._is_agent_chat_type(analysis_type):
            return self._history_rows_to_ai_messages(rows, chat_idx=self.current_chat_idx)

        protected_start_id = self._protected_turn_start_msg_id(rows)
        protected_limit = (protected_start_id - 1) if protected_start_id > 0 else 0
        stored_frontier = self._get_chat_compaction_frontier(self.current_chat_idx)
        effective_frontier = stored_frontier
        if protected_limit > 0:
            effective_frontier = min(effective_frontier, protected_limit)
        elif protected_start_id > 0:
            effective_frontier = 0

        messages = self._history_rows_to_ai_messages(
            rows,
            chat_idx=self.current_chat_idx,
            compact_frontier_msg_id=effective_frontier,
        )
        context_window = self._large_model_context_window()
        trigger_tokens = int(math.floor(context_window * AI_CONTEXT_COMPACTION_TRIGGER_RATIO))
        if self._estimate_token_count_for_messages(messages) <= trigger_tokens:
            return messages

        current_char_total = self._message_char_count(messages)
        target_tokens = int(math.floor(context_window * AI_CONTEXT_COMPACTION_TARGET_RATIO))
        target_char_budget = self._target_char_budget_for_messages(len(messages), target_tokens)
        if current_char_total <= target_char_budget:
            return messages

        candidate_rows: List[Tuple[int, int]] = []
        for msg in rows:
            if not isinstance(msg, tuple) or len(msg) < 5 or msg[2] != 'tool_result':
                continue
            msg_id = self._safe_message_id(msg)
            if msg_id <= effective_frontier:
                continue
            if protected_start_id > 0 and msg_id >= protected_start_id:
                continue
            compacted = self._compacted_tool_result_placeholder(str(msg[4] if msg[4] is not None else ''))
            if compacted is None:
                continue
            saved_chars = len(str(msg[4] if msg[4] is not None else '')) - len(compacted)
            if saved_chars <= 0:
                continue
            candidate_rows.append((msg_id, saved_chars))

        if len(candidate_rows) == 0:
            return messages

        saved_chars_total = 0
        new_frontier = effective_frontier
        for msg_id, saved_chars in candidate_rows:
            saved_chars_total += saved_chars
            new_frontier = msg_id
            if current_char_total - saved_chars_total <= target_char_budget:
                break

        if new_frontier <= effective_frontier:
            return messages

        self._set_chat_compaction_frontier(new_frontier, self.current_chat_idx)
        return self._history_rows_to_ai_messages(
            rows,
            chat_idx=self.current_chat_idx,
            compact_frontier_msg_id=new_frontier,
        )

    def _emit_project_table_changes(self, tables: list[str]) -> None:
        """Notify other views after committed chat history changes."""

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def history_add_message(self, msg_type: str, msg_author: str, msg_content: str,
                            chat_idx: Optional[int] = None, db_conn: Optional[sqlite3.Connection] = None,
                            refresh: bool = True, commit: bool = True) -> None:
        """Save a timestamped message and optionally commit and refresh the history.

        Args:
            chat_idx: Chat list index; defaults to the current chat.
            db_conn: Database connection; defaults to self.chat_history_conn.
            refresh: Reload the current chat's message list after inserting.
            commit: Commit now; callers batching writes must notify views after committing.
        """

        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx > -1:
            curr_chat_id = self.chat_list[chat_idx][0]
            if msg_type == 'ai':
                msg_content = self.replace_references(msg_content, chat_idx=chat_idx)
            if db_conn is None:
                db_conn = self.chat_history_conn
            cursor = db_conn.cursor()
            # Insert new message
            date_text = datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')
            cursor.execute('INSERT INTO chat_messages (chat_id, msg_type, msg_author, msg_content, date)'
                           ' VALUES (?, ?, ?, ?, ?)', (curr_chat_id, msg_type, msg_author, msg_content, date_text))
            if commit:
                db_conn.commit()
                self._emit_project_table_changes(["chat_messages"])
            if refresh:
                self.history_update_message_list(db_conn)

    def history_add_or_append_agent_status(self, status_text: str, chat_idx: Optional[int] = None,
                                          msg_author: str = 'ai_agent') -> None:
        """Save a timestamped agent status, skipping immediate duplicates.

        Args:
            chat_idx: Chat list index; defaults to the current chat.
            msg_author: AI profile identifier used to attribute the status.
        """
        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx <= -1:
            return
        if status_text is None or status_text.strip() == '':
            return
        msg_author = self._normalize_ai_profile_author(msg_author, chat_idx=chat_idx, fallback_to_current=True)
        curr_chat_id = self.chat_list[chat_idx][0]
        cursor = self.chat_history_conn.cursor()
        status_line = status_text.strip()

        # Guard against immediate duplicate callback events.
        cursor.execute(
            "SELECT msg_author, msg_content FROM chat_messages "
            "WHERE chat_id=? AND msg_type='agent_status' ORDER BY id DESC LIMIT 1",
            (curr_chat_id,),
        )
        row = cursor.fetchone()
        if row is not None:
            prev_author = '' if row[0] is None else str(row[0])
            prev_content = '' if row[1] is None else str(row[1])
            if prev_author == str(msg_author) and prev_content == status_line:
                return

        date_text = datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')
        cursor.execute('INSERT INTO chat_messages (chat_id, msg_type, msg_author, msg_content, date)'
                       ' VALUES (?, ?, ?, ?, ?)', (curr_chat_id, 'agent_status', msg_author, status_line, date_text))
        self.chat_history_conn.commit()
        self._emit_project_table_changes(["chat_messages"])

    def _chat_user_message_count(self, chat_id: int, db_conn=None) -> int:
        """Count persisted user messages for one chat."""

        if db_conn is None:
            db_conn = self.chat_history_conn
        cursor = db_conn.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM chat_messages WHERE chat_id=? AND msg_type='user'",
            (chat_id,),
        )
        row = cursor.fetchone()
        if row is None or row[0] is None:
            return 0
        return int(row[0])

    def _agent_chat_metadata_system_prompt(self) -> str:
        return self._load_internal_prompt_text("_chat-metadata")

    def _agent_chat_metadata_json_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "summary": {"type": "string"},
            },
            "required": ["name", "summary"],
            "additionalProperties": False,
        }

    def _sanitize_generated_chat_title(self, raw_title: str) -> str:
        title = re.sub(r'\s+', ' ', str(raw_title if raw_title is not None else '')).strip()
        title = title.strip('\'"“”‘’`')
        title = title.rstrip('.,:;!?')
        if len(title) > 80:
            title = title[:80].rstrip()
        return title

    def _sanitize_generated_chat_summary(self, raw_summary: str) -> str:
        summary = re.sub(r'\s+', ' ', str(raw_summary if raw_summary is not None else '')).strip()
        if len(summary) > 220:
            summary = summary[:220].rstrip()
        return summary

    def _queue_agent_chat_metadata_generation(self, chat_idx: int, user_message: str) -> None:
        """Generate chat title + summary after the first user turn for untitled agent chats."""

        if chat_idx < 0 or chat_idx >= len(self.chat_list):
            return
        chat = self.chat_list[chat_idx]
        chat_id, chat_name, analysis_type = chat[0], chat[1], chat[2]
        if not self._is_agent_chat_type(analysis_type):
            return
        if str(chat_name if chat_name is not None else '').strip() != '':
            return
        if self._chat_user_message_count(chat_id) != 1:
            return
        prompt_text = str(user_message if user_message is not None else '').strip()
        if prompt_text == '':
            return
        self.app.ai.start_query(
            self._generate_agent_chat_metadata_worker,
            self.agent_chat_metadata_callback,
            chat_id,
            prompt_text,
            model_kind='fast',
            scope_type='chat_title',
            scope_id=chat_id,
            cancel_result={"chat_id": chat_id, "canceled": True},
        )

    def _generate_agent_chat_metadata_worker(self, chat_id: int, user_message: str, signals=None) -> Dict[str, Any]:
        """Background worker for agent-chat metadata generation."""

        del signals
        response = self._invoke_json_llm(
            [
                SystemMessage(content=self._agent_chat_metadata_system_prompt()),
                HumanMessage(content='First user message:\n' + str(user_message)),
            ],
            schema_name='agent_chat_metadata',
            response_schema=self._agent_chat_metadata_json_schema(),
            context='agent_chat_metadata',
            model_kind='fast',
        )
        return {
            "chat_id": int(chat_id),
            "name": self._sanitize_generated_chat_title(response.get("name", "")),
            "summary": self._sanitize_generated_chat_summary(response.get("summary", "")),
        }

    def agent_chat_metadata_callback(self, result: Dict[str, Any]) -> None:
        """Persist generated chat metadata if the chat is still unnamed."""

        if not isinstance(result, dict) or result.get("canceled", False):
            return
        try:
            chat_id = int(result.get("chat_id", -1))
        except Exception:
            chat_id = -1
        if chat_id < 0:
            return
        generated_name = self._sanitize_generated_chat_title(result.get("name", ""))
        generated_summary = self._sanitize_generated_chat_summary(result.get("summary", ""))
        if generated_name == '' or generated_summary == '':
            return

        cursor = self.chat_history_conn.cursor()
        cursor.execute('SELECT name FROM chats WHERE id = ?', (chat_id,))
        row = cursor.fetchone()
        if row is None:
            return
        existing_name = str(row[0] if row[0] is not None else '').strip()
        if existing_name != '':
            return

        cursor.execute(
            "UPDATE chats SET name = ?, summary = ? "
            "WHERE id = ? AND TRIM(COALESCE(name, '')) = ''",
            (generated_name, generated_summary, chat_id),
        )
        if cursor.rowcount <= 0:
            self.chat_history_conn.rollback()
            return
        self.chat_history_conn.commit()
        self._emit_project_table_changes(["chats"])

        row_idx = self.find_chat_idx(chat_id)
        if row_idx is None:
            self.fill_chat_list()
            return
        chat = self.chat_list[row_idx]
        self.chat_list[row_idx] = (chat[0], generated_name, chat[2], generated_summary, chat[4], chat[5])
        self._refresh_chat_list_item(row_idx)
        self._refresh_chat_name_views()
        if row_idx == self.current_chat_idx:
            self.update_chat_window(scroll_to_bottom=False)
    
    def button_question_clicked(self):
        if self._chat_scope_active():
            self._cancel_chat_scope(ask=True)
        else:
            self.send_user_question()
                    
    def send_user_question(self) -> None:
        """Send the draft, creating a general chat when none is selected."""
        if self._multi_chat_selection_active:
            return
        self._dismiss_prompt_completion(accept=False)
        question = self.ui.plainTextEdit_question.toPlainText()
        if not question.strip():
            return
        if self.app.get_ai_status() == 'busy':
            msg = _('The AI is busy generating a response. Click on the button on the right to stop.')
            Message(self.app, _('AI busy'), msg, "warning").exec()
            return
        if self.current_chat_idx < 0:
            if not self._can_start_general_chat():
                return
            chat_idx = self._start_general_chat_session()
            if chat_idx is None or chat_idx < 0:
                return
        elif not ensure_ai_ready(self.app, _("AI Agent")):
            return
        self.ai_output_autoscroll = True
        if self.process_message('user', question):
            self.ui.plainTextEdit_question.clear()
            QtWidgets.QApplication.processEvents()
                        
    def process_message(self, msg_type, msg_content, chat_idx=None, db_conn=None, refresh_history=True, commit_history=True) -> bool:
        #if not self.app.ai.is_ready():
        #    msg = _('The AI is busy or not yet fully loaded. Please wait a moment and retry.')
        #    Message(self.app, _('AI not ready'), msg, "warning").exec()
        #    return False
        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx <= -1:
            self.chat_msg_list.clear()
            msg = _('Please select a chat or create a new one.')
            Message(self.app, _('Chat selection'), msg, "warning").exec()
            return False
             
        if msg_type == 'info':
            # info messages are only shown on screen, not send to the AI
            self.history_add_message(msg_type, '', msg_content, chat_idx, db_conn=db_conn, refresh=refresh_history, commit=commit_history)
            self.update_chat_window()
        elif msg_type == 'agent_status':
            self.history_add_or_append_agent_status(msg_content, chat_idx)
            if chat_idx == self.current_chat_idx:
                self._schedule_chat_window_refresh()
        elif msg_type == 'system':
            # System messages are hidden from the chat window.
            # Agent chats rebuild their system prompt fresh on every turn, so persisting it is unnecessary.
            # Other chat types still replay the stored system prompt from history.
            analysis_type = ''
            if 0 <= chat_idx < len(self.chat_list):
                analysis_type = self.chat_list[chat_idx][2]
            if not self._is_agent_chat_type(analysis_type):
                self.history_add_message(msg_type, '', msg_content, chat_idx, db_conn=db_conn, refresh=refresh_history, commit=commit_history)
        elif msg_type == 'tool_call':
            # tool messages are persisted for multi-turn MCP context, but not rendered in the chat window
            self.history_add_message(msg_type, 'ai_agent', msg_content, chat_idx, db_conn=db_conn, refresh=refresh_history, commit=commit_history)
        elif msg_type == 'tool_result':
            # tool messages are persisted for multi-turn MCP context, but not rendered in the chat window
            self.history_add_message(msg_type, 'mcp_server', msg_content, chat_idx, db_conn=db_conn, refresh=refresh_history, commit=commit_history)
        elif msg_type == 'single_instruct':
            # single_instruct messages are persisted for audit/logging, but not rendered
            # and not sent again in future turns.
            self.history_add_message(msg_type, 'ai_agent', msg_content, chat_idx, db_conn=db_conn, refresh=refresh_history, commit=commit_history)
        elif msg_type == 'prompt':
            # explicit prompt activations are persisted for future turns, but not rendered
            self.history_add_message(msg_type, '', msg_content, chat_idx, db_conn=db_conn, refresh=refresh_history, commit=commit_history)
        elif msg_type == 'agent_state':
            # compact state memory for future turns (persisted, not rendered)
            self.history_add_message(msg_type, 'ai_agent', msg_content, chat_idx, db_conn=db_conn, refresh=refresh_history, commit=commit_history)
        elif msg_type == 'env_update':
            # synthetic environment events are persisted for later turns, but not rendered
            self.history_add_message(msg_type, 'system_event', msg_content, chat_idx, db_conn=db_conn, refresh=refresh_history, commit=commit_history)
        elif msg_type == 'instruct':
            # instruct messages are only send to the AI, but not shown on screen
            # Other than system messages, instruct messages are send immediatly and will produce an answer that is shown on screen
            if chat_idx == self.current_chat_idx:
                self.history_add_message(msg_type, '', msg_content, chat_idx)
                analysis_type = self._chat_analysis_type(chat_idx)
                if self._is_agent_chat_type(analysis_type):
                    messages = self.history_get_ai_messages_compacted()
                else:
                    messages = self.history_get_ai_messages()
                self.current_streaming_chat_idx = self.current_chat_idx
                self._capture_chat_ai_profile_snapshot(chat_idx)
                self.current_streaming_run_id = self.app.ai.start_stream(
                    messages,
                    result_callback=self.ai_message_callback,
                    progress_callback=None,
                    streaming_callback=self.ai_streaming_callback,
                    error_callback=self.ai_error_callback,
                    model_kind='large',
                    scope_type='chat',
                    scope_id=chat_idx,
                )
        elif msg_type == 'user':
            # user question, shown on screen and send to the AI
            if chat_idx == self.current_chat_idx:
                self.history_add_message(msg_type, self.app.settings['codername'], msg_content, chat_idx)
                self._queue_agent_chat_metadata_generation(chat_idx, msg_content)
                self._flush_user_message_before_ai_start(chat_idx)
                messages = self.history_get_ai_messages()
                self.current_streaming_chat_idx = self.current_chat_idx
                self.current_streaming_run_id = ''
                analysis_type = ''
                if 0 <= chat_idx < len(self.chat_list):
                    analysis_type = self.chat_list[chat_idx][2]
                if self._is_agent_chat_type(analysis_type):
                    self._capture_chat_ai_profile_snapshot(chat_idx)
                    loaded_prompts = self._persist_explicit_agent_prompts(chat_idx, msg_content)
                    if len(loaded_prompts) == 1:
                        status_text = _('Loaded prompt: {name}').format(
                            name='/' + loaded_prompts[0].name
                        )
                        self.process_message(
                            'agent_status',
                            json.dumps({"kind": "prompt", "text": status_text}, ensure_ascii=False),
                            chat_idx,
                        )
                    elif len(loaded_prompts) > 1:
                        status_text = _('Loaded prompts: {names}').format(
                            names=', '.join('/' + prompt.name for prompt in loaded_prompts)
                        )
                        self.process_message(
                            'agent_status',
                            json.dumps({"kind": "prompt", "text": status_text}, ensure_ascii=False),
                            chat_idx,
                        )
                    messages = self.history_get_ai_messages_compacted()
                    self.app.ai.start_query(self._mcp_general_chat_worker,
                                            self.ai_mcp_message_callback,
                                            messages,
                                            chat_idx,
                                            progress_callback=self.ai_mcp_progress_callback,
                                            confirmation_callback=self._ai_internal_timeout_confirmation_callback,
                                            model_kind='large',
                                            scope_type='chat',
                                            scope_id=chat_idx,
                                            cancel_result={
                                                "chat_idx": chat_idx,
                                                "stream_messages": [],
                                                "tool_messages": [],
                                                "canceled": True,
                                                "direct_ai_message": "",
                                            })
                else:
                    self._capture_chat_ai_profile_snapshot(chat_idx)
                    self.current_streaming_run_id = self.app.ai.start_stream(
                        messages,
                        result_callback=self.ai_message_callback,
                        progress_callback=None,
                        streaming_callback=self.ai_streaming_callback,
                        error_callback=self.ai_error_callback,
                        model_kind='large',
                        scope_type='chat',
                        scope_id=chat_idx,
                    )
                self.update_chat_window()
        elif msg_type == 'ai':
            # ai responses.
            # create temporary db connection to make it thread safe
            db_conn = sqlite3.connect(self.chat_history_path)
            try: 
                ai_model_name = self._normalize_ai_profile_author(chat_idx=chat_idx, fallback_to_current=True)
                msg_content = strip_think_blocks(msg_content)
                self.history_add_message(msg_type, ai_model_name, msg_content, chat_idx, db_conn)
                self.update_chat_window()
            finally:
                db_conn.close()
        return True    

    def _mcp_planner_system_prompt(self) -> str:
        return self._load_internal_prompt_text("_planner")

    def _mcp_topic_exploration_planner_system_prompt(self) -> str:
        return self._load_internal_prompt_text("topic-exploration/_planner")

    def _mcp_reflection_system_prompt(self) -> str:
        return self._load_internal_prompt_text("_reflection")

    def _mcp_final_answer_system_prompt(self) -> str:
        return self._load_internal_prompt_text("_final-answer")

    def _empty_methodology_gate(self) -> Dict[str, Any]:
        """Return the default methodological gate state."""

        return {
            "decision": "allow",
            "note": "",
        }

    def _normalize_methodology_decision(self, value: Any) -> str:
        """Normalize one methodological gate decision string."""

        normalized = str(value if value is not None else "").strip().casefold().replace("-", "_")
        if normalized in ("allow", "allow_with_caveat", "reframe_and_ask", "refuse"):
            return normalized
        return "allow"

    def _extract_methodology_gate(self, payload: Any) -> Dict[str, Any]:
        """Normalize a methodology decision from model output or controller state."""

        if not isinstance(payload, dict):
            return self._empty_methodology_gate()
        decision = payload.get("methodology_decision", payload.get("decision", "allow"))
        note = payload.get("methodology_note", payload.get("note", ""))
        return {
            "decision": self._normalize_methodology_decision(decision),
            "note": self._normalize_progress_note(note, max_length=1000),
        }

    def _merge_methodology_gate(self, current: Any, new_gate: Any) -> Dict[str, Any]:
        """Keep the stronger methodological gate while preserving useful detail."""

        severity = {
            "allow": 0,
            "allow_with_caveat": 1,
            "reframe_and_ask": 2,
            "refuse": 3,
        }
        current_gate = self._extract_methodology_gate(current)
        incoming_gate = self._extract_methodology_gate(new_gate)
        current_rank = severity.get(current_gate["decision"], 0)
        incoming_rank = severity.get(incoming_gate["decision"], 0)
        selected = incoming_gate if incoming_rank >= current_rank else current_gate
        fallback = current_gate if selected is incoming_gate else incoming_gate
        merged = dict(selected)
        if merged.get("note", "") == "":
            merged["note"] = str(fallback.get("note", "")).strip()
        return merged

    def _is_methodology_gate_blocking(self, methodology_gate: Any) -> bool:
        """Return whether the methodological gate should stop direct task execution."""

        decision = self._extract_methodology_gate(methodology_gate).get("decision", "allow")
        return decision in ("reframe_and_ask", "refuse")

    def _methodology_gate_prompt_block(self, methodology_gate: Any) -> str:
        """Format one methodological gate note for the final-answer phase."""

        gate = self._extract_methodology_gate(methodology_gate)
        decision = gate.get("decision", "allow")
        if decision == "allow":
            return ""

        lines: List[str] = [f"Methodology gate result: {decision}."]
        if decision == "allow_with_caveat":
            lines.append(
                "Proceed only if you foreground the methodological caveat before the substantive answer."
            )
        elif decision == "reframe_and_ask":
            lines.append(
                "Do not fulfill the original request directly. Explain the concern briefly, then reframe it into a sound next step."
            )
        elif decision == "refuse":
            lines.append(
                "Do not carry out the requested analysis as asked. Explain briefly why it would be methodologically unsound and offer a safer alternative."
            )

        note = str(gate.get("note", "")).strip()
        if note != "":
            lines.append("Methodology note: " + note)
        return "\n".join(lines)

    def _snapshot_methodology_gate(self, methodology_gate: Any) -> Dict[str, str]:
        """Return the compact methodological gate state for agent-state snapshots."""

        gate = self._extract_methodology_gate(methodology_gate)
        return {
            "decision": str(gate.get("decision", "allow")).strip() or "allow",
            "note": str(gate.get("note", "")).strip(),
        }

    def _mcp_final_answer_phase_prompts(self, final_hint: str, stop_reason: str,
                                        methodology_gate: Optional[Dict[str, Any]] = None) -> Tuple[str, str]:
        """Build the stable system prompt and dynamic user prompt for the final answer phase."""

        final_hint_text = str(final_hint if final_hint is not None else "").strip()
        stop_reason_text = str(stop_reason if stop_reason is not None else "").strip()
        prompt_parts = ["Provide the final answer to the user now."]
        if final_hint_text != "":
            prompt_parts.append("Here is a draft idea for the answer:\n" + final_hint_text)
        methodology_note = self._methodology_gate_prompt_block(methodology_gate)
        if methodology_note != "":
            prompt_parts.append(methodology_note)
        if stop_reason_text not in ("", "final_answer") and not stop_reason_text.startswith("methodology_"):
            prompt_parts.append(
                "The available project evidence may still be incomplete. "
                "State the uncertainty clearly and mention what additional project material would help."
            )
        final_system_prompt = self._build_mcp_combined_system_prompt(self._mcp_final_answer_system_prompt())
        return final_system_prompt, "\n\n".join(prompt_parts)

    def _run_mcp_request(self, method: str, params: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any]]:
        request = {
            "jsonrpc": "2.0",
            "id": self.ai_mcp_server.new_request_id(),
            "method": method,
            "params": params,
        }
        response = self.ai_mcp_server.handle_request(request)
        return request, response

    def _mcp_local_error_response(self, code: int, message: str, data: Any = None) -> Dict[str, Any]:
        """Build one local MCP-shaped error response."""

        error_payload: Dict[str, Any] = {
            "code": int(code),
            "message": str(message if message is not None else "").strip(),
        }
        if data is not None:
            error_payload["data"] = data
        return {
            "jsonrpc": "2.0",
            "id": self.ai_mcp_server.new_request_id(),
            "error": error_payload,
        }

    def _validate_mcp_call_params(self, method_name: str, params: Any) -> str:
        """Validate essential MCP request params before dispatch."""

        if not isinstance(params, dict):
            return "MCP params must be an object."

        method = str(method_name if method_name is not None else "").strip()
        if method == "resources/read":
            uri = str(params.get("uri", "")).strip()
            if uri == "":
                return "Missing required `uri` for resources/read."
            return ""

        if method == "tools/call":
            name = str(params.get("name", "")).strip()
            if name == "":
                return "Missing required `name` for tools/call."
            arguments = params.get("arguments", {})
            if arguments is not None and not isinstance(arguments, dict):
                return "Tool arguments must be an object."
            return ""

        return ""

    def _summarize_mcp_failure(self, method_name: str, method_params: Dict[str, Any],
                               rpc_response: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Return one compact failure summary for model feedback, or None on success."""

        if not isinstance(rpc_response, dict):
            return {
                "method": str(method_name).strip(),
                "error_class": "invalid_response",
                "message": "Invalid MCP response.",
                "retry_advice": "revise_or_explain",
            }

        method = str(method_name if method_name is not None else "").strip()
        if method == "tools/call":
            tool_name = str(method_params.get("name", "")).strip()
        else:
            tool_name = ""

        error_payload = rpc_response.get("error", None)
        if isinstance(error_payload, dict):
            code = error_payload.get("code", "")
            message = str(error_payload.get("message", "")).strip() or "Unknown MCP error."
            data = error_payload.get("data", None)
            error_class = "rpc_error"
            retry_advice = "revise_or_explain"
            if code == -32602:
                error_class = "invalid_params"
                retry_advice = "do_not_retry_unchanged"
            elif code == -32601:
                error_class = "method_not_found"
                retry_advice = "do_not_retry_unchanged"
            elif code == -32000:
                error_class = "runtime_error"
                retry_advice = "retry_only_if_state_changed"
            summary: Dict[str, Any] = {
                "method": method,
                "error_class": error_class,
                "message": message,
                "retry_advice": retry_advice,
            }
            if tool_name != "":
                summary["tool"] = tool_name
            if data not in (None, ""):
                summary["details"] = data
            return summary

        result_payload = rpc_response.get("result", None)
        if method == "tools/call" and isinstance(result_payload, dict) and bool(result_payload.get("isError", False)):
            structured = result_payload.get("structuredContent", {})
            if not isinstance(structured, dict):
                structured = {}
            tool_error = structured.get("error", {})
            if not isinstance(tool_error, dict):
                tool_error = {}
            tool_code = str(tool_error.get("code", "")).strip()
            message = str(tool_error.get("message", "")).strip() or "Tool execution failed."
            error_class = "tool_error"
            retry_advice = "revise_or_explain"
            if tool_code == "ai_permissions_denied":
                error_class = "permissions_denied"
                retry_advice = "do_not_retry_until_permissions_change"
            summary = {
                "method": method,
                "error_class": error_class,
                "message": message,
                "retry_advice": retry_advice,
            }
            if tool_name != "":
                summary["tool"] = tool_name
            if tool_code != "":
                summary["details"] = {"code": tool_code}
            return summary

        return None

    def _mcp_failure_feedback_block(self, failures: List[Dict[str, Any]]) -> str:
        """Build an explicit reflection prompt block for recent MCP failures."""

        compact_failures: List[Dict[str, Any]] = []
        for item in failures:
            if not isinstance(item, dict) or len(item) == 0:
                continue
            compact_item: Dict[str, Any] = {}
            for key in ("method", "tool", "error_class", "message", "retry_advice", "details"):
                if key in item and item.get(key) not in (None, "", []):
                    compact_item[key] = item.get(key)
            if len(compact_item) > 0:
                compact_failures.append(compact_item)
        if len(compact_failures) == 0:
            return ""

        return (
            "\nRecent MCP execution failures (diagnostic facts, not user-facing text):\n"
            + json.dumps(compact_failures, ensure_ascii=False)
            + "\nRules for these failures:\n"
            + "- If retry_advice is do_not_retry_unchanged, do not repeat the same MCP call unchanged.\n"
            + "- For invalid_params, correct the call structure before trying again.\n"
            + "- For permissions_denied, do not retry unless permissions change; explain the limitation or ask the user.\n"
            + "- If you cannot correct the failure inside the allowed MCP methods, choose ask_user or final_answer."
        )

    def _execute_validated_mcp_call(self, method_name: str, raw_params: Dict[str, Any], allowed_methods: set[str],
                                    prepare_request, signals, chat_idx: int) -> Tuple[Dict[str, Any], Dict[str, Any], bool]:
        """Validate one MCP call locally, then dispatch it or return a structured local error."""

        method = str(method_name if method_name is not None else "").strip()
        params = dict(raw_params) if isinstance(raw_params, dict) else {}
        if method not in allowed_methods:
            return params, self._mcp_local_error_response(-32601, "Method not found", method), False

        validation_error = self._validate_mcp_call_params(method, params)
        if validation_error != "":
            return params, self._mcp_local_error_response(-32602, "Invalid params", validation_error), False

        request_params, display_params = prepare_request(method, params)
        status_text = self.ai_mcp_server.describe_status_event(method, request_params)
        self._emit_mcp_status(signals, chat_idx, status_text)
        _request, response = self._run_mcp_request(method, request_params)
        return display_params, response, True

    def _compact_mcp_result_content(self, method_name: str, method_params: Dict[str, Any],
                                    rpc_response: Dict[str, Any]) -> str:
        """Return a compact MCP result payload for conversation history."""

        compact: Dict[str, Any] = {
            "action": "mcp_result",
            "method": str(method_name).strip(),
        }
        if not isinstance(rpc_response, dict):
            compact["error"] = {"message": "Invalid MCP response."}
            return "MCP result:\n" + json.dumps(compact, ensure_ascii=False)

        error_payload = rpc_response.get("error", None)
        if isinstance(error_payload, dict):
            compact["error"] = error_payload
            return "MCP result:\n" + json.dumps(compact, ensure_ascii=False)

        result_payload = rpc_response.get("result", None)
        if not isinstance(result_payload, dict):
            compact["result"] = result_payload
            return "MCP result:\n" + json.dumps(compact, ensure_ascii=False)

        if method_name == "resources/read":
            compact["requested_uri"] = str(method_params.get("uri", "")).strip()
            compact_contents: List[Dict[str, Any]] = []
            raw_contents = result_payload.get("contents", [])
            if isinstance(raw_contents, list):
                for item in raw_contents:
                    if not isinstance(item, dict):
                        continue
                    compact_item: Dict[str, Any] = {}
                    uri = str(item.get("uri", "")).strip()
                    if uri != "":
                        compact_item["uri"] = uri
                    text_blob = item.get("text", None)
                    if isinstance(text_blob, str) and text_blob.strip() != "":
                        try:
                            parsed_payload = json.loads(text_blob)
                        except Exception:
                            compact_item["text"] = text_blob
                        else:
                            compact_item["payload"] = parsed_payload
                    blob_value = item.get("blob", None)
                    if "payload" not in compact_item and "text" not in compact_item and blob_value is not None:
                        compact_item["blob"] = blob_value
                    if len(compact_item) > 0:
                        compact_contents.append(compact_item)
            compact["contents"] = compact_contents
            return "MCP result:\n" + json.dumps(compact, ensure_ascii=False)

        if method_name == "tools/call":
            compact["tool"] = str(method_params.get("name", "")).strip()
            compact["isError"] = bool(result_payload.get("isError", False))
            if "structuredContent" in result_payload:
                compact["payload"] = result_payload.get("structuredContent")
            elif "content" in result_payload:
                compact["result"] = result_payload.get("content")
            else:
                compact["result"] = result_payload
            return "MCP result:\n" + json.dumps(compact, ensure_ascii=False)

        compact["result"] = result_payload
        return "MCP result:\n" + json.dumps(compact, ensure_ascii=False)

    def _begin_ai_change_set(self, messages: List[Any], chat_idx: int) -> str:
        """Delegate AI change-set creation to the AI service."""
        ai = getattr(self.app, "ai", None)
        if ai is None:
            return ""
        return ai.begin_ai_change_set(messages, chat_idx)

    def _discard_empty_ai_change_set(self, set_id: str) -> None:
        """Delegate AI change-set cleanup to the AI service."""
        ai = getattr(self.app, "ai", None)
        if ai is None:
            return
        ai.discard_empty_ai_change_set(set_id)

    def _mcp_allowed_call_json_schema(self) -> Dict[str, Any]:
        """Return the strict API schema for allowed MCP calls."""
        return mcp_call_json_schema()

    def _mcp_planner_json_schema(self) -> Dict[str, Any]:
        """Return the strict API schema for MCP planning and replanning."""
        return mcp_control_json_schema()

    def _mcp_reflection_json_schema(self) -> Dict[str, Any]:
        """Return the strict API schema for MCP reflection."""
        return mcp_control_json_schema(reflection=True)

    def _invoke_json_llm(self, messages: List[Any], schema_name: str = '',
                         response_schema: Optional[Dict[str, Any]] = None,
                         context: str = 'mcp_json_control',
                         model_kind: str = 'large',
                         run_context=None, *, has_deferred_calls: bool = False) -> Dict[str, Any]:
        """Invoke a JSON response and validate MCP decisions before returning.

        Args:
            messages: Conversation and phase instructions to send to the model.
            schema_name: Response format name; MCP controller names enable local validation.
            response_schema: Optional strict API response schema.
            context: Label for request logging.
            model_kind: Configured model profile to invoke.
            run_context: Existing run context for cancellation and request tracking.
            has_deferred_calls: Whether the reflection can continue an existing execution queue.
        """

        response_format = None
        if response_schema is not None:
            name = str(schema_name).strip()
            if name != "":
                response_format = self.app.ai.get_response_format_json_schema(name, response_schema)

        control_response = schema_name in MCP_CONTROL_SCHEMA_NAMES
        request_messages = list(messages)
        if control_response:
            request_messages.append(HumanMessage(content=MCP_CONTROL_FORMAT_INSTRUCTIONS))
        for attempt in range(2 if control_response else 1):
            llm_response = self.app.ai.invoke_with_logging(
                request_messages,
                response_format=response_format,
                context=context,
                fallback_without_response_format=True,
                model_kind=model_kind,
                run_context=run_context,
            )
            raw = strip_think_blocks(llm_content_to_text(getattr(llm_response, 'content', ''))).strip()
            raw = self._extract_first_json_object(raw)
            try:
                data = json.loads(raw)
                if control_response:
                    return parse_mcp_control_response(
                        data, reflection=schema_name == 'mcp_reflection_control',
                        has_deferred_calls=has_deferred_calls,
                    )
                return data if isinstance(data, dict) else {}
            except ValueError as err:
                if not control_response:
                    return {}
                if attempt == 1:
                    raise ValueError(f'Invalid MCP controller response after correction: {err}') from err
                request_messages.extend([
                    AIMessage(content=raw),
                    HumanMessage(content=(
                        'Your controller response is invalid: ' + str(err)[:2000]
                        + '\nReturn one corrected JSON object using the response schema and phase rules. '
                        'For call_mcp, provide executable calls or continue an existing deferred queue. '
                        'For ask_user, provide a question, '
                        'set user_decision_required=true and leave executable calls empty; '
                        'for final_answer leave all call lists empty. '
                        'A blocking methodology decision requires final_answer. '
                        + MCP_CONTROL_FORMAT_INSTRUCTIONS
                    )),
                ])
        return {}

    def _internal_json_step_timeouts(self) -> Tuple[float, float]:
        """Return soft/hard wall-clock timeouts for planner-like JSON steps."""

        ai_service = getattr(self.app, 'ai', None)
        if ai_service is None:
            read_timeout = float(self.app.settings.get('ai_timeout', '30.0'))
        else:
            timeout_obj = ai_service._run_timeout('large', 'invoke')
            read_timeout = float(getattr(timeout_obj, 'read', self.app.settings.get('ai_timeout', '30.0')))
        soft_timeout = max(1.0, 0.7 * read_timeout)
        hard_timeout = read_timeout + 60.0
        return soft_timeout, hard_timeout

    @staticmethod
    def _internal_step_timeout_question(step_name: str, status_kind: str) -> str:
        """Return the confirmation question for an internal AI step timeout."""

        step_label = str(step_name).strip() or _("Internal step")
        if str(status_kind).strip().lower() == "reflection":
            return _(
                '{step} has reached QualCoder\'s time limit. Do you want to stop the '
                'reflection and generate a provisional answer from the results collected so far?'
            ).format(step=step_label)
        return _(
            '{step} has reached QualCoder\'s time limit. Do you want to abort the AI process?'
        ).format(step=step_label)

    def _request_internal_step_timeout_confirmation(self, signals, chat_idx: int,
                                                    step_name: str, status_kind: str,
                                                    operation_finished: threading.Event) -> bool:
        """Ask the GUI thread whether a timed-out internal AI step should stop.

        Args:
            signals: Worker signals used to reach the GUI thread.
            chat_idx: Chat index associated with the running AI operation.
            step_name: User-facing name of the internal step.
            status_kind: Internal phase, such as planning or reflection.
            operation_finished: Event set when the timed-out operation finishes.

        Returns:
            True when the user chose to stop, otherwise False.
        """

        confirmation_signal = getattr(signals, 'confirmation', None)
        if confirmation_signal is None or not hasattr(confirmation_signal, 'emit'):
            return True

        answered = threading.Event()
        request: Dict[str, Any] = {
            "chat_idx": chat_idx,
            "question": self._internal_step_timeout_question(step_name, status_kind),
            "abort": True,
            "answered": answered,
            "operation_finished": operation_finished,
        }
        confirmation_signal.emit(request)

        ai_service = getattr(self.app, 'ai', None)
        while not answered.wait(0.2):
            if ai_service is not None and ai_service.is_current_run_canceled():
                return True
        return bool(request.get("abort", True))

    def _invoke_json_llm_with_step_timeout(self, messages: List[Any], schema_name: str = '',
                                           response_schema: Optional[Dict[str, Any]] = None,
                                           context: str = 'mcp_json_control',
                                           model_kind: str = 'large',
                                           step_name: str = '',
                                           status_kind: str = '',
                                           signals=None, chat_idx: int = -1,
                                           *, has_deferred_calls: bool = False) -> Dict[str, Any]:
        """Run one internal JSON LLM step with a visible soft timeout and a hard wall-clock timeout."""

        if status_kind == "reflection":
            self._emit_mcp_status_text(signals, chat_idx, _("Analyzing..."), status_kind=status_kind)

        ai_service = getattr(self.app, 'ai', None)
        if ai_service is None:
            return self._invoke_json_llm(
                messages,
                schema_name=schema_name,
                response_schema=response_schema,
                context=context,
                model_kind=model_kind,
                has_deferred_calls=has_deferred_calls,
            )

        soft_timeout, hard_timeout = self._internal_json_step_timeouts()
        step_label = str(step_name).strip() or _("Internal step")
        parent_context = ai_service._get_current_run_context()
        parent_run_id = str(getattr(parent_context, 'run_id', '')).strip()

        run_context = ai_service._create_run_context(
            model_kind=model_kind,
            purpose='invoke',
            scope_type='chat_internal_json',
            scope_id=chat_idx,
            group_id=parent_run_id,
            parent_run_id=parent_run_id,
        )
        run_context.worker_type = 'internal_json_step'
        ai_service._register_run_context(run_context)

        result_holder: Dict[str, Any] = {}
        error_holder: Dict[str, Exception] = {}
        finished = threading.Event()

        def _runner():
            ai_service._set_current_run_context(run_context)
            ai_service._update_run_status(run_context.run_id, 'running')
            try:
                result_holder["data"] = self._invoke_json_llm(
                    messages,
                    schema_name=schema_name,
                    response_schema=response_schema,
                    context=context,
                    model_kind=model_kind,
                    run_context=run_context,
                    has_deferred_calls=has_deferred_calls,
                )
            except Exception as err:
                error_holder["error"] = err
                ai_service._update_run_status(run_context.run_id, 'errored', str(err))
            finally:
                terminal_status = 'canceled' if run_context.cancel_event.is_set() else (
                    'errored' if run_context.error_text != '' else 'finished'
                )
                ai_service._finalize_run_context(run_context, terminal_status)
                ai_service._clear_current_run_context()
                finished.set()

        thread = threading.Thread(
            target=_runner,
            name=f'qualcoder-json-step-{context}',
            daemon=True,
        )
        thread.start()

        soft_notice_sent = False
        deadline = time.monotonic() + hard_timeout
        while not finished.wait(0.2):
            if ai_service.is_current_run_canceled():
                ai_service._request_cancel_run(run_context)
                thread.join(1.0)
                raise AICancelled(parent_run_id if parent_run_id != '' else run_context.run_id)

            remaining = deadline - time.monotonic()
            if not soft_notice_sent and remaining <= hard_timeout - soft_timeout:
                soft_notice_sent = True
                self._emit_mcp_status_text(
                    signals,
                    chat_idx,
                    _('{step} is taking longer than expected...').format(step=step_label),
                    status_kind=status_kind,
                )

            if remaining <= 0:
                abort_requested = self._request_internal_step_timeout_confirmation(
                    signals,
                    chat_idx,
                    step_label,
                    status_kind,
                    finished,
                )
                if ai_service.is_current_run_canceled():
                    ai_service._request_cancel_run(run_context)
                    thread.join(1.0)
                    raise AICancelled(parent_run_id if parent_run_id != '' else run_context.run_id)
                if finished.is_set():
                    break
                if abort_requested:
                    ai_service._request_cancel_run(run_context)
                    thread.join(2.0)
                    raise TimeoutError(step_label)
                self._emit_mcp_status_text(
                    signals,
                    chat_idx,
                    _('{step} is continuing at your request...').format(step=step_label),
                    status_kind=status_kind,
                )
                deadline = time.monotonic() + hard_timeout

        if "error" in error_holder:
            raise error_holder["error"]
        return result_holder.get("data", {})

    def _extract_first_json_object(self, text: str) -> str:
        """Extract the first complete JSON object from mixed model output text."""

        raw = str(text if text is not None else "").strip()
        if raw == "":
            return ""
        if raw.startswith("{") and raw.endswith("}"):
            return raw

        start = -1
        depth = 0
        in_string = False
        escaped = False

        for idx, ch in enumerate(raw):
            if start < 0:
                if ch == "{":
                    start = idx
                    depth = 1
                continue

            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == "\"":
                    in_string = False
                continue

            if ch == "\"":
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return raw[start:idx + 1].strip()
        return ""

    def _is_internal_control_json_payload(self, data: Any) -> bool:
        """Return True if a parsed JSON object looks like leaked internal control output."""

        if not isinstance(data, dict) or len(data) == 0:
            return False

        normalized_keys = {str(key).strip() for key in data.keys()}
        control_keys = {
            "action",
            "method",
            "params",
            "needs_mcp",
            "calls",
            "revised_calls",
            "proposed_next_calls",
            "enough_information",
            "user_decision_required",
            "decision_question",
            "decision_context",
            "answer_brief",
            "methodology_decision",
            "methodology_note",
            "plan_summary",
            "reflection_summary",
            "continue_deferred_calls",
            "pending_calls",
            "stop_reason",
        }
        if len(normalized_keys.intersection(control_keys)) == 0:
            return False

        action = str(data.get("action", "")).strip().lower()
        method = str(data.get("method", "")).strip().lower()
        if action == "mcp_call":
            return True
        if method.startswith("tools/") or method.startswith("resources/"):
            return True
        if "params" in data and "method" in data:
            return True
        return True

    def _is_invalid_final_output(self, text: str) -> bool:
        """Detect leaked planner/reflection JSON in a supposedly user-facing final answer."""

        raw = strip_think_blocks(str(text if text is not None else "")).strip()
        if raw == "":
            return False
        json_text = self._extract_first_json_object(raw)
        if json_text == "":
            return False
        try:
            data = json.loads(json_text)
        except Exception:
            return False
        return self._is_internal_control_json_payload(data)

    def _get_latest_user_message_text(self, chat_idx: int) -> str:
        """Return the latest persisted user message for one chat."""

        if chat_idx == self.current_chat_idx and isinstance(self.chat_msg_list, list):
            for msg in reversed(self.chat_msg_list):
                if len(msg) >= 5 and str(msg[2]) == 'user':
                    return str(msg[4] if msg[4] is not None else '').strip()

        if chat_idx < 0 or chat_idx >= len(self.chat_list):
            return ''

        db_conn = sqlite3.connect(self.chat_history_path)
        try:
            cursor = db_conn.cursor()
            cursor.execute(
                "SELECT msg_content FROM chat_messages WHERE chat_id=? AND msg_type='user' ORDER BY id DESC LIMIT 1",
                (int(self.chat_list[chat_idx][0]),),
            )
            row = cursor.fetchone()
            if row is None or row[0] is None:
                return ''
            return str(row[0]).strip()
        finally:
            db_conn.close()

    def _repair_invalid_final_output(self, invalid_text: str, chat_idx: int) -> str:
        """Attempt one repair pass when the final answer leaked internal control JSON."""

        ai_service = getattr(self.app, 'ai', None)
        if ai_service is None:
            return ''

        latest_user_message = self._get_latest_user_message_text(chat_idx)
        current_language = str(ai_service.get_curr_language()).strip()
        system_prompt = self._load_internal_prompt_text("_final-answer-repair")
        repair_prompt = (
            f'Current conversation language: "{current_language}".\n'
            f'Latest user request:\n{latest_user_message}\n\n'
            f'Invalid final output:\n{invalid_text}\n\n'
            'Rewrite this now as a normal user-facing answer only.'
        )
        messages: List[Any] = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=repair_prompt),
        ]
        try:
            repaired = ai_service.invoke_with_logging(
                messages,
                context='final_answer_repair',
                fallback_without_response_format=False,
                model_kind='large',
            )
            return strip_think_blocks(llm_content_to_text(getattr(repaired, 'content', ''))).strip()
        except Exception as err:
            logger.warning("Final answer repair failed: %s", err)
            return ''

    def _normalize_mcp_calls(self, raw_calls: Any, allowed_methods: set[str],
                             max_calls: Optional[int] = None) -> List[Dict[str, Any]]:
        """Validate and clamp model-proposed MCP calls."""

        normalized: List[Dict[str, Any]] = []
        if not isinstance(raw_calls, list):
            return normalized
        for item in raw_calls:
            if max_calls is not None and max_calls > 0 and len(normalized) >= max_calls:
                break
            if not isinstance(item, dict):
                continue
            method = str(item.get("method", "")).strip()
            if method not in allowed_methods:
                continue
            params = item.get("params", {})
            if not isinstance(params, dict):
                params = {}
            normalized.append({"method": method, "params": params})
        return normalized

    def _merge_mcp_call_lists(self, primary_calls: List[Dict[str, Any]],
                              secondary_calls: List[Dict[str, Any]],
                              max_calls: Optional[int] = None) -> List[Dict[str, Any]]:
        """Merge two MCP call lists while preserving order and removing duplicates."""

        merged: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for call_list in (primary_calls, secondary_calls):
            for call in call_list:
                if not isinstance(call, dict):
                    continue
                method = str(call.get("method", "")).strip()
                params = call.get("params", {})
                if not isinstance(params, dict):
                    params = {}
                key = self._mcp_call_key(method, params)
                if key in seen:
                    continue
                seen.add(key)
                merged.append({"method": method, "params": params})
                if max_calls is not None and max_calls > 0 and len(merged) >= max_calls:
                    return merged
        return merged

    def _split_mcp_call_queue(self, calls: List[Dict[str, Any]], round_limit: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Split queued MCP calls into this round and deferred remainder."""

        if round_limit <= 0:
            return [], list(calls)
        current_round = list(calls[:round_limit])
        deferred = list(calls[round_limit:])
        return current_round, deferred

    def _json_bool(self, value: Any, default: bool) -> bool:
        """Parse relaxed JSON boolean-like values."""

        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        if isinstance(value, str):
            text = value.strip().lower()
            if text in ("true", "1", "yes"):
                return True
            if text in ("false", "0", "no", ""):
                return False
        return default

    def _parse_mcp_planner_response(self, plan_data: Any, allowed_methods: set[str],
                                    max_queued_calls: int, max_calls_per_round: int) -> Dict[str, Any]:
        """Normalize one planner/replanner JSON payload into controller state."""

        data = plan_data if isinstance(plan_data, dict) else {}
        plan_summary = str(data.get("plan_summary", "")).strip()
        methodology_gate = self._extract_methodology_gate(data)
        user_decision_required = self._json_bool(data.get("user_decision_required", False), False)
        decision_question = self._normalize_progress_note(data.get("decision_question", ""), max_length=600)
        if user_decision_required and decision_question == "":
            decision_question = self._normalize_progress_note(plan_summary, max_length=600)
        planner_action = str(data.get("action", "")).strip().lower()
        if planner_action not in ("call_mcp", "final_answer", "ask_user"):
            if user_decision_required:
                planner_action = "ask_user"
            elif self._is_methodology_gate_blocking(methodology_gate):
                planner_action = "final_answer"
            elif self._json_bool(data.get("needs_mcp", True), True):
                planner_action = "call_mcp"
            else:
                planner_action = "final_answer"
        return {
            "action": planner_action,
            "planned_calls": self._normalize_mcp_calls(data.get("calls", []), allowed_methods, max_queued_calls),
            "proposed_next_calls": self._normalize_mcp_calls(
                data.get("proposed_next_calls", []),
                allowed_methods,
                max_calls_per_round,
            ),
            "plan_summary": plan_summary,
            "answer_brief": str(data.get("answer_brief", "")).strip(),
            "methodology_gate": methodology_gate,
            "user_decision_required": user_decision_required,
            "decision_question": decision_question,
            "decision_context": self._normalize_progress_note(data.get("decision_context", ""), max_length=600),
        }

    def _planner_output_missing_calls(self, planner_action: str, planned_calls: List[Dict[str, Any]],
                                      stop_reason: str) -> bool:
        """Return whether planner JSON requests MCP work but omitted executable calls."""

        if str(stop_reason).strip() != "":
            return False
        if str(planner_action).strip().lower() != "call_mcp":
            return False
        return len(planned_calls) == 0

    def _parse_mcp_reflection_response(self, reflection_data: Any, allowed_methods: set[str],
                                       max_queued_calls: int, max_calls_per_round: int) -> Dict[str, Any]:
        """Normalize one reflection JSON payload into controller state."""

        data = reflection_data if isinstance(reflection_data, dict) else {}
        reflection_summary = str(data.get("reflection_summary", "")).strip()
        answer_brief = str(data.get("answer_brief", "")).strip()
        methodology_gate = self._extract_methodology_gate(data)
        user_decision_required = self._json_bool(data.get("user_decision_required", False), False)
        decision_question = self._normalize_progress_note(data.get("decision_question", ""), max_length=600)
        decision_context = self._normalize_progress_note(data.get("decision_context", ""), max_length=600)
        if user_decision_required and decision_question == "":
            decision_question = self._normalize_progress_note(reflection_summary, max_length=600)
        action = str(data.get("action", "")).strip().lower()
        if action not in ("call_mcp", "final_answer", "ask_user"):
            if user_decision_required:
                action = "ask_user"
            elif self._is_methodology_gate_blocking(methodology_gate):
                action = "final_answer"
            elif self._json_bool(data.get("enough_information", False), False):
                action = "final_answer"
            else:
                action = "call_mcp"

        continue_deferred_calls = self._json_bool(data.get("continue_deferred_calls", False), False)
        revised_calls = self._normalize_mcp_calls(
            data.get("revised_calls", []), allowed_methods, max_queued_calls
        )
        proposed_next_calls = self._normalize_mcp_calls(
            data.get("proposed_next_calls", []), allowed_methods, max_calls_per_round
        )

        if self._is_methodology_gate_blocking(methodology_gate):
            action = "final_answer"
            continue_deferred_calls = False
            revised_calls = []
            proposed_next_calls = []
            user_decision_required = False
            decision_question = ""
            decision_context = ""
        elif action == "ask_user":
            continue_deferred_calls = False
            revised_calls = []
        elif action == "final_answer":
            if len(revised_calls) > 0 or continue_deferred_calls:
                action = "call_mcp"
            else:
                continue_deferred_calls = False
                proposed_next_calls = []
                user_decision_required = False
                decision_question = ""
                decision_context = ""
        elif action == "call_mcp":
            user_decision_required = False
            decision_question = ""
            decision_context = ""

        return {
            "action": action,
            "reflection_summary": reflection_summary,
            "answer_brief": answer_brief,
            "methodology_gate": methodology_gate,
            "continue_deferred_calls": continue_deferred_calls,
            "user_decision_required": user_decision_required,
            "decision_question": decision_question,
            "decision_context": decision_context,
            "revised_calls": revised_calls,
            "proposed_next_calls": proposed_next_calls,
        }

    def _mcp_call_key(self, method: str, params: Dict[str, Any]) -> str:
        try:
            params_key = json.dumps(params, sort_keys=True, ensure_ascii=False)
        except Exception:
            params_key = str(params)
        return method + "|" + params_key

    def _emit_mcp_status(self, signals, chat_idx: int, status_text: str):
        status_msg = self._normalize_progress_note(status_text)
        if status_msg == '':
            return
        if signals is None or signals.progress is None:
            return
        payload = {"chat_idx": chat_idx, "status": status_msg}
        signals.progress.emit(json.dumps(payload, ensure_ascii=False))

    def _normalize_progress_note(self, text: Any, max_length: int = 220) -> str:
        """Normalize model progress notes for compact UI display."""

        note = str(text if text is not None else "").replace("\r", " ").replace("\n", " ")
        note = " ".join(note.split()).strip()
        if note == "":
            return ""
        if len(note) > max_length:
            note = note[: max_length - 3].rstrip() + "..."
        return note

    def _emit_mcp_status_text(self, signals, chat_idx: int, status_text: str, status_kind: str = ""):
        """Emit one free-text MCP progress line."""

        status = self._normalize_progress_note(status_text)
        if status == "":
            return
        if signals is None or signals.progress is None:
            return
        payload = {"chat_idx": chat_idx, "status": status, "status_kind": str(status_kind).strip()}
        signals.progress.emit(json.dumps(payload, ensure_ascii=False))

    def _short_reflection_note(self, reflection_summary: str) -> str:
        """Shorten the reflection summary for the chat status display."""

        candidate = self._normalize_progress_note(reflection_summary, max_length=1000)
        if candidate == "":
            return ""

        max_length = 160
        if len(candidate) <= max_length:
            return candidate

        # Prefer a full sentence boundary before hard truncation.
        sentence_end = max(candidate.rfind("." , 0, max_length),
                           candidate.rfind("!", 0, max_length),
                           candidate.rfind("?", 0, max_length))
        if sentence_end >= 40:
            return candidate[: sentence_end + 1].strip()
        return self._normalize_progress_note(candidate, max_length=max_length)

    def _safe_int(self, value: Any, default: int = -1) -> int:
        try:
            if value is None or isinstance(value, bool):
                return default
            return int(value)
        except Exception:
            return default

    def _tool_result_messages_for_chat(self, chat_idx: Optional[int]) -> List[str]:
        """Return raw tool_result message contents for one chat."""

        if chat_idx is None:
            chat_idx = self.current_chat_idx
        if chat_idx is None or chat_idx < 0 or chat_idx >= len(self.chat_list):
            return []
        if chat_idx == self.current_chat_idx and isinstance(self.chat_msg_list, list) and len(self.chat_msg_list) > 0:
            return [
                str(msg[4])
                for msg in self.chat_msg_list
                if isinstance(msg, tuple) and len(msg) > 4 and str(msg[2]).strip() == 'tool_result' and msg[4] is not None
            ]
        curr_chat_id = self.chat_list[chat_idx][0]
        cursor = self.chat_history_conn.cursor()
        cursor.execute(
            "SELECT msg_content FROM chat_messages WHERE chat_id=? AND msg_type='tool_result' ORDER BY id",
            (curr_chat_id,),
        )
        rows = cursor.fetchall()
        return [str(row[0]) for row in rows if isinstance(row, tuple) and len(row) > 0 and row[0] is not None]

    @staticmethod
    def _build_ref_candidates_for_excerpt(source_id: int, source_name: str, start: int,
                                          excerpt: Any, context_before: Any = "",
                                          context_after: Any = "") -> List[Dict[str, Any]]:
        """Build resolver candidates for one excerpt plus optional surrounding context."""

        excerpt_text = str(excerpt if excerpt is not None else "")
        if source_id <= 0 or start < 0 or excerpt_text.strip() == "":
            return []

        before_text = str(context_before if context_before is not None else "")
        after_text = str(context_after if context_after is not None else "")
        before_start = start - len(before_text)
        after_start = start + len(excerpt_text)

        candidates: List[Dict[str, Any]] = []
        seen: set[tuple[int, int, str]] = set()

        def append_candidate(candidate_start: int, candidate_text: str) -> None:
            text_value = str(candidate_text if candidate_text is not None else "")
            if candidate_start < 0 or text_value.strip() == "":
                return
            key = (source_id, candidate_start, text_value)
            if key in seen:
                return
            seen.add(key)
            candidates.append(
                {
                    "source_id": source_id,
                    "source_name": source_name,
                    "start": candidate_start,
                    "length": len(text_value),
                    "text": text_value,
                }
            )

        # Prefer the primary retrieved excerpt. Extra context is only fallback evidence.
        append_candidate(start, excerpt_text)
        append_candidate(before_start, before_text)
        append_candidate(after_start, after_text)
        if before_text != "" or after_text != "":
            append_candidate(before_start, before_text + excerpt_text + after_text)
        return candidates

    def _extract_ref_candidates_from_tool_result(self, tool_result_raw: str) -> List[Dict[str, Any]]:
        """Extract evidence spans from one persisted MCP tool_result message."""

        if not isinstance(tool_result_raw, str):
            return []
        raw_text = tool_result_raw
        if raw_text.startswith("MCP result:\n"):
            raw_text = raw_text[len("MCP result:\n"):]
        elif raw_text.startswith("MCP response:\n"):
            raw_text = raw_text[len("MCP response:\n"):]
        else:
            return []
        try:
            stored_payload = json.loads(raw_text)
        except Exception:
            return []
        if not isinstance(stored_payload, dict):
            return []

        if str(stored_payload.get("action", "")).strip() == "mcp_result":
            contents = stored_payload.get("contents", [])
        else:
            result = stored_payload.get("result", {})
            if not isinstance(result, dict):
                return []
            contents = result.get("contents", [])
        if not isinstance(contents, list):
            return []

        candidates: List[Dict[str, Any]] = []
        for content in contents:
            if not isinstance(content, dict):
                continue
            uri = str(content.get("uri", "")).split("?", 1)[0]
            payload = content.get("payload", None)
            if not isinstance(payload, dict):
                text_blob = content.get("text", None)
                if not isinstance(text_blob, str) or text_blob.strip() == "":
                    continue
                try:
                    payload = json.loads(text_blob)
                except Exception:
                    continue
            if not isinstance(payload, dict):
                continue

            if re.fullmatch(r"qualcoder://codes/segments/\d+", uri):
                segments = payload.get("segments", [])
                if not isinstance(segments, list):
                    continue
                for seg in segments:
                    if not isinstance(seg, dict):
                        continue
                    source_id = self._safe_int(seg.get("fid", None), -1)
                    start = self._safe_int(seg.get("pos0", None), -1)
                    segment_quote = str(seg.get("quote", ""))
                    if source_id <= 0 or start < 0 or segment_quote.strip() == "":
                        continue
                    source_name = str(seg.get("source_name", "")).strip()
                    if source_name == "":
                        source_name = self.get_filename(source_id)
                    candidates.extend(
                        self._build_ref_candidates_for_excerpt(
                            source_id,
                            source_name,
                            start,
                            segment_quote,
                            seg.get("context_before", ""),
                            seg.get("context_after", ""),
                        )
                    )
                continue

            if uri == "qualcoder://annotations" or re.fullmatch(r"qualcoder://annotations/\d+", uri):
                annotation_items = payload.get("annotations", [])
                if re.fullmatch(r"qualcoder://annotations/\d+", uri):
                    annotation = payload.get("annotation", None)
                    annotation_items = [annotation] if isinstance(annotation, dict) else []
                if not isinstance(annotation_items, list):
                    continue
                for annotation in annotation_items:
                    if not isinstance(annotation, dict):
                        continue
                    source_id = self._safe_int(annotation.get("fid", None), -1)
                    start = self._safe_int(annotation.get("pos0", None), -1)
                    quote = str(annotation.get("quote", ""))
                    if source_id <= 0 or start < 0 or quote.strip() == "":
                        continue
                    source_name = str(annotation.get("source_name", "")).strip()
                    if source_name == "":
                        source_name = self.get_filename(source_id)
                    quote_truncated = bool(annotation.get("quote_truncated", False))
                    candidates.extend(
                        self._build_ref_candidates_for_excerpt(
                            source_id,
                            source_name,
                            start,
                            quote,
                            "" if quote_truncated else annotation.get("context_before", ""),
                            "" if quote_truncated else annotation.get("context_after", ""),
                        )
                    )
                continue

            if re.fullmatch(r"qualcoder://documents/text/\d+", uri):
                source_id = self._safe_int(payload.get("id", None), -1)
                start = self._safe_int(payload.get("start", None), -1)
                excerpt = str(payload.get("text", ""))
                if source_id <= 0 or start < 0 or excerpt.strip() == "":
                    continue
                source_name = str(payload.get("name", "")).strip()
                if source_name == "":
                    source_name = self.get_filename(source_id)
                candidates.extend(
                    self._build_ref_candidates_for_excerpt(
                        source_id,
                        source_name,
                        start,
                        excerpt,
                    )
                )
                continue

            if uri == "qualcoder://vector/search":
                hits = payload.get("hits", [])
                if not isinstance(hits, list):
                    continue
                for hit in hits:
                    if not isinstance(hit, dict):
                        continue
                    source_id = self._safe_int(hit.get("source_id", None), -1)
                    start = self._safe_int(hit.get("start", None), -1)
                    excerpt = str(hit.get("text", ""))
                    if source_id <= 0 or start < 0 or excerpt.strip() == "":
                        continue
                    source_name = str(hit.get("source_name", "")).strip()
                    if source_name == "":
                        source_name = self.get_filename(source_id)
                    candidates.extend(
                        self._build_ref_candidates_for_excerpt(
                            source_id,
                            source_name,
                            start,
                            excerpt,
                            hit.get("context_before", ""),
                            hit.get("context_after", ""),
                        )
                    )
                continue

            if uri == "qualcoder://search/bm25":
                hits = payload.get("hits", [])
                if not isinstance(hits, list):
                    continue
                for hit in hits:
                    if not isinstance(hit, dict):
                        continue
                    source_id = self._safe_int(hit.get("source_id", None), -1)
                    start = self._safe_int(hit.get("start", None), -1)
                    excerpt = str(hit.get("text", ""))
                    if source_id <= 0 or start < 0 or excerpt.strip() == "":
                        continue
                    source_name = str(hit.get("source_name", "")).strip()
                    if source_name == "":
                        source_name = self.get_filename(source_id)
                    candidates.extend(
                        self._build_ref_candidates_for_excerpt(
                            source_id,
                            source_name,
                            start,
                            excerpt,
                            hit.get("context_before", ""),
                            hit.get("context_after", ""),
                        )
                    )
                continue

            if uri == "qualcoder://search/regex":
                hits = payload.get("hits", [])
                if not isinstance(hits, list):
                    continue
                for hit in hits:
                    if not isinstance(hit, dict):
                        continue
                    source_id = self._safe_int(hit.get("source_id", None), -1)
                    start = self._safe_int(hit.get("start", None), -1)
                    excerpt = str(hit.get("text", ""))
                    if source_id <= 0 or start < 0 or excerpt.strip() == "":
                        continue
                    source_name = str(hit.get("source_name", "")).strip()
                    if source_name == "":
                        source_name = self.get_filename(source_id)
                    candidates.extend(
                        self._build_ref_candidates_for_excerpt(
                            source_id,
                            source_name,
                            start,
                            excerpt,
                            hit.get("context_before", ""),
                            hit.get("context_after", ""),
                        )
                    )
        return candidates

    def _collect_ref_candidates(self, chat_idx: Optional[int]) -> List[Dict[str, Any]]:
        """Collect deduplicated empirical evidence spans from MCP tool results."""

        tool_results = self._tool_result_messages_for_chat(chat_idx)
        candidates: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for raw in tool_results:
            for item in self._extract_ref_candidates_from_tool_result(raw):
                source_id = self._safe_int(item.get("source_id", None), -1)
                start = self._safe_int(item.get("start", None), -1)
                text = str(item.get("text", ""))
                key = f"{source_id}|{start}|{len(text)}|{text[:120]}"
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(item)
        return candidates

    def _resolve_ref_quote_to_anchor(self, quoted_text: str, candidates: List[Dict[str, Any]]) -> str:
        """Resolve one exact/fuzzy quote to a quote: anchor."""

        quote_text = str(quoted_text if quoted_text is not None else "").strip()
        if quote_text == "":
            return UNKNOWN_REFERENCE

        best_candidate: Optional[Dict[str, Any]] = None
        best_local_start = -1
        best_local_end = -1

        for item in candidates:
            segment_text = str(item.get("text", ""))
            local_start = segment_text.find(quote_text)
            if local_start > -1:
                best_candidate = item
                best_local_start = local_start
                best_local_end = local_start + len(quote_text)
                break

        if best_candidate is None:
            for item in candidates:
                segment_text = str(item.get("text", ""))
                local_start, local_end = ai_quote_search(quote_text, segment_text)
                if local_start > -1 < local_end:
                    best_candidate = item
                    best_local_start = local_start
                    best_local_end = local_end
                    break

        if best_candidate is None:
            print(quote_text)
            return UNKNOWN_REFERENCE

        source_id = self._safe_int(best_candidate.get("source_id", None), -1)
        span_start = self._safe_int(best_candidate.get("start", None), -1)
        source_name = str(best_candidate.get("source_name", "")).strip()
        if source_name == "":
            source_name = self.get_filename(source_id)
        if source_id <= 0 or span_start < 0:
            return UNKNOWN_REFERENCE

        abs_start = span_start + best_local_start
        fulltext = self.app.get_text_fulltext(source_id)
        if fulltext is None:
            return UNKNOWN_REFERENCE
        full_len = len(fulltext)
        if full_len <= 0:
            return UNKNOWN_REFERENCE
        if abs_start < 0:
            abs_start = 0
        if abs_start >= full_len:
            return UNKNOWN_REFERENCE

        abs_end = abs_start + max(1, best_local_end - best_local_start)
        if abs_end > full_len:
            abs_end = full_len
        if abs_end <= abs_start:
            abs_end = min(full_len, abs_start + 1)
            if abs_end <= abs_start:
                return UNKNOWN_REFERENCE
        abs_len = abs_end - abs_start

        line_start, line_end = self.app.get_line_numbers(fulltext, abs_start, abs_end)
        if line_start > 0 and line_end > 0:
            if line_start == line_end:
                label = f"{source_name}: {line_start}"
            else:
                label = f"{source_name}: {line_start} - {line_end}"
        else:
            label = source_name if source_name != "" else str(source_id)
        return f'(<a href="quote:{source_id}_{abs_start}_{abs_len}">{label}</a>)'

    def _mcp_general_chat_worker(self, messages: List[Any], chat_idx: int,
                                 bootstrap_calls_extra: Optional[List[Tuple[str, Dict[str, Any]]]] = None,
                                 signals=None) -> Dict[str, Any]:
        """Background worker: staged agent flow with MCP resource access."""

        result: Dict[str, Any] = {
            "chat_idx": chat_idx,
            "stream_messages": [],
            "tool_messages": [],
            "canceled": False,
            "direct_ai_message": "",
        }
        allowed_methods = {
            "initialize",
            "resources/list",
            "resources/templates/list",
            "resources/read",
            "tools/list",
            "tools/call",
        }

        ai_change_set_id = ""
        try:
            history_messages: List[Any] = list(messages)
            agent_messages: List[Any] = [msg for msg in history_messages if not isinstance(msg, SystemMessage)]
            mcp_base_system_prompt = self._mcp_base_system_prompt()
            ai_change_set_id = self._begin_ai_change_set(history_messages, chat_idx)
            final_hint = ''
            tool_messages: List[Dict[str, str]] = []
            tool_messages_streamed = signals is not None and getattr(signals, "progress", None) is not None
            bootstrap_calls: List[Tuple[str, Dict[str, Any]]] = [
                ("initialize", {}),
                ("resources/list", {}),
                ("resources/templates/list", {}),
            ]
            if isinstance(bootstrap_calls_extra, list):
                for item in bootstrap_calls_extra:
                    if not isinstance(item, tuple) or len(item) != 2:
                        continue
                    bootstrap_calls.append((str(item[0]).strip(), dict(item[1]) if isinstance(item[1], dict) else {}))
            planner_json_schema = self._mcp_planner_json_schema()
            reflection_json_schema = self._mcp_reflection_json_schema()
            max_calls_per_round = AI_AGENT_MAX_CALLS_PER_ROUND
            max_reflection_rounds = AI_AGENT_MAX_REFLECTION_ROUNDS
            max_queued_calls = AI_AGENT_MAX_QUEUED_CALLS
            stop_reason = ""
            methodology_gate = self._empty_methodology_gate()
            def _prepare_mcp_request(method_name: str, raw_params: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
                prepared_request_params = dict(raw_params) if isinstance(raw_params, dict) else {}
                prepared_display_params = dict(prepared_request_params)
                if method_name == "tools/call" and ai_change_set_id != "":
                    prepared_request_params["_ai_change_set_id"] = ai_change_set_id
                return prepared_request_params, prepared_display_params

            def append_tool_exchange(method_name: str, method_params: Dict[str, Any], rpc_response: Dict[str, Any]):
                call_content = json.dumps(
                    {"action": "mcp_call", "method": method_name, "params": method_params},
                    ensure_ascii=False,
                )
                result_content = self._compact_mcp_result_content(method_name, method_params, rpc_response)
                agent_messages.append(AIMessage(content=call_content))
                agent_messages.append(HumanMessage(content=result_content))
                if tool_messages_streamed:
                    payload_call = {
                        "chat_idx": chat_idx,
                        "msg_type": "tool_call",
                        "msg_author": "ai_agent",
                        "msg_content": call_content,
                    }
                    signals.progress.emit(json.dumps(payload_call, ensure_ascii=False))
                    payload_result = {
                        "chat_idx": chat_idx,
                        "msg_type": "tool_result",
                        "msg_author": "mcp_server",
                        "msg_content": result_content,
                    }
                    signals.progress.emit(json.dumps(payload_result, ensure_ascii=False))
                else:
                    tool_messages.append({"msg_type": "tool_call", "msg_author": "ai_agent", "msg_content": call_content})
                    tool_messages.append({"msg_type": "tool_result", "msg_author": "mcp_server", "msg_content": result_content})

            def append_single_instruct_log(phase: str, role: str, content: str):
                payload = json.dumps(
                    {"phase": phase, "role": role, "content": content},
                    ensure_ascii=False,
                )
                if tool_messages_streamed:
                    instruct_progress_payload = {
                        "chat_idx": chat_idx,
                        "msg_type": "single_instruct",
                        "msg_author": "ai_agent",
                        "msg_content": payload,
                    }
                    signals.progress.emit(json.dumps(instruct_progress_payload, ensure_ascii=False))
                else:
                    tool_messages.append({"msg_type": "single_instruct", "msg_author": "ai_agent", "msg_content": payload})

            def build_phase_request_message(phase_contract: str, trailing_instruction: str) -> HumanMessage:
                parts: List[str] = []
                phase_text = str(phase_contract if phase_contract is not None else "").strip()
                trailing_text = str(trailing_instruction if trailing_instruction is not None else "").strip()
                if phase_text != "":
                    parts.append(phase_text)
                if trailing_text != "":
                    parts.append(trailing_text)
                return HumanMessage(content="\n\n".join(parts).strip())

            def build_phase_messages(phase_contract: str, trailing_instruction: str) -> List[Any]:
                phase_messages: List[Any] = []
                if mcp_base_system_prompt != "":
                    phase_messages.append(SystemMessage(content=mcp_base_system_prompt))
                phase_messages.extend(agent_messages)
                phase_messages.append(build_phase_request_message(phase_contract, trailing_instruction))
                return phase_messages

            # Ensure baseline environment context exists before planning.
            for method, params in bootstrap_calls:
                if self.app.ai.is_current_run_canceled():
                    result["canceled"] = True
                    return result
                request_params, display_params = _prepare_mcp_request(method, params)
                status_text = self.ai_mcp_server.describe_status_event(method, request_params)
                self._emit_mcp_status(signals, chat_idx, status_text)
                _request, response = self._run_mcp_request(method, request_params)
                append_tool_exchange(method, display_params, response)

            planner_system_prompt = self._build_mcp_combined_system_prompt(self._mcp_planner_system_prompt())
            planner_user_prompt = "Create the initial MCP plan now."
            append_single_instruct_log(
                "planning",
                "user",
                build_phase_request_message(planner_system_prompt, planner_user_prompt).content,
            )
            self._emit_mcp_status_text(signals, chat_idx, _("Working..."), status_kind="planning")
            planner_messages = build_phase_messages(planner_system_prompt, planner_user_prompt)
            try:
                plan_data = self._invoke_json_llm_with_step_timeout(
                    planner_messages,
                    schema_name='mcp_planner_control',
                    response_schema=planner_json_schema,
                    context='mcp_json_planner',
                    step_name=_("Internal planning"),
                    status_kind="planning",
                    signals=signals,
                    chat_idx=chat_idx,
                )
            except TimeoutError:
                timeout_msg = _('Internal planning timed out. Please try again.')
                self._emit_mcp_status_text(signals, chat_idx, timeout_msg, status_kind="planning")
                result["direct_ai_message"] = timeout_msg
                result["tool_messages"] = tool_messages
                result["stream_messages"] = []
                return result
            plan_state = self._parse_mcp_planner_response(
                plan_data,
                allowed_methods,
                max_queued_calls,
                max_calls_per_round,
            )
            planned_calls = plan_state["planned_calls"]
            proposed_plan_calls = plan_state["proposed_next_calls"]
            planner_action = plan_state["action"]
            plan_summary = plan_state["plan_summary"]
            latest_plan_summary = plan_summary
            latest_reflection_summary = ""
            pending_user_decision = None
            if plan_summary != "":
                self._emit_mcp_status_text(signals, chat_idx, plan_summary, status_kind="planning")
            initial_brief = plan_state["answer_brief"]
            if initial_brief != "":
                final_hint = initial_brief
            planner_methodology_gate = plan_state["methodology_gate"]
            methodology_gate = self._merge_methodology_gate(methodology_gate, planner_methodology_gate)
            planner_user_decision_required = plan_state["user_decision_required"]
            planner_decision_question = plan_state["decision_question"]
            planner_decision_context = plan_state["decision_context"]
            if self._is_methodology_gate_blocking(planner_methodology_gate):
                planned_calls = []
                proposed_plan_calls = []
                planner_action = "final_answer"
                stop_reason = "methodology_" + planner_methodology_gate["decision"]
            else:
                if planner_action == "ask_user" and planner_decision_question != "":
                    pending_user_decision = {
                        "phase": "planning",
                        "question": planner_decision_question,
                        "context": planner_decision_context,
                        "proposed_next_calls": proposed_plan_calls,
                    }
                    result["direct_ai_message"] = planner_decision_question
                    stop_reason = "awaiting_user_decision"
            if self._planner_output_missing_calls(
                planner_action,
                planned_calls,
                stop_reason,
            ):
                repair_note = N_('The AI skipped the retrieval steps; retrying planning.')
                latest_plan_summary = repair_note
                self._emit_mcp_status_text(signals, chat_idx, _(repair_note), status_kind="planning")
                repair_user_prompt = (
                    "Your previous planner output was inconsistent: it used action=call_mcp but returned no executable calls. "
                    "Return corrected planner JSON now. If more project evidence is needed, set action=call_mcp and include at least one concrete MCP call. "
                    "If no MCP call is needed, set action=final_answer."
                )
                append_single_instruct_log(
                    "replanning",
                    "user",
                    build_phase_request_message(planner_system_prompt, repair_user_prompt).content,
                )
                repair_messages = build_phase_messages(planner_system_prompt, repair_user_prompt)
                try:
                    repair_plan_data = self._invoke_json_llm_with_step_timeout(
                        repair_messages,
                        schema_name='mcp_replanner_control',
                        response_schema=planner_json_schema,
                        context='mcp_json_replanner',
                        step_name=_("Internal replanning"),
                        status_kind="planning",
                        signals=signals,
                        chat_idx=chat_idx,
                    )
                except TimeoutError:
                    timeout_msg = _('Internal replanning timed out. Please try again.')
                    self._emit_mcp_status_text(signals, chat_idx, timeout_msg, status_kind="planning")
                    result["direct_ai_message"] = timeout_msg
                    result["tool_messages"] = tool_messages
                    result["stream_messages"] = []
                    return result
                plan_state = self._parse_mcp_planner_response(
                    repair_plan_data,
                    allowed_methods,
                    max_queued_calls,
                    max_calls_per_round,
                )
                planned_calls = plan_state["planned_calls"]
                proposed_plan_calls = plan_state["proposed_next_calls"]
                planner_action = plan_state["action"]
                plan_summary = plan_state["plan_summary"]
                pending_user_decision = None
                if plan_summary != "":
                    latest_plan_summary = plan_summary
                    self._emit_mcp_status_text(signals, chat_idx, plan_summary, status_kind="planning")
                initial_brief = plan_state["answer_brief"]
                if initial_brief != "":
                    final_hint = initial_brief
                planner_methodology_gate = plan_state["methodology_gate"]
                methodology_gate = self._merge_methodology_gate(methodology_gate, planner_methodology_gate)
                planner_user_decision_required = plan_state["user_decision_required"]
                planner_decision_question = plan_state["decision_question"]
                planner_decision_context = plan_state["decision_context"]
                if self._is_methodology_gate_blocking(planner_methodology_gate):
                    planned_calls = []
                    proposed_plan_calls = []
                    planner_action = "final_answer"
                    stop_reason = "methodology_" + planner_methodology_gate["decision"]
                else:
                    stop_reason = ""
                    if planner_action == "ask_user" and planner_decision_question != "":
                        pending_user_decision = {
                            "phase": "planning",
                            "question": planner_decision_question,
                            "context": planner_decision_context,
                            "proposed_next_calls": proposed_plan_calls,
                        }
                        result["direct_ai_message"] = planner_decision_question
                        stop_reason = "awaiting_user_decision"
                if self._planner_output_missing_calls(
                    planner_action,
                    planned_calls,
                    stop_reason,
                ):
                    invalid_msg = _(
                        'Error: The AI returned an inconsistent retrieval plan without executable steps. '
                        'Please try again or choose a different model.'
                    )
                    self._emit_mcp_status_text(signals, chat_idx, invalid_msg, status_kind="planning")
                    result["direct_ai_message"] = invalid_msg
                    result["tool_messages"] = tool_messages
                    result["stream_messages"] = []
                    return result
            if pending_user_decision is not None:
                agent_state_snapshot = {
                    "type": "mcp_agent_state",
                    "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                    "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                    "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                    "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                    "stop_reason": stop_reason,
                    "pending_calls": planned_calls if isinstance(planned_calls, list) else [],
                    "pending_user_decision": pending_user_decision,
                }
                agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
                if tool_messages_streamed:
                    progress_payload = {
                        "chat_idx": chat_idx,
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                    signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
                else:
                    tool_messages.append(
                        {
                            "msg_type": "agent_state",
                            "msg_author": "ai_agent",
                            "msg_content": agent_state_content,
                        }
                    )
                result["tool_messages"] = tool_messages
                result["stream_messages"] = []
                return result
            if planner_action != "call_mcp":
                planned_calls = []
            if len(planned_calls) == 0 and stop_reason == "":
                stop_reason = "final_answer"

            for reflection_round in range(max_reflection_rounds) if len(planned_calls) > 0 else []:
                if self.app.ai.is_current_run_canceled():
                    result["canceled"] = True
                    return result

                current_round_calls, deferred_calls = self._split_mcp_call_queue(planned_calls, max_calls_per_round)
                executed_any_call = False
                round_failures: List[Dict[str, Any]] = []
                for call in current_round_calls:
                    if self.app.ai.is_current_run_canceled():
                        result["canceled"] = True
                        return result
                    method = str(call.get("method", "")).strip()
                    params = call.get("params", {})
                    if not isinstance(params, dict):
                        params = {}
                    display_params, response, executed_remotely = self._execute_validated_mcp_call(
                        method,
                        params,
                        allowed_methods,
                        _prepare_mcp_request,
                        signals,
                        chat_idx,
                    )
                    if executed_remotely:
                        executed_any_call = True
                    append_tool_exchange(method, display_params if method in allowed_methods else params, response)
                    failure_summary = self._summarize_mcp_failure(
                        method,
                        display_params if method in allowed_methods else params,
                        response,
                    )
                    if failure_summary is not None:
                        round_failures.append(failure_summary)

                reflection_system_prompt = self._build_mcp_combined_system_prompt(self._mcp_reflection_system_prompt())
                reflection_prompt = "Reflect on sufficiency of the collected evidence and return JSON now."
                if plan_summary != "":
                    reflection_prompt += "\nInitial plan summary:\n" + plan_summary
                if len(deferred_calls) > 0:
                    reflection_prompt += (
                        "\nDeferred calls from the previous execution queue "
                        f"(not yet executed because the round limit is {max_calls_per_round}):\n"
                        + json.dumps(deferred_calls, ensure_ascii=False)
                    )
                if len(round_failures) > 0:
                    reflection_prompt += self._mcp_failure_feedback_block(round_failures)
                append_single_instruct_log(
                    "reflection",
                    "user",
                    build_phase_request_message(reflection_system_prompt, reflection_prompt).content,
                )
                reflection_messages = build_phase_messages(reflection_system_prompt, reflection_prompt)
                try:
                    reflection_data = self._invoke_json_llm_with_step_timeout(
                        reflection_messages,
                        schema_name='mcp_reflection_control',
                        response_schema=reflection_json_schema,
                        context='mcp_json_reflection',
                        step_name=_("Internal reflection"),
                        status_kind="reflection",
                        signals=signals,
                        chat_idx=chat_idx,
                        has_deferred_calls=bool(deferred_calls),
                    )
                except TimeoutError:
                    latest_reflection_summary = N_('Internal reflection timed out; proceeding with the collected evidence.')
                    self._emit_mcp_status_text(
                        signals,
                        chat_idx,
                        _(latest_reflection_summary),
                        status_kind="reflection",
                    )
                    planned_calls = []
                    stop_reason = "reflection_timeout"
                    break
                reflection_state = self._parse_mcp_reflection_response(
                    reflection_data,
                    allowed_methods,
                    max_queued_calls,
                    max_calls_per_round,
                )
                reflection_summary = reflection_state["reflection_summary"]
                if reflection_summary != "":
                    latest_reflection_summary = reflection_summary
                reflection_brief = reflection_state["answer_brief"]
                if reflection_brief != "":
                    final_hint = reflection_brief
                reflection_methodology_gate = reflection_state["methodology_gate"]
                methodology_gate = self._merge_methodology_gate(methodology_gate, reflection_methodology_gate)
                reflection_action = reflection_state["action"]
                continue_deferred_calls = reflection_state["continue_deferred_calls"]
                revised_calls = reflection_state["revised_calls"]
                proposed_next_calls = reflection_state["proposed_next_calls"]
                if continue_deferred_calls and len(deferred_calls) > 0:
                    revised_calls = self._merge_mcp_call_lists(revised_calls, deferred_calls, max_queued_calls)
                short_reflection_note = self._short_reflection_note(reflection_summary)
                if short_reflection_note != "":
                    self._emit_mcp_status_text(signals, chat_idx, short_reflection_note, status_kind="reflection")
                if self._is_methodology_gate_blocking(reflection_methodology_gate):
                    planned_calls = []
                    stop_reason = "methodology_" + reflection_methodology_gate["decision"]
                    break
                user_decision_required = reflection_state["user_decision_required"]
                decision_question = reflection_state["decision_question"]
                decision_context = reflection_state["decision_context"]
                if user_decision_required and decision_question == "":
                    decision_question = short_reflection_note
                if user_decision_required and decision_question != "":
                    planned_calls = revised_calls
                    pending_user_decision = {
                        "phase": "reflection",
                        "question": decision_question,
                        "context": decision_context,
                        "proposed_next_calls": proposed_next_calls,
                    }
                    result["direct_ai_message"] = decision_question
                    stop_reason = "awaiting_user_decision"
                    break
                if reflection_action == "final_answer":
                    planned_calls = revised_calls
                    stop_reason = "final_answer"
                    break

                if len(revised_calls) == 0:
                    if executed_any_call:
                        replanner_system_prompt = self._build_mcp_combined_system_prompt(
                            self._mcp_planner_system_prompt()
                        )
                        replanner_user_prompt = (
                            "The previous reflection said more evidence may be needed. "
                            "Propose a revised MCP plan now."
                        )
                        append_single_instruct_log(
                            "replanning",
                            "user",
                            build_phase_request_message(replanner_system_prompt, replanner_user_prompt).content,
                        )
                        replanner_messages = build_phase_messages(replanner_system_prompt, replanner_user_prompt)
                        try:
                            replan_data = self._invoke_json_llm_with_step_timeout(
                                replanner_messages,
                                schema_name='mcp_replanner_control',
                                response_schema=planner_json_schema,
                                context='mcp_json_replanner',
                                step_name=_("Internal replanning"),
                                status_kind="planning",
                                signals=signals,
                                chat_idx=chat_idx,
                            )
                        except TimeoutError:
                            latest_plan_summary = N_('Internal replanning timed out; proceeding with the current results.')
                            self._emit_mcp_status_text(
                                signals,
                                chat_idx,
                                _(latest_plan_summary),
                                status_kind="planning",
                            )
                            planned_calls = []
                            stop_reason = "replanner_timeout"
                            break
                        replan_state = self._parse_mcp_planner_response(
                            replan_data, allowed_methods, max_queued_calls, max_calls_per_round
                        )
                        replan_summary = replan_state["plan_summary"]
                        if replan_summary != "":
                            latest_plan_summary = replan_summary
                            self._emit_mcp_status_text(signals, chat_idx, replan_summary, status_kind="planning")
                        replan_methodology_gate = replan_state["methodology_gate"]
                        methodology_gate = self._merge_methodology_gate(methodology_gate, replan_methodology_gate)
                        if self._is_methodology_gate_blocking(replan_methodology_gate):
                            planned_calls = []
                            stop_reason = "methodology_" + replan_methodology_gate["decision"]
                            break
                        replan_question = replan_state["decision_question"]
                        if replan_state["action"] == "ask_user" and replan_question != "":
                            planned_calls = []
                            pending_user_decision = {
                                "phase": "planning",
                                "question": replan_question,
                                "context": replan_state["decision_context"],
                                "proposed_next_calls": replan_state["proposed_next_calls"],
                            }
                            result["direct_ai_message"] = replan_question
                            stop_reason = "awaiting_user_decision"
                            break
                        revised_calls = replan_state["planned_calls"]
                    if len(revised_calls) == 0:
                        stop_reason = "no_more_valid_calls"
                        break
                planned_calls = revised_calls
            else:
                if stop_reason == "":
                    stop_reason = "max_reflection_rounds_reached"

            if pending_user_decision is not None:
                agent_state_snapshot = {
                    "type": "mcp_agent_state",
                    "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                    "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                    "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                    "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                    "stop_reason": stop_reason,
                    "pending_calls": planned_calls if isinstance(planned_calls, list) else [],
                    "pending_user_decision": pending_user_decision,
                }
                agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
                if tool_messages_streamed:
                    progress_payload = {
                        "chat_idx": chat_idx,
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                    signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
                else:
                    tool_messages.append(
                        {
                            "msg_type": "agent_state",
                            "msg_author": "ai_agent",
                            "msg_content": agent_state_content,
                        }
                    )
                result["tool_messages"] = tool_messages
                result["stream_messages"] = []
                return result

            self._emit_mcp_status(signals, chat_idx, _('Preparing response...'))
            final_system_prompt, final_prompt = self._mcp_final_answer_phase_prompts(
                final_hint,
                stop_reason,
                methodology_gate,
            )

            agent_state_snapshot = {
                "type": "mcp_agent_state",
                "latest_plan_summary": self._normalize_progress_note(latest_plan_summary, max_length=600),
                "latest_reflection_summary": self._normalize_progress_note(latest_reflection_summary, max_length=600),
                "final_hint": self._normalize_progress_note(final_hint, max_length=600),
                "methodology_gate": self._snapshot_methodology_gate(methodology_gate),
                "stop_reason": stop_reason,
                "pending_calls": planned_calls if isinstance(planned_calls, list) else [],
                "pending_user_decision": None,
            }
            agent_state_content = json.dumps(agent_state_snapshot, ensure_ascii=False)
            if tool_messages_streamed:
                progress_payload = {
                    "chat_idx": chat_idx,
                    "msg_type": "agent_state",
                    "msg_author": "ai_agent",
                    "msg_content": agent_state_content,
                }
                signals.progress.emit(json.dumps(progress_payload, ensure_ascii=False))
            else:
                tool_messages.append(
                    {
                        "msg_type": "agent_state",
                        "msg_author": "ai_agent",
                        "msg_content": agent_state_content,
                    }
                )

            final_stream_messages = build_phase_messages(final_system_prompt, final_prompt)
            result["stream_messages"] = final_stream_messages
            result["tool_messages"] = tool_messages
        except Exception as err:
            result["error"] = _('Error during MCP-based AI agent chat: ') + self.app.ai._exception_summary(err)
        finally:
            if ai_change_set_id != "":
                self._discard_empty_ai_change_set(ai_change_set_id)
        return result

    def ai_mcp_message_callback(self, mcp_result):
        """Called when the MCP-based AI agent chat worker has finished."""

        if not isinstance(mcp_result, dict):
            self.process_message('info', _('Error: Invalid result from MCP AI agent chat worker.'), self.current_streaming_chat_idx)
            self._clear_chat_ai_profile_snapshot(self.current_streaming_chat_idx)
            self._update_undo_button_state()
            return

        chat_idx = int(mcp_result.get("chat_idx", self.current_streaming_chat_idx))
        if chat_idx < 0 or chat_idx >= len(self.chat_list):
            return

        if mcp_result.get("canceled", False):
            self._log_chat_canceled_env_update(chat_idx, partial_response=False)
            self.process_message('info', _('Chat has been canceled by the user.'), chat_idx)
            self._clear_chat_ai_profile_snapshot(chat_idx)
            self._update_undo_button_state()
            return

        err = str(mcp_result.get("error", "")).strip()
        if err != '':
            self.process_message('info', err, chat_idx)
            self._clear_chat_ai_profile_snapshot(chat_idx)
            self._update_undo_button_state()
            return

        tool_messages = mcp_result.get("tool_messages", None)
        if isinstance(tool_messages, list) and len(tool_messages) > 0:
            db_conn = sqlite3.connect(self.chat_history_path)
            try:
                for item in tool_messages:
                    if not isinstance(item, dict):
                        continue
                    msg_type = str(item.get("msg_type", "")).strip()
                    msg_content = str(item.get("msg_content", ""))
                    if msg_type in ("tool_call", "tool_result", "single_instruct", "agent_state", "env_update"):
                        self.process_message(
                            msg_type,
                            msg_content,
                            chat_idx,
                            db_conn=db_conn,
                            refresh_history=False,
                            commit_history=False,
                        )
                db_conn.commit()
                self._emit_project_table_changes(["chat_messages"])
                self.history_update_message_list(db_conn)
            finally:
                db_conn.close()
        self._update_undo_button_state()

        direct_ai_message = str(mcp_result.get("direct_ai_message", "")).strip()
        if direct_ai_message != "":
            self.process_message('ai', direct_ai_message, chat_idx)
            self._clear_chat_ai_profile_snapshot(chat_idx)
            self._update_undo_button_state()
            return

        direct_info_message = str(mcp_result.get("direct_info_message", "")).strip()
        if direct_info_message != "":
            self.process_message('info', direct_info_message, chat_idx)
            self._clear_chat_ai_profile_snapshot(chat_idx)
            self._update_undo_button_state()
            return

        stream_messages = mcp_result.get("stream_messages", None)
        if stream_messages is None or not isinstance(stream_messages, list) or len(stream_messages) == 0:
            self.process_message('info', _('Error: Invalid message stream from MCP AI agent chat worker.'), chat_idx)
            self._clear_chat_ai_profile_snapshot(chat_idx)
            self._update_undo_button_state()
            return

        self.current_streaming_chat_idx = chat_idx
        self._capture_chat_ai_profile_snapshot(chat_idx)
        self.current_streaming_run_id = self.app.ai.start_stream(
            stream_messages,
            result_callback=self.ai_message_callback,
            progress_callback=None,
            streaming_callback=self.ai_streaming_callback,
            error_callback=self.ai_error_callback,
            model_kind='large',
            scope_type='chat',
            scope_id=chat_idx,
        )
        self.update_chat_window()
        self._update_undo_button_state()

    def _ai_internal_timeout_confirmation_callback(self, request: Dict[str, Any]) -> None:
        """Show an internal-step timeout question on the GUI thread."""

        if not isinstance(request, dict):
            return
        answered = request.get("answered")
        try:
            question = str(request.get("question", "")).strip()
            if question == "":
                request["abort"] = True
                return
            operation_finished = request.get("operation_finished")
            if isinstance(operation_finished, threading.Event) and operation_finished.is_set():
                request["abort"] = False
                return
            msg_box = Message(self.app, _('AI timeout'), question, icon='warning')
            msg_box.setStandardButtons(
                QtWidgets.QMessageBox.StandardButton.Yes |
                QtWidgets.QMessageBox.StandardButton.No
            )
            msg_box.setDefaultButton(QtWidgets.QMessageBox.StandardButton.No)
            completion_timer = QtCore.QTimer(msg_box)
            completion_timer.setInterval(100)

            def close_completed_timeout_dialog() -> None:
                if isinstance(operation_finished, threading.Event) and operation_finished.is_set():
                    msg_box.reject()

            completion_timer.timeout.connect(close_completed_timeout_dialog)
            completion_timer.start()
            reply = msg_box.exec()
            completion_timer.stop()
            request["abort"] = reply == QtWidgets.QMessageBox.StandardButton.Yes
        finally:
            if isinstance(answered, threading.Event):
                answered.set()

    def ai_mcp_progress_callback(self, progress_msg):
        """Receive live MCP status updates from the worker thread."""
        try:
            payload = json.loads(str(progress_msg))
        except Exception:
            payload = None

        if isinstance(payload, dict):
            chat_idx = int(payload.get("chat_idx", self.current_chat_idx))
            msg_type = str(payload.get("msg_type", "")).strip()
            if msg_type in ("tool_call", "tool_result", "single_instruct", "agent_state", "env_update"):
                msg_content = str(payload.get("msg_content", ""))
                if msg_content != "":
                    self.process_message(
                        msg_type,
                        msg_content,
                        chat_idx,
                        refresh_history=False,
                        commit_history=True,
                    )
            status = str(payload.get("status", "")).strip()
            status_kind = str(payload.get("status_kind", "")).strip().lower()
        else:
            status = str(progress_msg).strip()
            chat_idx = self.current_chat_idx
            status_kind = ""
        if status == '':
            self._update_undo_button_state()
            return
        if status_kind != "":
            status = json.dumps({"kind": status_kind, "text": status}, ensure_ascii=False)
        self.process_message('agent_status', status, chat_idx)
        self._update_undo_button_state()
    
    def ai_streaming_callback(self, streamed_text: str) -> None:
        if streamed_text:
            self._schedule_stream_render()

    def ai_stream_process_reference(self, reference):
        '''Replace a reference to the empirical data with a clickable link'''
        return " {REFERENCE} "

    
    def ai_message_callback(self, ai_result):
        """Called if the AI has finished sending its response.
        The streamed resonse is now replaced with the final one.
        """
        chat_idx = self.current_streaming_chat_idx
        was_canceled = self._chat_scope_status(chat_idx) == 'canceled'
        self._cancel_pending_stream_render()
        if was_canceled:
            self._log_chat_canceled_env_update(chat_idx, partial_response=(ai_result != ''))
        try:
            self.app.ai.clear_streaming_output(self.current_streaming_run_id)
        except Exception:
            pass
        self.current_streaming_run_id = ''
        if ai_result != '':
            final_text = str(ai_result)
            if self._is_invalid_final_output(final_text):
                self.process_message('agent_status', json.dumps({
                    "kind": "repair",
                    "text": _('Repairing invalid final answer format...'),
                }, ensure_ascii=False), chat_idx)
                repaired_text = self._repair_invalid_final_output(final_text, chat_idx)
                if repaired_text != '' and not self._is_invalid_final_output(repaired_text):
                    final_text = repaired_text
                else:
                    self.process_message(
                        'info',
                        _('Error: The AI returned an internal control message instead of a final answer. Please try again.'),
                        chat_idx,
                    )
                    self._clear_chat_ai_profile_snapshot(chat_idx)
                    if was_canceled:
                        self.process_message('info', _('Chat has been canceled by the user. The partial response was kept.'), chat_idx)
                    return

            self.process_message('ai', final_text, chat_idx)
            self._clear_chat_ai_profile_snapshot(chat_idx)
            if was_canceled:
                self.process_message('info', _('Chat has been canceled by the user. The partial response was kept.'), chat_idx)
        else:
            self._clear_chat_ai_profile_snapshot(chat_idx)
            if was_canceled:
                self.process_message('info', _('Chat has been canceled by the user.'), chat_idx)
            else:
                self.process_message('info', _('Error: The AI returned an empty result. This may indicate that the AI model is not available at the moment. Try again later or choose a different model.'), chat_idx)
            
    def ai_error_callback(self, exception_type, value, tb_obj):
        """Display AI errors and their underlying causes in the chat."""
        self._cancel_pending_stream_render()
        run_id = str(getattr(self, 'current_streaming_run_id', '')).strip()
        partial_response = str(self.app.ai.get_streaming_output(run_id))
        try:
            self.app.ai.clear_streaming_output(run_id)
        except Exception:
            pass
        self.current_streaming_run_id = ''

        def _safe_to_text(obj: object) -> str:
            try:
                return str(obj)
            except Exception:
                try:
                    return repr(obj)
                except Exception:
                    return '<unprintable>'

        try:
            is_stream_interruption = False
            try:
                is_stream_interruption = self.app.ai._is_stream_interruption_exception(value)
            except Exception:
                class_name = exception_type.__name__.lower() if exception_type is not None else ''
                is_stream_interruption = any(
                    marker in class_name
                    for marker in ('timeout', 'timedout', 'connection', 'connect', 'network', 'transport')
                )

            if is_stream_interruption and partial_response != '':
                self.process_message('ai', partial_response, self.current_streaming_chat_idx)
                self.process_message(
                    'info',
                    _('The AI response was interrupted before it was complete. The partial response was kept.'),
                    self.current_streaming_chat_idx,
                )
            ai_model_name = self._normalize_ai_profile_author(
                chat_idx=self.current_streaming_chat_idx,
                fallback_to_current=True,
            )
            msg = _('Error communicating with ') + ai_model_name + '\n'
            if isinstance(value, BaseException):
                msg += html_to_text(self.app.ai._exception_summary(value))
            else:
                msg += exception_type.__name__ + ': ' + html_to_text(_safe_to_text(value))
            if hasattr(value, 'message'):
                msg += f' {_safe_to_text(getattr(value, "message", ""))}'
            if isinstance(value, BaseException):
                tb = ''.join(traceback.format_exception(exception_type, value, tb_obj))
            else:
                tb = '\n'.join(traceback.format_tb(tb_obj))
            if hasattr(value, 'body'):
                tb += f'\n{_safe_to_text(getattr(value, "body", ""))}\n'
            logger.error(_("Uncaught exception: ") + msg + '\n' + tb)
            if is_stream_interruption:
                if partial_response == '':
                    self.process_message(
                        'info',
                        _('The AI response was interrupted before it was complete.'),
                        self.current_streaming_chat_idx,
                    )
                self.process_message('info', msg, self.current_streaming_chat_idx)
                return
            # Error msg in chat and trigger message box show
            self.process_message('info', msg, self.current_streaming_chat_idx)
            qt_exception_hook._exception_caught.emit(msg, tb)
        except Exception as err:
            fallback = _('Error while handling AI error callback: ') + _safe_to_text(err)
            logger.error(fallback)
            self.process_message('info', fallback, self.current_streaming_chat_idx)
        finally:
            self._clear_chat_ai_profile_snapshot(self.current_streaming_chat_idx)
    
    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the chat workspace."""

        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self, source, event):
        editor = self.ui.plainTextEdit_question
        editor_viewport = editor.viewport()
        popup_menu = getattr(self, "_new_chat_popup_menu", None)

        output = self.ui.scrollArea_ai_output
        if source is output.viewport() and event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            # The transcript is centered inside the viewport, which excludes the scrollbar.
            viewport = source.geometry()
            margin = self.transcript.column_margin
            composer_layout = self.ui.chat_composer_layout
            gap = composer_layout.contentsMargins().top()
            left = viewport.x()
            right = output.width() - left - viewport.width()
            composer_layout.setContentsMargins(margin + left, gap, margin + right, 0)

        if source is self.ui.widget_chat and event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest):
            self._update_prompt_height_limit()

        if source is self.ui.widget_chat_composer and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            completion_popup = getattr(self, "_prompt_completion_popup", None)
            if completion_popup is not None and completion_popup.isVisible():
                self._position_prompt_completion_popup()

        if source is popup_menu and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                active_action = popup_menu.activeAction() if popup_menu is not None else None
                if active_action is None:
                    return True
                target = str(active_action.data() if active_action.data() is not None else '').strip()
                popup_menu.close()
                QtCore.QTimer.singleShot(0, lambda t=target: self._trigger_new_chat_menu_target(t))
                return True
            if event.key() == Qt.Key.Key_Escape and popup_menu is not None:
                popup_menu.close()
                return True

        if source in (editor, editor_viewport) and event.type() == QEvent.Type.ContextMenu:
            context_pos = event.pos()
            if source is editor:
                context_pos = editor_viewport.mapFrom(editor, context_pos)
            prompt = self._prompt_reference_record_at_position(context_pos)
            cursor = editor.cursorForPosition(context_pos)
            editor.setTextCursor(cursor)
            context_menu = editor.createStandardContextMenu()
            if prompt is not None:
                context_menu.addSeparator()
                open_prompt_action = QAction(_('Open prompt in library'), context_menu)
                open_prompt_action.triggered.connect(
                    lambda checked=False, p=prompt: self._open_prompt_record_in_library(p)
                )
                context_menu.addAction(open_prompt_action)
            context_menu.exec(event.globalPos())
            return True

        if source in (editor, editor_viewport) and event.type() == QEvent.Type.MouseButtonPress:
            if self._prompt_completion_popup.isVisible() or self._prompt_inline_completion is not None:
                click_pos = None
                try:
                    click_pos = event.position().toPoint()
                except Exception:
                    click_pos = None
                if click_pos is not None and source is editor:
                    click_pos = editor_viewport.mapFrom(editor, click_pos)
                self._suspend_prompt_completion_temporarily()
                self._dismiss_prompt_completion(accept=False)
                if click_pos is not None:
                    cursor = editor.cursorForPosition(click_pos)
                    editor.setTextCursor(cursor)
                    editor.setFocus(Qt.FocusReason.MouseFocusReason)
                    return True
            return super().eventFilter(source, event)

        if source in (editor, editor_viewport) and event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                click_pos = None
                try:
                    click_pos = event.position().toPoint()
                except Exception:
                    click_pos = None
                if click_pos is not None and source is editor:
                    click_pos = editor_viewport.mapFrom(editor, click_pos)
                if click_pos is not None:
                    prompt = self._prompt_reference_record_at_position(click_pos)
                    if prompt is not None:
                        self._open_prompt_record_in_library(prompt)
                        return True
            return super().eventFilter(source, event)

        if source is editor_viewport and event.type() == QEvent.Type.ToolTip:
            prompt = self._prompt_reference_record_at_position(event.pos())
            if prompt is not None:
                QtWidgets.QToolTip.showText(event.globalPos(), self._prompt_reference_tooltip(prompt), editor)
                return True
            QtWidgets.QToolTip.hideText()
            return True

        if event.type() == QEvent.Type.KeyPress and source is self.ui.plainTextEdit_question:
            if event.key() in (
                Qt.Key.Key_Backspace,
                Qt.Key.Key_Delete,
                Qt.Key.Key_Left,
                Qt.Key.Key_Right,
                Qt.Key.Key_Home,
                Qt.Key.Key_End,
            ):
                if self._prompt_completion_popup.isVisible() or self._prompt_inline_completion is not None:
                    self._suspend_prompt_completion_temporarily()
                    self._dismiss_prompt_completion(accept=False)
                return super().eventFilter(source, event)

            if self._prompt_completion_popup.isVisible():
                if event.key() == Qt.Key.Key_Down:
                    if self._move_prompt_completion_selection(1):
                        return True
                elif event.key() == Qt.Key.Key_Up:
                    if self._move_prompt_completion_selection(-1):
                        return True
                elif event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    if not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                        if self._accept_prompt_completion():
                            return True
                elif event.key() == Qt.Key.Key_Escape:
                    self._dismiss_prompt_completion(accept=False)
                    return True

            # Shift + Return/Enter creates a new line. Just pressing Return/Enter sends the question to the AI:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    self.send_user_question()
                    return True  # Event handled
        # For all other cases, return super's eventFilter result
        return super().eventFilter(source, event)

    def _ai_link_tooltip_colors(self) -> Tuple[QtGui.QColor, QtGui.QColor, QtGui.QColor]:
        """Return readable colors matching the current Qt tooltip style where possible."""

        application = QtWidgets.QApplication.instance()
        if application is not None:
            stylesheet = application.styleSheet()
            tooltip_rules = re.findall(r"QToolTip\s*\{([^}]*)\}", stylesheet, flags=re.IGNORECASE | re.DOTALL)
            if tooltip_rules:
                properties = {}
                for declaration in tooltip_rules[-1].split(";"):
                    if ":" not in declaration:
                        continue
                    name, value = declaration.split(":", 1)
                    properties[name.strip().lower()] = value.strip()

                def color_from_value(value: str) -> Optional[QtGui.QColor]:
                    tokens = re.findall(r"#[0-9a-fA-F]{3,8}|rgba?\([^)]+\)|[A-Za-z]+", value)
                    for token in reversed(tokens):
                        color = QtGui.QColor(token)
                        if color.isValid():
                            return color
                    return None

                background = color_from_value(properties.get("background-color", properties.get("background", "")))
                foreground = color_from_value(properties.get("color", ""))
                border = color_from_value(properties.get("border-color", properties.get("border", "")))
                if background is not None and foreground is not None:
                    if border is None:
                        border = background.darker(135) if background.lightness() >= 128 else background.lighter(135)
                    return background, foreground, border

        tooltip_palette = QtWidgets.QToolTip.palette()
        base_role = getattr(QtGui.QPalette.ColorRole, "ToolTipBase", QtGui.QPalette.ColorRole.Base)
        text_role = getattr(QtGui.QPalette.ColorRole, "ToolTipText", QtGui.QPalette.ColorRole.Text)
        background = tooltip_palette.color(base_role)
        foreground = tooltip_palette.color(text_role)
        if not background.isValid():
            background = QtGui.QColor("#d9d9d9")
        if not foreground.isValid():
            foreground = QtGui.QColor("#000000")

        border = background.darker(135) if background.lightness() >= 128 else background.lighter(135)
        return background, foreground, border

    def _ai_link_tooltip_position(self, tooltip_size: QtCore.QSize) -> QtCore.QPoint:
        """Position the AI link tooltip near the cursor while keeping it on screen."""

        cursor_pos = QCursor.pos()
        screen = QtGui.QGuiApplication.screenAt(cursor_pos)
        if screen is None:
            screen = QtGui.QGuiApplication.primaryScreen()
        if screen is None:
            return cursor_pos + QtCore.QPoint(12, 18)

        margin = 8
        available = screen.availableGeometry()
        preferred = cursor_pos + QtCore.QPoint(12, 18)
        if preferred.y() + tooltip_size.height() + margin > available.y() + available.height():
            preferred.setY(cursor_pos.y() - tooltip_size.height() - 18)

        min_x = available.x() + margin
        min_y = available.y() + margin
        max_x = available.x() + available.width() - tooltip_size.width() - margin
        max_y = available.y() + available.height() - tooltip_size.height() - margin
        return QtCore.QPoint(
            min(max(preferred.x(), min_x), max(min_x, max_x)),
            min(max(preferred.y(), min_y), max(min_y, max_y)),
        )

    def _show_ai_link_tooltip(self, text: str) -> None:
        """Show a styled tooltip for links in the AI chat output."""

        if self._ai_link_tooltip is None:
            tooltip = QtWidgets.QFrame(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
            tooltip.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            layout = QtWidgets.QVBoxLayout(tooltip)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            label = QtWidgets.QLabel(tooltip)
            label.setObjectName("ai_link_tooltip_label")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
            self._ai_link_tooltip = tooltip

        label = self._ai_link_tooltip.findChild(QtWidgets.QLabel, "ai_link_tooltip_label")
        if label is None:
            return
        doc_font_size = self.app.settings["docfontsize"]
        tooltip_font_family = self.app.settings["font"].replace("\\", "\\\\").replace('"', '\\"')
        label.setFont(QtGui.QFont(self.app.settings["font"], doc_font_size))
        background, foreground, border = self._ai_link_tooltip_colors()
        self._ai_link_tooltip.setStyleSheet(
            "QFrame {"
            f"background-color: {background.name()};"
            f"border: 1px solid {border.name()};"
            "}"
            "QLabel {"
            f"background-color: {background.name()};"
            f"color: {foreground.name()};"
            f'font-family: "{tooltip_font_family}";'
            f"font-size: {doc_font_size}pt;"
            "border: none;"
            "padding: 6px;"
            "}"
        )
        screen = QtGui.QGuiApplication.screenAt(QCursor.pos()) or QtGui.QGuiApplication.primaryScreen()
        if screen is not None:
            label.setMaximumWidth(max(240, min(560, screen.availableGeometry().width() - 32)))
        else:
            label.setMaximumWidth(560)
        label.setText(str(text if text is not None else ""))
        self._ai_link_tooltip.adjustSize()
        tooltip_pos = self._ai_link_tooltip_position(self._ai_link_tooltip.size())
        self._ai_link_tooltip.move(tooltip_pos)
        self._ai_link_tooltip.show()

    def _hide_ai_link_tooltip(self) -> None:
        """Hide the styled AI link tooltip."""

        if self._ai_link_tooltip is not None:
            self._ai_link_tooltip.hide()
    
    def on_linkHovered(self, link: str):

        if link:
            # Show tooltip when hovering over a link
            if link.startswith('promptref:'):
                prompt_name, prompt_scope = self._decode_prompt_reference_href(link)
                self._refresh_prompt_completion_records()
                if prompt_scope != "":
                    prompt = self.agent_prompts_catalog.find_prompt_variant(
                        prompt_name,
                        prompt_scope,
                        include_internal=True,
                    )
                else:
                    prompt = self._resolve_prompt_reference_name(prompt_name)
                if prompt is not None:
                    self._show_ai_link_tooltip(self._prompt_reference_tooltip(prompt))
            elif link.startswith('coding:'):
                try:
                    coding_id = link[len('coding:'):]
                    cursor = self.app.conn.cursor()
                    sql = (f'SELECT code_text.ctid, source.name, code_text.seltext '
                            f'FROM code_text JOIN source ON code_text.fid = source.id '
                            f'WHERE code_text.ctid = {coding_id}')
                    cursor.execute(sql)
                    coding = cursor.fetchone()
                except Exception as e:
                    logger.debug(f'Link: "{link}" - Error: {e}')
                    coding = None                
                if coding is not None:
                    tooltip_txt = f'{coding[1]}:\n'  # file name
                    tooltip_txt += f'"{coding[2]}"'  # seltext
                else:
                    tooltip_txt = _('Invalid source reference.')
                self._show_ai_link_tooltip(tooltip_txt)
            elif link.startswith('chunk:'):
                try:
                    chunk_id = link[len('chunk:'):]
                    chunk_id_elem = chunk_id.split('_')
                    if len(chunk_id_elem) == 3:  # legacy format
                        source_id, start, length = chunk_id_elem
                        line_start = 0
                        line_end = 0
                    else:
                        source_id, start, length, line_start, line_end = chunk_id_elem
                    cursor = self.app.conn.cursor()
                    sql = f'SELECT name, fulltext FROM source WHERE id = {source_id}'
                    cursor.execute(sql)
                    source = cursor.fetchone()
                    tooltip_txt = f'{source[0]}: {line_start} - {line_end}\n'  # File name
                    tooltip_txt += f'"{source[1][int(start):int(start) + int(length)]}"'  # Chunk extracted from fulltext                    
                except Exception as e:
                    logger.debug(f'Link: "{link}" - Error: {e}')
                    source = None  # TODO source not used
                    tooltip_txt = _('Invalid source reference.')
                self._show_ai_link_tooltip(tooltip_txt)
            elif link.startswith('quote:'):
                # tooltip_txt = _('Open source document')
                tooltip_txt = ''
                try:
                    quote_id = link[len('quote:'):]
                    source_id, start, length = quote_id.split('_')
                    tooltip_txt = f'"{self.app.get_text_fulltext(int(source_id), int(start), int(length))}"'
                except Exception as e:
                    print(e)
                    tooltip_txt = ''
                if tooltip_txt == '':
                    tooltip_txt = _('Error retrieving source text')
                self._show_ai_link_tooltip(tooltip_txt)
            elif link.startswith('action:topic_chat_analyze_more'):
                tooltip_txt = _('This expands the data basis for the analysis. However, '
                                'be careful not to overdo it, as this can also dilute '
                                'the focus of the analysis.')
                self._show_ai_link_tooltip(tooltip_txt)
        else:
            QtWidgets.QToolTip.hideText()
            self._hide_ai_link_tooltip()

    def _open_text_reference(self, doc_id: int, start: int, end: int):
        """Show AI chat in sidebar mode and open the selected text span."""

        if not getattr(self.main_window, 'ai_chat_sidebar_mode', False):
            self.main_window.set_ai_chat_sidebar_mode(
                True,
                target_tab=self.main_window.ui.tab_coding
            )
        self.main_window.text_coding(
            task='documents',
            doc_id=int(doc_id),
            doc_sel_start=int(start),
            doc_sel_end=int(end)
        )

    def _dispatch_qualcoder_link(self, link: str) -> bool:
        """Validate AI-generated qualcoder:// links, normalize help page links and
        delegate the final URL to the main-window handler."""

        url = QtCore.QUrl(link)
        if not url.isValid() or url.scheme().casefold() != 'qualcoder':
            return False

        if url.host().casefold() == 'help':
            path_segments = [segment for segment in url.path().split('/') if segment]
            if path_segments[:1] == ['pages'] or path_segments[:1] == ['search']:
                msg = _('Invalid help reference.')
                Message(self.app, _('AI Agent'), msg, icon='warning').exec()
                return True
            if path_segments[:1] == ['page']:
                if len(path_segments) != 2:
                    msg = _('Invalid help reference.')
                    Message(self.app, _('AI Agent'), msg, icon='critical').exec()
                    return True
                slug = unquote(path_segments[1]).strip().strip('/')
                if slug == '':
                    msg = _('Invalid help reference.')
                    Message(self.app, _('AI Agent'), msg, icon='critical').exec()
                    return True
                url = QtCore.QUrl(f"qualcoder://help/{quote(slug, safe='-._~')}")

        self.main_window.handle_placeholder_link(url)
        return True
            
    def on_linkActivated(self, link: str):

        if link:
            # Open doc in coding window 
            if link.startswith('coding:'):
                try:
                    coding_id = link[len('coding:'):]
                    cursor = self.app.conn.cursor()
                    sql = (f'SELECT fid, pos0, pos1 '
                            f'FROM code_text '
                            f'WHERE code_text.ctid = {coding_id}')
                    cursor.execute(sql)
                    coding = cursor.fetchone()
                except Exception as e:
                    logger.debug(f'Link: "{link}" - Error: {e}')
                    coding = None
                if coding is not None:
                    self._open_text_reference(int(coding[0]), int(coding[1]), int(coding[2]))
                else:
                    msg = _('Invalid source reference.')
                    Message(self.app, _('AI Agent'), msg, icon='critical').exec()
            elif link.startswith('chunk:'):
                try:
                    chunk_id = link[len('chunk:'):]
                    chunk_id_elem = chunk_id.split('_')
                    if len(chunk_id_elem) == 3:  # legacy format
                        source_id, start, length = chunk_id_elem
                        line_start = 0
                        line_end = 0
                    else:
                        source_id, start, length, line_start, line_end = chunk_id_elem
                    end = int(start) + int(length)
                    self._open_text_reference(int(source_id), int(start), end)
                except Exception as e:
                    logger.debug(f'Link: "{link}" - Error: {e}')
                    source_id = None  # TODO source_id not used
                    msg = _('Invalid source reference.')
                    Message(self.app, _('AI Agent'), msg, icon='critical').exec()  
            elif link.startswith('quote:'):
                    quote_id = link[len('quote:'):]
                    source_id, start, length = quote_id.split('_')
                    end = int(start) + int(length)
                    self._open_text_reference(int(source_id), int(start), end)
            elif self._dispatch_ai_agent_tab_link(link):
                return
            elif self._dispatch_qualcoder_link(link):
                return
            elif link.startswith('action:topic_chat_analyze_more'):
                self.topic_chat_analyze_more()
            elif link.startswith('promptref:'):
                prompt_name, prompt_scope = self._decode_prompt_reference_href(link)
                if prompt_scope != '':
                    prompt_record = self.agent_prompts_catalog.find_prompt_variant(
                        prompt_name,
                        prompt_scope,
                        include_internal=True,
                    )
                else:
                    prompt_record = self._resolve_prompt_reference_name(prompt_name)
                    if prompt_record is None:
                        prompt_record = self.agent_prompts_catalog.get_prompt(prompt_name, include_internal=True)
                if prompt_record is None:
                    msg = _('The selected prompt could not be found in the prompt library.')
                    Message(self.app, _('AI Prompt Library'), msg, icon='warning').exec()
                    return
                self._open_prompt_record_in_library(prompt_record)
                return
