"""Lightweight Qt helpers shared by AI views."""

from typing import Any

from PyQt6 import QtCore, QtGui
import qtawesome as qta


class AIChatSignalEmitter(QtCore.QObject):
    """Relay events from AI views to the chat."""

    newTextChatSignal = QtCore.pyqtSignal(int, str, str, int, object)
    promptLibraryChanged = QtCore.pyqtSignal()


# Construct the QObject on the GUI thread during normal application imports.
ai_chat_signal_emitter = AIChatSignalEmitter()


def _chat_type_icon(app: Any, name: str, highlighted: bool) -> QtGui.QIcon:
    """Render a chat icon in the theme accent or the default icon colour."""
    if highlighted:
        return qta.icon(name, color=app.highlight_color())
    return qta.icon(name)


def code_analysis_icon(app: Any, *, highlighted: bool = True) -> QtGui.QIcon:
    return _chat_type_icon(app, 'mdi6.tag-text-outline', highlighted)


def topic_exploration_icon(app: Any, *, highlighted: bool = True) -> QtGui.QIcon:
    return _chat_type_icon(app, 'mdi6.star-outline', highlighted)


def search_icon(app: Any) -> QtGui.QIcon:
    return qta.icon('mdi6.magnify', color=app.highlight_color())


def text_analysis_icon(app: Any, *, highlighted: bool = True) -> QtGui.QIcon:
    return _chat_type_icon(app, 'mdi6.text-box-outline', highlighted)


def general_chat_icon(app: Any, *, highlighted: bool = True) -> QtGui.QIcon:
    return _chat_type_icon(app, 'mdi6.chat-question-outline', highlighted)


def prompt_scope_icon(app: Any) -> QtGui.QIcon:
    return qta.icon('mdi6.folder-open-outline', color=app.highlight_color())


def prompt_icon(app: Any) -> QtGui.QIcon:
    return qta.icon('mdi6.script-text-outline', color=app.highlight_color())
