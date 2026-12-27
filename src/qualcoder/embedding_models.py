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

import importlib.util
import logging
import os
import threading

import qtawesome as qta
from PyQt6 import QtCore, QtGui, QtWidgets

from .GUI.ui_dialog_embedding_models import Ui_DialogEmbeddingModels
from .helpers import Message
from .topic_model import AI_MODEL, DownloadCancelled, delete_model, download_model, embedding_models, \
    local_model_path, model_storage_folder

logger = logging.getLogger(__name__)

STATUS_DOWNLOADED = "downloaded"
STATUS_INCOMPLETE = "incomplete"
STATUS_MISSING = "missing"


def model_status(model_name: str) -> str:
    """Downloaded, incomplete (an interrupted download) or missing. """

    if local_model_path(model_name):
        return STATUS_DOWNLOADED
    folder = model_storage_folder(model_name)
    if os.path.isdir(folder) and os.listdir(folder):
        return STATUS_INCOMPLETE
    return STATUS_MISSING


def folder_size_text(folder: str) -> str:
    """Disk space of the files of a folder, counting each one once: the Hugging Face
    cache links them. """

    files = {os.path.realpath(os.path.join(root, name)) for root, _dirs, names in os.walk(folder) for name in names}
    total = sum(os.path.getsize(path) for path in files if os.path.isfile(path))
    if total >= 1e9:
        return f"{total / 1e9:.1f} GB"
    return f"{total / 1e6:.0f} MB"


class _DownloadRelay(QtCore.QObject):
    """Carries download progress and outcome back to the GUI thread. """

    progress = QtCore.pyqtSignal(str, int, int, int)  # file name, file index, file count, percent
    done = QtCore.pyqtSignal(object)  # exception, or None on success


class DialogEmbeddingModels(QtWidgets.QDialog):
    """Lists the embedding models of the Topics tab, shows whether each one is on
    this computer and what it is for, and downloads or deletes them on request.
    The model of the AI features cannot be deleted here.
    Topics never downloads a model on its own. """

    def __init__(self, app, current_model: str = "", parent=None):
        QtWidgets.QDialog.__init__(self, parent)
        self.app = app
        self.models = embedding_models()
        self._download_thread = None
        self.ui = Ui_DialogEmbeddingModels()
        self.ui.setupUi(self)
        self._delete_tooltip = self.ui.pushButton_delete.toolTip()
        self.setWindowTitle(_("Embedding models"))
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.ui.pushButton_download.setIcon(qta.icon("mdi6.download"))
        self.ui.pushButton_delete.setIcon(qta.icon("mdi6.delete-outline"))
        self.ui.pushButton_open_folder.setIcon(qta.icon("mdi6.folder-open-outline"))
        self.ui.pushButton_download.clicked.connect(self._download_selected_model)
        self.ui.pushButton_delete.clicked.connect(self._delete_selected_model)
        self.ui.pushButton_open_folder.clicked.connect(self._open_model_folder)
        self.ui.pushButton_close.clicked.connect(self.accept)
        self.ui.tableWidget_models.itemSelectionChanged.connect(self._update_selection_details)
        self._fill_table()
        names = [model["name"] for model in self.models]
        self.ui.tableWidget_models.selectRow(names.index(current_model) if current_model in names else 0)

    # --- Table ---

    def _fill_table(self):
        selected = self.ui.tableWidget_models.currentRow()
        status_text = {STATUS_DOWNLOADED: _("Downloaded"),
                       STATUS_INCOMPLETE: _("Incomplete (download again to finish)"),
                       STATUS_MISSING: _("Not downloaded")}
        status_icon = {STATUS_DOWNLOADED: "mdi6.check-circle-outline",
                       STATUS_INCOMPLETE: "mdi6.alert-outline",
                       STATUS_MISSING: "mdi6.cloud-download-outline"}
        table = self.ui.tableWidget_models
        table.setRowCount(len(self.models))
        for row, model in enumerate(self.models):
            status = model_status(model["name"])
            model["status"] = status
            items = [QtWidgets.QTableWidgetItem(model["name"]), QtWidgets.QTableWidgetItem(model["size"]),
                     QtWidgets.QTableWidgetItem(status_text[status]),
                     QtWidgets.QTableWidgetItem(model["description"])]
            items[0].setToolTip(model["repo_id"])
            items[2].setIcon(qta.icon(status_icon[status]))
            items[2].setToolTip(model_storage_folder(model["name"]))
            items[3].setToolTip(model["description"])
            for column, item in enumerate(items):
                item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                table.setItem(row, column, item)
        table.resizeColumnsToContents()
        table.setColumnWidth(0, min(table.columnWidth(0), 330))
        # rows grow with the wrapped description when the dialog is resized
        table.verticalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        if selected >= 0:
            table.selectRow(selected)
        self._update_selection_details()

    def _selected_model(self):
        rows = self.ui.tableWidget_models.selectionModel().selectedRows()
        return self.models[rows[0].row()] if rows else None

    @staticmethod
    def _is_ai_model(model) -> bool:
        return model is not None and model["repo_id"] == AI_MODEL

    def _can_delete_model(self, model) -> bool:
        """The AI model is protected: the AI features would have to download it again. """

        return model is not None and not self._is_ai_model(model) \
            and model.get("status") in (STATUS_DOWNLOADED, STATUS_INCOMPLETE)

    def _update_selection_details(self):
        """Location of the selected model, and which buttons apply to it. """

        model = self._selected_model()
        status = model.get("status") if model else None
        self.ui.pushButton_download.setEnabled(model is not None and status != STATUS_DOWNLOADED)
        self.ui.pushButton_delete.setEnabled(self._can_delete_model(model))
        self.ui.pushButton_delete.setToolTip(
            _("QualCoder's AI features use this model, so it cannot be deleted") if self._is_ai_model(model)
            else self._delete_tooltip)
        self.ui.pushButton_open_folder.setEnabled(model is not None)
        folder = model_storage_folder(model["name"]) if model else ""
        self.ui.label_folder.setText(_("Location: ") + folder if folder else "")

    # --- Actions ---

    def _open_model_folder(self):
        model = self._selected_model()
        if model is None:
            return
        folder = model_storage_folder(model["name"])
        while not os.path.isdir(folder) and os.path.dirname(folder) != folder:
            folder = os.path.dirname(folder)  # not downloaded yet: nearest existing folder
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))

    def _delete_selected_model(self):
        model = self._selected_model()
        if not self._can_delete_model(model):
            return
        folder = model_storage_folder(model["name"])
        question = _("Delete the model {name} from this computer? This frees {size}. "
                     "You can download it again later.").format(name=model["name"], size=folder_size_text(folder))
        answer = QtWidgets.QMessageBox.question(self, _("Delete model"), question,
                                                defaultButton=QtWidgets.QMessageBox.StandardButton.No)
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        try:
            delete_model(model["name"])
        except (OSError, ValueError) as err:
            logger.error(err)
            Message(self.app, _("Delete failed"),
                    _("Some files could not be deleted, perhaps because they are in use. Close QualCoder and "
                      "delete this folder by hand:") + "\n" + folder, "warning").exec()
        self._fill_table()

    def _download_selected_model(self):
        model = self._selected_model()
        if model is None:
            return
        if importlib.util.find_spec("huggingface_hub") is None:
            Message(self.app, _("Download unavailable"),
                    _("Downloading models needs the huggingface_hub package, installed with QualCoder's AI features "
                      "(pip install sentence-transformers)."), "warning").exec()
            return
        if self._download_thread is not None and self._download_thread.is_alive():
            Message(self.app, _("Please wait"),
                    _("The previous download is still stopping. Try again in a moment.")).exec()
            return
        question = _("Download the model {name} ({size})? It can take several minutes "
                     "and needs an internet connection.").format(name=model["name"], size=model["size"])
        answer = QtWidgets.QMessageBox.question(self, _("Download model"), question)
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        error = self._run_download(model["name"])
        self._fill_table()
        if isinstance(error, DownloadCancelled):
            return
        if error is not None:
            logger.error(error)
            Message(self.app, _("Download failed"),
                    _("The model could not be downloaded. Check the internet connection and try again; "
                      "the files already downloaded are kept.") + "\n" + str(error), "warning").exec()
            return
        if model_status(model["name"]) != STATUS_DOWNLOADED:
            Message(self.app, _("Download failed"),
                    _("The download finished but the model is incomplete. Try again."), "warning").exec()

    def _run_download(self, model_name: str):
        """Download in a worker thread behind a cancellable progress dialog.
        Returns None on success, DownloadCancelled or the error raised. """

        cancelled = threading.Event()
        outcome = {}
        loop = QtCore.QEventLoop()
        relay = _DownloadRelay(self)  # owned by the dialog, never deleted from the worker thread
        progress = QtWidgets.QProgressDialog(_("Connecting..."), _("Cancel"), 0, 100, self)
        progress.setWindowTitle(_("Download model"))
        progress.setWindowModality(QtCore.Qt.WindowModality.ApplicationModal)
        progress.setMinimumDuration(0)
        progress.setMinimumWidth(460)
        progress.setAutoReset(False)  # each file reaches 100%; keep the dialog open between files
        progress.setAutoClose(False)

        def show_progress(filename, index, count, percent):
            if outcome:
                return  # late signal from a cancelled download
            progress.setLabelText(_("File {index} of {count}: {name}").format(index=index, count=count, name=filename))
            progress.setValue(percent)

        def store_outcome(error):
            outcome["error"] = error
            relay.deleteLater()
            loop.quit()

        def cancel():
            cancelled.set()
            outcome.setdefault("error", DownloadCancelled())
            loop.quit()

        def download():
            try:
                download_model(model_name, progress=relay.progress.emit, is_cancelled=cancelled.is_set)
                error = None
            except BaseException as err:
                error = err
            try:
                relay.done.emit(error)
            except RuntimeError:
                pass  # dialog closed after the download was cancelled

        relay.progress.connect(show_progress)
        relay.done.connect(store_outcome)
        progress.canceled.connect(cancel)
        progress.rejected.connect(cancel)  # Escape key
        # daemon thread: a stalled download does not keep QualCoder alive on exit
        self._download_thread = threading.Thread(target=download, daemon=True)
        self._download_thread.start()
        progress.show()
        loop.exec()
        progress.canceled.disconnect(cancel)
        progress.rejected.disconnect(cancel)
        progress.close()
        progress.deleteLater()
        return outcome.get("error")
