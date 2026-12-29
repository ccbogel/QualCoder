#!/usr/bin/python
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

Author: Colin Curtain C, Kai Dröge, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder-org.github.io
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

import base64
import datetime
import gettext
import html
import logging
from logging.handlers import RotatingFileHandler
import multiprocessing
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import sys
import traceback
from typing import Any, Optional
import webbrowser

if __name__ == "__main__":
    # Handle frozen child processes and stdio before importing the GUI.
    multiprocessing.freeze_support()
    if "--mcp-stdio" in sys.argv[1:]:
        from qualcoder.mcp_stdio import main as mcp_stdio_main
        sys.exit(mcp_stdio_main([arg for arg in sys.argv[1:] if arg != "--mcp-stdio"]))

# Hugging Face tokenizers otherwise creates a native Rayon thread pool which can
# outlive the Qt window in frozen macOS builds and crash during QApplication teardown.
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from PyQt6 import QtCore, QtGui, QtWidgets
import qtawesome as qta
from qualcoder.app import App
from qualcoder.ai_runtime import (
    AI_DISABLED,
    AI_FAILED,
    AI_INITIALIZING,
    AI_LOADING,
    AI_READY,
    AiImportThread,
    VECTORSTORE_DISABLED,
    VECTORSTORE_FAILED,
    VECTORSTORE_LOADING,
    VECTORSTORE_UNLOADED,
    VectorstoreImportThread,
    ai_runtime_ready,
    ensure_ai_loaded,
    ensure_ai_ready,
    show_ai_runtime_not_ready,
    vectorstore_required,
)
from qualcoder.error_dlg import qt_exception_hook
from qualcoder.external_mcp import ExternalMcpController
from qualcoder.attributes import DialogManageAttributes
from qualcoder.cases import DialogCases
from qualcoder.code_av import DialogCodeAV
from qualcoder.code_color_scheme import DialogCodeColorScheme
from qualcoder.code_organiser import CodeOrganiser
from qualcoder.code_text import DialogCodeText
from qualcoder.code_pdf import DialogCodePdf
from qualcoder.codebook import Codebook, ImportPlainTextCodes
from qualcoder.coder_names import DialogCoderNames
from qualcoder.context_help import ContextHelp
from qualcoder.GUI.base64_droidsansmono_helper import DroidSansMono
from qualcoder.GUI.base64_notosans_helper import NotoSans
from qualcoder.GUI.ui_main import Ui_MainWindow
from qualcoder.helpers import ComboWheelGuard, ElidedLabel, get_default_user_directory, Message
from qualcoder.import_survey import DialogImportSurvey
from qualcoder.information import DialogInformation, menu_shortcuts_display, coding_shortcuts_display
from qualcoder.information import project_tab_info, manage_tab_info, coding_tab_info, reports_tab_info, render_tab_info_markdown
from qualcoder.journals import DialogJournals, JID_COLUMN
from qualcoder.main_tab_rail import MainTabRail
from qualcoder.recent_projects_delegate import RecentProjectDelegate, DATE_ROLE, PATH_ROLE
from qualcoder.manage_files import DialogManageFiles
from qualcoder.manage_links import DialogManageLinks
from qualcoder.manage_memos import DialogManageMemos, MEMO_OWNER_TABLES, delete_orphan_memo_links
from qualcoder.manage_references import DialogReferenceManager
from qualcoder.manage_segment_links import DialogManageSegmentLinks
from qualcoder.memo import DialogMemo, mark_links_to_deleted_segments
from qualcoder.refi import RefiExport, RefiImport
from qualcoder.reports import DialogReportCoderComparisons, DialogReportCodeFrequencies
from qualcoder.report_code_summary import DialogReportCodeSummary
from qualcoder.report_compare_coder_file import DialogCompareCoderByFile
from qualcoder.report_comparison_table import DialogReportComparisonTable
from qualcoder.report_codes import DialogReportCodes
from qualcoder.report_codes_by_segments import DialogCodesBySegments
from qualcoder.report_cooccurrence import DialogReportCooccurrence
from qualcoder.report_file_summary import DialogReportFileSummary
from qualcoder.report_exact_matches import DialogReportExactTextMatches
from qualcoder.report_relations import DialogReportRelations
from qualcoder.report_sql import DialogSQL
from qualcoder.dialog_text_stats import DialogTextStats
from qualcoder.rqda import RqdaImport
from qualcoder.select_linked_coded import cancel_link_started_on_deleted_segment, delete_orphan_segment_links
from qualcoder.settings import DialogSettings
from qualcoder.special_functions import DialogSpecialFunctions
from qualcoder.text_positions import (apply_legacy_position_changes, coded_text_not_at_its_range,
                                      emojis_counted_without_library_note, legacy_position_changes,
                                      legacy_position_changes_report, report_journal_name,
                                      save_backup_before_position_changes, uses_legacy_positions)
from qualcoder.taguette_import import TaguetteImport
from qualcoder.sonal_import import SonalImport
from qualcoder.view_charts import ViewCharts
from qualcoder.view_graph import ViewGraph
from qualcoder.view_image import DialogCodeImage

# Check if VLC installed, for warning message for code_av
vlc = None
try:
    import vlc
except Exception as e:  # python-vlc missing: Qt backend takes over, no console noise
    logging.getLogger(__name__).debug(f"python-vlc unavailable: {e}")

qc_config_folder = Path('~').expanduser() / '.qualcoder'

if not qc_config_folder.exists():
    try:
        qc_config_folder.mkdir(exist_ok=True)
    except Exception as e:
        print(f"Cannot create .qualcoder folder.\n{e}")
        raise
logfile = qc_config_folder / 'QualCoder.log'
log_maxBytes = 500000  # 500 KB: max length of the logfile before old entries are discarded
# Hack for Windows 10 PermissionError that stops the rotating file handler, will produce massive files.
try:
    log_file = open(logfile, "r")
    data = log_file.read()
    log_file.close()
    if len(data) > log_maxBytes:
        logfile.unlink()
        log_file = open(logfile, "w")
        log_file.write(data[len(data) - (log_maxBytes // 2):])  # frees up half of log_maxBytes
        log_file.close()
except Exception as e:
    print(e)
logging.basicConfig(format='%(asctime)s %(levelname)s %(name)s.%(funcName)s %(message)s',
                    datefmt='%Y/%m/%d %H:%M:%S', filename=logfile)
logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)
# The rotating file handler does not work on Windows
handler = RotatingFileHandler(logfile, maxBytes=log_maxBytes, backupCount=2)
logger.addHandler(handler)

BUILTIN_LANGUAGE_LABELS = [
    ("de", "Deutsch"),
    ("en", "English"),
    ("es", "Español"),
    ("fr", "Français")
]


class ProjectOpenError(Exception):
    """Describe why a selected folder cannot be opened as a QualCoder project."""

    def __init__(self, reason: str, project_path: str, details: str = "") -> None:
        super().__init__(details)
        self.reason = reason
        self.project_path = project_path
        self.details = details


class MainWindow(QtWidgets.QMainWindow):
    """ Main GUI window.
    Project data is stored in a directory with .qda suffix
    core data is stored in data.qda sqlite file.
    Journal and coding dialogs can be shown non-modally - multiple dialogs open.
    There is a risk of a clash if two coding windows are open with the same file text or
    two journals open with the same journal entry.

    Note: App.settings does not contain projectName, conn or path (to database)
    app.project_name and app.project_path contain these.
    """

    @staticmethod
    def _find_ai_model_index_by_name(ai_models: list, model_name: str) -> int:
        """Return the index of a named AI profile, or -1 if it is not present."""

        target_name = str(model_name).strip()
        for idx, model in enumerate(ai_models):
            if str(model.get('name', '')).strip() == target_name:
                return idx
        return -1

    @staticmethod
    def _open_project_connection(project_path: str) -> tuple[str, sqlite3.Connection]:
        """Normalize and validate a project path, then open its database.

        Args:
            project_path: Selected project directory.

        Returns:
            The normalized project path and an open database connection.

        Raises:
            ProjectOpenError: The folder or database is not a QualCoder project.
        """

        # QFileDialog normally returns forward slashes on every platform and much
        # of QualCoder relies on that internal convention. Path also removes a
        # trailing separator without converting Windows paths to backslashes.
        normalized_path = Path(project_path).as_posix()
        project_directory = Path(normalized_path)
        if project_directory.suffix.lower() != ".qda":
            raise ProjectOpenError("wrong_suffix", normalized_path)
        if not project_directory.is_dir():
            raise ProjectOpenError("folder_unavailable", normalized_path)

        database_path = project_directory / "data.qda"
        if not database_path.is_file():
            raise ProjectOpenError("missing_database", normalized_path)

        try:
            connection = sqlite3.connect(database_path)
        except (OSError, sqlite3.Error) as err:
            raise ProjectOpenError("database_unavailable", normalized_path, str(err)) from err

        try:
            result = connection.execute(
                "select databaseversion, date, memo, about from project"
            ).fetchone()
            if result is None or not isinstance(result[3], str) or "QualCoder" not in result[3]:
                raise ProjectOpenError("invalid_database", normalized_path)
        except ProjectOpenError:
            connection.close()
            raise
        except (IndexError, sqlite3.Error) as err:
            connection.close()
            raise ProjectOpenError("invalid_database", normalized_path, str(err)) from err

        try:
            # Acquire and release a write transaction without changing the database.
            # This catches read-only, locked, or incompletely downloaded cloud files
            # before the active project is closed.
            connection.execute("begin immediate")
            connection.rollback()
        except sqlite3.Error as err:
            connection.close()
            raise ProjectOpenError("database_unavailable", normalized_path, str(err)) from err

        return normalized_path, connection

    def _show_pending_ai_model_upgrade_offer(self) -> None:
        """Show one deferred AI-profile upgrade offer after the main window is visible."""

        if self.app.settings.get('ai_enable', 'False') != 'True':
            return

        offer = getattr(self.app, 'pending_ai_model_upgrade_offer', None)
        if not isinstance(offer, dict) or len(offer) == 0:
            return

        current_model_name = str(offer.get('current_model_name', '')).strip()
        suggested_model_name = str(offer.get('suggested_model_name', '')).strip()
        current_index = self._find_ai_model_index_by_name(self.app.ai_models, current_model_name)
        suggested_index = self._find_ai_model_index_by_name(self.app.ai_models, suggested_model_name)
        try:
            selected_index = int(self.app.settings.get('ai_model_index', -1))
        except (TypeError, ValueError):
            selected_index = -1
        if current_index < 0 or suggested_index < 0 or current_index == suggested_index or \
                selected_index != current_index:
            self.app.pending_ai_model_upgrade_offer = None
            self.app.settings['ai_model_upgrade_offer_pending'] = ''
            self.app.write_config_ini(self.app.settings, self.app.ai_models)
            return

        seen_value = str(self.app.settings.get('ai_model_upgrade_offers_seen', '')).strip()
        seen_offers = {item for item in seen_value.split('||') if item != ''}
        if suggested_model_name in seen_offers:
            self.app.pending_ai_model_upgrade_offer = None
            self.app.settings['ai_model_upgrade_offer_pending'] = ''
            self.app.write_config_ini(self.app.settings, self.app.ai_models)
            return

        current_model = self.app.ai_models[current_index]
        suggested_model = self.app.ai_models[suggested_index]
        msg = _(
            'A newer default AI profile is now available for this provider.\n\n'
            'Current profile: {current}\n'
            'New profile: {new}\n\n'
            'Do you want to switch to the new profile now?\n'
            'Your existing API-key (if available) will be copied to the new profile for convenience.'
        ).format(
            current=str(current_model.get('name', '')).strip(),
            new=str(suggested_model.get('name', '')).strip(),
        )
        msg_box = Message(self.app, _('AI Setup'), msg, 'Information')
        switch_button = msg_box.addButton(_('Switch to new profile'), QtWidgets.QMessageBox.ButtonRole.YesRole)
        keep_button = msg_box.addButton(_('Keep current profile'), QtWidgets.QMessageBox.ButtonRole.NoRole)
        msg_box.setDefaultButton(keep_button)
        msg_box.exec()

        seen_offers.add(suggested_model_name)
        self.app.settings['ai_model_upgrade_offers_seen'] = '||'.join(sorted(seen_offers))
        if msg_box.clickedButton() == switch_button:
            suggested_model['api_key'] = current_model.get('api_key', '')
            self.app.settings['ai_model_index'] = suggested_index
        self.app.settings['ai_model_upgrade_offer_pending'] = ''
        self.app.write_config_ini(self.app.settings, self.app.ai_models)
        self.app.pending_ai_model_upgrade_offer = None

    def __init__(self, app, force_quit=False):
        """ Set up user interface from ui_main.py file. """
        self.app = app
        self.force_quit = force_quit
        self.journal_display = None
        self.segment_links_window = None
        self.memo_manager_window = None
        self.ai_chat_window = None
        self.ai_import_thread = None
        self.vectorstore_import_thread = None
        self.ai_initialize_llm_after_load = True
        self.ai_chat_sidebar_mode = False
        self.ai_chat_tab_label = None
        self.ai_chat_tab_sidebar_button = None
        self.last_non_ai_chat_tab = None
        self.project = {"databaseversion": "", "date": "", "memo": "", "about": ""}
        self.coded_text_positions_warning = ""  # Shown after a project is opened
        self.recent_projects = []  # a list of recent projects for the qmenu
        self.project_cards = {}  # Clickable frames in the Project tab mapped to their handlers
        self.project_panel_colors = {}
        self.action_log_visible = True

        QtWidgets.QMainWindow.__init__(self)
        self.external_mcp = ExternalMcpController(self.app, self)
        self.external_mcp.status_changed.connect(self._external_mcp_status_changed)
        self.external_mcp.start_failed.connect(self._external_mcp_start_failed)
        self.ai_sidebar_splitter_save_timer = QtCore.QTimer(self)
        self.ai_sidebar_splitter_save_timer.setSingleShot(True)
        self.ai_sidebar_splitter_save_timer.timeout.connect(self.persist_ai_sidebar_splitter_setting)
        self.ai_sidebar_splitter_is_restoring = False
        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)
        # Blend every workspace page into the navigation background, without a tab frame.
        self.ui.tabWidget.setDocumentMode(True)
        self.init_action_log()
        self.init_placeholder_tab_layouts()
        # Keep platform menu integration consistent across themes.
        self.ui.menubar.setNativeMenuBar(True)
        self.ui.textEdit.append(
                    f'<p><b>{html.escape(self.app.version)}</b> &middot; '
                    f'<a href="qualcoder://action/about">{html.escape(_("About"))}</a></p>')
        # self.get_latest_github_release()
        try:
            # Restore main window geometry (size, position, maximized state) from config
            geometry_hex = self.app.settings.get('mainwindow_geometry', '')
            if geometry_hex:
                self.restoreGeometry(QtCore.QByteArray.fromHex(geometry_hex.encode('utf-8')))
        except KeyError:
            pass
        self.hide_menu_options()
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.init_ui()
        self.ui.tabWidget.setCurrentIndex(0)
        self.show()
        QtWidgets.QApplication.processEvents() 
        QtCore.QTimer.singleShot(0, self._restore_ai_splitters_after_show)
        self._show_pending_ai_model_upgrade_offer()
        # Start expensive AI imports only after this constructor returns and
        # the normal Qt event loop can keep the visible window responsive.
        QtCore.QTimer.singleShot(0, self.external_mcp.sync_with_application_state)
        QtCore.QTimer.singleShot(0, self.start_vectorstore_background_loading)
        QtCore.QTimer.singleShot(0, self.start_ai_background_loading)
        QtCore.QTimer.singleShot(0, self._offer_first_ai_setup)

    def start_vectorstore_background_loading(self) -> None:
        """Load and initialize the shared vectorstore when a consumer needs it."""

        if not vectorstore_required(self.app):
            if getattr(self.app, "vectorstore", None) is not None:
                self.app.vectorstore.close()
            self.app.vectorstore_runtime_state = VECTORSTORE_DISABLED
            self.app.vectorstore_runtime_error = ""
            return
        if getattr(self.app, "vectorstore", None) is not None:
            self._initialize_shared_vectorstore()
            return
        # The full AI loader also imports and constructs the vectorstore. The
        # dedicated loader is only needed for the MCP-only configuration.
        if self.app.settings['ai_enable'] == 'True':
            return
        if (
                self.vectorstore_import_thread is not None
                and self.vectorstore_import_thread.isRunning()
        ):
            return

        self.app.vectorstore_runtime_state = VECTORSTORE_LOADING
        self.app.vectorstore_runtime_error = ""
        self.ui.textEdit.append(_("Search: Loading components in the background..."))
        self.vectorstore_import_thread = VectorstoreImportThread(self)
        self.vectorstore_import_thread.loaded.connect(
            self._finish_vectorstore_runtime_initialization
        )
        self.vectorstore_import_thread.failed.connect(
            self._vectorstore_runtime_loading_failed
        )
        self.vectorstore_import_thread.start(QtCore.QThread.Priority.LowPriority)

    @QtCore.pyqtSlot()
    def _finish_vectorstore_runtime_initialization(self) -> None:
        """Construct and initialize the shared vectorstore on the GUI thread."""

        if not vectorstore_required(self.app):
            self.app.vectorstore_runtime_state = VECTORSTORE_DISABLED
            self.app.vectorstore_runtime_error = ""
            return
        try:
            from qualcoder.ai_vectorstore import AiVectorstore

            if getattr(self.app, "vectorstore", None) is None:
                self.app.vectorstore = AiVectorstore(
                    self.app,
                    self.ui.textEdit,
                    "qualcoder",
                )
                self.app.vectorstore_runtime_state = VECTORSTORE_UNLOADED
                self.app.vectorstore_runtime_error = ""
            self._initialize_shared_vectorstore()
        except Exception as err:
            self._vectorstore_runtime_loading_failed(
                "".join(traceback.format_exception(type(err), err, err.__traceback__))
            )

    def _initialize_shared_vectorstore(self) -> None:
        """Open the project index unless it is already open or being prepared."""

        vectorstore = getattr(self.app, "vectorstore", None)
        if vectorstore is None or vectorstore.is_open() or vectorstore.ai_worker_running():
            return
        vectorstore.init_vectorstore()

    @QtCore.pyqtSlot(str)
    def _vectorstore_runtime_loading_failed(self, error_text: str) -> None:
        """Record a failure while importing or constructing the vectorstore."""

        self.app.vectorstore_runtime_state = VECTORSTORE_FAILED
        self.app.vectorstore_runtime_error = error_text
        logger.error("Vectorstore background loading failed:\n%s", error_text)
        self.ui.textEdit.append(
            _("Search: Components could not be loaded. See the log for details.")
        )

    def start_ai_background_loading(
            self, force: bool = False, initialize_llm_after_load: bool = True) -> None:
        """Preload optional AI packages on a low-priority worker thread."""

        if ai_runtime_ready(self.app):
            return
        # Joining an existing load must preserve its initialization intent.
        # Settings may wait for startup and then be cancelled.
        if self.ai_import_thread is not None and self.ai_import_thread.isRunning():
            return
        if self.app.settings['ai_enable'] != 'True' and not force:
            self.app.ai_runtime_state = AI_DISABLED
            return
        self.ai_initialize_llm_after_load = initialize_llm_after_load
        self.app.ai_runtime_state = AI_LOADING
        self.ui.textEdit.append(_("AI: Loading components in the background..."))
        self.ai_import_thread = AiImportThread(self)
        self.ai_import_thread.loaded.connect(self._finish_ai_runtime_initialization)
        self.ai_import_thread.failed.connect(self._ai_runtime_loading_failed)
        self.ai_import_thread.start(QtCore.QThread.Priority.LowPriority)

    @QtCore.pyqtSlot()
    def _finish_ai_runtime_initialization(self) -> None:
        """Construct AI Qt objects on the GUI thread after imports finish."""

        self.app.ai_runtime_state = AI_INITIALIZING
        try:
            from qualcoder.ai_llm import AiLLM

            if self.ai_chat_window is None:
                self.ai_chat()
            self.app.ai = AiLLM(self.app, self.ui.textEdit)
            self.app.ai_runtime_state = AI_READY
            self.app.ai_runtime_error = ""
            if self.ai_initialize_llm_after_load:
                self.app.ai.init_llm(self)
            self.app.write_config_ini(self.app.settings, self.app.ai_models)
            self.ui.textEdit.append(_("AI: Components loaded."))
        except Exception as err:
            self._ai_runtime_loading_failed(
                "".join(traceback.format_exception(type(err), err, err.__traceback__))
            )

    @QtCore.pyqtSlot(str)
    def _ai_runtime_loading_failed(self, error_text: str) -> None:
        """Keep QualCoder usable when optional AI imports fail."""

        self.app.ai_runtime_state = AI_FAILED
        self.app.ai_runtime_error = error_text
        logger.error("AI background loading failed:\n%s", error_text)
        self.ui.textEdit.append(_("AI: Components could not be loaded. See the log for details."))

    def load_ai_runtime_modal(
            self, title: str, parent: Optional[QtWidgets.QWidget] = None) -> bool:
        """Load AI packages in the background while displaying a modal step."""

        if ai_runtime_ready(self.app):
            return True
        self.start_ai_background_loading(
            force=True,
            initialize_llm_after_load=self.app.settings['ai_enable'] == 'True',
        )
        progress = QtWidgets.QProgressDialog(
            _("Loading AI components..."),
            "",
            0,
            0,
            parent if parent is not None else self,
        )
        progress.setWindowTitle(title)
        progress.setCancelButton(None)
        progress.setWindowModality(QtCore.Qt.WindowModality.ApplicationModal)
        progress.setMinimumDuration(0)
        poll_timer = QtCore.QTimer(progress)

        def finish_when_loaded() -> None:
            if self.app.ai_runtime_state not in (AI_LOADING, AI_INITIALIZING):
                progress.accept()

        poll_timer.timeout.connect(finish_when_loaded)
        poll_timer.start(50)
        progress.exec()
        poll_timer.stop()
        if ai_runtime_ready(self.app):
            return True
        show_ai_runtime_not_ready(self.app, title)
        return False

    def _offer_first_ai_setup(self) -> None:
        """Offer the lightweight first-run setup without preloading AI packages."""

        if self.app.settings['ai_first_startup'] != 'True' or self.app.settings['ai_enable'] == 'True':
            return
        msg = _('Welcome\n\n\
The new AI enhanced functions in QualCoder need some additional setup. \
Do you want to enable the AI and start the setup? \
You can also do this later by starting the AI Setup Wizard from the AI menu in the main window. \
Click "Yes" to start now.')
        msg_box = QtWidgets.QMessageBox(self)
        msg_box.setWindowTitle(_('AI Integration'))
        msg_box.setText(msg)
        msg_box.setStyleSheet(f"* {{font-size:{self.app.settings['fontsize']}pt}} ")
        msg_box.addButton(QtWidgets.QMessageBox.StandardButton.Yes)
        msg_box.addButton(QtWidgets.QMessageBox.StandardButton.No)
        msg_box.addButton(QtWidgets.QMessageBox.StandardButton.Help)
        reply = None
        while reply is None or reply == QtWidgets.QMessageBox.StandardButton.Help:
            reply = msg_box.exec()
            if reply == QtWidgets.QMessageBox.StandardButton.Help:
                self.app.help_wiki("2.3.-AI-Setup")
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self.ai_setup_wizard()
        self.app.settings['ai_first_startup'] = 'False'
        self.app.write_config_ini(self.app.settings, self.app.ai_models)

    def init_placeholder_tab_layouts(self):
        """Put the startup placeholder browsers into real tab layouts."""

        self.tab_placeholders = {
            self.ui.tab_action_log: self.ui.textBrowser_project,
            self.ui.tab_manage: self.ui.textBrowser_manage,
            self.ui.tab_coding: self.ui.textBrowser_coding,
            self.ui.tab_reports: self.ui.textBrowser_reports,
        }
        for tab_widget, placeholder in self.tab_placeholders.items():
            # The project placeholder already lives in the Project tab splitter.
            if placeholder.parentWidget() is tab_widget:
                layout = tab_widget.layout()
                if layout is None:
                    layout = QtWidgets.QVBoxLayout(tab_widget)
                    layout.setContentsMargins(0, 4, 0, 4)  # Same as the module pages
                if layout.indexOf(placeholder) == -1:
                    layout.addWidget(placeholder)
            placeholder.setOpenExternalLinks(False)
            placeholder.setOpenLinks(False)
            placeholder.anchorClicked.connect(self.handle_placeholder_link)
            placeholder.show()
        self.update_placeholder_tab_styles()

    @QtCore.pyqtSlot(str)
    def _external_mcp_status_changed(self, message: str) -> None:
        """Show External MCP lifecycle information in the action log."""

        logger.info(message)
        if getattr(self, "ui", None) is not None and hasattr(self.ui, "textEdit"):
            endpoint = html.escape(self.external_mcp.endpoint)
            message_html = html.escape(message).replace(endpoint, '<br />' + endpoint)
            self.ui.textEdit.append(f'<p>{message_html}</p>')

    @QtCore.pyqtSlot(str)
    def _external_mcp_start_failed(self, message: str) -> None:
        """Make failed MCP activation visible even outside the action log."""

        dialog = Message(self.app, _("External MCP"), message, "warning")
        dialog.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        dialog.exec()

    @staticmethod
    def _object_name_aliases(object_name):
        """Return case-insensitive aliases for a menu or action objectName."""

        if not object_name:
            return set()
        aliases = {object_name.casefold()}
        for prefix in ("menu", "action"):
            if object_name.startswith(prefix) and len(object_name) > len(prefix):
                aliases.add(object_name[len(prefix):].casefold())
        return aliases

    def _matches_object_name(self, segment, obj):
        """Check whether a URI segment matches an object by name."""

        return segment.casefold() in self._object_name_aliases(obj.objectName())

    def _top_level_menus(self):
        """Return all top-level menus from the menubar."""

        return [action.menu() for action in self.ui.menubar.actions() if action.menu() is not None]

    def _resolve_placeholder_menu_link(self, url):
        """Resolve a qualcoder://menu/... link to a QMenu or QAction."""

        if url.host().casefold() != "menu":
            raise ValueError(_("Unsupported QualCoder link target: ") + url.host())
        path_segments = [segment for segment in url.path().split("/") if segment]
        if not path_segments:
            raise ValueError(_("Menu link has no target path."))

        current_menu = next(
            (menu for menu in self._top_level_menus() if self._matches_object_name(path_segments[0], menu)),
            None,
        )
        if current_menu is None:
            raise ValueError(_("Menu not found: ") + path_segments[0])

        menu_chain = [current_menu]
        for index, segment in enumerate(path_segments[1:], start=1):
            match = None
            for action in current_menu.actions():
                if action.isSeparator():
                    continue
                submenu = action.menu()
                if submenu is not None and self._matches_object_name(segment, submenu):
                    match = submenu
                    menu_chain.append(submenu)
                    break
                if self._matches_object_name(segment, action):
                    match = action
                    break
            if match is None:
                raise ValueError(_("Menu entry not found: ") + segment)
            if isinstance(match, QtWidgets.QMenu):
                current_menu = match
                continue
            if index != len(path_segments) - 1:
                raise ValueError(_("Action cannot contain subentries: ") + segment)
            return match, menu_chain
        return current_menu, menu_chain

    def _iter_actions_with_menu_chain(self, menu=None, menu_chain=None):
        """Yield actions together with the chain of menus containing them."""

        if menu is None:
            for top_menu in self._top_level_menus():
                yield from self._iter_actions_with_menu_chain(top_menu, [top_menu])
            return
        if menu_chain is None:
            menu_chain = [menu]
        for action in menu.actions():
            if action.isSeparator():
                continue
            yield action, list(menu_chain)
            submenu = action.menu()
            if submenu is not None:
                yield from self._iter_actions_with_menu_chain(submenu, menu_chain + [submenu])

    def _resolve_placeholder_action_link(self, url):
        """Resolve a qualcoder://action/... link to a QAction."""

        if url.host().casefold() != "action":
            raise ValueError(_("Unsupported QualCoder link target: ") + url.host())
        path_segments = [segment for segment in url.path().split("/") if segment]
        if not path_segments:
            raise ValueError(_("Action link has no target path."))
        if len(path_segments) == 1:
            matches = [
                (action, menu_chain)
                for action, menu_chain in self._iter_actions_with_menu_chain()
                if self._matches_object_name(path_segments[0], action)
            ]
            if not matches:
                raise ValueError(_("Action not found: ") + path_segments[0])
            if len(matches) > 1:
                raise ValueError(_("Action name is ambiguous: ") + path_segments[0])
            return matches[0]

        resolved, menu_chain = self._resolve_placeholder_menu_link(
            QtCore.QUrl(f"qualcoder://menu/{'/'.join(path_segments)}")
        )
        if isinstance(resolved, QtWidgets.QMenu):
            raise ValueError(_("Action link must end with a menu action."))
        return resolved, menu_chain

    def _popup_menu_chain(self, menu_chain, active_action=None):
        """Display a top-level menu and any nested submenu chain."""

        if not menu_chain:
            return
        top_menu = menu_chain[0]
        menu_bar_action = next(
            (action for action in self.ui.menubar.actions() if action.menu() == top_menu),
            None,
        )
        if menu_bar_action is not None:
            rect = self.ui.menubar.actionGeometry(menu_bar_action)
            popup_pos = self.ui.menubar.mapToGlobal(rect.bottomLeft())
        else:
            popup_pos = QtGui.QCursor.pos()
        top_menu.popup(popup_pos)
        if len(menu_chain) > 1:
            top_menu.setActiveAction(menu_chain[1].menuAction())
        elif active_action is not None:
            top_menu.setActiveAction(active_action)

        parent_menu = top_menu
        for submenu in menu_chain[1:]:
            QtWidgets.QApplication.processEvents()
            rect = parent_menu.actionGeometry(submenu.menuAction())
            submenu.popup(parent_menu.mapToGlobal(rect.topRight()))
            submenu_index = menu_chain.index(submenu)
            next_menu = menu_chain[submenu_index + 1] if submenu_index + 1 < len(menu_chain) else None
            if next_menu is not None:
                submenu.setActiveAction(next_menu.menuAction())
            elif active_action is not None:
                submenu.setActiveAction(active_action)
            parent_menu = submenu

    def _show_placeholder_link_error(self, url_text, details):
        """Show a visible error for an invalid placeholder link."""

        msg = _("Cannot open link: ") + url_text + "\n\n" + details
        logger.warning(msg)
        Message(self.app, _("Link error"), msg, "warning").exec()

    def _use_placeholder_menu_links_as_actions(self):
        """Return True when native menus cannot be shown reliably in the window."""

        return platform.system() == "Darwin" and self.ui.menubar.isNativeMenuBar()

    def handle_placeholder_link(self, url):
        """Open external links or dispatch custom qualcoder:// menu links."""

        url_text = url.toString()
        scheme = url.scheme().casefold()
        if scheme in ("http", "https"):
            webbrowser.open(url_text)
            return
        if scheme != "qualcoder":
            self._show_placeholder_link_error(url_text, _("Unsupported link scheme."))
            return
        try:
            host = url.host().casefold()
            if host == "help":
                page_path = url.path().lstrip("/")
                self.app.help_wiki(page_path)
                return
            if host == "menu":
                target, menu_chain = self._resolve_placeholder_menu_link(url)
                if self._use_placeholder_menu_links_as_actions():
                    if isinstance(target, QtWidgets.QMenu):
                        raise ValueError(_("This menu is in the macOS menu bar. Please use the menu bar at the top of the screen."))
                    if not target.isEnabled():
                        raise ValueError(_("Menu action is currently disabled."))
                    target.trigger()
                    return
                if isinstance(target, QtWidgets.QMenu):
                    self._popup_menu_chain(menu_chain)
                    return
                self._popup_menu_chain(menu_chain, active_action=target)
                return
            if host == "action":
                target, menu_chain = self._resolve_placeholder_action_link(url)
                if not target.isEnabled():
                    raise ValueError(_("Menu action is currently disabled."))
                target.trigger()
                return
            raise ValueError(_("Unsupported QualCoder link target: ") + url.host())
        except ValueError as err:
            self._show_placeholder_link_error(url_text, str(err))

    def update_placeholder_tab_styles(self):
        """Match placeholder browser colors and link styling to the application theme."""

        workspace_palette = self.ui.tabWidget.palette()
        workspace_background = workspace_palette.color(QtGui.QPalette.ColorRole.Window).name()
        text_color = workspace_palette.color(QtGui.QPalette.ColorRole.WindowText).name()
        browser_style = f"""
            QTextBrowser {{
                background-color: {workspace_background};
                border: none;
            }}
            QTextBrowser:focus {{
                background-color: {workspace_background};
                border: none;
            }}
        """
        for tab_widget, placeholder in self.tab_placeholders.items():
            placeholder.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            placeholder.setFrameShadow(QtWidgets.QFrame.Shadow.Plain)
            placeholder.viewport().setStyleSheet(
                f"background-color: {workspace_background}; border: none;"
            )
            placeholder.setStyleSheet(browser_style)
            placeholder.document().setDefaultStyleSheet(
                f"a {{ color: {text_color}; }} "
                f"a:visited {{ color: {text_color}; }}"
            )
        self.update_project_panel_styles()
        self.refresh_placeholder_tab_content()

    def refresh_placeholder_tab_content(self):
        """Render placeholder tab Markdown with the current theme colors."""

        for tab_widget in self.tab_placeholders:
            self.refresh_placeholder_browser(tab_widget)

    def refresh_placeholder_browser(self, tab_widget):
        """Render one placeholder browser with the current theme colors."""

        placeholder = self.tab_placeholders.get(tab_widget)
        if placeholder is None:
            return
        highlight_color = self.app.highlight_color()
        text_color = self.ui.tabWidget.palette().color(QtGui.QPalette.ColorRole.WindowText).name()
        doc_font_size = self.app.settings["docfontsize"]
        doc_font_family = self.app.settings.get("docfont", self.app.settings["font"])
        placeholder_map = {
            self.ui.tab_action_log: (project_tab_info, "mdi6.folder-outline"),
            self.ui.tab_manage: (manage_tab_info, "mdi6.file-outline"),
            self.ui.tab_coding: (coding_tab_info, "mdi6.tag-text-outline"),
            self.ui.tab_reports: (reports_tab_info, "mdi6.format-list-group"),
        }
        markdown_text_func, heading_icon_name = placeholder_map[tab_widget]
        placeholder.setHtml(
            render_tab_info_markdown(
                markdown_text_func(),
                highlight_color,
                text_color,
                doc_font_size,
                doc_font_family,
                heading_icon_name=heading_icon_name,
                link_text_color=text_color,
            )
        )

    def clear_tab_widgets(self, tab_widget, show_placeholder=True):
        """Remove loaded tab content and optionally show the placeholder browser."""

        if tab_widget is self.ui.tab_action_log:
            return  # The Project tab never hosts module widgets
        layout = tab_widget.layout()
        if layout is None:
            return
        placeholder = self.tab_placeholders.get(tab_widget)
        for i in reversed(range(layout.count())):
            widget = layout.itemAt(i).widget()
            if widget is None or widget == placeholder:
                continue
            widget.close()
            widget.setParent(None)
        if placeholder is not None:
            if layout.indexOf(placeholder) == -1:
                layout.addWidget(placeholder)
            if show_placeholder:
                # Re-render the placeholder when it is restored so project switches
                # and tab resets never leave a previously cleared browser blank.
                self.refresh_placeholder_browser(tab_widget)
            placeholder.setVisible(show_placeholder)
    
    def init_ui(self):
        """ Set up menu triggers """

        # Project menu
        self.ui.actionCreate_New_Project.triggered.connect(self.new_project_requested)
        self.ui.actionCreate_New_Project.setShortcut('Ctrl+N')
        self.ui.actionOpen_Project.triggered.connect(self.open_project)
        self.ui.actionOpen_Project.setShortcut('Ctrl+O')
        self.fill_recent_projects_menu_actions()
        self.ui.actionProject_Memo.triggered.connect(self.project_memo)
        self.ui.actionProject_Memo.setShortcut('Ctrl+M')
        self.ui.actionClose_Project.triggered.connect(self.close_project_requested)
        self.ui.actionClose_Project.setShortcut('Alt+X')
        self.ui.actionSettings.triggered.connect(self.change_settings)
        self.ui.actionSettings.setShortcut('Alt+S')
        self.ui.actionProject_summary.triggered.connect(self.project_summary_requested)
        self.ui.actionProject_Exchange_Export.triggered.connect(self.refi_project_export)
        self.ui.actionREFI_Codebook_export.triggered.connect(self.refi_codebook_export)
        self.ui.actionREFI_Codebook_import.triggered.connect(self.refi_codebook_import)
        self.ui.actionREFI_QDA_Project_import.triggered.connect(self.refi_project_import)
        self.ui.actionRQDA_Project_import.triggered.connect(self.rqda_project_import)
        self.ui.actionTaguette_import.triggered.connect(self.taguette_project_import)
        self.ui.actionSonal_import.triggered.connect(self.sonal_project_import)
        self.ui.actionExport_codebook.triggered.connect(self.codebook)
        self.ui.actionExport_codebook_with_memos.triggered.connect(self.codebook_with_memos)
        self.ui.actionExit.triggered.connect(self.close)
        self.ui.actionExit.setShortcut('Ctrl+Q')
        self.ui.actionImport_plain_text_codes_list.triggered.connect(self.import_plain_text_codes)
        # Manage menu
        self.ui.actionManage_files.setShortcut('Alt+F')
        self.ui.actionManage_files.triggered.connect(self.manage_files)
        self.ui.actionManage_journals.triggered.connect(self.journals)
        self.ui.actionManage_journals.setShortcut('Alt+J')
        self.ui.actionManage_memos.triggered.connect(self.manage_memos)
        self.ui.actionManage_cases.triggered.connect(self.manage_cases)
        self.ui.actionManage_cases.setShortcut('Alt+C')
        self.ui.actionManage_attributes.triggered.connect(self.manage_attributes)
        self.ui.actionManage_attributes.setShortcut('Alt+A')
        self.ui.actionImport_survey_2.triggered.connect(self.import_survey)
        self.ui.actionImport_survey_2.setShortcut('Ctrl+I')
        self.ui.actionManage_bad_links_to_files.triggered.connect(self.manage_bad_file_links)
        self.ui.actionManage_references.setShortcut('Alt+R')
        self.ui.actionManage_references.triggered.connect(self.manage_references)
        # Coding menu
        self.ui.actionCodes.triggered.connect(self.text_coding)
        self.ui.actionCodes.setShortcut('Alt+T')
        self.ui.actionAI_assisted_coding.triggered.connect(self.ai_go_search)
        self.ui.actionCode_image.triggered.connect(self.image_coding)
        self.ui.actionCode_image.setShortcut('Alt+I')
        self.ui.actionCode_audio_video.triggered.connect(self.av_coding)
        self.ui.actionCode_audio_video.setShortcut('Alt+V')
        self.ui.actionCode_pdf.triggered.connect(self.pdf_coding)
        self.ui.actionCode_pdf.setShortcut('Alt+P')
        self.ui.actionColour_scheme.setShortcut('Alt+E')
        self.ui.actionColour_scheme.triggered.connect(self.code_color_scheme)
        self.ui.actionCode_organiser.triggered.connect(self.code_organiser)
        self.ui.actionSegment_links.triggered.connect(self.segment_links)
        # Analysis menu
        self.ui.actionCoding_reports.setShortcut('Alt+K')
        self.ui.actionCoding_reports.triggered.connect(self.report_coding)
        self.ui.actionCode_co_occurrence.triggered.connect(self.co_occurence)
        self.ui.actionCode_relations.setShortcut('Alt+Q')
        self.ui.actionCode_relations.triggered.connect(self.report_code_relations)
        self.ui.actionCode_text_exact_matches.triggered.connect(self.report_exact_text_matches)
        self.ui.actionText_segments_by_codes.triggered.connect(self.text_segments_codes_table)
        self.ui.actionText_statistics.triggered.connect(self.text_stats)
        self.ui.actionView_Graph.setShortcut('Alt+G')
        self.ui.actionView_Graph.triggered.connect(self.view_graph_original)
        self.ui.actionAI_topic_exploration.triggered.connect(self.ai_go_analysis)
        self.ui.actionAI_text_analysis.triggered.connect(self.ai_go_analysis)
        self.ui.actionAI_code_analysis.triggered.connect(self.ai_go_analysis)
        # Reports menu
        self.ui.actionCoding_comparison.setShortcut('Alt+L')
        self.ui.actionCoding_comparison.triggered.connect(self.report_coding_comparison)
        self.ui.actionCoding_comparison_by_file.setShortcut('Alt+M')
        self.ui.actionCoding_comparison_by_file.triggered.connect(self.report_compare_coders_by_file)
        self.ui.actionCode_comparison_table.triggered.connect(self.report_comparison_table)
        self.ui.actionCode_frequencies.setShortcut('Alt+N')
        self.ui.actionCode_frequencies.triggered.connect(self.report_code_frequencies)
        self.ui.actionFile_summary.setShortcut('Alt+O')
        self.ui.actionFile_summary.triggered.connect(self.report_file_summary)
        self.ui.actionCode_summary.setShortcut('Alt+W')
        self.ui.actionCode_summary.triggered.connect(self.report_code_summary)

        self.ui.actionCharts.setShortcut('Alt+U')
        self.ui.actionCharts.triggered.connect(self.view_charts)
        self.ui.actionSQL_statements.setShortcut('Alt+D')
        self.ui.actionSQL_statements.triggered.connect(self.report_sql)

        # AI menu
        self.ui.actionAI_Setup_wizard.triggered.connect(self.ai_setup_wizard)
        self.ui.actionAI_Configuration.triggered.connect(self.ai_settings)
        self.ui.actionAI_Rebuild_internal_memory.triggered.connect(self.ai_rebuild_memory)
        self.ui.actionAI_Edit_Project_Memo.triggered.connect(self.project_memo)
        self.ui.actionAI_Prompts.triggered.connect(self.ai_prompts)
        self.ui.actionAI_Agent.triggered.connect(self.ai_go_chat)
        self.ui.actionAI_Agent_Sidebar.setCheckable(True)
        self.ui.actionAI_Agent_Sidebar.toggled.connect(self.toggle_ai_chat_sidebar)
        self.ui.actionAI_Search_and_Coding.triggered.connect(self.ai_go_search)
        self.ui.actionCheck_project_AI_readiness.triggered.connect(self.ai_check_project_readiness)
        self.ui.tabWidget.currentChanged.connect(self.remember_last_non_ai_chat_tab)
        # Help menu
        self.ui.actionContents.setShortcut('Alt+H')
        self.ui.actionContents.triggered.connect(self.help)
        self.ui.actionAsk_the_AI_Agent.triggered.connect(self.ai_go_help_support)
        self.ui.actionAbout.setShortcut('Alt+Y')
        self.ui.actionAbout.triggered.connect(self.about)
        self.ui.actionSpecial_functions.setShortcut('Alt+Z')
        self.ui.actionSpecial_functions.triggered.connect(self.special_functions)
        self.ui.actionMenu_Key_Shortcuts.triggered.connect(self.display_menu_key_shortcuts)
        # Ensure the action_log always scrolls to the very bottom once new log entries are added:
        self.ui.textEdit.verticalScrollBar().rangeChanged.connect(self.action_log_scroll_bottom)
        self.ui.textEdit.setReadOnly(True)
        self.ui.splitter.setChildrenCollapsible(False)
        self.ui.splitter.setCollapsible(1, False)
        self.ui.sidebar.setMinimumWidth(0)
        self.ui.splitter.splitterMoved.connect(self.on_main_splitter_moved)
        
        self.ui.tabWidget.setCurrentIndex(0)
        self.last_non_ai_chat_tab = self.ui.tab_action_log
        self.ai_chat()
        self.refresh_placeholder_tab_content()

        # Add tab widget icons
        try:
            self.ui.tabWidget.setTabIcon(0, qta.icon('mdi6.folder-outline', color=self.app.highlight_color()))  # Project
            self.ui.tabWidget.setTabIcon(1, qta.icon('mdi6.file-outline', color=self.app.highlight_color()))  # Manage
            self.ui.tabWidget.setTabIcon(2, qta.icon('mdi6.tag-text-outline', color=self.app.highlight_color()))  # Coding
            self.ui.tabWidget.setTabIcon(3, qta.icon('mdi6.format-list-group', color=self.app.highlight_color()))  # Reports
            self.ui.tabWidget.setTabIcon(4, qta.icon('mdi6.message-processing-outline', color=self.app.highlight_color()))  # Ai Chat
        except Exception as e_:
            logger.log(e_)
        self.ai_tab_icon = self.ui.tabWidget.tabIcon(self.ui.tabWidget.indexOf(self.ui.tab_ai_agent))
        self.main_tab_rail = MainTabRail(self.ui.tabWidget, lambda: self.app.highlight_color())
        self._setup_main_tab_context_menu()
        self.apply_main_tabs_position()
        self.init_project_panel()
        self.update_ai_menu_options()

    def init_project_panel(self):
        """Wire the project cards, recent projects list and log toggle in the Project tab."""

        self.project_cards = {
            self.ui.frame_new_project: lambda: self.activate_project_panel_action(
                self.ui.actionCreate_New_Project, self.ui.label_project_title),
            self.ui.frame_open_project: lambda: self.activate_project_panel_action(
                self.ui.actionOpen_Project, self.ui.label_project_title),
        }
        for card in self.project_cards:
            card.installEventFilter(self)
            for child in card.findChildren(QtWidgets.QWidget):
                child.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                child.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        combo = self.ui.comboBox_recent_projects
        combo.setItemDelegate(RecentProjectDelegate(self.recent_project_colors, combo))
        combo.activated.connect(self.open_recent_project_from_combo)
        # Wheel and arrow keys on the closed combo must not open another project
        combo.installEventFilter(self)
        # Own chevron, so the arrow follows the theme colours
        self.recent_projects_arrow = QtWidgets.QLabel(combo)
        self.recent_projects_arrow.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        arrow_layout = QtWidgets.QHBoxLayout(combo)
        arrow_layout.setContentsMargins(0, 0, 8, 0)
        arrow_layout.addStretch()
        arrow_layout.addWidget(self.recent_projects_arrow)
        files_label = self.ui.label_project_summary_files
        for link_label in (files_label, self.ui.label_project_summary_warning):
            link_label.setTextFormat(QtCore.Qt.TextFormat.RichText)
            link_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                              QtCore.Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        files_label.linkActivated.connect(self.open_coding_for_file_type)
        self.ui.label_project_summary_warning.linkActivated.connect(self.project_summary_warning_link)
        # Project contents refresh after database changes and when the Project tab is shown
        self.project_summary_timer = QtCore.QTimer(self)
        self.project_summary_timer.setSingleShot(True)
        self.project_summary_timer.setInterval(300)
        self.project_summary_timer.timeout.connect(self.update_project_summary_panel)
        self.project_summary_dirty = True
        self.project_summary_check_links = True
        self.project_summary_events = None
        self.connect_project_summary_events()
        self.ui.tabWidget.currentChanged.connect(self.project_tab_shown)
        QtGui.QGuiApplication.instance().applicationStateChanged.connect(self.application_state_changed)
        self.ui.pushButton_action_log.toggled.connect(self.set_action_log_visible)
        self.ui.pushButton_hide_side_panel.clicked.connect(lambda: self.set_side_panel_visible(False))
        self.ui.pushButton_show_side_panel.clicked.connect(lambda: self.set_side_panel_visible(True))
        self.set_side_panel_visible(self.app.settings.get('project_side_panel', 'True') != 'False', persist=False)
        self.build_project_summary_tiles()
        self.build_recent_activity_rows()
        self.update_project_panel_styles()
        # New users see the guide, everyone else the action log
        self.set_action_log_visible(bool(self.recent_projects), persist=False)

    def update_project_panel_styles(self):
        """Match the project cards and recent list to the current theme and highlight colour."""

        if not hasattr(self.ui, "frame_new_project"):
            return
        palette = self.ui.textEdit.viewport().palette()
        base = palette.color(QtGui.QPalette.ColorRole.Base)
        text = palette.color(QtGui.QPalette.ColorRole.Text)
        highlight = QtGui.QColor(self.app.highlight_color())

        def blend(first, second, ratio):
            return QtGui.QColor(
                round(first.red() * ratio + second.red() * (1 - ratio)),
                round(first.green() * ratio + second.green() * (1 - ratio)),
                round(first.blue() * ratio + second.blue() * (1 - ratio)),
            )

        border = blend(text, base, 0.25).name()
        secondary = blend(text, base, 0.6).name()
        self.project_panel_colors = {"text": text.name(), "secondary": secondary, "border": border}
        # Scale the log panel with the font
        metrics = QtGui.QFontMetrics(QtGui.QFont(self.app.settings['font'], int(self.app.settings['fontsize'])))
        self.ui.frame_log_panel.setFixedWidth(max(320, metrics.horizontalAdvance("M") * 22))
        font_size = int(self.app.settings['fontsize'])
        self.ui.label_project_title.setStyleSheet(
            f"color: {text.name()}; font-size: {font_size + 12}pt; font-weight: bold; background: transparent;")
        for label in (self.ui.label_recent_activity, self.ui.label_project_summary, self.ui.label_log_title):
            label.setStyleSheet(f"color: {text.name()}; font-size: {font_size + 1}pt; background: transparent;")
        try:
            self.ui.label_project_icon.setPixmap(qta.icon('mdi6.folder-outline', color=highlight.name()).pixmap(44, 44))
        except Exception as err:
            logger.debug(str(err))
        card_icons = {
            self.ui.frame_new_project: (self.ui.label_new_project_icon, "mdi6.folder-plus-outline"),
            self.ui.frame_open_project: (self.ui.label_open_project_icon, "mdi6.folder-open-outline"),
        }
        for card, (icon_label, icon_name) in card_icons.items():
            name = card.objectName()
            card.setStyleSheet(
                f"QFrame#{name} {{background-color: {base.name()}; border: 1px solid {border}; border-radius: 10px;}}"
                f"QFrame#{name}:hover {{border: 1px solid {highlight.name()};}}"
                f"QFrame#{name}:focus {{border: 2px solid {highlight.name()};}}"
                f"QFrame#{name} QLabel {{background-color: transparent; border: none; color: {text.name()};}}"
            )
            try:
                icon_label.setPixmap(qta.icon(icon_name, color=highlight.name()).pixmap(26, 26))
            except Exception as err:
                logger.debug(str(err))
        for label in (self.ui.label_new_project_description, self.ui.label_open_project_description,
                      self.ui.label_project_summary_files, self.ui.label_project_summary_empty,
                      self.ui.label_recent_activity_empty):
            label.setStyleSheet(f"color: {secondary}; background-color: transparent; border: none;")
        self.project_panel_colors["highlight"] = highlight.name()
        self.project_panel_colors["base"] = base.name()
        self.ui.textEdit.document().setDefaultStyleSheet(
            f"p {{margin-top: 0; margin-bottom: 8px;}} a {{color: {highlight.name()};}}")
        tint = f"rgba({highlight.red()}, {highlight.green()}, {highlight.blue()}, 18)"
        self.ui.comboBox_recent_projects.setStyleSheet(
            f"QComboBox#comboBox_recent_projects {{background-color: {base.name()}; color: {text.name()};"
            f" border: 1px solid {border}; border-radius: 8px; padding: 4px 30px 4px 10px;}}"
            f"QComboBox#comboBox_recent_projects:hover {{border: 1px solid {highlight.name()};}}"
            f"QComboBox#comboBox_recent_projects:focus {{border: 2px solid {highlight.name()};}}"
            f"QComboBox#comboBox_recent_projects::drop-down {{subcontrol-origin: padding;"
            f" subcontrol-position: center right; width: 22px; border: none;}}"
            f"QComboBox#comboBox_recent_projects::down-arrow {{image: none; width: 0px; height: 0px;}}"
            f"QComboBox#comboBox_recent_projects QAbstractItemView {{background-color: {base.name()};"
            f" border: 1px solid {border}; outline: none;}}"
        )
        hover = f"rgba({highlight.red()}, {highlight.green()}, {highlight.blue()}, 22)"
        for frame in (self.ui.frame_project_summary, self.ui.frame_recent_activity):
            name = frame.objectName()
            frame.setStyleSheet(
                f"QFrame#{name} {{background-color: {base.name()}; border: 1px solid {border}; border-radius: 10px;}}"
                f"QFrame#{name} QLabel {{background-color: transparent; border: none;}}"
                f"QFrame[summary_tile=\"true\"] {{background-color: {tint}; border: 1px solid transparent;"
                f" border-radius: 8px;}}"
                f"QFrame[summary_tile=\"true\"][clickable=\"true\"]:hover {{border: 1px solid {highlight.name()};}}"
                f"QFrame[summary_tile=\"true\"][clickable=\"true\"]:focus {{border: 2px solid {highlight.name()};}}"
                f"QFrame[activity_row=\"true\"] {{background-color: transparent; border: 1px solid transparent;"
                f" border-radius: 8px;}}"
                f"QFrame[activity_row=\"true\"]:hover {{background-color: {hover}; border: 1px solid {highlight.name()};}}"
                f"QFrame[activity_row=\"true\"]:focus {{border: 2px solid {highlight.name()};}}"
            )
        for button, icon_name in ((self.ui.pushButton_action_log, None),
                                  (self.ui.pushButton_hide_side_panel, 'mdi6.chevron-double-right'),
                                  (self.ui.pushButton_show_side_panel, 'mdi6.chevron-double-left')):
            name = button.objectName()
            button.setStyleSheet(
                f"QPushButton#{name} {{background-color: transparent; border: 1px solid {border}; border-radius: 6px;}}"
                f"QPushButton#{name}:hover {{border: 1px solid {highlight.name()};}}"
                f"QPushButton#{name}:focus {{border: 2px solid {highlight.name()};}}")
            if icon_name:
                try:
                    button.setIcon(qta.icon(icon_name, color=text.name()))
                except Exception as err:
                    logger.debug(str(err))
        # Log and guide share one rounded box
        for widget in (self.ui.textEdit, self.ui.textBrowser_project):
            widget.setStyleSheet(
                f"{type(widget).__name__}#{widget.objectName()} {{background-color: {base.name()};"
                f" border: 1px solid {border}; border-radius: 10px; padding: 6px;}}")
        self.ui.label_project_summary_warning.setStyleSheet(
            "color: #d9534f; background-color: transparent; border: none;")
        self.style_project_summary_tiles()
        self.style_recent_activity_rows()
        arrow = getattr(self, "recent_projects_arrow", None)
        if arrow is not None:
            try:
                arrow.setPixmap(qta.icon('mdi6.chevron-down', color=secondary).pixmap(18, 18))
            except Exception as err:
                logger.debug(str(err))
        self.update_side_panel_header()
        self.fill_recent_projects_list()

    def recent_project_colors(self):
        """Colours for the recent projects drop-down rows."""

        return getattr(self, "project_panel_colors", {})

    def fill_recent_projects_list(self):
        """Fill the recent projects drop-down: name, date and path for each project."""

        combo = getattr(self.ui, "comboBox_recent_projects", None)
        if combo is None:
            return
        combo.blockSignals(True)
        combo.clear()
        current_index = -1
        for entry in self.recent_projects:
            date_text, separator, project_path = entry.partition("|")
            if not separator:  # Legacy lines only contain the path
                date_text, project_path = "", entry
            combo.addItem(Path(project_path).name, entry)
            index = combo.count() - 1
            combo.setItemData(index, date_text.replace("_", " ")[:16], DATE_ROLE)
            combo.setItemData(index, project_path, PATH_ROLE)
            combo.setItemData(index, project_path, QtCore.Qt.ItemDataRole.ToolTipRole)
            if project_path == self.app.project_path and self.app.project_path != "":
                current_index = index
        combo.setCurrentIndex(current_index)
        combo.setToolTip(self.app.project_path if current_index >= 0 else
                         _("Choose a recently opened project to open it"))
        combo.blockSignals(False)
        self.request_project_summary_update()

    def open_recent_project_from_combo(self, index: int) -> None:
        """Open the project chosen in the recent projects drop-down."""

        combo = self.ui.comboBox_recent_projects
        self.ui.label_recent_projects.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
        project_path = combo.itemData(index, PATH_ROLE)
        if project_path and project_path != self.app.project_path:
            self.open_project(combo.itemData(index))
        # Show the project that is really open, also if opening was cancelled
        self.fill_recent_projects_list()
        self.focus_project_navigation_destination(self.ui.tabWidget.currentWidget())

    def reset_recent_projects_focus(self) -> None:
        """Clear the drop-down outline after popup focus restoration, including cancellation."""

        combo = self.ui.comboBox_recent_projects
        if combo.hasFocus() and not combo.view().isVisible():
            self.ui.label_recent_projects.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)

    def connect_project_summary_events(self):
        """Listen to database changes of the current App (new_project replaces the App)."""

        events = getattr(self.app, "project_events", None)
        if events is None or events is self.project_summary_events:
            return
        if self.project_summary_events is not None:
            for slot in (self.schedule_project_summary_update, self.update_memo_links_after_change):
                try:
                    self.project_summary_events.project_data_changed.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
        events.project_data_changed.connect(self.schedule_project_summary_update)
        events.project_data_changed.connect(self.update_memo_links_after_change)
        self.project_summary_events = events

    def update_memo_links_after_change(self, tables=None, source=None):
        """ After items are deleted, before a new item can reuse the id: drop the links between memos that
        pointed to them, mark the coded segment links written in memos and journals as deleted, and cancel
        a link started on a deleted coding. """

        if self.app.conn is None or not isinstance(tables, list) or source is self:
            return
        cancel_link_started_on_deleted_segment(self.app)
        if not MEMO_OWNER_TABLES.isdisjoint(tables):
            delete_orphan_memo_links(self.app, tables)
        marked_tables = mark_links_to_deleted_segments(self.app, tables)
        if marked_tables:
            self.app.project_events.emit_table_changes(sorted(marked_tables), source=self)

    def schedule_project_summary_update(self, tables=None, source=None):
        """React to database changes that alter the counts shown in the project contents box."""

        relevant = {"source", "cases", "code_name", "code_cat", "attribute_type", "journal",
                    "code_text", "code_image", "code_av", "project", "chats", "chat_messages"}
        if tables is not None and not relevant.intersection(tables):
            return
        if tables is not None and "source" in tables:
            self.project_summary_check_links = True
        self.request_project_summary_update(check_links=False)

    def request_project_summary_update(self, check_links=True):
        """Mark the project contents as outdated; refresh soon if the Project tab is showing."""

        if not hasattr(self, "project_summary_timer"):
            return
        self.project_summary_dirty = True
        if check_links:
            self.project_summary_check_links = True
        if self.app.conn is None:  # Nothing to query, so clear the box at once
            self.update_project_summary_panel()
        elif self.ui.tabWidget.currentWidget() is self.ui.tab_action_log:
            self.project_summary_timer.start()

    def project_tab_shown(self, index):
        """Refresh the project contents when the Project tab comes into view; files may have changed on disk."""

        if self.ui.tabWidget.widget(index) is self.ui.tab_action_log:
            self.request_project_summary_update()

    def application_state_changed(self, state):
        """Check files on disk again when QualCoder becomes active and the Project tab is showing."""

        if state == QtCore.Qt.ApplicationState.ApplicationActive:
            self.request_project_summary_update()

    def project_summary_warning_link(self, link: str) -> None:
        """Open the dialog that fixes the reported file problem."""

        actions = {
            "bad_links": self.ui.actionManage_bad_links_to_files,
            "missing_files": self.ui.actionManage_files,
        }
        action = actions.get(link)
        if action is not None:
            self.activate_project_panel_action(action, self.ui.label_project_summary)

    def count_missing_project_files(self):
        """Count imported images, audio, video and PDFs missing from the project folder.

        Linked files are covered by App.check_bad_file_links; imported text lives in the database.
        """

        cur = self.app.conn.cursor()
        cur.execute("select mediapath from source where mediapath like '/images/%' or mediapath like '/audio/%' "
                    "or mediapath like '/video/%' or (mediapath like '/docs/%' and mediapath like '%.pdf')")
        missing = 0
        for (mediapath,) in cur.fetchall():
            if mediapath.startswith("/docs/"):  # Imported documents are kept in the documents folder
                mediapath = "/documents/" + mediapath[6:]
            if not Path(self.app.project_path + mediapath).exists():
                missing += 1
        return missing

    def open_coding_for_file_type(self, file_type: str) -> None:
        """Open the coding workspace for a file type chosen in the project contents box."""

        actions = {
            "text": self.ui.actionCodes,
            "pdf": self.ui.actionCode_pdf,
            "image": self.ui.actionCode_image,
            "av": self.ui.actionCode_audio_video,
        }
        action = actions.get(file_type)
        if action is not None:
            self.activate_project_panel_action(action, self.ui.label_project_summary)

    def activate_project_panel_action(self, action: QtGui.QAction, heading: QtWidgets.QWidget) -> None:
        """Activate a Project tab action without retaining its focus highlight.

        Args:
            action: Menu action associated with the panel, tile or text link.
            heading: Neutral focus target to remember when returning to the Project tab.
        """

        if not action.isEnabled():
            return
        heading.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
        action.trigger()
        destination = self.ui.tabWidget.currentWidget()
        if action is self.ui.actionManage_journals:
            destination = self.journal_display
        self.focus_project_navigation_destination(destination)

    def open_ai_chats_from_summary(self) -> None:
        """Open saved chats in their current tab or sidebar without retaining a tile outline."""

        if self.app.conn is None:
            return
        self.ui.label_project_summary.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
        self.ai_go_chat()
        destination = self.ai_chat_window or self.ui.tabWidget.currentWidget()
        self.focus_project_navigation_destination(destination)

    def build_project_summary_tiles(self):
        """Create the count tiles of the project contents box once; refreshes only change the numbers."""

        # Tiles with a menu action open that manager when clicked
        specs = [
            ("files", "mdi6.file-multiple-outline", _("Files"), self.ui.actionManage_files, _("Open the file manager")),
            ("cases", "mdi6.briefcase-outline", _("Cases"), self.ui.actionManage_cases, _("Open the case manager")),
            ("codes", "mdi6.tag-outline", _("Codes"), None, ""),
            ("journals", "mdi6.notebook-outline", _("Journals"), self.ui.actionManage_journals,
             _("Open the journals")),
            ("ai_chats", "mdi6.message-processing-outline", _("AI agent chats"), None, _("Open the AI Agent")),
        ]
        self.project_summary_tiles = {}
        for position, (key, icon_name, caption, action, tooltip) in enumerate(specs):
            tile = QtWidgets.QFrame(self.ui.frame_project_summary)
            tile.setProperty("summary_tile", True)
            clickable = action is not None or key == "ai_chats"
            tile.setProperty("clickable", clickable)
            if clickable:
                tile.setToolTip(tooltip)
                tile.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
                tile.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
                tile.installEventFilter(self)
                # Same click and keyboard handling as the New and Open project cards
                if key == "ai_chats":
                    self.project_cards[tile] = self.open_ai_chats_from_summary
                else:
                    self.project_cards[tile] = lambda menu_action=action: self.activate_project_panel_action(
                        menu_action, self.ui.label_project_summary)
            tile_layout = QtWidgets.QHBoxLayout(tile)
            tile_layout.setContentsMargins(8, 6, 8, 6)
            tile_layout.setSpacing(8)
            icon_label = QtWidgets.QLabel(tile)
            tile_layout.addWidget(icon_label)
            text_layout = QtWidgets.QVBoxLayout()
            text_layout.setSpacing(0)
            value_label = QtWidgets.QLabel("0", tile)
            caption_label = QtWidgets.QLabel(caption, tile)
            text_layout.addWidget(value_label)
            text_layout.addWidget(caption_label)
            tile_layout.addLayout(text_layout, 1)
            for child in (icon_label, value_label, caption_label):
                child.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.ui.gridLayout_project_summary.addWidget(tile, position // 2, position % 2)
            if key == "ai_chats":
                tile.hide()
            self.project_summary_tiles[key] = {"tile": tile, "icon": icon_label, "icon_name": icon_name,
                                               "value": value_label, "caption": caption_label,
                                               "caption_text": caption}

    def build_recent_activity_rows(self):
        """Create the recent activity rows once; refreshes only fill, show or hide them."""

        specs = [("coded", "mdi6.tag-text-outline"), ("text_bookmark", "mdi6.bookmark-outline"),
                 ("av_bookmark", "mdi6.play-circle-outline"), ("journal", "mdi6.notebook-outline"),
                 ("ai_chat", "mdi6.message-processing-outline")]
        self.recent_activity_rows = {}
        self.recent_activity_targets = {}
        for key, icon_name in specs:
            row = QtWidgets.QFrame(self.ui.frame_recent_activity)
            row.setProperty("activity_row", True)
            row.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            row.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
            row_layout = QtWidgets.QHBoxLayout(row)
            row_layout.setContentsMargins(8, 6, 8, 6)
            row_layout.setSpacing(10)
            icon_label = QtWidgets.QLabel(row)
            row_layout.addWidget(icon_label)
            text_layout = QtWidgets.QVBoxLayout()
            text_layout.setSpacing(0)
            title_label = ElidedLabel(row)
            detail_label = ElidedLabel(row)
            text_layout.addWidget(title_label)
            text_layout.addWidget(detail_label)
            row_layout.addLayout(text_layout, 1)
            for child in (icon_label, title_label, detail_label):
                child.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.installEventFilter(self)
            # Same click and keyboard handling as the New and Open project cards
            self.project_cards[row] = lambda key=key: self.open_recent_activity(key)
            row.hide()
            self.ui.verticalLayout_recent_activity.addWidget(row)
            self.recent_activity_rows[key] = {"row": row, "icon": icon_label, "icon_name": icon_name,
                                              "title": title_label, "detail": detail_label}

    def style_recent_activity_rows(self):
        """Apply theme colours to the recent activity rows."""

        rows = getattr(self, "recent_activity_rows", None)
        if not rows:
            return
        colors = self.project_panel_colors
        for row in rows.values():
            try:
                row["icon"].setPixmap(qta.icon(row["icon_name"], color=colors.get("highlight")).pixmap(22, 22))
            except Exception as err:
                logger.debug(str(err))
            row["title"].setStyleSheet(f"color: {colors.get('text')};")
            row["detail"].setStyleSheet(f"color: {colors.get('secondary')};")

    @staticmethod
    def format_activity_date(date_text: Optional[str]) -> str:
        """Short date for the recent activity list: today, yesterday or the date."""

        try:
            moment = datetime.datetime.strptime(str(date_text)[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            return str(date_text or "")[:16]
        days = (datetime.date.today() - moment.date()).days
        if days == 0:
            return _("today {0}").format(moment.strftime("%H:%M"))
        if days == 1:
            return _("yesterday {0}").format(moment.strftime("%H:%M"))
        return moment.strftime("%Y-%m-%d %H:%M")

    def collect_recent_activity(self) -> dict[str, tuple[str, str, Any, Optional[str]]]:
        """Find where the current coder left off: last coding, bookmarks, last journal and AI chat."""

        cur = self.app.conn.cursor()
        coder = self.app.settings['codername']
        activity = {}

        def source_name(file_id: int) -> Optional[str]:
            cur.execute("select name from source where id=?", [file_id])
            res = cur.fetchone()
            return res[0] if res else None

        cur.execute("select kind, fid, pos0, pos1, date from ("
                    "select 'text' as kind, fid, pos0, pos1, date from code_text where owner=? "
                    "union all select 'image', id, 0, 0, date from code_image where owner=? "
                    "union all select 'av', id, 0, 0, date from code_av where owner=?) "
                    "order by date desc limit 1", [coder, coder, coder])
        res = cur.fetchone()
        if res and source_name(res[1]):
            activity["coded"] = (source_name(res[1]),
                                 _("Last coded, {0}").format(self.format_activity_date(res[4])), res, res[4])
        cur.execute("select bookmarkfile, bookmarkpos, avbookmarkfile, avbookmarkmsec from project")
        res = cur.fetchone()
        if res and res[0] is not None and source_name(res[0]):
            activity["text_bookmark"] = (source_name(res[0]), _("Text bookmark"), None, None)
        if res and res[2] is not None and source_name(res[2]):
            seconds = int(res[3] or 0) // 1000
            activity["av_bookmark"] = (source_name(res[2]),
                                       _("Audio/video bookmark at {0}").format(f"{seconds // 60}:{seconds % 60:02d}"),
                                       None, None)
        cur.execute("select jid, name, date from journal order by date desc limit 1")
        res = cur.fetchone()
        if res:
            activity["journal"] = (res[1], _("Journal, edited {0}").format(self.format_activity_date(res[2])),
                                   res[0], res[2])
        chat = self.last_ai_chat()
        if chat is not None:
            detail = _("Last AI chat")
            if chat[2]:
                detail = _("AI chat, last changed {0}").format(self.format_activity_date(chat[2]))
            activity["ai_chat"] = (chat[1], detail, chat[0], chat[2])
        return activity

    def last_ai_chat(self) -> Optional[tuple[int, str, Optional[str]]]:
        """Return the latest AI chat, using its creation date for undated messages."""

        if self.app.settings.get('ai_enable', 'False') != 'True':
            return None
        history = Path(self.app.project_path) / "ai_data" / "chat_history.sqlite"
        if not history.exists():
            return None
        try:
            conn = sqlite3.connect(f"{history.as_uri()}?mode=ro", uri=True)
            try:
                columns = {row[1] for row in conn.execute("PRAGMA table_info(chat_messages)")}
                # The Project tab can read history before AI initialization upgrades its schema.
                date_column = "COALESCE(NULLIF(chat_messages.date, ''), chats.date)" if "date" in columns else "chats.date"
                res = conn.execute(f"select chats.id, chats.name, chats.analysis_type, {date_column} as activity_date "
                                   "from chat_messages join chats on chats.id = chat_messages.chat_id "
                                   "where chat_messages.msg_type in ('user', 'ai', 'info', 'agent_status') "
                                   "order by activity_date desc, chat_messages.id desc limit 1").fetchone()
            finally:
                conn.close()
        except sqlite3.Error as err:
            logger.debug(str(err))
            return None
        if res is None:
            return None
        name = str(res[1] or "").strip()
        if self.ai_chat_window is not None:
            name = self.ai_chat_window._display_chat_name(res[1], res[2])
        return res[0], name or _("AI chat"), res[3]

    def show_recent_activity(self, activity: dict[str, tuple[str, str, Any, Optional[str]]]) -> None:
        """Fill and sort activity rows by date, placing undated entries last.

        Args:
            activity: Entries containing a title, detail, target and optional local timestamp.
        """

        rows = getattr(self, "recent_activity_rows", None)
        if not rows:
            return
        self.recent_activity_targets = {}
        for key, row in rows.items():
            entry = activity.get(key)
            row["row"].setVisible(entry is not None)
            if entry is None:
                continue
            title, detail, target = entry[:3]
            row["title"].setText(title)
            row["detail"].setText(detail)
            row["row"].setToolTip(f"{title}\n{detail}")
            row["row"].setAccessibleName(f"{title}, {detail}")
            self.recent_activity_targets[key] = target
        ordered_keys = sorted(self.recent_activity_targets,
                              key=lambda activity_key: activity[activity_key][3] or "", reverse=True)
        previous_row = None
        for position, key in enumerate(ordered_keys):
            activity_row = rows[key]["row"]
            self.ui.verticalLayout_recent_activity.insertWidget(position, activity_row)
            if previous_row is not None:
                QtWidgets.QWidget.setTabOrder(previous_row, activity_row)
            previous_row = activity_row
        self.ui.label_recent_activity_empty.setVisible(not self.recent_activity_targets)

    def open_recent_activity(self, key: str) -> None:
        """Open an activity and clear its focus highlight when returning to the Project tab.

        Args:
            key: Activity identifier from self.recent_activity_targets.
        """

        if self.app.conn is None or key not in self.recent_activity_targets:
            return
        # Qt remembers this neutral heading instead of restoring focus to the activated row.
        self.ui.label_recent_activity.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
        target = self.recent_activity_targets[key]
        if key == "coded":
            kind, file_id, pos0, pos1 = target[0], target[1], target[2], target[3]
            if kind == "text":  # PDFs are redirected to PDF coding
                self.text_coding(doc_id=file_id, doc_sel_start=pos0, doc_sel_end=pos1)
            elif kind == "image":
                self.image_coding()
            else:
                self.av_coding()
        elif key == "text_bookmark":
            self.text_coding()
            self.call_on_coding_widget(DialogCodeText, "go_to_bookmark")
        elif key == "av_bookmark":
            self.av_coding()
            self.call_on_coding_widget(DialogCodeAV, "go_to_bookmark")
        elif key == "journal":
            self.journals()
            self.select_journal(target)
        elif key == "ai_chat":
            self.open_ai_chat(target)

        destination = self.ui.tabWidget.currentWidget()
        if key == "journal":
            destination = self.journal_display
        elif key == "ai_chat" and self.ai_chat_window is not None:
            destination = self.ai_chat_window
        self.focus_project_navigation_destination(destination)

    def focus_project_navigation_destination(self, destination: Optional[QtWidgets.QWidget]) -> None:
        """Focus opened content, keeping any child that already has focus.

        Args:
            destination: Opened tab, sidebar or modeless dialog, if available.
        """

        if destination is None or not destination.isVisible():
            return
        focused_widget = QtWidgets.QApplication.focusWidget()
        if focused_widget is None or not (focused_widget is destination or destination.isAncestorOf(focused_widget)):
            focus_target = destination.focusWidget() or destination
            focus_target.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)

    def call_on_coding_widget(self, widget_class, method_name):
        """Call a method on the coding workspace of the given class, if it is open."""

        layout = self.ui.tab_coding.layout()
        if layout is None:
            return
        for i in range(layout.count()):
            widget = layout.itemAt(i).widget()
            if isinstance(widget, widget_class):
                try:
                    getattr(widget, method_name)()
                except Exception as err:  # e.g. media player not available
                    logger.warning(str(err))
                return

    def select_journal(self, jid):
        """Select a journal in the open journals window."""

        dialog = getattr(self, "journal_display", None)
        if dialog is None:
            return
        try:
            dialog.update_database_text()  # Keep the last typing of the journal being left
            table = dialog.ui.tableWidget
            for row in range(table.rowCount()):
                item = table.item(row, JID_COLUMN)
                if item is not None and item.text() == str(jid):
                    table.setCurrentCell(row, 0)
                    return
        except (RuntimeError, AttributeError) as err:
            logger.debug(str(err))

    def open_ai_chat(self, chat_id):
        """Show the AI Agent with the given chat selected."""

        self.ai_go_chat()
        if self.ai_chat_window is None:
            return
        index = self.ai_chat_window.find_chat_idx(chat_id)
        if index is not None:
            self.ai_chat_window._set_chat_list_current_row(index)

    def style_project_summary_tiles(self):
        """Apply theme colours and the font size to the project contents tiles."""

        tiles = getattr(self, "project_summary_tiles", None)
        if not tiles:
            return
        colors = self.project_panel_colors
        # Font through the stylesheet: the window font stylesheet would override setFont
        value_size = int(self.app.settings['fontsize']) + 2
        for tile in tiles.values():
            try:
                tile["icon"].setPixmap(qta.icon(tile["icon_name"], color=colors.get("highlight")).pixmap(18, 18))
            except Exception as err:
                logger.debug(str(err))
            tile["value"].setStyleSheet(
                f"color: {colors.get('text')}; font-size: {value_size}pt; font-weight: bold;")
            tile["caption"].setStyleSheet(f"color: {colors.get('secondary')};")

    def count_ai_chats(self) -> int:
        """Count saved AI conversations without loading AI or creating chat storage."""

        history = Path(self.app.project_path) / "ai_data" / "chat_history.sqlite"
        if not history.exists():
            return 0
        try:
            conn = sqlite3.connect(f"{history.as_uri()}?mode=ro", uri=True)
            try:
                return conn.execute("SELECT COUNT(*) FROM chats").fetchone()[0]
            finally:
                conn.close()
        except sqlite3.Error as err:
            logger.debug(str(err))
            return 0

    def update_project_summary_panel(self):
        """Show counts of files, cases, codes and more for the open project in the Project tab."""

        tiles = getattr(self, "project_summary_tiles", None)
        if not tiles:
            return
        if hasattr(self, "project_summary_events"):
            self.connect_project_summary_events()
        project_open = self.app.conn is not None
        counts = {}
        activity = {}
        text_files = pdf_files = image_files = av_files = 0
        if project_open:
            try:
                cur = self.app.conn.cursor()
                for key, sql in (("cases", "select count(caseid) from cases"),
                                 ("codes", "select count(cid) from code_name"),
                                 ("journals", "select count(jid) from journal")):
                    cur.execute(sql)
                    counts[key] = cur.fetchone()[0]
                pdf_files = len(self.app.get_pdf_filenames())
                text_files = len(self.app.get_text_filenames()) - pdf_files  # Text list includes PDFs
                image_files = len(self.app.get_image_filenames())
                av_files = len(self.app.get_av_filenames())
                counts["files"] = text_files + pdf_files + image_files + av_files
                counts["ai_chats"] = self.count_ai_chats()
                # Checking links touches the disk, so only after file changes, opening or closing
                activity = self.collect_recent_activity()
                if self.project_summary_check_links:
                    self.project_summary_bad_links = len(self.app.check_bad_file_links())
                    self.project_summary_missing_files = self.count_missing_project_files()
                    self.project_summary_check_links = False
            except Exception as err:  # Database busy or closing: keep the last values
                logger.debug(str(err))
                return
        else:
            self.project_summary_bad_links = 0
            self.project_summary_missing_files = 0
        self.project_summary_dirty = False
        bad_links = getattr(self, "project_summary_bad_links", 0) if project_open else 0
        missing_files = getattr(self, "project_summary_missing_files", 0) if project_open else 0
        self.ui.actionManage_bad_links_to_files.setEnabled(bool(bad_links))
        self.ui.label_project_summary_empty.setVisible(not project_open)
        self.ui.label_project_summary_files.setVisible(project_open)
        self.ui.label_project_summary_warning.setVisible(bool(bad_links or missing_files))
        self.show_recent_activity(activity if project_open else {})
        for key, tile in tiles.items():
            value = counts.get(key, 0)
            visible = project_open
            if key == "ai_chats":
                visible = project_open and (value > 0 or self.app.settings.get("ai_enable", "False") == "True")
            tile["tile"].setVisible(visible)
            tile["value"].setText(str(value))
            tile["tile"].setAccessibleName(f"{tile['caption_text']}: {value}")
        if not project_open:
            return
        # Each file type opens its coding workspace; types without files stay plain text
        link_color = self.project_panel_colors.get("secondary")
        parts = []
        for link, caption, count in (("text", _("Text"), text_files), ("pdf", _("PDF"), pdf_files),
                                     ("image", _("Images"), image_files), ("av", _("Audio/video"), av_files)):
            caption = html.escape(caption)
            if count:
                parts.append(f'<a href="{link}" style="color: {link_color};">{caption}: {count}</a>')
            else:
                parts.append(f"{caption}: {count}")
        self.ui.label_project_summary_files.setText(", ".join(parts))
        warnings = []
        if bad_links:
            warnings.append(html.escape(_("Linked files not found: {0}.").format(bad_links)) +
                            f' <a href="bad_links" style="color: #d9534f;">{html.escape(_("Manage links"))}</a>')
        if missing_files:
            warnings.append(html.escape(_("Files missing from the project folder: {0}.").format(missing_files)) +
                            f' <a href="missing_files" style="color: #d9534f;">{html.escape(_("Manage files"))}</a>')
        if warnings:
            self.ui.label_project_summary_warning.setText("<br>".join(warnings))

    def eventFilter(self, watched, event):
        """Make the project cards clickable and keep the recent projects combo from opening projects by accident."""

        if watched is getattr(self.ui, "comboBox_recent_projects", None):
            event_type = event.type()
            if event_type == QtCore.QEvent.Type.FocusIn and event.reason() == QtCore.Qt.FocusReason.PopupFocusReason:
                # Qt restores combo focus while the popup is still closing.
                QtCore.QTimer.singleShot(0, self.reset_recent_projects_focus)
            if not watched.view().isVisible():
                if event_type == QtCore.QEvent.Type.Wheel:
                    return True
                if event_type == QtCore.QEvent.Type.KeyPress:
                    navigation_keys = (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down, QtCore.Qt.Key.Key_PageUp,
                                       QtCore.Qt.Key.Key_PageDown, QtCore.Qt.Key.Key_Home, QtCore.Qt.Key.Key_End)
                    if event.key() in navigation_keys:
                        watched.showPopup()
                        return True
                    if event.text().strip():  # Typing would jump to a matching project and open it
                        return True
        handler = self.project_cards.get(watched)
        if handler is not None:
            event_type = event.type()
            if event_type == QtCore.QEvent.Type.MouseButtonRelease:
                if (event.button() == QtCore.Qt.MouseButton.LeftButton
                        and watched.rect().contains(event.position().toPoint())):
                    handler()
                    return True
            elif event_type == QtCore.QEvent.Type.KeyPress:
                if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter, QtCore.Qt.Key.Key_Space):
                    handler()
                    return True
        return super().eventFilter(watched, event)

    def set_action_log_visible(self, visible, persist=True):
        """Show the action log or the guide in the panel on the right of the Project tab."""

        stack = self.ui.stackedWidget_project
        stack.setCurrentWidget(self.ui.textEdit if visible else self.ui.textBrowser_project)
        self.action_log_visible = visible
        button = self.ui.pushButton_action_log
        if button.isChecked() != visible:
            button.blockSignals(True)
            button.setChecked(visible)
            button.blockSignals(False)
        if visible:
            self.ui.textEdit.verticalScrollBar().setValue(self.ui.textEdit.verticalScrollBar().maximum())
        if visible and persist and not self.ui.frame_log_panel.isVisibleTo(self):
            self.set_side_panel_visible(True)  # Menu actions that write to the log bring the panel back
        self.update_side_panel_header()

    def set_side_panel_visible(self, visible, persist=True):
        """Show or hide the action log column of the Project tab."""

        self.ui.frame_log_panel.setVisible(visible)
        self.ui.pushButton_show_side_panel.setVisible(not visible)
        if persist:
            self.app.settings['project_side_panel'] = 'True' if visible else 'False'
            self.app.write_config_ini(self.app.settings, self.app.ai_models)

    def update_side_panel_header(self):
        """Title and toggle button of the panel on the right, for the page it shows."""

        log_shown = getattr(self, "action_log_visible", True)
        self.ui.label_log_title.setText(_("Action log") if log_shown else _("Guide"))
        tooltip = _("Show the guide") if log_shown else _("Show the action log")
        self.ui.pushButton_action_log.setToolTip(tooltip)
        self.ui.pushButton_action_log.setAccessibleName(tooltip)
        try:
            icon_name = 'mdi6.book-open-page-variant-outline' if log_shown else 'mdi6.text-box-outline'
            self.ui.pushButton_action_log.setIcon(qta.icon(icon_name))
        except Exception as err:
            logger.debug(str(err))

    def project_summary_requested(self):
        """Project summary from the menu: make sure the log is visible before writing to it."""

        self.set_action_log_visible(True)
        self.project_summary_report()

    def fill_recent_projects_menu_actions(self):
        """ Get the recent projects from the .qualcoder txt file.
        Add up to five recent projects to the menu. """

        self.recent_projects = self.app.read_previous_project_paths()
        self.fill_recent_projects_list()
        if len(self.recent_projects) == 0:
            return
        # Removes the qtdesigner default action. Also clears the section when a project is closed
        # so that the options for recent projects can be updated
        self.ui.menuOpen_Recent_Project.clear()
        for i, r in enumerate(self.recent_projects):
            display_name = r
            if len(r.split("|")) == 2:
                display_name = r.split("|")[1]
            if i == 0:
                action0 = QtGui.QAction(display_name, self)
                self.ui.menuOpen_Recent_Project.addAction(action0)
                action0.triggered.connect(self.project0)
            if i == 1:
                action1 = QtGui.QAction(display_name, self)
                self.ui.menuOpen_Recent_Project.addAction(action1)
                action1.triggered.connect(self.project1)
            if i == 2:
                action2 = QtGui.QAction(display_name, self)
                self.ui.menuOpen_Recent_Project.addAction(action2)
                action2.triggered.connect(self.project2)
            if i == 3:
                action3 = QtGui.QAction(display_name, self)
                self.ui.menuOpen_Recent_Project.addAction(action3)
                action3.triggered.connect(self.project3)
            if i == 4:
                action4 = QtGui.QAction(display_name, self)
                self.ui.menuOpen_Recent_Project.addAction(action4)
                action4.triggered.connect(self.project4)
            if i == 5:
                action5 = QtGui.QAction(display_name, self)
                self.ui.menuOpen_Recent_Project.addAction(action5)
                action5.triggered.connect(self.project5)

    def project0(self):
        self.open_project(self.recent_projects[0])

    def project1(self):
        self.open_project(self.recent_projects[1])

    def project2(self):
        self.open_project(self.recent_projects[2])

    def project3(self):
        self.open_project(self.recent_projects[3])

    def project4(self):
        self.open_project(self.recent_projects[4])

    def project5(self):
        self.open_project(self.recent_projects[5])

    def hide_menu_options(self):
        """ No project opened, hide most menu options.
         Enable project import options.
         Called by init and by close_project. """

        # Project menu
        self.ui.actionClose_Project.setEnabled(False)
        self.ui.actionProject_Memo.setEnabled(False)
        self.ui.actionProject_Exchange_Export.setEnabled(False)
        self.ui.actionREFI_Codebook_export.setEnabled(False)
        self.ui.actionREFI_Codebook_import.setEnabled(False)
        self.ui.actionREFI_QDA_Project_import.setEnabled(True)
        self.ui.actionRQDA_Project_import.setEnabled(True)
        self.ui.actionTaguette_import.setEnabled(True)
        self.ui.actionSonal_import.setEnabled(True)
        self.ui.actionExport_codebook.setEnabled(False)
        self.ui.actionImport_plain_text_codes_list.setEnabled(False)
        # Manage menu
        self.ui.actionManage_files.setEnabled(False)
        self.ui.actionManage_journals.setEnabled(False)
        self.ui.actionManage_memos.setEnabled(False)
        self.ui.actionManage_cases.setEnabled(False)
        self.ui.actionManage_attributes.setEnabled(False)
        self.ui.actionImport_survey_2.setEnabled(False)
        self.ui.actionManage_bad_links_to_files.setEnabled(False)
        self.ui.actionManage_references.setEnabled(False)
        # Coding menu
        self.ui.actionCodes.setEnabled(False)
        self.ui.actionCode_image.setEnabled(False)
        self.ui.actionCode_audio_video.setEnabled(False)
        self.ui.actionCode_pdf.setEnabled(False)
        self.ui.actionColour_scheme.setEnabled(False)
        self.ui.actionCode_organiser.setEnabled(False)
        self.ui.actionSegment_links.setEnabled(False)
        # Analysis menu
        self.ui.actionCoding_reports.setEnabled(False)
        self.ui.actionCode_co_occurrence.setEnabled(False)
        self.ui.actionCode_relations.setEnabled(False)
        self.ui.actionText_segments_by_codes.setEnabled(False)
        self.ui.actionText_statistics.setEnabled(False)
        self.ui.actionView_Graph.setEnabled(False)
        # Reports menu
        self.ui.actionCoding_comparison.setEnabled(False)
        self.ui.actionCoding_comparison_by_file.setEnabled(False)
        self.ui.actionCode_frequencies.setEnabled(False)
        self.ui.actionCode_text_exact_matches.setEnabled(False)
        self.ui.actionCode_comparison_table.setEnabled(False)
        self.ui.actionSQL_statements.setEnabled(False)
        self.ui.actionFile_summary.setEnabled(False)
        self.ui.actionCode_summary.setEnabled(False)
        self.ui.actionCategories.setEnabled(False)
        self.ui.actionCharts.setEnabled(False)
        # Help menu
        self.ui.actionSpecial_functions.setEnabled(False)
        self.update_ai_menu_options()

    def show_menu_options(self):
        """ Project opened, show most menu options.
         Disable project import options. """

        # Project menu
        self.ui.actionClose_Project.setEnabled(True)
        self.ui.actionProject_Memo.setEnabled(True)
        self.ui.actionProject_Exchange_Export.setEnabled(True)
        self.ui.actionREFI_Codebook_export.setEnabled(True)
        self.ui.actionREFI_Codebook_import.setEnabled(True)
        self.ui.actionREFI_QDA_Project_import.setEnabled(True)
        self.ui.actionRQDA_Project_import.setEnabled(True)
        self.ui.actionSonal_import.setEnabled(True)
        self.ui.actionExport_codebook.setEnabled(True)
        self.ui.actionImport_plain_text_codes_list.setEnabled(True)
        # Manage menu
        self.ui.actionManage_files.setEnabled(True)
        self.ui.actionManage_journals.setEnabled(True)
        self.ui.actionManage_memos.setEnabled(True)
        self.ui.actionManage_cases.setEnabled(True)
        self.ui.actionManage_attributes.setEnabled(True)
        self.ui.actionImport_survey_2.setEnabled(True)
        self.ui.actionManage_references.setEnabled(True)
        # Coding menu
        self.ui.actionCodes.setEnabled(True)
        self.ui.actionCode_image.setEnabled(True)
        self.ui.actionCode_audio_video.setEnabled(True)
        self.ui.actionCode_pdf.setEnabled(True)
        self.ui.actionColour_scheme.setEnabled(True)
        self.ui.actionCode_organiser.setEnabled(True)
        self.ui.actionSegment_links.setEnabled(True)
        # Analysis menu
        self.ui.actionCoding_reports.setEnabled(True)
        self.ui.actionCode_co_occurrence.setEnabled(True)
        self.ui.actionCode_relations.setEnabled(True)
        self.ui.actionCode_text_exact_matches.setEnabled(True)
        self.ui.actionText_segments_by_codes.setEnabled(True)
        self.ui.actionText_statistics.setEnabled(True)
        self.ui.actionView_Graph.setEnabled(True)
        # Reports menu
        self.ui.actionCoding_comparison.setEnabled(True)
        self.ui.actionCoding_comparison_by_file.setEnabled(True)
        self.ui.actionCode_comparison_table.setEnabled(True)
        self.ui.actionCode_frequencies.setEnabled(True)
        self.ui.actionSQL_statements.setEnabled(True)
        self.ui.actionFile_summary.setEnabled(True)
        self.ui.actionCode_summary.setEnabled(True)
        self.ui.actionCategories.setEnabled(True)
        self.ui.actionCharts.setEnabled(True)
        # Help menu
        self.ui.actionSpecial_functions.setEnabled(True)
        self.update_ai_menu_options()

    def update_ai_menu_options(self):
        """Refresh all AI-related menu and widget enablement from current app state."""

        project_open = str(getattr(self.app, 'project_name', '')).strip() != ''
        ai_enabled = self.app.settings.get('ai_enable', 'False') == 'True'
        ai_actions_enabled = project_open and ai_enabled

        self.ui.actionAI_Edit_Project_Memo.setEnabled(project_open)
        self.ui.actionAI_Rebuild_internal_memory.setEnabled(ai_actions_enabled)
        self.ui.actionAI_Agent.setEnabled(ai_actions_enabled)
        self.ui.actionAI_Agent_Sidebar.setEnabled(ai_actions_enabled)
        self.ui.actionAI_Search_and_Coding.setEnabled(ai_actions_enabled)
        self.ui.actionAI_assisted_coding.setEnabled(ai_actions_enabled)
        self.ui.actionAI_topic_exploration.setEnabled(ai_actions_enabled)
        self.ui.actionAI_text_analysis.setEnabled(ai_actions_enabled)
        self.ui.actionAI_code_analysis.setEnabled(ai_actions_enabled)
        self.ui.actionCheck_project_AI_readiness.setEnabled(ai_actions_enabled)
        self.ui.actionAsk_the_AI_Agent.setEnabled(ai_actions_enabled)

        if self.ai_chat_tab_sidebar_button is not None:
            self.ai_chat_tab_sidebar_button.setEnabled(ai_actions_enabled)

        for widget in self.findChildren(QtWidgets.QWidget):
            updater = getattr(widget, "update_ai_menu_options", None)
            if callable(updater):
                updater()

    def keyPressEvent(self, event):
        """ Used to open top level menus. """

        key = event.key()
        mods = QtWidgets.QApplication.keyboardModifiers()
        if mods & QtCore.Qt.KeyboardModifier.AltModifier and key == QtCore.Qt.Key.Key_1:
            self.ui.menuProject.popup(QtGui.QCursor.pos())
        if mods & QtCore.Qt.KeyboardModifier.AltModifier and key == QtCore.Qt.Key.Key_2:
            self.ui.menuFiles_and_Cases.popup(QtGui.QCursor.pos())
        if mods & QtCore.Qt.KeyboardModifier.AltModifier and key == QtCore.Qt.Key.Key_3:
            self.ui.menuCoding.popup(QtGui.QCursor.pos())
        if mods & QtCore.Qt.KeyboardModifier.AltModifier and key == QtCore.Qt.Key.Key_4:
            self.ui.menuReports.popup(QtGui.QCursor.pos())
        if mods & QtCore.Qt.KeyboardModifier.AltModifier and key == QtCore.Qt.Key.Key_5:
            self.ui.menuHelp.popup(QtGui.QCursor.pos())

    def text_segments_codes_table(self):
        """ Show table of text segments (rows) by codes (columns). """

        self.ui.textBrowser_reports.hide()
        ui = DialogCodesBySegments(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_sql(self):
        """ Run SQL statements on database. """

        self.ui.textBrowser_reports.hide()
        ui = DialogSQL(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def text_stats(self):
        """ Text statistics in the style of IRaMuTeQ (corpus, descending statistics,
        specificities, correspondence analysis, similarity graph, Reinert classification,
        IRaMuTeQ export) on the coded segments or whole documents of the project. """

        self.ui.textBrowser_reports.hide()
        ui = DialogTextStats(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_coding_comparison(self):
        """ Compare two or more coders across all text files using Cohens Kappa. """

        self.ui.textBrowser_reports.hide()
        ui = DialogReportCoderComparisons(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_comparison_table(self):
        self.ui.textBrowser_reports.hide()
        ui = DialogReportComparisonTable(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_compare_coders_by_file(self):
        """ Compare two coders selection by file - text, A/V or image. """

        self.ui.textBrowser_reports.hide()
        ui = DialogCompareCoderByFile(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_code_frequencies(self):
        """ Show code frequencies overall and by coder. """

        self.ui.textBrowser_reports.hide()
        ui = DialogReportCodeFrequencies(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_code_relations(self):
        """ Show code relations in text files. """

        self.ui.textBrowser_reports.hide()
        ui = DialogReportRelations(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def co_occurence(self):
        """ Show overlapping codes in text files. """

        self.ui.textBrowser_reports.hide()
        ui = DialogReportCooccurrence(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_exact_text_matches(self):
        """ Show exact text coding matches in text files. """

        self.ui.textBrowser_reports.hide()
        ui = DialogReportExactTextMatches(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_coding(self):
        """ Report on coding and categories. """

        self.ui.textBrowser_reports.hide()
        ui = DialogReportCodes(self.app, self.ui.textEdit, self.ui.tab_coding)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_file_summary(self):
        """ Report on file details. """

        self.ui.textBrowser_reports.hide()
        ui = DialogReportFileSummary(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def report_code_summary(self):
        """ Report on code details. """

        self.ui.textBrowser_reports.hide()
        ui = DialogReportCodeSummary(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def view_graph_original(self):
        """ Show list or acyclic graph of codes and categories. """

        self.ui.textBrowser_reports.hide()
        ui = ViewGraph(self.app)
        ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def view_charts(self):
        """ Show charts of codes and categories. """

        self.ui.textBrowser_reports.hide()
        ui = ViewCharts(self.app)
        ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.tab_layout_helper(self.ui.tab_reports, ui)

    def help(self):
        """ Display manual in browser. """

        self.app.help_wiki("")

    def display_menu_key_shortcuts(self):
        self.set_action_log_visible(True)
        self.ui.textEdit.append(menu_shortcuts_display)
        self.ui.textEdit.append(coding_shortcuts_display)
        self.ui.tabWidget.setCurrentWidget(self.ui.tab_action_log)
        
    def init_action_log(self) -> None:
        """Set up paragraph spacing and clickable links in the action log."""

        self.ui.textEdit.setOpenLinks(False)
        self.ui.textEdit.anchorClicked.connect(self.action_log_link_clicked)
        self.ui.textEdit.document().setDefaultStyleSheet("p {margin-top: 0; margin-bottom: 8px;}")
        self.ui.textEdit.document().setDocumentMargin(8)

    def action_log_link_clicked(self, url: QtCore.QUrl) -> None:
        """Open backup folders, websites or QualCoder actions from the log.

        Args:
            url: Link activated in the action log.
        """

        if url.isLocalFile():
            QtGui.QDesktopServices.openUrl(url)
        else:
            self.handle_placeholder_link(url)

    def action_log_scroll_bottom(self):
        """Scroll the action log to the bottom to show new entries."""
        self.ui.textEdit.verticalScrollBar().setValue(self.ui.textEdit.verticalScrollBar().maximum())

    def about(self):
        """ About dialog. """

        ui = DialogInformation(self.app, "About", "")
        ui.exec()

    def special_functions(self):
        """ User requested special functions dialog. """

        ui = DialogSpecialFunctions(self.app, self.ui.textEdit, self.ui.tab_coding)
        ui.exec()
        if ui.projects_merged:
            self.tab_layout_helper(self.ui.tab_manage, None)
            self.tab_layout_helper(self.ui.tab_coding, None)
            self.tab_layout_helper(self.ui.tab_reports, None)
            self.project_summary_report()

    def manage_attributes(self):
        """ Create, edit, delete, rename attributes. """

        self.ui.textBrowser_manage.hide()
        ui = DialogManageAttributes(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_manage, ui)

    def manage_references(self):
        """ Manage references. Import references. Edit references.
        Link/unlink references to files. """

        ui = DialogReferenceManager(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_manage, ui)

    def import_plain_text_codes(self):
        """ Import a plain text or csv codebook. Tab separates the code path from its memo.
        category>>code assigns a code to a category, code>>>subcode nests a code under a code.
        """

        ImportPlainTextCodes(self.app, self.ui.textEdit)

    def import_survey(self):
        """ Import survey flat sheet: csv file or xlsx.
        Create cases and assign attributes to cases.
        Identify qualitative questions and assign these data to the source table for
        coding and review. Modal dialog. """

        self.ui.textBrowser_manage.hide()
        ui = DialogImportSurvey(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_manage, ui)

    def manage_cases(self):
        """ Create, edit, delete, rename cases, add cases to files or parts of
        files, add memos to cases. """

        self.ui.textBrowser_manage.hide()
        ui = DialogCases(self.app, self.ui.textEdit)
        self.tab_layout_helper(self.ui.tab_manage, ui)

    def manage_files(self):
        """ Create text files or import files from odt, docx, html and
        plain text. Rename, delete and add memos to files.
        """

        self.ui.textBrowser_manage.hide()
        ui = DialogManageFiles(self.app, self.ui.textEdit, self.ui.tab_coding, self.ui.tab_reports, self)
        self.tab_layout_helper(self.ui.tab_manage, ui)

    def manage_bad_file_links(self):
        """ Fix any bad links to files.
        File names must match but paths can be different. """

        self.ui.textBrowser_manage.hide()
        ui = DialogManageLinks(self.app, self.ui.textEdit, self.ui.tab_coding)
        self.tab_layout_helper(self.ui.tab_manage, ui)
        bad_links = self.app.check_bad_file_links()
        if not bad_links:
            self.ui.actionManage_bad_links_to_files.setEnabled(False)

    def segment_links(self):
        """ View and edit links between coded segments.
        Own window with a taskbar entry, so it stays open while going to segments in the Coding tab. """

        window = self.segment_links_window
        try:
            if window is not None:  # Already open: restore it if minimized and bring it forward
                if window.isMinimized():
                    window.showNormal()
                window.show()
                window.raise_()
                window.activateWindow()
                return
        except RuntimeError:  # Deleted on close
            pass
        ui = DialogManageSegmentLinks(self.app, self.ui.textEdit, self)
        ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.segment_links_window = ui
        ui.show()

    def close_segment_links(self):
        """ Close the segment links window, saving its pending edits while the project is open. """

        window = self.segment_links_window
        self.segment_links_window = None
        if window is not None:
            try:
                window.close()
            except RuntimeError:
                pass

    def manage_memos(self, memo_type=None, memo_id=None):
        """ View, edit, link and export all memos.
        Own window with a taskbar entry, so it stays open while going to coded segments in the Coding tab.
        Args:
            memo_type : memo owner type ('file', 'code', ...) to show at once, or None
            memo_id : id of that memo owner
        """

        window = self.memo_manager_window
        try:
            if window is not None:  # Already open: restore it if minimized and bring it forward
                if window.isMinimized():
                    window.showNormal()
                window.show()
                window.raise_()
                window.activateWindow()
        except RuntimeError:  # Deleted on close
            window = None
        if window is None:
            window = DialogManageMemos(self.app, self.ui.textEdit, self)
            window.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
            self.memo_manager_window = window
            window.show()
        if isinstance(memo_type, str):  # The menu action passes its checked state instead
            window.select_memo(memo_type, memo_id)

    def close_memo_manager(self):
        """ Close the memo manager, saving its pending edits while the project is open. """

        window = self.memo_manager_window
        self.memo_manager_window = None
        if window is not None:
            try:
                window.close_with_project()
            except RuntimeError:
                pass

    def journals(self):
        """ Create and edit journals.
        From version 3.4 in a non-modal window.
        An open journals window is brought forward instead of opening another. """

        window = self.journal_display
        try:
            if window is not None and window.isVisible():
                if window.isMinimized():
                    window.showNormal()
                window.raise_()
                window.activateWindow()
                return
        except RuntimeError:  # Deleted on close
            pass
        ui = DialogJournals(self.app, self.ui.textEdit)
        ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.journal_display = ui
        ui.show()

    def close_journals(self):
        """ Close the journals window, saving its pending text while the project is open. """

        window = self.journal_display
        self.journal_display = None
        if window is not None:
            try:
                window.close_with_project()
            except RuntimeError:
                pass

    def text_coding(self, task: str = 'documents', doc_id: Optional[int] = None,
                    doc_sel_start: int = 0, doc_sel_end: int = 0,
                    doc_ids: Optional[list[int]] = None) -> None:
        """Show text coding, reusing the open dialog to preserve its context.

        Args:
            task: "documents": The default, shows the tab with the text documents
                  "ai_search": Shows the tab "AI Search"
            doc_id: If not None and task = "documents", this document will be loaded in the coding window
            doc_sel_start: The character-position of the beginning of the selection in the coding window
            doc_sel_end: The end of the selection
            doc_ids: Optional list of file ids; with task = "mark_speakers" they become
                the preselected files in the Mark speakers dialog (multi-selection from
                Manage files).
        """

        files = self.app.get_text_filenames()
        # Central redirection: if the referred document is a PDF, open the PDF coding
        # view. Covers all callers at once: mark speakers from Manage files, AI chat
        # internal references and qualcoder:// links (PDFs no longer load in code_text).
        if doc_id is not None:
            cur = self.app.conn.cursor()
            cur.execute("select mediapath from source where id=?", [int(doc_id)])
            res_mp = cur.fetchone()
            if res_mp is not None and res_mp[0] is not None and res_mp[0].lower().endswith(".pdf"):
                self.pdf_coding(task=task, doc_id=doc_id,
                                doc_sel_start=doc_sel_start, doc_sel_end=doc_sel_end)
                return
        if len(files) > 0:
            self.ui.textBrowser_coding.hide()
            ui = None
            contents = self.ui.tab_coding.layout()
            if contents is not None:
                for i in range(contents.count()):
                    widget = contents.itemAt(i).widget()
                    if not isinstance(widget, DialogCodeText):
                        continue
                    try:
                        widget.objectName()  # Detect a deleted C++ object.
                    except RuntimeError:
                        continue
                    ui = widget
                    break
            if ui is None:
                ui = DialogCodeText(self.app, self.ui.textEdit, self.ui.tab_reports)
                ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
                if not self.tab_layout_helper(self.ui.tab_coding, ui):
                    return
            else:
                self.ui.tabWidget.setCurrentWidget(self.ui.tab_coding)
            if task == 'documents':
                ui.ui.tabWidget.setCurrentWidget(ui.ui.tab_docs)
                if doc_id is not None:
                    ui.open_doc_selection(doc_id, doc_sel_start, doc_sel_end)
            elif task == 'ai_search':
                ui.ui.tabWidget.setCurrentWidget(ui.ui.tab_ai)
            elif task == 'mark_speakers':
                ui.ui.tabWidget.setCurrentWidget(ui.ui.tab_docs)
                if doc_id is not None:
                    ui.open_doc_selection(doc_id, doc_sel_start, doc_sel_end)
                    ui.mark_speakers(preselected_ids=doc_ids)                               
        else:
            msg = _("This project contains no text files.")
            Message(self.app, _('No text files'), msg).exec()

    def pdf_coding(self, task='documents', doc_id=None, doc_sel_start=0, doc_sel_end=0):
        """ Create edit and delete codes. Apply and remove codes  to the pdf
        text in imported pdf files.
        Signature equivalent to text_coding, to receive its redirections when the
        referred document is a PDF (mark speakers, AI chat references,
        qualcoder:// links).
        Args:
            task: "documents": the default. "mark_speakers": opens the Mark Speakers
                  dialog for doc_id after loading it.
            doc_id: If not None, this document will be loaded in the pdf coding window
            doc_sel_start: The character-position of the beginning of the selection
            doc_sel_end: The end of the selection
        """

        files = self.app.get_pdf_filenames()
        if len(files) > 0:
            existing = None
            contents = self.ui.tab_coding.layout()
            if contents is not None:
                for i in range(contents.count()):
                    widget = contents.itemAt(i).widget()
                    if isinstance(widget, DialogCodePdf):
                        try:
                            widget.ui.treeWidget.objectName()  # Detects a deleted C++ object.
                        except RuntimeError:
                            continue
                        existing = widget
                        break
            if existing is not None:
                self.ui.tabWidget.setCurrentWidget(self.ui.tab_coding)
                if doc_id is not None:
                    existing.open_doc_selection(doc_id, doc_sel_start, doc_sel_end)
                    if task == 'mark_speakers':
                        existing.mark_speakers()
                return
            self.ui.textBrowser_coding.hide()
            ui = DialogCodePdf(self.app, self.ui.textEdit, self.ui.tab_reports)
            ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
            if not self.tab_layout_helper(self.ui.tab_coding, ui):
                return
            if doc_id is not None:
                ui.open_doc_selection(doc_id, doc_sel_start, doc_sel_end)
                if task == 'mark_speakers':
                    # DialogSpeakers works on the DB; it only requires file_ loaded.
                    ui.mark_speakers()
        else:
            msg = _("This project contains no pdf files.")
            Message(self.app, _('No pdf files'), msg).exec()

    def image_coding(self):
        """ Create edit and delete codes. Apply and remove codes to the image (or regions)
        """

        image_files = self.app.get_image_filenames()
        pdf_files = self.app.get_pdf_filenames()

        if len(image_files) + len(pdf_files) > 0:
            self.ui.textBrowser_coding.hide()
            ui = DialogCodeImage(self.app, self.ui.textEdit, self.ui.tab_reports)
            ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
            self.tab_layout_helper(self.ui.tab_coding, ui)
        else:
            msg = _("This project contains no image files.")
            Message(self.app, _('No image files'), msg).exec()

    def av_coding(self):
        """ Create edit and delete codes. Apply and remove codes to segments of the
        audio or video file. Added try block in case VLC bindings do not work. """

        files = self.app.get_av_filenames()
        if len(files) == 0:
            msg = _("This project contains no audio/video files.")
            Message(self.app, _('No a/v files'), msg).exec()
            return
        if not vlc and self.app.settings.get('av_player', 'vlc') != 'qt':
            # Without python-vlc the Qt Multimedia backend still works: switch to
            # it instead of blocking A/V coding.
            self.app.settings['av_player'] = 'qt'
            self.app.write_config_ini(self.app.settings, self.app.ai_models)
        self.ui.textBrowser_coding.hide()
        try:
            ui = DialogCodeAV(self.app, self.ui.textEdit, self.ui.tab_reports)
            ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
            self.tab_layout_helper(self.ui.tab_coding, ui)
        except Exception as err:
            logger.debug(str(err))
            Message(self.app, _("A/V Coding"), str(err), "warning").exec()

    def code_color_scheme(self):
        """ Edit code color scheme. """

        ui = DialogCodeColorScheme(self.app, self.ui.textEdit)
        ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.tab_layout_helper(self.ui.tab_coding, ui)

    def code_organiser(self):
        """ Organise codes structure. """

        # Ask before building: a new organiser resets the shared model
        if not self.confirm_leave_unsaved([self.ui.tab_reports, self.ui.tab_coding]):
            return
        ui = CodeOrganiser(self.app, self.ui.textEdit)
        ui.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.tab_layout_helper(self.ui.tab_reports, None)
        self.tab_layout_helper(self.ui.tab_coding, ui, confirm=False)

    def ai_chat(self):
        """Initialize AI chat and place it in tab or sidebar based on settings."""

        from qualcoder.ai_chat import DialogAIChat

        self.ai_chat_window = DialogAIChat(self.app, self.ui.textEdit, self)
        if self.app.project_path != "":
            # A project may have been restored before the Qt event loop started,
            # while the AI modules were still loading in the background.
            self.ai_chat_window.init_ai_chat()
        sidebar_mode = self.app.settings.get('ai_chat_sidebar', 'False') == 'True'
        self.set_ai_chat_sidebar_mode(sidebar_mode, persist=False)

    def _setup_ai_chat_tab_sidebar_button(self, rail_mode=False):
        """Add a small button in the AI chat tab to move the chat into sidebar view.

        In the left icon column the button goes under the icon, otherwise beside the title.
        """

        tab_index = self.ui.tabWidget.indexOf(self.ui.tab_ai_agent)
        if tab_index < 0:
            return
        tab_bar = self.ui.tabWidget.tabBar()
        if not rail_mode:
            tab_label = QtWidgets.QWidget(tab_bar)
            tab_label.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            tab_label.setStyleSheet("QWidget {background-color: transparent; border: none;}")
            tab_label_layout = QtWidgets.QHBoxLayout(tab_label)
            tab_label_layout.setContentsMargins(0, 0, 0, 0)
            tab_label_layout.setSpacing(4)
            icon_label = QtWidgets.QLabel(tab_label)
            icon_label.setStyleSheet("background-color: transparent; border: none;")
            icon = tab_bar.tabIcon(tab_index)
            if not icon.isNull():
                icon_label.setPixmap(icon.pixmap(16, 16))
                tab_label_layout.addWidget(icon_label)
            text_label = QtWidgets.QLabel(_('AI Agent'), tab_label)
            text_label.setStyleSheet("background-color: transparent; border: none;")
            tab_label_layout.addWidget(text_label)
            tab_label_layout.addStretch()
            tab_bar.setTabText(tab_index, "")
            tab_bar.setTabIcon(tab_index, QtGui.QIcon())
            tab_bar.setTabToolTip(tab_index, _('AI Agent'))
            tab_bar.setTabButton(
                tab_index, QtWidgets.QTabBar.ButtonPosition.LeftSide, tab_label
            )
            self.ai_chat_tab_label = tab_label
        button = QtWidgets.QToolButton(tab_bar)
        button.setAutoRaise(True)
        button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.setToolTip(_('Move AI Agent to sidebar view'))
        button.setFixedSize(16, 16)
        button.setStyleSheet(
            "QToolButton {background-color: transparent; border: none; padding: 0px;}"
            "QToolButton:hover {background-color: transparent; border: 1px solid #8a8a8a; border-radius: 3px;}"
            "QToolButton:pressed {background-color: transparent; border: 1px solid #707070; border-radius: 3px;}"
        )
        icon_color = tab_bar.tabTextColor(tab_index)
        if not icon_color.isValid():
            icon_color = tab_bar.palette().color(QtGui.QPalette.ColorRole.WindowText)
        try:
            button.setIcon(qta.icon('mdi6.arrow-right-bold-outline', color=icon_color))
            button.setIconSize(QtCore.QSize(12, 12))
        except Exception:
            button.setText(">")
        button.clicked.connect(self.open_ai_chat_sidebar_from_tab_button)

        self.ai_chat_tab_sidebar_button = button
        if rail_mode:
            self.main_tab_rail.attach_button_below_icon(self.ui.tab_ai_agent, button)
        else:
            tab_bar.setTabButton(tab_index, QtWidgets.QTabBar.ButtonPosition.RightSide, button)
        self._sync_ai_chat_tab_widget_visibility()

    def apply_main_tabs_position(self):
        """Show the main tabs on top or as an icon-only column on the left, as chosen in Settings."""

        left = self.app.settings.get('main_tabs_position', 'top') == 'left'
        self._remove_ai_chat_tab_widgets()
        self.main_tab_rail.set_enabled(left)
        self._setup_ai_chat_tab_sidebar_button(rail_mode=left)
        self.place_help_settings_buttons(left)

    def build_help_settings_buttons(self):
        """Help and Settings buttons shown next to the main tabs."""

        self.tab_tools = QtWidgets.QWidget(self.ui.tabWidget)
        self.tab_tools_layout = QtWidgets.QBoxLayout(QtWidgets.QBoxLayout.Direction.TopToBottom, self.tab_tools)
        self.tab_tools_layout.setContentsMargins(0, 0, 0, 0)
        self.tab_tools_layout.setSpacing(4)
        self.tab_tool_buttons = []
        self.context_help = ContextHelp(self)
        for icon_name, tooltip, handler in (("mdi6.help-circle-outline", _("Help for this tab"), self.context_help.open_current),
                                            ("mdi6.cog-outline", _("Settings"), self.change_settings)):
            button = QtWidgets.QToolButton(self.tab_tools)
            button.setAutoRaise(True)
            button.setToolTip(tooltip)
            button.setAccessibleName(tooltip)
            button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            button.setProperty("tab_tool_icon", icon_name)
            button.clicked.connect(lambda _checked=False, h=handler: h())
            self.tab_tools_layout.addWidget(button)
            self.tab_tool_buttons.append(button)

    def place_help_settings_buttons(self, rail_mode):
        """Bottom of the left icon column, or the right corner of the top tabs."""

        if not hasattr(self, "tab_tools"):
            self.build_help_settings_buttons()
        size = 40 if rail_mode else 28
        color = self.ui.textEdit.viewport().palette().color(QtGui.QPalette.ColorRole.Text).name()
        for button in self.tab_tool_buttons:
            button.setFixedSize(size, size)
            button.setIconSize(QtCore.QSize(size - 16, size - 16) if rail_mode else QtCore.QSize(18, 18))
            try:
                button.setIcon(qta.icon(button.property("tab_tool_icon"), color=color))
            except Exception as err:
                logger.debug(str(err))
        if rail_mode:
            self.ui.tabWidget.setCornerWidget(None, QtCore.Qt.Corner.TopRightCorner)
            self.tab_tools_layout.setDirection(QtWidgets.QBoxLayout.Direction.TopToBottom)
            self.main_tab_rail.set_footer(self.tab_tools)
        else:
            self.main_tab_rail.set_footer(None)
            self.tab_tools_layout.setDirection(QtWidgets.QBoxLayout.Direction.LeftToRight)
            self.ui.tabWidget.setCornerWidget(self.tab_tools, QtCore.Qt.Corner.TopRightCorner)
            self.tab_tools.show()

    def _remove_ai_chat_tab_widgets(self):
        """Take the custom label and sidebar button off the AI Agent tab."""

        tab_index = self.ui.tabWidget.indexOf(self.ui.tab_ai_agent)
        if tab_index < 0:
            return
        tab_bar = self.ui.tabWidget.tabBar()
        self.main_tab_rail.detach_button_below_icon(self.ui.tab_ai_agent)
        tab_bar.setTabButton(tab_index, QtWidgets.QTabBar.ButtonPosition.LeftSide, None)
        tab_bar.setTabButton(tab_index, QtWidgets.QTabBar.ButtonPosition.RightSide, None)
        had_label = self.ai_chat_tab_label is not None
        for widget in (self.ai_chat_tab_label, self.ai_chat_tab_sidebar_button):
            if widget is not None:
                widget.deleteLater()
        self.ai_chat_tab_label = None
        self.ai_chat_tab_sidebar_button = None
        if had_label:
            # The label replaced the tab title and icon, so put them back
            tab_bar.setTabText(tab_index, _('AI Agent'))
            tab_bar.setTabIcon(tab_index, self.ai_tab_icon)
            tab_bar.setTabToolTip(tab_index, "")

    def _setup_main_tab_context_menu(self):
        """Offer the AI sidebar switch from a right-click on the AI Agent tab."""

        tab_bar = self.ui.tabWidget.tabBar()
        tab_bar.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        tab_bar.customContextMenuRequested.connect(self._main_tab_context_menu)

    def _main_tab_context_menu(self, position):
        """Show the context menu for the main tab rail."""

        tab_bar = self.ui.tabWidget.tabBar()
        if self.ui.tabWidget.widget(tab_bar.tabAt(position)) != self.ui.tab_ai_agent:
            return
        menu = QtWidgets.QMenu(self)
        action_sidebar = menu.addAction(_('Move AI Agent to sidebar view'))
        action_sidebar.setEnabled(self.ui.actionAI_Agent_Sidebar.isEnabled())
        chosen = menu.exec(tab_bar.mapToGlobal(position))
        menu.deleteLater()
        if chosen == action_sidebar:
            self.open_ai_chat_sidebar_from_tab_button()

    def _sync_ai_chat_tab_widget_visibility(self):
        """Keep custom AI tab widgets hidden when the AI tab is hidden."""

        tab_visible = not bool(self.ai_chat_sidebar_mode)
        if self.ai_chat_tab_label is not None:
            self.ai_chat_tab_label.setVisible(tab_visible)
        if self.ai_chat_tab_sidebar_button is not None:
            self.ai_chat_tab_sidebar_button.setVisible(tab_visible)

    def open_ai_chat_sidebar_from_tab_button(self):
        """Switch AI chat to sidebar mode from the tab button."""

        self.ui.actionAI_Agent_Sidebar.setChecked(True)

    def _ensure_widget_layout(self, widget):
        """Ensure a widget has a layout so child widgets can be hosted in it."""

        layout = widget.layout()
        if layout is None:
            layout = QtWidgets.QVBoxLayout()
            layout.setContentsMargins(0, 0, 0, 0)
            widget.setLayout(layout)
        return layout

    def _ai_chat_sidebar_host_widget(self):
        """Return the widget that should host AI chat in sidebar mode."""

        return self.ui.sidebar_frame

    def _move_ai_chat_to_host(self, host_widget):
        """Reparent the AI chat widget without closing or recreating it."""

        if self.ai_chat_window is None:
            return
        current_parent = self.ai_chat_window.parentWidget()
        if current_parent is not None:
            current_layout = current_parent.layout()
            if current_layout is not None:
                current_layout.removeWidget(self.ai_chat_window)
        target_layout = self._ensure_widget_layout(host_widget)
        if target_layout.indexOf(self.ai_chat_window) == -1:
            target_layout.addWidget(self.ai_chat_window)
        self.ai_chat_window.setParent(host_widget)
        self.ai_chat_window.show()

    def _get_saved_ai_sidebar_width(self, fallback_total=1000):
        """Return configured sidebar width without imposing artificial minima."""

        try:
            width = int(self.app.settings.get('ai_chat_sidebar_width', 320))
        except (TypeError, ValueError):
            width = 320
        total = max(2, int(fallback_total))
        return max(1, min(width, total - 1))

    def _remember_ai_sidebar_width(self):
        """Read current splitter sidebar width and keep it in settings (in-memory)."""

        if self.ui.sidebar.isVisible():
            sizes = self.ui.splitter.sizes()
            if len(sizes) >= 2 and sizes[1] > 0:
                self.app.settings['ai_chat_sidebar_width'] = int(sizes[1])

    def persist_ai_sidebar_splitter_setting(self):
        """Write the AI sidebar splitter width to config.ini after drag operations settle."""

        try:
            self.app.write_config_ini(self.app.settings, self.app.ai_models)
        except Exception as e_:
            logger.debug(f"Could not persist ai sidebar splitter setting: {e_}")

    def _apply_ai_sidebar_splitter_sizes(self):
        """Apply main/sidebar splitter sizes from the stored sidebar width."""

        sizes = self.ui.splitter.sizes()
        total = sum(sizes) if sum(sizes) > 0 else 1000
        sidebar_width = self._get_saved_ai_sidebar_width(fallback_total=total)
        main_width = max(1, total - sidebar_width)
        self.ai_sidebar_splitter_is_restoring = True
        try:
            with QtCore.QSignalBlocker(self.ui.splitter):
                self.ui.splitter.setSizes([main_width, sidebar_width])
        finally:
            self.ai_sidebar_splitter_is_restoring = False

    def _sync_ai_chat_sidebar_action(self):
        """Keep the AI sidebar menu action aligned with the active sidebar mode."""

        with QtCore.QSignalBlocker(self.ui.actionAI_Agent_Sidebar):
            self.ui.actionAI_Agent_Sidebar.setChecked(bool(self.ai_chat_sidebar_mode))

    def _restore_ai_splitters_after_show(self):
        """Re-apply saved splitter positions once window geometry is finalized."""

        if self.ai_chat_window is not None:
            self.ai_chat_window.schedule_ai_output_splitter_restore()
        if self.ai_chat_sidebar_mode:
            self._apply_ai_sidebar_splitter_sizes()
            QtCore.QTimer.singleShot(30, self._apply_ai_sidebar_splitter_sizes)

    def remember_last_non_ai_chat_tab(self, index):
        """Store the most recent visible main tab other than AI Agent."""

        widget = self.ui.tabWidget.widget(index)
        if widget == self.ui.tab_ai_agent and self.ai_chat_window is not None:
            self.ai_chat_window.schedule_ai_output_splitter_restore()
            return
        if widget is None or widget == self.ui.tab_ai_agent:
            return
        if not self.ui.tabWidget.isTabVisible(index):
            return
        self.last_non_ai_chat_tab = widget

    def get_tab_after_ai_chat_sidebar_switch(self):
        """Choose which main tab to show when AI chat moves into the sidebar."""

        current_widget = self.ui.tabWidget.currentWidget()
        current_index = self.ui.tabWidget.indexOf(current_widget)
        if (
            current_widget is not None
            and current_widget != self.ui.tab_ai_agent
            and current_index >= 0
            and self.ui.tabWidget.isTabVisible(current_index)
        ):
            return current_widget
        if self.last_non_ai_chat_tab is not None:
            return self.last_non_ai_chat_tab
        return self.ui.tab_action_log

    def set_ai_chat_sidebar_mode(self, enabled, persist=True, target_tab=None):
        """Switch AI chat between main tab view and sidebar view."""

        if self.ai_chat_window is None:
            self._sync_ai_chat_sidebar_action()
            return
        sidebar_target_tab = None
        if bool(enabled):
            sidebar_target_tab = target_tab if target_tab is not None else self.get_tab_after_ai_chat_sidebar_switch()
        ai_output_anchor = self.ai_chat_window.capture_ai_output_top_anchor()

        def restore_ai_output_anchor():
            if self.ai_chat_window is not None:
                self.ai_chat_window.restore_ai_output_top_anchor(ai_output_anchor)

        if self.ai_chat_sidebar_mode and not bool(enabled):
            self._remember_ai_sidebar_width()
        enabled = bool(enabled)
        self.ai_chat_sidebar_mode = enabled

        if enabled:
            self._move_ai_chat_to_host(self._ai_chat_sidebar_host_widget())
        else:
            self._move_ai_chat_to_host(self.ui.tab_ai_agent)

        self.ai_chat_window.set_sidebar_mode(enabled)
        ai_tab_index = self.ui.tabWidget.indexOf(self.ui.tab_ai_agent)
        self.ui.tabWidget.setTabVisible(ai_tab_index, not enabled)
        self._sync_ai_chat_tab_widget_visibility()
        self.ui.sidebar.setVisible(enabled)

        if enabled:
            self.ui.sidebar.setMinimumWidth(0)
            self.ai_chat_window.setMinimumWidth(0)
            self.ui.tabWidget.setCurrentWidget(sidebar_target_tab)
            self._apply_ai_sidebar_splitter_sizes()
            QtCore.QTimer.singleShot(0, self._apply_ai_sidebar_splitter_sizes)
            QtCore.QTimer.singleShot(30, self._apply_ai_sidebar_splitter_sizes)
        else:
            sizes = self.ui.splitter.sizes()
            total = sum(sizes) if sum(sizes) > 0 else 1000
            self.ui.splitter.setSizes([total, 0])
        restore_ai_output_anchor()
        QtCore.QTimer.singleShot(0, restore_ai_output_anchor)
        QtCore.QTimer.singleShot(30, restore_ai_output_anchor)
        QtCore.QTimer.singleShot(90, restore_ai_output_anchor)

        self._sync_ai_chat_sidebar_action()

        if persist:
            if enabled:
                self._remember_ai_sidebar_width()
            self.app.settings['ai_chat_sidebar'] = 'True' if enabled else 'False'
            self.app.write_config_ini(self.app.settings, self.app.ai_models)

    def toggle_ai_chat_sidebar(self, checked):
        """Handle menu toggle for AI chat sidebar mode."""

        self.set_ai_chat_sidebar_mode(checked)
        if bool(self.ai_chat_sidebar_mode) != bool(checked):
            self._sync_ai_chat_sidebar_action()
            return
        if not self.ai_chat_sidebar_mode:
            self.ui.tabWidget.setCurrentWidget(self.ui.tab_ai_agent)

    def close_ai_chat_sidebar(self):
        """Return AI chat from sidebar back into the main AI tab."""

        self.set_ai_chat_sidebar_mode(False)
        self.ui.tabWidget.setCurrentWidget(self.ui.tab_ai_agent)

    def on_main_splitter_moved(self, pos, index):  # pos/index are Qt callback args
        """Track current AI sidebar width while user drags splitter."""

        if getattr(self, 'ai_sidebar_splitter_is_restoring', False):
            return
        if self.ai_chat_sidebar_mode:
            self._remember_ai_sidebar_width()
            self.ai_sidebar_splitter_save_timer.start(400)

    def tab_layout_helper(self, tab_widget, ui, confirm=True):
        """ Used when loading a coding, report or manage dialog  in to a tab widget.
         Add widget if no layout.
         If there is a layout, then remove all widgets from it and add the new widget.
         Returns False if the user chose to keep unsaved work, so ui was discarded. """

        if ui is not None and confirm and not self.confirm_leave_unsaved([tab_widget]):
            # Closing a dialog that was never shown would store wrong splitter sizes
            saved_settings = dict(self.app.settings)
            ui.close()
            ui.deleteLater()
            if self.app.settings != saved_settings:
                self.app.settings.clear()
                self.app.settings.update(saved_settings)
                self.app.write_config_ini(self.app.settings, self.app.ai_models)
            self.ui.tabWidget.setCurrentWidget(tab_widget)
            return False
        self.ui.tabWidget.setCurrentWidget(tab_widget)
        contents = tab_widget.layout()
        if contents is None:
            contents = QtWidgets.QVBoxLayout(tab_widget)
            # Space under the tabs and above the status bar only, the window gives the side margin
            contents.setContentsMargins(0, 4, 0, 4)
        self.clear_tab_widgets(tab_widget, show_placeholder=ui is None)
        if ui is not None:
            contents.addWidget(ui)
        return True

    def confirm_leave_unsaved(self, tab_widgets=None):
        """ Ask before discarding an unsaved graph or unapplied code organiser changes.
        Checks the given tabs, or all tabs if None. Returns True to continue. """

        if tab_widgets is None:
            tab_widgets = (self.ui.tab_reports, self.ui.tab_coding, self.ui.tab_manage)
        for tab_widget in tab_widgets:
            layout = tab_widget.layout()
            if layout is None:
                continue
            for i in range(layout.count()):
                widget = layout.itemAt(i).widget()
                if isinstance(widget, ViewGraph):
                    title = _("Unsaved graph")
                    msg = _("The graph has unsaved changes.") + "\n"
                    msg += _("Leave the graph and lose the unsaved changes?")
                elif isinstance(widget, CodeOrganiser):
                    title = _("Code organiser")
                    msg = _("The code organiser has changes that were not applied.") + "\n"
                    msg += _("Leave the code organiser and lose the changes?")
                else:
                    continue
                try:
                    if not widget.has_unsaved_changes():
                        continue
                except Exception as err:  # Never block closing because the check failed
                    logger.warning(f"Unsaved changes check failed: {err}")
                    continue
                self.ui.tabWidget.setCurrentWidget(tab_widget)
                reply = QtWidgets.QMessageBox.question(
                    self, title, msg,
                    QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
                    QtWidgets.QMessageBox.StandardButton.No)
                if reply != QtWidgets.QMessageBox.StandardButton.Yes:
                    return False
        return True

    def close_project_requested(self):
        """ Close project from the menu, asking first if there is unsaved work. """

        if self.confirm_leave_unsaved():
            self.close_project()

    def refresh_open_code_display_settings(self):
        """Apply saved code stripe and highlight settings to open code text, PDF and image dialogs."""

        for tab_widget in (self.ui.tab_coding, self.ui.tab_reports, self.ui.tab_manage):
            layout = tab_widget.layout()
            if layout is None:
                continue
            for i in range(layout.count()):
                widget = layout.itemAt(i).widget()
                if isinstance(widget, (DialogCodeText, DialogCodePdf)):
                    widget.apply_margin_stripe_setting()
                    widget.apply_highlight_style_setting()
                elif isinstance(widget, DialogCodeImage):
                    widget.apply_margin_stripe_setting()

    def codebook(self):
        """ Export a text file code book of categories and codes. """

        Codebook(self.app, self.ui.textEdit)

    def codebook_with_memos(self):
        """ Export a text file code book of categories and codes with their memos.
        """

        Codebook(self.app, self.ui.textEdit, memos=True)

    def refi_project_export(self):
        """ Export the project as a qpdx zipped folder.
         Follows the REFI Project Exchange standards.
         NEED TO TEST RELATIVE EXPORTS, TIMESTAMPS AND TRANSCRIPTION
        """

        RefiExport(self.app, self.ui.textEdit, "project")

    def refi_codebook_export(self):
        """ Export the codebook as .qdc
        Follows the REFI standard version 1.0. https://www.qdasoftware.org/
        """
        #
        RefiExport(self.app, self.ui.textEdit, "codebook")

    def refi_codebook_import(self):
        """ Import a codebook .qdc into an opened project.
        Follows the REFI-QDA standard version 1.0. https://www.qdasoftware.org/
         """

        RefiImport(self.app, self.ui.textEdit, "qdc")

    def refi_project_import(self):
        """ Import a qpdx QDA project into a new project space.
        Follows the REFI standard.
        CURRENTLY IN TESTING AND NOT COMPLETE NOR VALIDATED.
         NEED TO TEST RELATIVE EXPORTS, TIMESTAMPS AND TRANSCRIPTION
        """

        if not self._confirm_project_import_when_project_open():
            return
        if not self.confirm_leave_unsaved():
            return
        msg = _(
            "Step 1: You will be asked for a new QualCoder project name.\nStep 2: You will be asked for the QDPX file.")
        Message(self.app, _('REFI-QDA import steps'), msg).exec()
        # Check project created successfully
        if not self.new_project():
            Message(self.app, _("Project creation"), _("REFI-QDA Project not successfully created"), "warning").exec()
            return
        self.ui.textEdit.append(_("IMPORTING REFI-QDA PROJECT"))
        RefiImport(self.app, self.ui.textEdit, "qdpx")
        if self.app.settings['ai_enable'] == 'True' and self.app.ai is not None:
            self.app.ai.init_llm(self, rebuild_vectorstore=True)
        self.project_summary_report()

    def taguette_project_import(self):
        """ Import a Taguette project into a new project space. """

        if not self._confirm_project_import_when_project_open():
            return
        if not self.confirm_leave_unsaved():
            return
        msg = _(
            "Step 1: You will be asked for a new QualCoder project name.\nStep 2: You will be asked for the Taguette.sqlite3 file.")
        Message(self.app, _('Taguette import steps'), msg).exec()
        # Check project created successfully
        if not self.new_project():
            Message(self.app, _('Project creation'), _("Project not successfully created"), "critical").exec()
            return
        TaguetteImport(self.app, self.ui.textEdit)
        self.project_summary_report()
    
    def sonal_project_import(self):
        """ Import a Sonal (SonalPi) project into a new project space. """

        if not self._confirm_project_import_when_project_open():
            return
        if not self.confirm_leave_unsaved():
            return
        msg = _(
            "Step 1: You will be asked for a new QualCoder project name.\nStep 2: You will be asked for the Sonal corpus file (.crp or .zip).")
        Message(self.app, _('Sonal import steps'), msg).exec()
        # Check project created successfully
        if not self.new_project():
            Message(self.app, _('Project creation'), _("Project not successfully created"), "critical").exec()
            return
        self.ui.textEdit.append(_("IMPORTING SONAL PROJECT"))
        SonalImport(self.app, self.ui.textEdit)
        self.project_summary_report()
  
    def rqda_project_import(self):
        """ Import an RQDA format project into a new project space. """

        if not self._confirm_project_import_when_project_open():
            return
        if not self.confirm_leave_unsaved():
            return
        msg = _(
            "Step 1: You will be asked for a new QualCoder project name.\nStep 2: You will be asked for the RQDA file.")
        Message(self.app, _('RQDA import steps'), msg).exec()
        # Check project created successfully
        if not self.new_project():
            Message(self.app, _('Project creation'), _("Project not successfully created"), "critical").exec()
            return
        self.ui.textEdit.append(_("IMPORTING RQDA PROJECT"))
        RqdaImport(self.app, self.ui.textEdit)
        self.project_summary_report()

    def closeEvent(self, event):
        """ Override the QWindow close event.
        Close all dialogs and database connection.
        Close project will also delete a backup if a backup was made and no changes occurred.
        """

        if not self.force_quit:
            reply = QtWidgets.QMessageBox.question(
                self, _('Exit'), _("Are you sure you want to quit?"),
                QtWidgets.QMessageBox.StandardButton.Yes,
                QtWidgets.QMessageBox.StandardButton.No
            )
            if reply != QtWidgets.QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            if not self.confirm_leave_unsaved():
                event.ignore()
                return

        if self.ai_chat_sidebar_mode:
            self._remember_ai_sidebar_width()
        self.ai_sidebar_splitter_save_timer.stop()

        # Avoid destroying a QThread while Python is in the middle of importing
        # native AI extensions. This only waits when QualCoder is closed during
        # the short background-loading window.
        if self.ai_import_thread is not None and self.ai_import_thread.isRunning():
            self.ai_import_thread.wait()
        # Same for the lighter search index import started without the AI runtime
        if self.vectorstore_import_thread is not None and self.vectorstore_import_thread.isRunning():
            self.vectorstore_import_thread.wait()

        self.external_mcp.stop()
        self.close_project()

        self.app.settings['mainwindow_geometry'] = (
            self.saveGeometry().toHex().data().decode('utf-8')
        )
        self.app.write_config_ini(self.app.settings, self.app.ai_models)

        if self.app.conn is not None:
            try:
                self.app.conn.commit()
                self.app.conn.close()
            except Exception as err:
                print("closeEvent", err)
                logger.warning("close event " + str(err))

        # Accept the event and let Qt handle quitting
        event.accept()

        # Let pending deleteLaters run before loop exits
        QtCore.QTimer.singleShot(0, QtCore.QCoreApplication.processEvents)

    def _confirm_closing_open_project(self, title: str, consequence: str, question: str) -> bool:
        """ Ask before an action that closes the open project. Default button is No. """

        if self.app.project_name == "" and self.app.conn is None:
            return True
        msg = _("A project is open: ") + self.app.project_name + "\n"
        msg += consequence + "\n" + question
        msg_box = QtWidgets.QMessageBox(
            QtWidgets.QMessageBox.Icon.Question, title, msg,
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No, self)
        msg_box.setTextFormat(QtCore.Qt.TextFormat.PlainText)  # Project name may look like markup
        msg_box.setDefaultButton(QtWidgets.QMessageBox.StandardButton.No)
        msg_box.exec()
        return msg_box.clickedButton() is msg_box.button(QtWidgets.QMessageBox.StandardButton.Yes)

    def _confirm_new_project_when_project_open(self) -> bool:
        """ Ask before creating a new project while another project is open. """

        return self._confirm_closing_open_project(
            _("New project"),
            _("It will be closed and a new project will be created."),
            _("Create a new project?"))

    def _confirm_project_import_when_project_open(self) -> bool:
        """ Ask before importing a project while another project is open. """

        return self._confirm_closing_open_project(
            _("Import project"),
            _("It will be closed and the import will be created as a new project."),
            _("Import a project?"))

    def new_project_requested(self):
        """ Create a new project from the menu, asking first if a project is open or there is unsaved work. """

        if not self._confirm_new_project_when_project_open():
            return
        if not self.confirm_leave_unsaved():
            return
        self.new_project()

    def new_project(self) -> bool:
        """ Create a new project folder with data.qda (sqlite) and folders for documents,
        images, audio and video.
        Note the database does not keep a table specifically for users (coders), instead
        usernames can be freely entered through the settings dialog and are collated from
        coded text, images and a/v.
        v2 has added column in code_text table to link to avid in code_av table.
        v3 has added columns in code_text, code_image, code_av for important - to mark particular important codings.
        v4 has added column ctid (autonumber) in code_text.
        v5 had added column for codername in project. added column for av_text_id in source to link A/V with text file.
            And a stored_sql table.
        v6 has tables for storage of graph items.
        v7 has memo links from graph items (text/image/av to coding memos).
        v8 has table for ris bibliography data.
        v9 has project.recently_used_codes text')  # code ids list split by a space
        v10 has code_image.pdf_page integer added
        v11 has gr_pix_item.pdf_page integer added
        v12 has manage_files_display table added. For Table display profile.
        v13 creates table files_filter?
        v14 has coder_names table added to store codernames and their visibility status
        v18 coded_links - link ocded text/image/av segments
        v19 has coded_links.direction text added: forward, both or none
        v20 memo_links - links between memos of project, files, cases, codes, categories, attributes and coded segments
        v21 text positions count characters as Python and SQLite do. Emojis no longer shift coded text
        v22 graph appearance columns (node shape, size and line width modes, item widths), hidden kinds of link
            and gr_pinned_relation
        An open project is only closed after the new project name is entered.
        Returns:
            True if the project was created and opened
        """

        directory = self.app.settings['directory']
        if directory == "":
            directory = get_default_user_directory()
        project_path, ok = QtWidgets.QFileDialog.getSaveFileName(self, _("Enter project name"), directory)
        if project_path == "":
            Message(self.app, _("Project"), _("No project created."), "critical").exec()
            return False
        self.close_project()
        self.journal_display = None
        previous_app = self.app
        self.app = App()
        self.app.ai_runtime_state = previous_app.ai_runtime_state
        self.app.ai_runtime_error = previous_app.ai_runtime_error
        if self.app.settings['directory'] == "":
            self.app.settings['directory'] = get_default_user_directory()
        if ai_runtime_ready(self.app):
            from qualcoder.ai_llm import AiLLM

            self.app.ai = AiLLM(self.app, self.ui.textEdit)

        # Add suffix to project name if it already exists
        counter = 0
        extension = ""
        while Path(f"{project_path}{extension}.qda").exists():
            if counter > 0:
                extension = f"_{counter}"
            counter += 1
        self.app.project_path = project_path + extension + ".qda"
        try:
            Path(self.app.project_path).mkdir()
            i = Path(self.app.project_path) / "images"
            i.mkdir()
            a = Path(self.app.project_path) / "audio"
            a.mkdir()
            v = Path(self.app.project_path) / "video"
            v.mkdir()
            d = Path(self.app.project_path) / "documents"
            d.mkdir()
        except Exception as err:
            logger.critical(_("Project creation error ") + str(err))
            Message(self.app, _("Project"), self.app.project_path + _(" not successfully created"), "critical").exec()
            failed_app = self.app
            self.app = App()
            self.app.ai_runtime_state = failed_app.ai_runtime_state
            self.app.ai_runtime_error = failed_app.ai_runtime_error
            if ai_runtime_ready(self.app):
                from qualcoder.ai_llm import AiLLM

                self.app.ai = AiLLM(self.app, self.ui.textEdit)
            return False
        self.app.project_name = self.app.project_path.rpartition('/')[2]
        self.app.settings['directory'] = self.app.project_path.rpartition('/')[0]
        self.app.create_connection(self.app.project_path)
        cur = self.app.conn.cursor()
        cur.execute(
            "CREATE TABLE project (databaseversion text, date text, memo text,about text, bookmarkfile integer, "
            "bookmarkpos integer, codername text, recently_used_codes text, avbookmarkfile integer, avbookmarkmsec integer, avbookmarktextpos integer)")
        cur.execute(
            "CREATE TABLE source (id integer primary key, name text, fulltext text, mediapath text, memo text, "
            "owner text, date text, av_text_id integer, risid integer, unique(name))")
        cur.execute(
            "CREATE TABLE code_image (imid integer primary key,id integer,x1 integer, y1 integer, width integer, "
            "height integer, cid integer, memo text, date text, owner text, important integer, pdf_page integer)")
        cur.execute(
            "CREATE TABLE code_av (avid integer primary key,id integer,pos0 integer, pos1 integer, cid integer, "
            "memo text, date text, owner text, important integer)")
        cur.execute(
            "CREATE TABLE annotation (anid integer primary key, fid integer,pos0 integer, pos1 integer, memo text, "
            "owner text, date text, unique(fid,pos0,pos1,owner))")
        cur.execute(
            "CREATE TABLE attribute_type (name text primary key, date text, owner text, memo text, caseOrFile text, "
            "valuetype text)")
        # Database version v6 - unique constraint for attribute (name, attr_type, id)
        cur.execute(
            "CREATE TABLE attribute (attrid integer primary key, name text, attr_type text, value text, id integer, "
            "date text, owner text, unique(name,attr_type,id))")
        cur.execute(
            "CREATE TABLE case_text (id integer primary key, caseid integer, fid integer, pos0 integer, pos1 integer, "
            "owner text, date text, memo text)")
        cur.execute(
            "CREATE TABLE cases (caseid integer primary key, name text, memo text, owner text,date text, "
            "constraint ucm unique(name))")
        cur.execute(
            "CREATE TABLE code_cat (catid integer primary key, name text, owner text, date text, memo text, "
            "supercatid integer, unique(name))")
        cur.execute(
            "CREATE TABLE code_text (ctid integer primary key, cid integer, fid integer,seltext text, pos0 integer, "
            "pos1 integer, owner text, date text, memo text, avid integer, important integer, "
            "unique(cid,fid,pos0,pos1, owner))")
        cur.execute(
            "CREATE TABLE code_name (cid integer primary key, name text, memo text, catid integer, owner text,"
            "date text, color text, supercid integer, unique(name))")  # supercid: sub-code (parent code)
        # Database version v6 - unique name for journal
        cur.execute("CREATE TABLE journal (jid integer primary key, name text, jentry text, date text, owner text, "
                    "unique(name))")
        cur.execute("CREATE TABLE stored_sql (title text, description text, grouper text, ssql text, unique(title))")
        # Tables to store graph. sqlite 0 is False 1 is True
        # Database version v22. Graph appearance columns and hidden kinds of link
        cur.execute("CREATE TABLE graph (grid integer primary key, name text, description text, "
                    "date text, scene_width integer, scene_height integer, node_shape text, node_size_mode text, "
                    "line_width_mode text, hidden_link_kinds text, unique(name));")
        cur.execute("CREATE TABLE gr_cdct_text_item (gtextid integer primary key, grid integer, x integer, y integer, "
                    "supercatid integer, catid integer, cid integer, font_size integer, bold integer, "
                    "isvisible integer, displaytext text, shape text, size_mode text, text_width real);")
        cur.execute("CREATE TABLE gr_case_text_item (gcaseid integer primary key, grid integer, x integer, "
                    "y integer, caseid integer, font_size integer, bold integer, color text, displaytext text, "
                    "text_width real);")
        cur.execute("CREATE TABLE gr_file_text_item (gfileid integer primary key, grid integer, x integer, "
                    "y integer, fid integer, font_size integer, bold integer, color text, displaytext text, "
                    "text_width real);")
        cur.execute("CREATE TABLE gr_free_text_item (gfreeid integer primary key, grid integer, freetextid integer,"
                    "x integer, y integer, free_text text, font_size integer, bold integer, color text,"
                    "tooltip text, ctid integer,memo_ctid integer, memo_imid integer, memo_avid integer, "
                    "text_width real);")
        # Database version v17. Label and arrow_mode columns on line items
        cur.execute("CREATE TABLE gr_cdct_line_item (glineid integer primary key, grid integer, "
                    "fromcatid integer, fromcid integer, tocatid integer, tocid integer, color text, "
                    "linewidth real, linetype text, isvisible integer, label text, arrow_mode text, "
                    "width_mode text);")
        cur.execute("CREATE TABLE gr_free_line_item (gflineid integer primary key, grid integer, "
                    "fromfreetextid integer, fromcatid integer, fromcid integer, fromcaseid integer,"
                    "fromfileid integer, fromimid integer, fromavid integer, tofreetextid integer, tocatid integer, "
                    "tocid integer, tocaseid integer, tofileid integer, toimid integer, toavid integer, color text,"
                    "linewidth real, linetype text, label text, arrow_mode text);")
        # Database version v17. Memo nodes on graphs
        cur.execute("CREATE TABLE gr_memo_item (gmemoid integer primary key, grid integer, "
                    "memo_source_type text, memo_source_id integer, x integer, y integer, "
                    "color text, font_size integer, text_width real);")
        cur.execute("CREATE TABLE gr_pix_item (grpixid integer primary key, grid integer, imid integer,"
                    "x integer, y integer, px integer, py integer, w integer, h integer, filepath text,"
                    "tooltip text, pdf_page integer, display_width real);")
        cur.execute("CREATE TABLE gr_av_item (gr_avid integer primary key, grid integer, avid integer,"
                    "x integer, y integer, pos0 integer, pos1 integer, filepath text, tooltip text, color text);")
        cur.execute("CREATE TABLE gr_pinned_relation (framework text, relation text, position integer, "
                    "unique(framework, relation));")
        cur.execute("CREATE TABLE ris (risid integer, tag text, longtag text, value text);")
        cur.execute("CREATE TABLE manage_files_display (mfid integer primary key, name text, tblrows text, tblcolumns text, owner text);")
        cur.execute("CREATE TABLE files_filter (filterid integer primary key, name text, filter text, owner text);")
        cur.execute("create table coded_links (fromtype text, fromid integer, totype text, toid integer, reltype, relstrength real," 
                    " memo text, date text, owner text, direction text, unique(fromtype,fromid,totype,toid));")
        cur.execute("create table memo_links (fromtype text, fromid text, totype text, toid text, date text, "
                    "owner text, unique(fromtype,fromid,totype,toid));")

        self.app.update_coder_names()  # Create table coder_names, add current coder, create views, etc.
        cur.execute("INSERT INTO project VALUES(?,?,?,?,?,?,?,?,null,null,null)",
                    ('v22', datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"), '', self.app.version, 0,
                     0, self.app.settings['codername'], ""))
        self.app.conn.commit()
        try:
            # Get and display some project details
            self.ui.textEdit.append("\n" + _("New project: ") + self.app.project_path + _(" created."))
            self.ui.textEdit.append(_("Opening: ") + self.app.project_path)
            self.setWindowTitle("QualCoder " + self.app.project_name)
            cur.execute('select sqlite_version()')
            self.ui.textEdit.append(f"SQLite version: {cur.fetchone()}")
            cur.execute("select databaseversion, date, memo, about from project")
            result = cur.fetchone()
            self.project['databaseversion'] = result[0]
            self.project['date'] = result[1]
            self.project['memo'] = result[2]
            self.project['about'] = result[3]
            self.ui.textEdit.append(_("New Project Created") + "\n" + "▔" * 20 + "\n"  # U2594
                                    + _("DB Version:") + f"{self.project['databaseversion']}\n"
                                    + _("Date: ") + f"{self.project['date']}\n"
                                    + _("About: ") + f"{self.project['about']}\n"
                                    + _("Coder:") + f"{self.app.settings['codername']}\n"
                                    + "▔" * 20)
        except Exception as err:
            msg = _("Problem creating database ")
            logger.warning(f"{msg}{self.app.project_path} Exception: {err}")
            self.ui.textEdit.append(f"\n{msg}\n{self.app.project_path}")
            self.ui.textEdit.append(str(err))
            print(err)
            self.close_project()
            return False
        # New project, so tell open project NOT to back up, as there will be nothing in there to back up
        self.open_project(self.app.project_path, "yes")
        self.ui.tabWidget.setCurrentWidget(self.ui.tab_action_log)
        for tab_widget in (self.ui.tab_reports, self.ui.tab_coding, self.ui.tab_manage):
            self.clear_tab_widgets(tab_widget, show_placeholder=True)
        return self.app.project_name != ""

    def change_settings(self, section: Optional[str] = None, enable_ai: bool = False) -> None:
        """Change settings, closing other dialogs if coder names change.

        Args:
            section: 'AI' or 'advanced AI' scrolls to the requested AI settings.
            enable_ai: Whether to enable AI in the settings dialog.
        """
        if (enable_ai or self.app.settings['ai_enable'] == 'True') and not ai_runtime_ready(self.app):
            if not self.load_ai_runtime_modal(_("AI Settings")):
                return
        current_coder = self.app.settings['codername']
        ui = DialogSettings(
            self.app,
            section=section,
            enable_ai=enable_ai,
            ai_runtime_loader=self.load_ai_runtime_modal,
        )
        ret = ui.exec()
        if ret == QtWidgets.QDialog.DialogCode.Rejected:  # Dialog has been canceled
            return

        self.app.settings, self.app.ai_models = self.app.load_settings()
        self.external_mcp.sync_with_application_state()
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.update_placeholder_tab_styles()
        self.apply_main_tabs_position()
        if self.ai_chat_window is not None:
            self.ai_chat_window.init_styles()
        self.refresh_open_code_display_settings()
        
        if self.app.settings['ai_enable'] == 'True':
            if not ai_runtime_ready(self.app):
                self.load_ai_runtime_modal(_("AI Settings"))
            if self.app.ai is not None:
                self.app.ai.init_llm(self, rebuild_vectorstore=False)
        elif self.app.ai is not None:
            self.app.ai.close()
        else:
            self.app.ai_runtime_state = AI_DISABLED
        self.start_vectorstore_background_loading()
        self._show_pending_ai_model_upgrade_offer()
        self.update_ai_menu_options()
        if self.ai_chat_window is not None:
            self.ai_chat_window.refresh_placeholder_if_visible()
            
        # Change in coder names: Close all opened dialogs as coder names needs to change everywhere
        if ui.coder_names_changes:
            if current_coder != self.app.settings['codername']:
                self.ui.textEdit.append(_("Coder name changed to: ") + self.app.settings['codername'])
            for tab_widget in (self.ui.tab_reports, self.ui.tab_coding, self.ui.tab_manage):
                self.clear_tab_widgets(tab_widget, show_placeholder=True)
                    
    def project_memo(self):
        """ Give the entire project a memo. """
        memo = self.app.get_project_memo()
        # If the memo is empty, add a template that defines all the necessary information for the AI  
        if memo is None or memo == '':
            memo = _('**Research topic, questions and objectives:** \n\n'
                     '**Methodology:** \n\n'
                     '**Participants and data collected:** \n\n'
                     '#####\n'
                     '(Everything below this mark is a personal note and will never be sent to the AI.)')
        ui = DialogMemo(self.app, _("Memo for project ") + self.app.project_name,
                        memo, entity_type="project")
        ui.exec()
        if memo != ui.memo:
            cur = self.app.conn.cursor()
            cur.execute('update project set memo=?', (ui.memo,))
            self.app.conn.commit()
            self.ui.textEdit.append(_("Project memo entered."))
            self.app.delete_backup = False

    def open_project(self, path_: str = "", newproject: str = "no") -> None:
        """ Open an existing project.
        if set, also save a backup datetime stamped copy at the same time.
        Do not back up on a newly created project, as it will not contain data.
        A backup is created if settings backup is True.
        The backup is deleted, if no changes.
        Backups are created using the date and 24 hour suffix: _BKUP_yyyymmdd_hh
        Backups are not replaced within the same hour.
        Update older databases to current version mainly by adding columns and tables.
        Table constraints are not updated (code_text duplicated codings).
        Args:
            path_: if path is "" then get the path from a dialog, otherwise use the supplied path
            newproject: yes or no  if yes then do not make an initial backup
        """

        default_directory = self.app.settings['directory']
        if path_ == "" or path_ is False:
            if default_directory == "":
                default_directory = get_default_user_directory()
            path_ = QtWidgets.QFileDialog.getExistingDirectory(self,
                                                               _('Open project directory'), default_directory)
        if path_ == "" or path_ is False:
            return
        # New path variable from recent_projects.txt contains time | path
        # Older variable only listed the project path
        proj_path = path_.split("|", maxsplit=1)[-1]
        progress = self._show_project_open_progress(Path(proj_path).name)
        self.coded_text_positions_warning = ""
        try:
            self._open_project_steps(proj_path, newproject, progress)
        finally:
            progress.close()
            progress.deleteLater()
        if self.coded_text_positions_warning != "":
            Message(self.app, _("Coded text positions"), self.coded_text_positions_warning, "warning").exec()

    def _show_project_open_progress(self, project_name):
        """Show a progress dialog so opening a project gives visible feedback."""

        progress = QtWidgets.QProgressDialog(_("Opening project: ") + project_name, "", 0, 5, self)
        progress.setWindowTitle(_("Open project"))
        progress.setCancelButton(None)
        progress.setWindowModality(QtCore.Qt.WindowModality.NonModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setMinimumWidth(420)
        progress.setValue(0)
        progress.show()
        QtWidgets.QApplication.processEvents()
        return progress

    @staticmethod
    def _project_open_step(progress, value, text):
        """Advance the project opening progress dialog and repaint it."""

        if progress is None:
            return
        progress.setLabelText(text)
        progress.setValue(value)
        QtWidgets.QApplication.processEvents()

    def _update_text_positions_to_v21(self, cur):
        """ Database version v21. Convert coded text, annotation and case text positions of files
        with emojis or other characters that Qt counts twice. Other files are not changed.
        A backup is saved first, and a journal entry lists what was changed.
        Returns:
            False if the update failed. The positions are unchanged and the project must not be opened, as
            coding in it would mix both ways of counting and the next update would shift the new positions. """

        try:
            changes = legacy_position_changes(cur)
            rows_to_update = sum(len(changes[kind]) for kind in ('code_text', 'seltext', 'annotation', 'case_text'))
            report = legacy_position_changes_report(changes)
            if rows_to_update > 0 or changes['bookmark'] is not None or changes['av_bookmark'] is not None:
                msg, backup_name = save_backup_before_position_changes(self.app, "_before_v21")
                self.ui.textEdit.append(msg)
                apply_legacy_position_changes(cur, changes)
                report += "\n\n" + _("Backup saved before the update: ") + Path(backup_name).name
            if rows_to_update > 0 or changes['details']:
                now = datetime.datetime.now().astimezone()
                cur.execute("insert into journal (name, jentry, owner, date) values (?,?,?,?)",
                            [report_journal_name(cur, _("Text positions update"), now), report,
                             self.app.settings['codername'], now.strftime("%Y-%m-%d %H:%M:%S")])
                self.ui.textEdit.append(_("Text positions updated. See the journal for details."))
            if changes['emojis_counted_without_library']:
                self.ui.textEdit.append(emojis_counted_without_library_note())
            cur.execute('update project set databaseversion="v21", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v21")
        except Exception as err:  # Any failure must roll back, a later commit would save half an update
            self.app.conn.rollback()
            logger.exception("Text positions were not updated to database version v21")
            msg = _("Text positions could not be updated, so the project was not opened. "
                    "The saved positions were not changed.") + "\n"
            # Folder, disk, memory or database file. Other database errors come from the statements
            if isinstance(err, (OSError, MemoryError, sqlite3.OperationalError)) or type(err) is sqlite3.DatabaseError:
                msg += str(err) + "\n" + _("Check that the project folder can be written to and that the disk "
                                           "has free space, then open the project again.")
            else:
                msg += f"{type(err).__name__}: {err}\n" + _("This is an error in QualCoder, please report it with "
                                                           "this message. The project still opens with the "
                                                           "earlier version of QualCoder.")
            self.ui.textEdit.append(msg)
            Message(self.app, _("Cannot open project"), msg, "critical").exec()
            return False
        return True

    def _note_coded_text_not_at_its_range(self, cur):
        """ Tell in the action log if coded text segments are not at their saved coded text. Coding by
        hand with a QualCoder earlier than database v21 leaves them so, and that also gets a warning.
        Nothing is changed. They are checked in Manage files. """

        cur.execute("select databaseversion from project")
        if uses_legacy_positions(cur.fetchone()[0]):
            return
        try:
            found = coded_text_not_at_its_range(cur)
        except Exception:  # A check that only reads must not stop the project from opening
            logger.exception("Coded text positions could not be checked")
            return
        if not found:
            return
        file_names = sorted({item['file'] for item in found})
        msg = _("Coded text segments that are not at their saved coded text: ") + str(len(found)) + "\n"
        msg += _("Files: ") + ", ".join(file_names[:10])
        if len(file_names) > 10:
            msg += ", ..."
        msg += "\n" + _("To check them: Manage files, right click on the file name, Check coded text positions.")
        self.ui.textEdit.append(msg)
        if any(item['found_as'] == 'qt' and item['sure'] for item in found):
            self.coded_text_positions_warning = msg

    def _open_project_steps(self, proj_path, newproject, progress=None):
        """Validate, migrate and load the project at proj_path. See open_project."""

        try:
            proj_path, project_connection = self._open_project_connection(proj_path)
        except ProjectOpenError as err:
            messages = {
                "wrong_suffix": _("The selected folder is not a QualCoder project folder. "
                                  "Its name must end with .qda."),
                "folder_unavailable": _("The selected project folder does not exist or cannot be accessed."),
                "missing_database": _("No data.qda database found in the selected folder."),
                "database_unavailable": _("The project database could not be opened."),
                "invalid_database": _("The selected folder does not contain a valid QualCoder project database."),
            }
            msg = messages[err.reason]
            if err.details:
                msg += f"\n\n{err.details}"
            msg += f"\n\n{err.project_path}"
            logger.warning(msg)
            Message(self.app, _("Cannot open project"), msg, "critical").exec()
            return

        # Do not alter the active project until the selected project has been validated.
        if newproject == "no" and (self.app.project_name != "" or self.app.conn is not None) \
                and not self.confirm_leave_unsaved():
            project_connection.close()
            return
        if newproject == "no" and (self.app.project_name != "" or self.app.conn is not None):
            try:
                self.close_project()
            except Exception:
                project_connection.close()
                raise
        elif self.app.conn is not None and self.app.conn is not project_connection:
            # A newly created project already has a connection at this point.
            self.app.conn.close()
        self.app.project_path = proj_path
        self.app.project_name = Path(proj_path).name
        self.app.conn = project_connection

        cur = self.app.conn.cursor()

        # Potential design flaw to have the current coders name in the config.ini file (early versions of QC).
        # as it would change to this coder when opening different projects
        # Check that the coder name from setting ini file is in the project
        # If not then user is asked if they want to switch.
        # Database version 5 (QualCoder 2.8 and newer) stores the current coder in the project table
        last_project_coder = self.app.get_last_project_coder()
        if last_project_coder != "" and last_project_coder != self.app.settings['codername']:
            msg = _(
                'Your current coder name ("{}") differs from the one last used in the project ("{}"). '
                'Do you want to keep your current name or switch to the one from the project?'
            ).format(self.app.settings['codername'], last_project_coder)
            msg_box = Message(self.app, _('Coder name'), msg, 'warning')
            msg_box.setStandardButtons(QtWidgets.QMessageBox.StandardButton.NoButton)  # Clear default buttons
            keep_button = msg_box.addButton(_('Keep'), QtWidgets.QMessageBox.ButtonRole.YesRole)
            switch_button = msg_box.addButton(_('Switch'), QtWidgets.QMessageBox.ButtonRole.NoRole)
            cancel_button = msg_box.addButton(_('Cancel'), QtWidgets.QMessageBox.ButtonRole.RejectRole)
            msg_box.setDefaultButton(keep_button) 
            msg_box.exec()
            res = msg_box.clickedButton()
            if res == keep_button:
                pass                
            elif res == switch_button:
                self.app.settings['codername'] = last_project_coder
                self.app.write_config_ini(self.app.settings, self.app.ai_models)
                self.ui.textEdit.append(_("Default coder name changed to: ") + last_project_coder)                
            else:  # Cancel or closed
                self.close_project()                
                return

        # Display some project details
        self.app.append_recent_project(self.app.project_path)
        self.fill_recent_projects_menu_actions()
        self.setWindowTitle("QualCoder " + self.app.project_name)
        self._project_open_step(progress, 1, _("Checking the project database"))

        # Check avid column in code_text table, Database version v2
        cur = self.app.conn.cursor()
        try:
            cur.execute("select avid from code_text")
        except sqlite3.OperationalError:
            try:
                cur.execute("ALTER TABLE code_text ADD avid integer")
                self.app.conn.commit()
            except Exception as err:
                logger.debug(str(err))
        try:
            cur.execute("select bookmarkfile from project")
        except sqlite3.OperationalError:
            try:
                cur.execute("ALTER TABLE project ADD bookmarkfile integer")
                self.app.conn.commit()
                cur.execute("ALTER TABLE project ADD bookmarkpos integer")
                self.app.conn.commit()
                self.ui.textEdit.append(_("Updating database to version") + " v2")
            except Exception as err:
                logger.debug(str(err))
        # Database version v3
        cur = self.app.conn.cursor()
        try:
            cur.execute("select important from code_text")
        except sqlite3.OperationalError:
            try:
                cur.execute("ALTER TABLE code_text ADD important integer")
                self.app.conn.commit()
            except Exception as err:
                logger.debug(str(err))
                cur = self.app.conn.cursor()
        try:
            cur.execute("select important from code_av")
        except sqlite3.OperationalError:
            try:
                cur.execute("ALTER TABLE code_av ADD important integer")
                self.app.conn.commit()
            except Exception as err:
                logger.debug(str(err))
        cur = self.app.conn.cursor()
        try:
            cur.execute("select important from code_image")
        except sqlite3.OperationalError:
            try:
                cur.execute("ALTER TABLE code_image ADD important integer")
                self.app.conn.commit()
                self.ui.textEdit.append(_("Updating database to version") + " v3")
            except Exception as err:
                logger.debug(str(err))
        # Database version v4
        try:
            cur.execute("select ctid from code_text")
        except sqlite3.OperationalError:
            cur.execute(
                "CREATE TABLE code_text2 (ctid integer primary key, cid integer, fid integer,seltext text, "
                "pos0 integer, pos1 integer, owner text, date text, memo text, avid integer, important integer, "
                "unique(cid,fid,pos0,pos1, owner))")
            self.app.conn.commit()
            sql = "insert into code_text2 (cid, fid, seltext, pos0, pos1, owner, date, memo, avid, important) "
            sql += "select cid, fid, seltext, pos0, pos1, owner, date, memo, avid, important from code_text"
            cur.execute(sql)
            self.app.conn.commit()
            cur.execute("drop table code_text")
            cur.execute("alter table code_text2 rename to code_text")
            cur.execute('update project set databaseversion="v4", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v4")
        # Database version v5
        # Add codername to project, add av_text_id to source, add stored sql table
        try:
            cur.execute("select codername from project")
        except sqlite3.OperationalError:
            print(self.app.settings['codername'])
            cur.execute("ALTER TABLE project ADD codername text")
            self.app.conn.commit()
            cur.execute('update project set databaseversion="v5", about=?, codername=?',
                        [self.app.version, self.app.settings['codername']])
            self.app.conn.commit()
        try:
            cur.execute("select av_text_id from source")
        except sqlite3.OperationalError:
            cur.execute('ALTER TABLE source ADD av_text_id integer')
            self.app.conn.commit()
            # Add id link from AV file to text file.
            av_files = self.app.get_av_filenames()  # id, name, memo
            text_files = self.app.get_text_filenames()  # id, name, memo
            for av in av_files:
                for t in text_files:
                    if av['name'] + ".transcribed" == t['name']:
                        cur.execute('update source set av_text_id =? where id=?', [t['id'], av['id']])
                        self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v5")
        try:
            cur.execute("select title from stored_sql")
        except sqlite3.OperationalError:
            cur.execute(
                "CREATE TABLE stored_sql (title text, description text, grouper text, ssql text, unique(title));")
            self.app.conn.commit()
        # Database version 6  - add Graph tables
        try:
            cur.execute("select name, description, date from graph")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE graph (grid integer primary key, name text, description text, "
                        "date text, scene_width integer, scene_height integer, unique(name));")
            self.app.conn.commit()
        try:
            cur.execute("select gtextid from gr_cdct_text_item")
        except sqlite3.OperationalError:
            cur.execute(
                "CREATE TABLE gr_cdct_text_item (gtextid integer primary key, grid integer, x integer, y integer, "
                "supercatid integer, catid integer, cid integer, font_size integer, bold integer, "
                "isvisible integer, displaytext text);")
            self.app.conn.commit()
        try:
            cur.execute("select gcaseid from gr_case_text_item")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE gr_case_text_item (gcaseid integer primary key, grid integer, x integer, "
                        "y integer, caseid integer, font_size integer, bold integer, color text, displaytext text);")
            self.app.conn.commit()
        try:
            cur.execute("select gfileid from gr_file_text_item")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE gr_file_text_item (gfileid integer primary key, grid integer, x integer, "
                        "y integer, fid integer, font_size integer, bold integer, color text, displaytext text);")
            self.app.conn.commit()
        try:
            cur.execute("select gfreeid from gr_free_text_item")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE gr_free_text_item (gfreeid integer primary key, grid integer, freetextid integer,"
                        "x integer, y integer, free_text text, font_size integer, bold integer, color text,"
                        "tooltip text, ctid integer);")
            self.app.conn.commit()
        try:
            cur.execute("select glineid from gr_cdct_line_item")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE gr_cdct_line_item (glineid integer primary key, grid integer, "
                        "fromcatid integer, fromcid integer, tocatid integer, tocid integer, color text, "
                        "linewidth real, linetype text, isvisible integer);")
            self.app.conn.commit()
        try:
            cur.execute("select gflineid from gr_free_line_item")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE gr_free_line_item (gflineid integer primary key, grid integer, "
                        "fromfreetextid integer, fromcatid integer, fromcid integer, fromcaseid integer,"
                        "fromfileid integer, fromimid integer, fromavid integer, tofreetextid integer, tocatid integer,"
                        "tocid integer, tocaseid integer, tofileid integer, toimid integer, toavid integer, color text,"
                        " linewidth real, linetype text);")
            self.app.conn.commit()
        try:
            cur.execute("select grpixid from gr_pix_item")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE gr_pix_item (grpixid integer primary key, grid integer, imid integer,"
                        "x integer, y integer, px integer, py integer, w integer, h integer, filepath text,"
                        "tooltip text);")
            self.app.conn.commit()
        try:
            cur.execute("select gr_avid from gr_av_item")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE gr_av_item (gr_avid integer primary key, grid integer, avid integer,"
                        "x integer, y integer, pos0 integer, pos1 integer, filepath text, tooltip text, color text);")
            self.app.conn.commit()
            cur.execute('update project set databaseversion="v6", about=?', [self.app.version])
            self.ui.textEdit.append(_("Updating database to version") + " v6")
        # Database version v7
        db7_update = False
        try:
            cur.execute("select memo_ctid from gr_free_text_item")
        except sqlite3.OperationalError:
            cur.execute('ALTER TABLE gr_free_text_item ADD memo_ctid integer')
            self.app.conn.commit()
            db7_update = True
        try:
            cur.execute("select memo_imid from gr_free_text_item")
        except sqlite3.OperationalError:
            cur.execute('ALTER TABLE gr_free_text_item ADD memo_imid integer')
            self.app.conn.commit()
            db7_update = True
        try:
            cur.execute("select memo_avid from gr_free_text_item")
        except sqlite3.OperationalError:
            cur.execute('ALTER TABLE gr_free_text_item ADD memo_avid integer')
            self.app.conn.commit()
            db7_update = True
        if db7_update:
            cur.execute('update project set databaseversion="v7", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v7")
        # Database version v8
        try:
            cur.execute("select risid from ris")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE ris (risid integer, tag text, longtag text, value text);")
            cur.execute('update project set databaseversion="v8", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v8")
        try:
            cur.execute("select risid from source")
        except sqlite3.OperationalError:
            cur.execute('ALTER TABLE source ADD risid integer')
        # Database version v9
        try:
            cur.execute("select recently_used_codes from project")
        except sqlite3.OperationalError:
            cur.execute('ALTER TABLE project ADD recently_used_codes text')  # code ids list split by a space
            cur.execute('update project set databaseversion="v9", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v9")
        # Database version v10
        try:
            cur.execute("select pdf_page from code_image")
        except sqlite3.OperationalError:
            cur.execute('ALTER TABLE code_image ADD pdf_page integer')  #
            cur.execute('update project set databaseversion="v10", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v10")
        # Database version v11
        try:
            cur.execute("select pdf_page from gr_pix_item")
        except sqlite3.OperationalError:
            cur.execute('ALTER TABLE gr_pix_item ADD pdf_page integer')  #
            cur.execute('update project set databaseversion="v11", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v11")

        # Database version v12
        try:
            cur.execute("select name from manage_files_display")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE manage_files_display (mfid integer primary key, name text, tblrows text, tblcolumns text, owner text);")
            cur.execute('update project set databaseversion="v12", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v12")
        # Database version v13
        try:
            cur.execute("select name from files_filter")
        except sqlite3.OperationalError:
            cur.execute("CREATE TABLE files_filter (filterid integer primary key, name text, filter text, owner text);")
            cur.execute('update project set databaseversion="v13", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v13")
        # Database version v14
        try:
            cur.execute("select name from coder_names")
        except sqlite3.OperationalError:
            self.app.update_coder_names()  # Create table coder_names, add current coder, create views, etc.
            cur.execute('update project set databaseversion="v14", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v14")
        # Database version v15
        try:
            cur.execute("select avbookmarkfile from project")
        except sqlite3.OperationalError:
            cur.execute("alter table project add avbookmarkfile integer")
            cur.execute("alter table project add avbookmarkmsec integer")
            cur.execute('update project set databaseversion="v15", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v15")
        # Repair: projects created with the DDL typo 'avbookmarktext' instead of
        # 'avbookmarktextpos'. The v15 block never fixes them because avbookmarkfile exists.
        try:
            cur.execute("select avbookmarktextpos from project")
        except sqlite3.OperationalError:
            try:
                # Rename keeps any stored bookmark position
                cur.execute("alter table project rename column avbookmarktext to avbookmarktextpos")
            except sqlite3.OperationalError:
                cur.execute("alter table project add avbookmarktextpos integer")
            self.app.conn.commit()
            self.ui.textEdit.append(_("Repaired project table column avbookmarktextpos"))
        # Database version v16 - sub-codes: a code can be nested under another code (supercid)
        try:
            cur.execute("select supercid from code_name")
        except sqlite3.OperationalError:
            cur.execute("alter table code_name add supercid integer")
            cur.execute('update project set databaseversion="v16", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v16")
        # Database version v17. Graph memo nodes and relation line label/arrow persistence
        try:
            cur.execute("select label, arrow_mode from gr_cdct_line_item")
        except sqlite3.OperationalError:
            cur.execute("alter table gr_cdct_line_item add label text")
            cur.execute("alter table gr_cdct_line_item add arrow_mode text")
            cur.execute("alter table gr_free_line_item add label text")
            cur.execute("alter table gr_free_line_item add arrow_mode text")
            cur.execute("CREATE TABLE IF NOT EXISTS gr_memo_item (gmemoid integer primary key, grid integer, "
                        "memo_source_type text, memo_source_id integer, x integer, y integer, "
                        "color text, font_size integer);")
            cur.execute('update project set databaseversion="v17", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v17")
        # Database version v18. Add coded_links table for linking coded text/image/av segments.
        try:
            cur.execute("select * from coded_links")
        except sqlite3.OperationalError:
            cur.execute("create table coded_links (fromtype text, fromid integer, totype text, toid integer, reltype, relstrength real," 
                        " memo text, date text, owner text, unique(fromtype,fromid,totype,toid));")
            cur.execute('update project set databaseversion="v18", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v18")
        # Database version v19. Direction of a link between coded segments: forward, both or none
        try:
            cur.execute("select direction from coded_links")
        except sqlite3.OperationalError:
            cur.execute("alter table coded_links add direction text")
            cur.execute("update coded_links set direction='forward'")
            cur.execute('update project set databaseversion="v19", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v19")
        # Database version v20. Links between memos, kept apart from the memo text so editing never breaks them
        try:
            cur.execute("select * from memo_links")
        except sqlite3.OperationalError:
            cur.execute("create table memo_links (fromtype text, fromid text, totype text, toid text, date text, "
                        "owner text, unique(fromtype,fromid,totype,toid));")
            cur.execute('update project set databaseversion="v20", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v20")
        # Database version v21. Text positions count characters as Python and SQLite do, emojis no longer shift them
        cur.execute("select databaseversion from project")
        if uses_legacy_positions(cur.fetchone()[0]) and not self._update_text_positions_to_v21(cur):
            self.close_project()
            return
        # Database version v22. Graph appearance: node shape, size and line width modes, resized item widths.
        # Kinds of link (between coded segments, between memos) hidden in a graph
        graph_columns_v22 = (("graph", "node_shape", "text"), ("graph", "node_size_mode", "text"),
                             ("graph", "line_width_mode", "text"), ("graph", "hidden_link_kinds", "text"),
                             ("gr_cdct_text_item", "shape", "text"), ("gr_cdct_text_item", "size_mode", "text"),
                             ("gr_cdct_text_item", "text_width", "real"),
                             ("gr_cdct_line_item", "width_mode", "text"),
                             ("gr_case_text_item", "text_width", "real"), ("gr_file_text_item", "text_width", "real"),
                             ("gr_free_text_item", "text_width", "real"), ("gr_memo_item", "text_width", "real"),
                             ("gr_pix_item", "display_width", "real"))
        db22_update = False
        for table_name, column_name, column_type in graph_columns_v22:
            cur.execute(f"pragma table_info({table_name})")
            if column_name not in [row[1] for row in cur.fetchall()]:
                cur.execute(f"alter table {table_name} add {column_name} {column_type}")
                db22_update = True
        # Relations pinned to the top of the graph quick relations menu
        cur.execute("select name from sqlite_master where type='table' and name='gr_pinned_relation'")
        if cur.fetchone() is None:
            cur.execute("CREATE TABLE gr_pinned_relation (framework text, relation text, position integer, "
                        "unique(framework, relation));")
            db22_update = True
        if db22_update:
            cur.execute('update project set databaseversion="v22", about=?', [self.app.version])
            self.app.conn.commit()
            self.ui.textEdit.append(_("Updating database to version") + " v22")

        # Delete codings (fid, id) that do not have a matching source id
        sql = "select fid from code_text where fid not in (select source.id from source)"
        cur.execute(sql)
        res = cur.fetchall()
        if res:
            self.ui.textEdit.append(_("Deleting code_text coding to deleted files: ") + str(res))
        for r in res:
            cur.execute("delete from code_text where fid=?", [r[0]])
        sql = "select code_image.id from code_image where code_image.id not in (select source.id from source)"
        cur.execute(sql)
        res = cur.fetchall()
        if res:
            self.ui.textEdit.append(_("Deleting code_image coding to deleted files: ") + str(res))
        for r in res:
            cur.execute("delete from code_image where id=?", [r[0]])
        sql = "select code_av.id from code_av where code_av.id not in (select source.id from source)"
        cur.execute(sql)
        res = cur.fetchall()
        if res:
            self.ui.textEdit.append(_("Deleting code_av coding to deleted files: ") + str(res))
        for r in res:
            cur.execute("delete from code_av where id=?", [r[0]])
        # Orphans keyed by file id would be inherited by the next import that reuses the id
        sql = "select distinct fid from case_text where fid not in (select source.id from source)"
        cur.execute(sql)
        res = cur.fetchall()
        if res:
            self.ui.textEdit.append(_("Deleting case links to deleted files: ") + str(res))
        for r in res:
            cur.execute("delete from case_text where fid=?", [r[0]])
        sql = "select distinct fid from annotation where fid not in (select source.id from source)"
        cur.execute(sql)
        res = cur.fetchall()
        if res:
            self.ui.textEdit.append(_("Deleting annotations to deleted files: ") + str(res))
        for r in res:
            cur.execute("delete from annotation where fid=?", [r[0]])
        sql = "select distinct id from attribute where attr_type='file' and id not in (select source.id from source)"
        cur.execute(sql)
        res = cur.fetchall()
        if res:
            self.ui.textEdit.append(_("Deleting attributes of deleted files: ") + str(res))
        for r in res:
            cur.execute("delete from attribute where attr_type='file' and id=?", [r[0]])
        deleted_segment_links = delete_orphan_segment_links(cur)
        if deleted_segment_links:
            self.ui.textEdit.append(_("Deleting segment links to deleted codings: ") + str(len(deleted_segment_links)))
        self.app.conn.commit()
        deleted_memo_links = delete_orphan_memo_links(self.app)
        if deleted_memo_links:
            self.ui.textEdit.append(_("Deleting memo links to deleted items: ") + str(deleted_memo_links))
        mark_links_to_deleted_segments(self.app)

        # Fix 'lost' categories if present.
        sql = "update code_cat set supercatid=null where supercatid is not null and supercatid not in "
        sql += "(select catid from code_cat)"
        cur.execute(sql)
        self.app.conn.commit()
        # Fix 'lost' sub-codes if present (parent code deleted but supercid not cleared).
        sql = "update code_name set supercid=null where supercid is not null and supercid not in "
        sql += "(select cid from code_name)"
        cur.execute(sql)
        # Mutual exclusivity: if a code somehow has both catid and supercid, supercid wins.
        cur.execute("update code_name set catid=null where supercid is not null and catid is not null")
        self.app.conn.commit()
        # Break hierarchy cycles (a corrupted project could make a branch disappear).
        # Categories: code_cat.supercatid
        cur.execute("select catid, supercatid from code_cat")
        cat_parent = {row[0]: row[1] for row in cur.fetchall()}
        cat_changed = False
        for start in list(cat_parent.keys()):
            seen = set()
            node = start
            while node is not None and node in cat_parent:
                if node in seen:
                    cur.execute("update code_cat set supercatid=null where catid=?", [node])
                    cat_parent[node] = None
                    cat_changed = True
                    break
                seen.add(node)
                node = cat_parent[node]
        # Codes: code_name.supercid
        cur.execute("select cid, supercid from code_name")
        code_parent = {row[0]: row[1] for row in cur.fetchall()}
        code_changed = False
        for start in list(code_parent.keys()):
            seen = set()
            node = start
            while node is not None and node in code_parent:
                if node in seen:
                    cur.execute("update code_name set supercid=null where cid=?", [node])
                    code_parent[node] = None
                    code_changed = True
                    break
                seen.add(node)
                node = code_parent[node]
        if cat_changed or code_changed:
            self.app.conn.commit()
            self.ui.textEdit.append(_("Repaired a cyclic code/category hierarchy."))
        # Vacuum database
        cur.execute("vacuum")
        self.app.conn.commit()
        
        # Update coder_names table and current coder in project
        self.app.update_coder_names()
        cur.execute('update project set codername=?', [self.app.settings['codername']])
        self.app.conn.commit()
        
        # Fix missing folders within QualCoder project. Otherwise, will cause import errors.
        span = '<span style="color:red">'
        end_span = "</span>"
        documents_folder = Path(self.app.project_path) / "documents"
        documents_folder.mkdir(exist_ok=True)
        audio_folder = Path(self.app.project_path) / "audio"
        audio_folder.mkdir(exist_ok=True)
        images_folder = Path(self.app.project_path) / "images"
        images_folder.mkdir(exist_ok=True)
        video_folder = Path(self.app.project_path) / "video"
        video_folder.mkdir(exist_ok=True)

        # Save a date and 24 hour stamped backup
        if self.app.settings['backup_on_open'] == 'True' and newproject == "no":
            self._project_open_step(progress, 2, _("Saving a backup copy of the project"))
            msg, backup_name = self.app.save_backup()
            backup_path = Path(backup_name)
            backup_url = QtCore.QUrl.fromLocalFile(str(backup_path)).toString()
            backup_link = (f'<a href="{html.escape(backup_url)}" title="{html.escape(str(backup_path))}">'
                           f'{html.escape(backup_path.name)}</a>')
            backup_message = html.escape(msg).replace(html.escape(backup_name), '<br />' + backup_link)
            backup_message = backup_message.replace("\n", "<br />")
            self.ui.textEdit.append(f'<p>{backup_message}</p>')
        self._project_open_step(progress, 3, _("Preparing AI and search components"))
        # AI: init llm and update vectorstore after backup to avoid locked sqlite sidecar files.
        if self.app.ai is not None:
            self.app.ai.init_llm(self)
        self.start_vectorstore_background_loading()
        if self.ai_chat_window is not None:
            self.ai_chat_window.init_ai_chat(self.app)
        self._project_open_step(progress, 4, _("Preparing the project summary"))
        project_url = QtCore.QUrl.fromLocalFile(self.app.project_path).toString()
        msg = (f"<p><b>{html.escape(_('Project Opened: '))}</b><br />"
               f'<a href="{html.escape(project_url)}" title="{html.escape(self.app.project_path)}">'
               f"{html.escape(self.app.project_name)}</a></p>")
        self.ui.textEdit.append(msg)
        cur.execute("select databaseversion, date, memo from project")
        result = cur.fetchall()[-1]
        self.project['databaseversion'] = result[0]
        self.project['date'] = result[1]
        self.project['memo'] = result[2]
        self.request_project_summary_update()
        self.ui.tabWidget.setCurrentWidget(self.ui.tab_action_log)
        self.show_menu_options()
        self.external_mcp.sync_with_application_state()
        self._note_coded_text_not_at_its_range(cur)
        self._project_open_step(progress, 5, _("Project opened"))

    def project_summary_report(self):
        """ Add a summary of the project to the text edit.
         Display project memo, and code, attribute, journal, files frequencies.
         Also detect and display bad links to linked files. """

        if self.app.conn is None:
            return
        cur = self.app.conn.cursor()
        cur.execute("select databaseversion, date, memo, about, bookmarkfile,bookmarkpos,avbookmarkfile,avbookmarkmsec,avbookmarktextpos from project")
        result = cur.fetchall()[-1]
        self.project['databaseversion'] = result[0]
        self.project['date'] = result[1]
        self.project['memo'] = result[2]
        self.ui.textEdit.append(f"<p><b>{html.escape(_('Project summary'))}</b></p>")
        msg = f"<p>{self.app.project_name}<br />"
        msg += f'{_("Project path: ")}{self.app.project_path}<br />'
        msg += f"{_('Project date: ')}{self.project['date']}<br />"
        sql = "select memo from project"
        cur.execute(sql)
        memo_res = cur.fetchone()
        if memo_res[0] != "":
            msg += _("Project memo: ") + f"<br /><i>{memo_res[0]}</i><br />▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔<br />"
        sql = "select count(id) from source"
        cur.execute(sql)
        files_res = cur.fetchone()
        text_res = self.app.get_text_filenames()
        image_res = self.app.get_image_filenames()
        av_res = self.app.get_av_filenames()
        msg += _("Files: ") + f"{files_res[0]} | Text files: {len(text_res)} | Image files: {len(image_res)} | AV files: {len(av_res)}<br />"
        sql = "select count(caseid) from cases"
        cur.execute(sql)
        res = cur.fetchone()
        msg += f"{_('Cases: ')}{res[0]} | "
        sql = "select count(catid) from code_cat"
        cur.execute(sql)
        res = cur.fetchone()
        msg += f"{_('Code categories: ')}{res[0]} | "
        sql = "select count(cid) from code_name"
        cur.execute(sql)
        res = cur.fetchone()
        msg += f"{_('Codes: ')}{res[0]}<br />"
        sql = "select count(name) from attribute_type"
        cur.execute(sql)
        res = cur.fetchone()
        msg += f"{_('Attributes: ')}{res[0]} | "
        sql = "select count(jid) from journal"
        cur.execute(sql)
        res = cur.fetchone()
        msg += f"{_('Journals: ')}{res[0]}<br />"
        cur.execute("select name from source where id=?", [result[4]])
        bookmark_filename = cur.fetchone()
        if bookmark_filename is not None and result[5] is not None:
            msg += f"Text Bookmark: {bookmark_filename[0]}, position: {result[5]}<br />"
        cur.execute("select name from source where id=?", [result[6]])
        avbookmark_filename = cur.fetchone()
        if avbookmark_filename is not None and result[6] is not None:
            msg += f"A/V Bookmark: {avbookmark_filename[0]}, Milliseconds: {result[7]}, Text position: {result[8]}<br />"
        bad_links = self.app.check_bad_file_links()
        if bad_links:
            span = '<span style="color:red">'
            #self.ui.textEdit.append(span + _("Bad links to files") + "</span>")
            msg += span + _("Bad links to files") + "</span><br />"
            for lnk in bad_links:
                #self.ui.textEdit.append(span + lnk['name'] + "   " + lnk['mediapath'] + '</span><br />')
                msg += span + lnk['name'] + "   " + lnk['mediapath'] + '</span><br />'
            self.ui.actionManage_bad_links_to_files.setEnabled(True)
        else:
            self.ui.actionManage_bad_links_to_files.setEnabled(False)
        msg += "▔" * 20 + "</p>"
        self.ui.textEdit.append(msg)
        self.request_project_summary_update()
        self.ui.tabWidget.setCurrentWidget(self.ui.tab_action_log)
        self.ui.textEdit.verticalScrollBar().setValue(self.ui.textEdit.verticalScrollBar().maximum())

    def close_project(self):
        """ Close an open project.
        Remove widgets from tabs, clear dialog list. Close app connection.
        Delete old backups. Hide menu options. """

        self.app.ai_mcp_server.reset_project_state()
        self.close_journals()
        self.close_segment_links()
        self.close_memo_manager()
        self.app.link_coded['fromtype'] = self.app.link_coded['fromid'] = None  # A started link belongs to this project
        for tab_widget in (self.ui.tab_reports, self.ui.tab_coding, self.ui.tab_manage):
            self.clear_tab_widgets(tab_widget, show_placeholder=True)
        # Added if statement for the first opening of QualCoder. Looks odd closing a project that is not there.
        if self.app.project_name != "":
            self.ui.textEdit.append(_("Closing project: ") + self.app.project_name +"\n" + "▔" * 20 + "\n")
            self.app.append_recent_project(self.app.project_path)
        # AI
        if self.ai_chat_window is not None:
            self.ai_chat_window.close()
        if self.app.ai is not None:
            self.app.ai.close()
        if getattr(self.app, "vectorstore", None) is not None:
            self.app.vectorstore.close()
        
        if self.app.conn is not None:
            try:
                self.app.conn.commit()
                self.app.conn.close()
            except Exception as e_:  # TODO add specific exception
                print(e_)
                logger.warning(e_)
                self.app.conn = None
        self.delete_backup_folders()
        self.fill_recent_projects_menu_actions()
        self.app.conn = None
        self.app.project_path = ""
        self.app.project_name = ""
        self.app.coding_tree_collapsed.clear()
        self.app.delete_backup_path_name = ""
        self.app.delete_backup = True
        self.project = {"databaseversion": "", "date": "", "memo": "", "about": ""}
        self.fill_recent_projects_list()  # No open project left to highlight
        self.hide_menu_options()
        self.setWindowTitle("QualCoder")
        self.app.write_config_ini(self.app.settings, self.app.ai_models)
        self.ui.tabWidget.setCurrentWidget(self.ui.tab_action_log)
        self.ui.textEdit.verticalScrollBar().setValue(self.ui.textEdit.verticalScrollBar().maximum())

    def delete_backup_folders(self) -> None:
        """ Delete the most current backup created on opening a project,
        providing the project was not changed in any way.
        Delete the oldest backups if more than BACKUP_NUM are created.
        Backup name format: directories/projectname_BKUP_yyyymmdd_hh.qda
        Requires: self.settings['backup_num'] """

        project_path = Path(self.app.project_path)
        if self.app.project_path == "" or not project_path.exists():
            return
        if self.app.delete_backup_path_name != "" and self.app.delete_backup:
            try:
                shutil.rmtree(self.app.delete_backup_path_name)
            except Exception as err:
                print(str(err))
                logger.warning(str(err))
        # Get a list of backup folders for the current project. Path handles both
        # slash styles and also relative project paths without producing an empty
        # parent directory.
        directory = project_path.parent
        project_name_and_bkup = project_path.stem + "_BKUP_"
        try:
            backups = [
                path for path in directory.iterdir()
                if path.is_dir()
                and path.name.startswith(project_name_and_bkup)
                and path.suffix.lower() == ".qda"
            ]
        except OSError as err:
            logger.warning(str(err))
            return
        # Sort newest to oldest, and remove any that are more than BACKUP_NUM position in the list
        backups.sort(key=lambda path: path.name, reverse=True)
        to_remove = []
        if len(backups) > self.app.settings['backup_num']:
            to_remove = backups[self.app.settings['backup_num']:]
        if not to_remove:
            return
        for backup_path in to_remove:
            try:
                if backup_path != '':
                    shutil.rmtree(backup_path)
                    self.ui.textEdit.append(_("Deleting: ") + str(backup_path))
            except Exception as err:
                print(str(err))
                logger.warning(str(err))

    # AI Menu Actions
    def ai_setup_wizard(self):
        """Action triggered by AI Setup Wizard menu item or at the first start of QualCoder."""
        if not ai_runtime_ready(self.app) and not self.load_ai_runtime_modal(_("AI Setup Wizard")):
            return
        if self.app.settings['ai_enable'] == 'True':
            msg = _('The AI is setup and enabled, so there is nothing to do here. '
                    'Go to AI > settings to change the current model or other settings.')
            Message(self.app, _('AI Setup Wizard'), msg).exec() 
            return
        self.ui.textEdit.append(_('AI: Setup Wizard'))
        QtWidgets.QApplication.processEvents()  # update ui
        self.app.ai.init_llm(self, rebuild_vectorstore=False, enable_ai=True)
        self._show_pending_ai_model_upgrade_offer()
        self.update_ai_menu_options()
        self.ai_chat_window.refresh_placeholder_if_visible()
        self.ui.textEdit.append(_('AI: Setup Wizard finished'))
        if self.app.settings['ai_enable'] == 'True':
            ai_status = self.app.get_ai_status()
            if ai_status == 'reading data':
                msg = _('The AI setup is complete. The AI is now reading your project data in the background.')
            elif ai_status == 'ready':
                msg = _('The AI setup is complete and the AI is ready to use.')
            else:
                msg = _('The AI setup is complete.')
            Message(self.app, _('AI Setup Wizard'), msg).exec()
        
    def ai_settings(self):
        """ Action triggered by AI Settings menu item."""
        self.change_settings(section='AI')

    def ai_rebuild_memory(self):
        """ Action triggered by AI Rebuild Internal Memory menu item."""
        if not ensure_ai_ready(self.app, _("Rebuild AI Memory")):
            return
        
        msg = _('This will re-read all of your empirical documents, which may take some time. Do you want to continue?')
        mb = QtWidgets.QMessageBox(self)
        mb.setWindowTitle(_('Rebuild AI Memory'))
        mb.setText(msg)
        mb.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Ok |
                            QtWidgets.QMessageBox.StandardButton.Abort)
        mb.setStyleSheet(f'* {{font-size: {self.app.settings["fontsize"]}pt}}')
        if mb.exec() == QtWidgets.QMessageBox.StandardButton.Ok: 
            self.ui.tabWidget.setCurrentIndex(0)  # Show action log
            self.app.ai.sources_vectorstore.init_vectorstore(rebuild=True)
    
    def ai_prompts(self, initial_prompt_name: str = "", initial_prompt_scope: str = ""):
        """ Action triggered by AI Prompts menu item."""
        from qualcoder.ai_prompt_library import DialogAiEditPrompts

        DialogAiEditPrompts(
            self.app,
            initial_prompt_name=initial_prompt_name,
            initial_prompt_scope=initial_prompt_scope,
        ).exec()

    def ai_go_chat(self):
        """Action triggered by AI Agent menu item."""
        if self.ai_chat_sidebar_mode:
            self.set_ai_chat_sidebar_mode(True, persist=False)
        else:
            self.set_ai_chat_sidebar_mode(False, persist=False)
            self.ui.tabWidget.setCurrentWidget(self.ui.tab_ai_agent)

    def ai_go_analysis(self) -> None:
        """Start the AI analysis selected in the Analysis menu."""

        if not ensure_ai_ready(self.app, _("AI Analysis")):
            return
        if self.ai_chat_window is None:
            return
        handlers = {
            self.ui.actionAI_topic_exploration: (self.ai_chat_window.new_topic_exploration, True),
            self.ui.actionAI_text_analysis: (self.ai_chat_window.new_text_analysis, False),
            self.ui.actionAI_code_analysis: (self.ai_chat_window.new_code_analysis, True),
        }
        selected_handler = handlers.get(self.sender())
        if selected_handler is None:
            logger.warning("Unknown AI analysis menu action")
            return
        handler, show_ai_agent = selected_handler
        if show_ai_agent:
            self.set_ai_chat_sidebar_mode(False, persist=False)
            self.ui.tabWidget.setCurrentWidget(self.ui.tab_ai_agent)
        handler()

    def ai_check_project_readiness(self) -> None:
        """Start an AI Agent chat that assesses the current project."""

        if not ensure_ai_ready(self.app, _("AI Agent")):
            return
        if self.ai_chat_window is None:
            return
        self.set_ai_chat_sidebar_mode(False, persist=False)
        self.ui.tabWidget.setCurrentWidget(self.ui.tab_ai_agent)
        self.ai_chat_window.new_project_ai_readiness_chat()

    def ai_go_help_support(self):
        """Action triggered by Help > Ask the AI Agent."""

        if not ensure_ai_ready(self.app, _("AI Agent")):
            return
        if self.app.settings['ai_enable'] != 'True':
            msg = _('Please enable the AI first and set it up in Settings.')
            Message(self.app, _('AI Agent'), msg).exec()
            return
        if self.ai_chat_sidebar_mode:
            self.set_ai_chat_sidebar_mode(True, persist=False)
        else:
            self.set_ai_chat_sidebar_mode(False, persist=False)
            self.ui.tabWidget.setCurrentWidget(self.ui.tab_ai_agent)
        self.ai_chat_window.new_help_support_chat()

    def ai_go_search(self):
        """ Action triggered by AI Search and Coding menu item."""
        if not ensure_ai_loaded(self.app, _("AI Search")):
            return
        if self.app.settings['ai_enable'] != 'True':
            msg = _('Please enable the AI first and set it up in Settings.')
            Message(self.app, _('Rebuild AI Memory'), msg).exec() 
            return
        self.text_coding(task='ai_search')

    '''def get_latest_github_release(self):
        """Show a compact version header."""

        self.ui.textEdit.append(
            f'<p><b>{html.escape(self.app.version)}</b> &middot; '
            f'<a href="qualcoder://action/about">{html.escape(_("About"))}</a></p>')
        if "beta" in self.app.version.lower():
            return
        try:
            _json = json.loads(urllib.request.urlopen(urllib.request.Request(
                'https://api.github.com/repos/ccbogel/QualCoder/releases/latest',
                headers={'Accept': 'application/vnd.github.v3+json'},
            )).read())
            release_version_number = _json['name'].split()[1]
            tmp_release_num = release_version_number.split('.', 1)
            release_num = float(tmp_release_num[0] + '.' + tmp_release_num[1].replace('.', ''))
            temp_this_version = self.app.version.replace("QualCoder", "")
            tmp_this_version_num = temp_this_version.split('.', 1)
            this_version_num = float(tmp_this_version_num[0] + '.' + tmp_this_version_num[1].replace('.', ''))
            release_link = (f'<a href="{html.escape(_json["html_url"])}">'
                            f'{html.escape(_json["name"])}</a>')
            if release_num > this_version_num:
                html_string = '<span style="color:red">' + html.escape(_("Newer release available: "))
                self.ui.textEdit.append(html_string + release_link + '</span>')
            elif str(release_num) == str(this_version_num):
                self.ui.textEdit.append(html.escape(_("Latest Release: ")) + release_link)
            else:
                self.ui.textEdit.append(_("This version may be a pre-release version."))
        except Exception as err:
            print(err)
            logger.warning(str(err))'''

def gui():
    # print("Qt version: " + str(QtCore.qVersion()))
    qual_app = App()
    settings = qual_app.settings
    ai_models = qual_app.ai_models
    project_path = qual_app.get_most_recent_projectpath()
    
    if sys.platform in ["linux", "bsd"]: 
        QtWidgets.QApplication.setDesktopFileName("QualCoder")
        
    # Prefer Fusion during initialization, then enforce it before applying colors.
    os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")
    # Native video frame must not force sibling widgets native
    QtWidgets.QApplication.setAttribute(
        QtCore.Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings)
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    app._qc_installed_translators = []
    # Mouse wheel must not change closed comboboxes by accident, in any dialog
    app._qc_combo_wheel_guard = ComboWheelGuard(app)
    app.installEventFilter(app._qc_combo_wheel_guard)
    # Noto Sans - for general application
    install_noto_sans()
    QtGui.QFontDatabase.addApplicationFont(str(qc_config_folder / "NotoSans-Regular.ttf"))
    # DroidSandMono - for wordcloud
    install_droid_sans_mono()
    qual_app.apply_theme(settings)
    qta.reset_cache()
    qta.set_defaults(
        color=qual_app.qtawesome_icon_color,
        color_disabled=qual_app.qtawesome_icon_color_disabled
    )
    if sys.platform != 'darwin':
        qualcoder32_icon = b'iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAHlHpUWHRSYXcgcHJvZmlsZSB0eXBlIGV4aWYAAHja7ZdZkuS2DkX/uQovQRzAYTkkQUZ4B2/5PqAys7Kq2u52vP50KlKiOIDgvZjk1v/+3O4PfkHy5ZKUmlvOF7/UUgudRr3uXzt3f6VzP7/wGOL9U797DQS6Is94v5b+mN/pl48Fzz38+Nzv6mMk1Iegx8BTYLSdbTd9V5L+cPf79BDU1t3IrZZ3VcdD1fmYeFR5/GO5T/gUYu/uvSMVUFJhVgxhRR+vc6+3BtH+Pnb+dr9iZh5zTrs5HgGJtyYA8ul4z+d1vQP0CeRny31F/9X6An7oj/74Bcv8wIjGDwe8/Bj8A/HbxvGlUfg8MNuL4W8g761173WfrqcMovlhUZd7omNrmDiAPJ5lmavwF9rlXO2yTfo1IUeveQ2u6ZsPIL6dT15999uv85x+omIKKxSeIUyIsr4aS2hhRuMp2eV3KLFFjRWyZlguRrrDSxd/9m1nv+krO6tnavAI8yz528v90+C/udze0yDyV31hhV7BLBc1jDm7MwtC/H7wJgfg5/Wg/3qzH0wVBuXAXDlgv8YtYoj/sK14eI7ME563V3hX9CEAiNhbUAYXSP7KPorP/iohFO/BsUJQR/MQUxgw4EWComRIEW9xJdRge7Om+DM3SMjBuolNECExxwI3LXbISkmwn5IqNtQlShKRLEWqkyY9x5yy5JxLtiDXSyypSMmllFpa6TXWVKXmWmqtrfYWWiQGSsuttNpa6z24zkYdWZ35nZ4RRhxpyMijjDra6BPzmWnKzLPMOtvsGjQqYUKzFq3atC/vFpFipSUrr7LqaqtvbG3HnbbsvMuuu+3+Yu3B6rfrX7DmH6yFw5TNKy/W6HWlPEV4CydinMFYSB7GizGAQQfj7Ko+pWDMGWdXCziFBJQU48apN8agMC0fZPsXdx/M/RJvTuov8RZ+xpwz6n4Hcw7qvvP2A9bU8tw8jN1eaJheEe9jTg/V8b8ubv/v8z9Bv1MQpNbL7ITGmISkmaxjdS7e3KQO6cYhS8b0637BKAaXRJMTl/a+WhiLnL5zshk9r9ZkFZVZNI+rO5lb02o91rIxUsV8pE8WxIzkLtkvZcKu61q689hotTo+ERrOsQcmFzE4wkjGFWREpJckoaSOYMGQZfe2ppexZZlj9hFxF5a1Varfa5d1FZT2MqOW7IbMESqpOPZy0b2TeNyyUetY4/r0xPpjsoPtFtZnGAF7DOHkVjvuZt27z96yQZMmo2CBzwjD6zqLaIWhAcSVFyXugGV2XaQQLHeKukLLo2rfKfe1JY62lKbu7hvHpqoUEGx75E0i311L86t4GwlCFlER3wf+ymHJzEp9kI7CA9LYvKxhqjRKj5WIWnOWoSqDmAyg2XhZXZzpNaVrMr0GmUoOGK3NddCZdiYsh6riUL/9sLO9zrj61YfKIoskOFl9foEWYWlYq7ShZTYvhAstfjB9+3a2A3dwqRDstyMMqo3lpKTO3qd+SCtxyBL+q0nqg8AnkXDpVRKhfM0FeuvCWnITl4lwpZcStae1PBEPWzOLaokQCjRpt8mCbk6ChXLACKQISD3mqy+hE7ycbz2lZub5UnY0+6xQAw1dtVqK/2pR357uoBBAYWDwBSunRjNxt1iPWYsdpnAO2elHcjiMrOhYTqGAJ8C1TpztWqN7zJIjatglrtLMLKu5ntzGQw2iPW7VPQu1qV9g6dYUo7umVTAQw3ssMgTGx7vtstDmMnuo9Y2qVWRfttds6D0KRyttSz4qmgnIwqezxQ6VDL4RIBsGM74BIzsGBEUkRozYXaWGt502SJyG2k69/BO+n8S6/VjPY4d5oI/6FPx3T2xPJoZ32FDzQnUAQKTbxfpSMHsmGuqtOlOUQoSK+mxQ9UNzvGmz8FbButzPNn+trQMLS1rC0cOXD6lUEbM7xZXZL1cpyXzu4V8EPW+c5Vt/k4iZQRPkMz51P60I/REqDg3n09/kgmpjjgi7yP4fdrkWR4HP0lQt+nyH246Gv5Y2NTdfS/RD+Rac+6QBi5CzElSxz7hyxlKADm0tkMZACNQ+ic+EIncdt8QCKy4thnagSprDLMrqEZCZ8tlpKkqZLxkhVDEcb3h1IEE0fXed1iz+tDv+tHkgqfrNcBRELtsq2Qwhi+T8Ja12DpDHpOCivovNjoa2jehDQJ/hJIhE1CaW6MxxdpPuSGlJxyC6gEgpTdR2J3KUllUnVVabo9U7tiaqVfqxwPbOph3WTQs6LwDUwhHdpIBzTCWPPbPYSdRoWvqo5Vtp4E4DTE9OOImeNEeu33VaeCd0rkkNGU+uGAVoOsUgOZivxJFXv0HD+4mAJ21Qa2TcRy00Dr4ww7DdSduEaQQTc3IIY1Oj5novtvr5w/JfLlKiiIb75BEUKtxZLJiH35ksQ1LDCgTa+8Y8y5i3tV68OOoAJaTY+sBa8yYDKVnamcfF9NimP/KuYfKwjXkgnOQTA1UKrHEjx2r2aVAHNyI+SVQvy9RrUenkSIWRlaObv0KYeSWFOoWWWFBOw5PDh4u7NlzrZCvzCMjlRiQlkVE6PXIqH9o/Kevcbykg/xP0i4IiXz6NCPcXkG3wBnlTA/kAAAGFaUNDUElDQyBwcm9maWxlAAB4nH2RPUjDQBzFX1Nr/ag4WFDEIUN1siAq4qhVKEKFUCu06mBy6YfQpCFJcXEUXAsOfixWHVycdXVwFQTBDxA3NydFFynxf0mhRawHx/14d+9x9w4QqkWmWW1jgKbbZjIeE9OZFTH4im4E0I9OtMvMMmYlKYGW4+sePr7eRXlW63N/jh41azHAJxLPMMO0ideJpzZtg/M+cZgVZJX4nHjUpAsSP3Jd8fiNc95lgWeGzVRyjjhMLOabWGliVjA14kniiKrplC+kPVY5b3HWimVWvyd/YSirLy9xneYQ4ljAIiSIUFDGBoqwEaVVJ8VCkvZjLfyDrl8il0KuDTByzKMEDbLrB/+D391auYlxLykUAwIvjvMxDAR3gVrFcb6PHad2AvifgSu94S9VgelP0isNLXIE9G4DF9cNTdkDLneAgSdDNmVX8tMUcjng/Yy+KQP03QJdq15v9X2cPgAp6ipxAxwcAiN5yl5r8e6O5t7+PVPv7wfz2XJ065JIMgAAF41pVFh0WE1MOmNvbS5hZG9iZS54bXAAAAAAADw/eHBhY2tldCBiZWdpbj0i77u/IiBpZD0iVzVNME1wQ2VoaUh6cmVTek5UY3prYzlkIj8+Cjx4OnhtcG1ldGEgeG1sbnM6eD0iYWRvYmU6bnM6bWV0YS8iIHg6eG1wdGs9IlhNUCBDb3JlIDQuNC4wLUV4aXYyIj4KIDxyZGY6UkRGIHhtbG5zOnJkZj0iaHR0cDovL3d3dy53My5vcmcvMTk5OS8wMi8yMi1yZGYtc3ludGF4LW5zIyI+CiAgPHJkZjpEZXNjcmlwdGlvbiByZGY6YWJvdXQ9IiIKICAgIHhtbG5zOmlwdGNFeHQ9Imh0dHA6Ly9pcHRjLm9yZy9zdGQvSXB0YzR4bXBFeHQvMjAwOC0wMi0yOS8iCiAgICB4bWxuczp4bXBNTT0iaHR0cDovL25zLmFkb2JlLmNvbS94YXAvMS4wL21tLyIKICAgIHhtbG5zOnN0RXZ0PSJodHRwOi8vbnMuYWRvYmUuY29tL3hhcC8xLjAvc1R5cGUvUmVzb3VyY2VFdmVudCMiCiAgICB4bWxuczpzdFJlZj0iaHR0cDovL25zLmFkb2JlLmNvbS94YXAvMS4wL3NUeXBlL1Jlc291cmNlUmVmIyIKICAgIHhtbG5zOnBsdXM9Imh0dHA6Ly9ucy51c2VwbHVzLm9yZy9sZGYveG1wLzEuMC8iCiAgICB4bWxuczpHSU1QPSJodHRwOi8vd3d3LmdpbXAub3JnL3htcC8iCiAgICB4bWxuczpkYz0iaHR0cDovL3B1cmwub3JnL2RjL2VsZW1lbnRzLzEuMS8iCiAgICB4bWxuczpleGlmPSJodHRwOi8vbnMuYWRvYmUuY29tL2V4aWYvMS4wLyIKICAgIHhtbG5zOnBob3Rvc2hvcD0iaHR0cDovL25zLmFkb2JlLmNvbS9waG90b3Nob3AvMS4wLyIKICAgIHhtbG5zOnRpZmY9Imh0dHA6Ly9ucy5hZG9iZS5jb20vdGlmZi8xLjAvIgogICAgeG1sbnM6eG1wPSJodHRwOi8vbnMuYWRvYmUuY29tL3hhcC8xLjAvIgogICB4bXBNTTpEb2N1bWVudElEPSJhZG9iZTpkb2NpZDpwaG90b3Nob3A6ZWU1YjRlNWUtNGU1MS02NzRkLTk1ZDItNTIwMzA3YWQ0MWFhIgogICB4bXBNTTpJbnN0YW5jZUlEPSJ4bXAuaWlkOmJjMTRjZDA2LTQzYzItNDBhOS1iOGExLWY3NjZjMGI0NzVkMSIKICAgeG1wTU06T3JpZ2luYWxEb2N1bWVudElEPSJ4bXAuZGlkOmE1ZTMzYzY4LTAyNGEtNzk0MS05N2VmLWZhN2NjODExODdlOSIKICAgR0lNUDpBUEk9IjIuMCIKICAgR0lNUDpQbGF0Zm9ybT0iTGludXgiCiAgIEdJTVA6VGltZVN0YW1wPSIxNjM2MTUzNzY5NTY3OTIyIgogICBHSU1QOlZlcnNpb249IjIuMTAuMTgiCiAgIGRjOkZvcm1hdD0iaW1hZ2UvcG5nIgogICBleGlmOlBpeGVsWERpbWVuc2lvbj0iNTEyIgogICBleGlmOlBpeGVsWURpbWVuc2lvbj0iNTEyIgogICBwaG90b3Nob3A6Q29sb3JNb2RlPSIzIgogICB0aWZmOk9yaWVudGF0aW9uPSIxIgogICB0aWZmOlJlc29sdXRpb25Vbml0PSIyIgogICB0aWZmOlhSZXNvbHV0aW9uPSI3MjAwMDAvMTAwMDAiCiAgIHRpZmY6WVJlc29sdXRpb249IjcyMDAwMC8xMDAwMCIKICAgeG1wOkNyZWF0ZURhdGU9IjIwMjEtMTEtMDVUMTE6MzU6NDkrMDE6MDAiCiAgIHhtcDpDcmVhdG9yVG9vbD0iR0lNUCAyLjEwIgogICB4bXA6TWV0YWRhdGFEYXRlPSIyMDIxLTExLTA1VDEyOjM0OjMxKzAxOjAwIgogICB4bXA6TW9kaWZ5RGF0ZT0iMjAyMS0xMS0wNVQxMjozNDozMSswMTowMCI+CiAgIDxpcHRjRXh0OkxvY2F0aW9uQ3JlYXRlZD4KICAgIDxyZGY6QmFnLz4KICAgPC9pcHRjRXh0OkxvY2F0aW9uQ3JlYXRlZD4KICAgPGlwdGNFeHQ6TG9jYXRpb25TaG93bj4KICAgIDxyZGY6QmFnLz4KICAgPC9pcHRjRXh0OkxvY2F0aW9uU2hvd24+CiAgIDxpcHRjRXh0OkFydHdvcmtPck9iamVjdD4KICAgIDxyZGY6QmFnLz4KICAgPC9pcHRjRXh0OkFydHdvcmtPck9iamVjdD4KICAgPGlwdGNFeHQ6UmVnaXN0cnlJZD4KICAgIDxyZGY6QmFnLz4KICAgPC9pcHRjRXh0OlJlZ2lzdHJ5SWQ+CiAgIDx4bXBNTTpIaXN0b3J5PgogICAgPHJkZjpTZXE+CiAgICAgPHJkZjpsaQogICAgICBzdEV2dDphY3Rpb249ImNyZWF0ZWQiCiAgICAgIHN0RXZ0Omluc3RhbmNlSUQ9InhtcC5paWQ6YTVlMzNjNjgtMDI0YS03OTQxLTk3ZWYtZmE3Y2M4MTE4N2U5IgogICAgICBzdEV2dDpzb2Z0d2FyZUFnZW50PSJBZG9iZSBQaG90b3Nob3AgQ0MgKFdpbmRvd3MpIgogICAgICBzdEV2dDp3aGVuPSIyMDIxLTExLTA1VDExOjM1OjQ5KzAxOjAwIi8+CiAgICAgPHJkZjpsaQogICAgICBzdEV2dDphY3Rpb249ImNvbnZlcnRlZCIKICAgICAgc3RFdnQ6cGFyYW1ldGVycz0iZnJvbSBpbWFnZS9wbmcgdG8gYXBwbGljYXRpb24vdm5kLmFkb2JlLnBob3Rvc2hvcCIvPgogICAgIDxyZGY6bGkKICAgICAgc3RFdnQ6YWN0aW9uPSJzYXZlZCIKICAgICAgc3RFdnQ6Y2hhbmdlZD0iLyIKICAgICAgc3RFdnQ6aW5zdGFuY2VJRD0ieG1wLmlpZDo0NTJhODhhNi1iYWVjLTgzNDktODZjNy0xMWM0NWVmY2IyNDEiCiAgICAgIHN0RXZ0OnNvZnR3YXJlQWdlbnQ9IkFkb2JlIFBob3Rvc2hvcCBDQyAoV2luZG93cykiCiAgICAgIHN0RXZ0OndoZW49IjIwMjEtMTEtMDVUMTI6MjQ6MTMrMDE6MDAiLz4KICAgICA8cmRmOmxpCiAgICAgIHN0RXZ0OmFjdGlvbj0ic2F2ZWQiCiAgICAgIHN0RXZ0OmNoYW5nZWQ9Ii8iCiAgICAgIHN0RXZ0Omluc3RhbmNlSUQ9InhtcC5paWQ6MDU3OGM4ZTMtYjllNC03ZjRiLWEyOGMtYWExNmYzOGJmZjA5IgogICAgICBzdEV2dDpzb2Z0d2FyZUFnZW50PSJBZG9iZSBQaG90b3Nob3AgQ0MgKFdpbmRvd3MpIgogICAgICBzdEV2dDp3aGVuPSIyMDIxLTExLTA1VDEyOjM0OjMxKzAxOjAwIi8+CiAgICAgPHJkZjpsaQogICAgICBzdEV2dDphY3Rpb249ImNvbnZlcnRlZCIKICAgICAgc3RFdnQ6cGFyYW1ldGVycz0iZnJvbSBhcHBsaWNhdGlvbi92bmQuYWRvYmUucGhvdG9zaG9wIHRvIGltYWdlL3BuZyIvPgogICAgIDxyZGY6bGkKICAgICAgc3RFdnQ6YWN0aW9uPSJkZXJpdmVkIgogICAgICBzdEV2dDpwYXJhbWV0ZXJzPSJjb252ZXJ0ZWQgZnJvbSBhcHBsaWNhdGlvbi92bmQuYWRvYmUucGhvdG9zaG9wIHRvIGltYWdlL3BuZyIvPgogICAgIDxyZGY6bGkKICAgICAgc3RFdnQ6YWN0aW9uPSJzYXZlZCIKICAgICAgc3RFdnQ6Y2hhbmdlZD0iLyIKICAgICAgc3RFdnQ6aW5zdGFuY2VJRD0ieG1wLmlpZDo1ZGM3ZDg0Ny1kNGRhLTk1NGUtYTQ0NC00NzhmOGVhZjY3MDEiCiAgICAgIHN0RXZ0OnNvZnR3YXJlQWdlbnQ9IkFkb2JlIFBob3Rvc2hvcCBDQyAoV2luZG93cykiCiAgICAgIHN0RXZ0OndoZW49IjIwMjEtMTEtMDVUMTI6MzQ6MzErMDE6MDAiLz4KICAgICA8cmRmOmxpCiAgICAgIHN0RXZ0OmFjdGlvbj0ic2F2ZWQiCiAgICAgIHN0RXZ0OmNoYW5nZWQ9Ii8iCiAgICAgIHN0RXZ0Omluc3RhbmNlSUQ9InhtcC5paWQ6YzJlMmQyMmEtZWUyNy00MTEzLTg0OTQtYTRhZDYzMjhkOTBmIgogICAgICBzdEV2dDpzb2Z0d2FyZUFnZW50PSJHaW1wIDIuMTAgKExpbnV4KSIKICAgICAgc3RFdnQ6d2hlbj0iKzExOjAwIi8+CiAgICA8L3JkZjpTZXE+CiAgIDwveG1wTU06SGlzdG9yeT4KICAgPHhtcE1NOkRlcml2ZWRGcm9tCiAgICBzdFJlZjpkb2N1bWVudElEPSJhZG9iZTpkb2NpZDpwaG90b3Nob3A6N2YxMDM5N2ItZTBmZi05NzRlLThkMjktY2VmZDU3MGFiNDFiIgogICAgc3RSZWY6aW5zdGFuY2VJRD0ieG1wLmlpZDowNTc4YzhlMy1iOWU0LTdmNGItYTI4Yy1hYTE2ZjM4YmZmMDkiCiAgICBzdFJlZjpvcmlnaW5hbERvY3VtZW50SUQ9InhtcC5kaWQ6YTVlMzNjNjgtMDI0YS03OTQxLTk3ZWYtZmE3Y2M4MTE4N2U5Ii8+CiAgIDxwbHVzOkltYWdlU3VwcGxpZXI+CiAgICA8cmRmOlNlcS8+CiAgIDwvcGx1czpJbWFnZVN1cHBsaWVyPgogICA8cGx1czpJbWFnZUNyZWF0b3I+CiAgICA8cmRmOlNlcS8+CiAgIDwvcGx1czpJbWFnZUNyZWF0b3I+CiAgIDxwbHVzOkNvcHlyaWdodE93bmVyPgogICAgPHJkZjpTZXEvPgogICA8L3BsdXM6Q29weXJpZ2h0T3duZXI+CiAgIDxwbHVzOkxpY2Vuc29yPgogICAgPHJkZjpTZXEvPgogICA8L3BsdXM6TGljZW5zb3I+CiAgPC9yZGY6RGVzY3JpcHRpb24+CiA8L3JkZjpSREY+CjwveDp4bXBtZXRhPgogICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAKICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIAogICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAKICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIAogICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAKICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIAogICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAKICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIAogICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAKICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIAogICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAKICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIAogICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAKICAgICAgICAgICAgICAgICAgICAgICAgICAgCjw/eHBhY2tldCBlbmQ9InciPz7mcyShAAAACXBIWXMAAAsTAAALEwEAmpwYAAAAB3RJTUUH5QsFFwkdYf6D1wAAA2NJREFUSMftVl9IU1EYP7fd1VX8y8r/yMAtcoWDwGES5EAoTGeUkFGSrD0k+rKRCQ7qRV+ESkEMQXQPqSAo+K8xZuGQ8s9Q9CpqugkhUyduNtfm5p07PUyOh+t0+iC9+OM83Hu+7/f9zvnu+b5zCQghOE9cAueMC4H/L0AGnTWZTLOzszMzM16vFwDA5XLFYnFGRoZAICAIwu/bt61s2pY3HSvbft8+ACCKHxubdvXa9UQuxWWFIljH1GQyNTQ0NDY2BhVWKBQvH7/wfLV71z1HrZwoMu2ZKE164xLJCS4wODiYn58fctfK269z+Hc5RPD0Rt6MkbzJoSLD2AJ9fX2FhYXILzMzUy6XJycnEwSxtrbW0dFhMBiQtUL86lFOQVx2EhnG9fv8mxNr7mUnsoYLI7PVuVciKAAAgBBCCBcXF/FVaDSa3d1diGFvb0+r1eI+BoMBd9iYt+jLewaedATG6KdvgXkAIfT5fAqFAjF7enrgMZicnERuEonE7XbjVve2C9ewTP8+EJibm0M0lUrl9/vh8Whvb0fOQ0NDLKt1wYIERmp1BwLNzc2IMzU1BU+E3W5HzlVVVTAUAIRQLpcjjtPpDMnB8xnSmQQAtLa2IoLD4TAajVarlWEYiqIEAkF6ejpFUfjnjY+PR882m43H452hklNSUlgzEomkpqZGKpWSJIlWfVhHBBGiaiCExcXFIYtLrVbv7OwEdi2TyU6fIgAhbGpqQgSRSFRXV9fV1dXZ2alSqXCNkpKS9fX1hYUFNFNZWXkqgenpacSprq7GzVtbW/X19Xi6SktL0ater2eF+2Ox//wwFBhTmh8HAgzD4Fnq7e1l0fr7+48mLSsri1VoXpdnWD2A6mBl5NeBAIRwfn4eJ7e0tLhcLpys0+lYAuPj47iDc9NheDeIon9/2+fzMhDCw2bX3d1dVFSE+Hw+X6lU8vl8DodjsVja2trGxsZwgfLyctmDgoSkhPC/lx3Ltg3t6mHfjiTv1OZGJ8Wy2zWroZ4SXx5+jqGiDw9+NFfyXhqbygtyZcpksqWlpYqKiuNilZWVDQ8Pn3CsE/NS733MQ9GD3GgBmM1mmqZpmvZ4PPiVKRQKAQAMw9A0bRydMC+ZV/Xm5/efxgkSeKL4hFvJEXFRIa7Mi9+WC4Gz4x8imSOgwBMa1AAAAABJRU5ErkJggg=='
        pm = QtGui.QPixmap()
        pm.loadFromData(QtCore.QByteArray.fromBase64(qualcoder32_icon), "png")
        app.setWindowIcon(QtGui.QIcon(pm))

    lang = settings.get('language', 'en')
    translator = gettext.NullTranslations()
    startup_language_error = None
    if lang != 'en':
        zip_sync_error = None
        try:
            qual_app.sync_current_language_zip(lang)
        except Exception as err:
            print(err)
            logger.error(err)
            zip_sync_error = err
        qm_path = qual_app.get_language_file_path(lang, 'qm')
        mo_path = qual_app.get_language_file_path(lang, 'mo')
        try:
            if qm_path is None or mo_path is None:
                raise FileNotFoundError(f"Missing translation files for language '{lang}'")
            qt_translator = QtCore.QTranslator()
            if not qt_translator.load(qm_path):
                raise RuntimeError(f"Could not load Qt translation file: {qm_path}")
            with open(mo_path, 'rb') as file_:
                translator = gettext.GNUTranslations(file_)
            app.installTranslator(qt_translator)
            app._qc_installed_translators.append(qt_translator)

            qt_translations_path = QtCore.QLibraryInfo.path(QtCore.QLibraryInfo.LibraryPath.TranslationsPath)
            qt_base_candidates = [f"qtbase_{lang}"]
            locale_name = QtCore.QLocale(lang).name()
            if locale_name:
                qt_base_candidates.append(f"qtbase_{locale_name}")
            qt_base_candidates = list(dict.fromkeys(qt_base_candidates))
            qt_base_translator = QtCore.QTranslator()
            qt_base_loaded = False
            for candidate in qt_base_candidates:
                if qt_base_translator.load(candidate, qt_translations_path):
                    app.installTranslator(qt_base_translator)
                    app._qc_installed_translators.append(qt_base_translator)
                    qt_base_loaded = True
                    break
            if not qt_base_loaded:
                logger.warning(
                    f"No Qt base translation found for language '{lang}' in '{qt_translations_path}'"
                )
        except Exception as err:
            print(err)
            logger.error(err)
            translator = gettext.NullTranslations()
            details = f'{type(err).__name__}: {err}'
            if zip_sync_error is not None:
                details = f'{type(zip_sync_error).__name__}: {zip_sync_error}\n{details}'
            startup_language_error = (
                f'The configured language "{lang}" could not be loaded.\n'
                'QualCoder will start in English.\n\n'
                f'{details}'
            )

    translator.install()
    if startup_language_error is not None:
        Message(qual_app, "Translation error", startup_language_error, "warning").exec()

    ex = MainWindow(qual_app)
    try:
        if project_path:
            split_ = project_path.split("|")
            proj_path = ""
            # Only the path - legacy format
            if len(split_) == 1:
                proj_path = split_[0]
            # Newer datetime | path
            if len(split_) == 2:
                proj_path = split_[1]
            ex.open_project(path_=proj_path)
    except Exception as err:
        type_e = type(err)
        value = err
        tb_obj = err.__traceback__
        # log the exception and show error msg
        qt_exception_hook.exception_hook(type_e, value, tb_obj)

    exit_code = app.exec()
    app.processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()
    return exit_code


def install_droid_sans_mono():
    """ Install DroidSansMono ttf font for wordclouds into .qualcoder folder """

    qc_folder = qc_config_folder / 'DroidSansMono.ttf'
    with open(qc_folder, 'wb') as file_:
        decoded_data = base64.decodebytes(DroidSansMono)
        file_.write(decoded_data)


def install_noto_sans():
    """ Install NotoSans ttf font for general application into .qualcoder folder """

    qc_folder = qc_config_folder / 'NotoSans-Regular.ttf'
    with open(qc_folder, 'wb') as file_:
        decoded_data = base64.decodebytes(NotoSans)
        file_.write(decoded_data)


if __name__ == "__main__":
    sys.exit(gui())
