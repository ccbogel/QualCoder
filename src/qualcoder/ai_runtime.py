# -*- coding: utf-8 -*-

"""
Background loading support for the optional AI runtime.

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

import logging
import traceback
from typing import Any

from PyQt6 import QtCore

from .helpers import Message

logger = logging.getLogger(__name__)

AI_UNLOADED = "unloaded"
AI_DISABLED = "disabled"
AI_LOADING = "loading"
AI_INITIALIZING = "initializing"
AI_READY = "ready"
AI_FAILED = "failed"

VECTORSTORE_DISABLED = "disabled"
VECTORSTORE_UNLOADED = "unloaded"
VECTORSTORE_LOADING = "loading"
VECTORSTORE_INDEXING = "indexing"
VECTORSTORE_READY = "ready"
VECTORSTORE_FAILED = "failed"


def vectorstore_required(app: Any) -> bool:
    """Return whether AI or External MCP currently requires the vectorstore."""

    settings = getattr(app, "settings", {})
    return (
        str(settings.get("ai_enable", "False")).lower() == "true"
        or str(settings.get("mcp_external_enabled", "False")).lower() == "true"
    )


class AiImportThread(QtCore.QThread):
    """Import expensive AI modules without blocking the GUI event loop."""

    loaded = QtCore.pyqtSignal()
    failed = QtCore.pyqtSignal(str)

    def run(self) -> None:
        """Load expensive AI dependencies in this worker thread."""

        try:
            from . import ai_llm

            ai_llm.load_ai_runtime_dependencies()
        except Exception:
            error_text = traceback.format_exc()
            logger.exception("Could not load the AI runtime")
            self.failed.emit(error_text)
            return
        self.loaded.emit()


class VectorstoreImportThread(QtCore.QThread):
    """Import vectorstore dependencies without loading the LLM runtime."""

    loaded = QtCore.pyqtSignal()
    failed = QtCore.pyqtSignal(str)

    def run(self) -> None:
        """Import the vectorstore module in this worker thread."""

        try:
            from . import ai_vectorstore  # noqa: F401
        except Exception:
            error_text = traceback.format_exc()
            logger.exception("Could not load the vectorstore runtime")
            self.failed.emit(error_text)
            return
        self.loaded.emit()


def ai_runtime_ready(app: Any) -> bool:
    """Return whether the application's AI runtime can be used."""

    return getattr(app, "ai_runtime_state", AI_UNLOADED) == AI_READY


def runtime_status_bar_text(app: Any, mcp_active: bool = False) -> str:
    """Describe the AI state and an optional running external MCP listener.

    Args:
        app: Current QualCoder application state.
        mcp_active: Whether the external MCP listener is accepting requests.
    """

    ai_status = app.get_ai_status()
    if ai_status in (AI_UNLOADED, AI_LOADING, AI_INITIALIZING, "starting"):
        status_text = _("AI: Starting up...")
    elif ai_status == AI_DISABLED:
        status_text = _("AI: Disabled")
    elif ai_status == AI_FAILED:
        status_text = _("AI: Components could not be loaded.")
    elif ai_status == "reading data":
        vectorstore = getattr(getattr(app, "ai", None), "sources_vectorstore", None)
        reading_doc = getattr(vectorstore, "reading_doc", "")
        status_text = _("AI: Reading data")
        if reading_doc:
            status_text += f" ({reading_doc})"
    elif ai_status == "ready":
        status_text = _("AI: Ready")
    elif ai_status == "busy":
        status_text = _("AI: Busy")
    elif ai_status == "no data":
        status_text = _("AI: No data")
    elif ai_status == "closed":
        status_text = _("AI: Closed")
    elif ai_status == "closing":
        status_text = _("AI: Closing")
    else:
        status_text = _("AI: ") + str(ai_status)

    if mcp_active:
        status_text += " | " + _("MCP active")
    return status_text


def show_ai_not_ready(app: Any, title: str = "AI") -> None:
    """Explain why the AI cannot handle the requested action yet."""

    get_ai_status = getattr(app, "get_ai_status", None)
    status = (
        get_ai_status()
        if callable(get_ai_status)
        else getattr(app, "ai_runtime_state", AI_UNLOADED)
    )
    if getattr(app, "project_path", None) == "":
        text = _("No project is open. Open or create a project in QualCoder, then try again.")
    elif status == AI_FAILED:
        text = _("The AI components could not be loaded. Please restart QualCoder or check the log for details.")
    elif status == AI_DISABLED:
        text = _("The AI is disabled. Enable it in the AI Setup Wizard or AI Settings.")
    elif status == "busy":
        text = _("The AI is busy. Please wait a moment and retry.")
    elif status == "no data":
        text = _("The project search index is not available yet. Please retry in a moment.")
    elif status == "reading data":
        text = _("The AI is still preparing the project data. Please retry in a moment.")
    else:
        text = _("The AI components are still loading in the background. Please retry in a moment.")
    Message(app, title, text, "Information").exec()


def show_ai_runtime_not_ready(app: Any, title: str = "AI") -> None:
    """Compatibility wrapper for callers that manage runtime loading."""

    show_ai_not_ready(app, title)


def ensure_ai_loaded(app: Any, title: str = "AI") -> bool:
    """Return whether AI-dependent UI may be used, otherwise explain why."""

    status = app.get_ai_status()
    if status not in (AI_UNLOADED, AI_LOADING, AI_INITIALIZING, AI_FAILED, AI_DISABLED):
        return True
    show_ai_not_ready(app, title)
    return False


def ensure_ai_ready(app: Any, title: str = "AI") -> bool:
    """Return whether the AI can accept a request, otherwise explain why."""

    if getattr(app, "project_path", None) == "":
        show_ai_not_ready(app, title)
        return False
    if app.get_ai_status() == AI_READY:
        return True
    show_ai_not_ready(app, title)
    return False
