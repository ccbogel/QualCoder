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


Helpers contains functions used across QualCoder:
file typer - returns text, image, audio, video
msecs to mins and secs, or to hours mins and secs
Message

Dialogs for:
File dialogs - shared open file, select folder and save file dialogs, using the operating system dialog
Export Directory Path - save dialog with a suggested file name, kept for existing callers
Get start and end marks - used to automatically assign to selected case or a code
Code in text - View the coded text in context of the original file
Code in A/V - View the coded A/V and text in context of the original file
Code in image - View the coded image in context of the original file
Markdown highlighter
Number bar - display line numbers alongside text content
Code resize handles for text coding
"""

import bisect
import datetime
from zipfile import BadZipFile

import ebooklib
from ebooklib import epub
import html
import pymupdf
from io import BytesIO
import logging
import os
from pathlib import Path
from PIL import Image, ImageOps, ImageFilter
import platform
from PyQt6 import QtCore, QtGui, QtWidgets, sip  # sip: detect deleted C++ objects in deferred callbacks
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
import re

from .color_selector import TextColor
from .GUI.ui_dialog_code_context_image import Ui_Dialog_code_context_image
from .GUI.ui_dialog_start_and_end_marks import Ui_Dialog_StartAndEndMarks
from .html_parser import html_to_text
from .text_positions import TextPositionMap

# If VLC not installed, it will not crash
vlc = None
from .media_player_qt import MediaInstance as QtMediaInstance, make_vlc_instance
try:
    import vlc
except Exception as e:
    print(e)


logger = logging.getLogger(__name__)


def get_default_user_directory():
    """Return a usable default directory for project dialogs and exports."""

    documents_dir = QtCore.QStandardPaths.writableLocation(
        QtCore.QStandardPaths.StandardLocation.DocumentsLocation
    )
    if documents_dir and Path(documents_dir).is_dir():
        return documents_dir

    home_dir = QtCore.QDir.homePath()
    if home_dir and Path(home_dir).is_dir():
        return home_dir

    expanded_home = str(Path('~').expanduser())
    if expanded_home and Path(expanded_home).is_dir():
        return expanded_home

    return Path.cwd()


def msecs_to_mins_and_secs(msecs):
    """ Convert milliseconds to minutes and seconds.
    msecs is an integer. Minutes and seconds output is a string."""

    secs = int(msecs / 1000)
    mins = int(secs / 60)
    remainder_secs = str(secs - mins * 60)
    if len(remainder_secs) == 1:
        remainder_secs = f"0{remainder_secs}"
    return f"{mins}.{remainder_secs}"


def msecs_to_hours_mins_secs(msecs):
    """ Convert milliseconds to hours, minutes and seconds.
    msecs is an integer. Hours, minutes and seconds output is a string."""

    secs = int(msecs / 1000)
    mins = int(secs / 60)
    remainder_secs = str(secs - mins * 60)
    if len(remainder_secs) == 1:
        remainder_secs = f"0{remainder_secs}"
    hours = int(mins / 60)
    remainder_mins = str(mins - hours * 60)
    if len(remainder_mins) == 1:
        remainder_mins = f"0{remainder_mins}"
    hours = str(hours)
    if len(hours) == 1:
        hours = f"0{hours}"
    res = hours + f".{remainder_mins}.{remainder_secs}"
    return res


def file_typer(mediapath):
    """ Take the source mediapath and return type as: text, audio, video, image
    Required function as this is a historical quirk of development
    param:
        mediapath: String containing the mediapath
    """

    if mediapath is None:
        return "text"
    if len(mediapath) < 6:
        return "text"
    if len(mediapath) > 5 and mediapath[:6] == "/docs/" or mediapath[:5] == "docs:":
        return "text"
    mediapath = mediapath.lower()
    if mediapath[-3:] in ('jpg', 'png'):
        return "image"
    if len(mediapath) > 4 and mediapath[-4:] == 'jpeg':
        return "image"
    if mediapath[-3:] in ('mp3', 'wav', 'm4a', 'ogg'):
        return "audio"
    # ogg was in video (pre 2 April 2026)
    if mediapath[-3:] in ('mkv', 'mov', 'mp4', 'm4v', 'wmv') or mediapath[-4:] == 'webm':
        return "video"
    return "text"


def doc_end_position(text_edit):
    """
    End position of a text edit document, in Qt character units.
    Qt counts UTF-16 units, so len(toPlainText()) is one short per non-BMP
    character (emoji) and cursor positions drift left.
    param:
        text_edit: QTextEdit or QPlainTextEdit
    """

    return text_edit.document().characterCount() - 1


def doc_position_from_index(plain_text, index):
    """
    Convert a Python string index into a Qt document position.
    param:
        plain_text: String the index refers to, from toPlainText()
        index: Integer, Python index into plain_text
    """

    return index + sum(1 for char in plain_text[:index] if ord(char) > 0xFFFF)


def init_persistent_tree_header(tree_widget, app, settings_key):
    """Configure a tree header for interactive widths that persist in config.ini."""

    header = tree_widget.header()
    header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Interactive)
    header.setStretchLastSection(False)
    tree_widget._qc_tree_widths_settings_key = settings_key
    if getattr(tree_widget, "_qc_tree_widths_initialized", False):
        return

    tree_widget._qc_tree_widths_app = app
    tree_widget._qc_restoring_tree_widths = False
    tree_widget._qc_tree_widths_ready = False
    tree_widget._qc_tree_widths_pending_restore = False
    save_timer = QtCore.QTimer(tree_widget)
    save_timer.setSingleShot(True)
    save_timer.setInterval(300)
    def _flush_config(*_args):
        app.write_config_ini(app.settings, app.ai_models)

    save_timer.timeout.connect(_flush_config)
    tree_widget._qc_tree_widths_save_timer = save_timer

    def _save_widths(_logical_index, _old_size, _new_size):
        if getattr(tree_widget, "_qc_restoring_tree_widths", False):
            return
        if not getattr(tree_widget, "_qc_tree_widths_ready", False):
            return
        save_persistent_tree_widths(tree_widget)
        tree_widget._qc_tree_widths_save_timer.start()

    header.sectionResized.connect(_save_widths)
    tree_widget.destroyed.connect(_flush_config)
    event_filter = PersistentTreeWidthEventFilter(tree_widget)
    tree_widget.installEventFilter(event_filter)
    tree_widget._qc_tree_widths_event_filter = event_filter
    tree_widget._qc_tree_widths_initialized = True


def save_persistent_tree_widths(tree_widget):
    """Save the current widths of all tree columns to app settings."""

    app = getattr(tree_widget, "_qc_tree_widths_app", None)
    settings_key = getattr(tree_widget, "_qc_tree_widths_settings_key", "")
    if app is None or settings_key == "":
        return
    widths = []
    header = tree_widget.header()
    for index in range(tree_widget.columnCount()):
        widths.append(str(header.sectionSize(index)))
    app.settings[settings_key] = ",".join(widths)


def _normalized_tree_minimum_widths(minimum_widths):
    """Return minimum widths as a dict keyed by column index."""

    if minimum_widths is None:
        return {}
    if isinstance(minimum_widths, dict):
        return minimum_widths
    return dict(enumerate(minimum_widths))


def _tree_widths_look_uninitialized(tree_widget, widths, default_width_factors):
    """Detect fallback Qt header widths saved before the widget had a real size."""

    if default_width_factors is None or len(widths) != tree_widget.columnCount():
        return False
    normalized = []
    for index, width in enumerate(widths):
        if tree_widget.isColumnHidden(index):
            normalized.append(0)
        else:
            normalized.append(width)
    visible_default_count = sum(1 for width in normalized if width == 100)
    return visible_default_count >= 2 and all(width in (0, 100) for width in normalized)


class PersistentTreeWidthEventFilter(QtCore.QObject):
    """Apply deferred tree widths once the widget has a real size."""

    def eventFilter(self, watched, event):
        if watched is None:
            return False
        if not getattr(watched, "_qc_tree_widths_pending_restore", False):
            return False
        if event.type() in (
                QtCore.QEvent.Type.Show,
                QtCore.QEvent.Type.Resize,
                QtCore.QEvent.Type.LayoutRequest):
            QtCore.QTimer.singleShot(0, lambda: _apply_pending_tree_widths(watched))
        return False


def _apply_pending_tree_widths(tree_widget):
    """Apply deferred default widths if the tree is ready for sizing.

    Called via QTimer.singleShot(0, ...), so the tree widget may have been
    destroyed (dialog closed or rebuilt, e.g. after a font size change) between
    queueing and execution. In that case the Python wrapper still exists but the
    C++ object is gone, and any method call raises RuntimeError.  # <- L
    """

    if tree_widget is None or sip.isdeleted(tree_widget):  # <- L widget destroyed before the deferred call ran
        return
    if not getattr(tree_widget, "_qc_tree_widths_pending_restore", False):
        return
    _apply_default_tree_widths(
        tree_widget,
        minimum_widths=getattr(tree_widget, "_qc_pending_tree_minimum_widths", {}),
        default_width_factors=getattr(tree_widget, "_qc_pending_tree_default_width_factors", None)
    )


def _apply_default_tree_widths(tree_widget, minimum_widths=None, default_width_factors=None):
    """Apply initial column widths after the widget has a usable viewport size."""

    if tree_widget.columnCount() == 0:
        return

    header = tree_widget.header()
    available_width = tree_widget.viewport().width()
    if not tree_widget.isVisible() or available_width < 250:
        return

    minimum_widths = _normalized_tree_minimum_widths(minimum_widths)
    tree_widget._qc_restoring_tree_widths = True
    try:
        for index in range(tree_widget.columnCount()):
            tree_widget.resizeColumnToContents(index)
        if default_width_factors is not None:
            visible_factors = {}
            reserved_width = 0
            for index in range(tree_widget.columnCount()):
                if tree_widget.isColumnHidden(index):
                    continue
                if index not in default_width_factors:
                    reserved_width += header.sectionSize(index)
                    continue
                factor = default_width_factors[index]
                if factor is None:
                    continue
                visible_factors[index] = factor
            total_factor = sum(visible_factors.values())
            if total_factor > 0:
                flexible_width = max(available_width - reserved_width, 100)
                allocated_width = 0
                factor_columns = list(visible_factors.items())
                for position, (index, factor) in enumerate(factor_columns):
                    if position == len(factor_columns) - 1:
                        target_width = max(flexible_width - allocated_width, 1)
                    else:
                        target_width = max(1, int(round(flexible_width * (factor / total_factor))))
                        allocated_width += target_width
                    minimum_width = minimum_widths.get(index)
                    if minimum_width is not None:
                        target_width = max(target_width, minimum_width)
                    header.resizeSection(index, target_width)
        for index, width in minimum_widths.items():
            if width is not None and index < tree_widget.columnCount() and not tree_widget.isColumnHidden(index):
                header.resizeSection(index, max(header.sectionSize(index), width))
        tree_widget._qc_tree_widths_ready = True
        tree_widget._qc_tree_widths_pending_restore = False
        save_persistent_tree_widths(tree_widget)
    finally:
        tree_widget._qc_restoring_tree_widths = False


def restore_persistent_tree_widths(tree_widget, minimum_widths=None, default_width_factors=None):
    """Restore saved tree column widths or size to contents on first use."""

    app = getattr(tree_widget, "_qc_tree_widths_app", None)
    settings_key = getattr(tree_widget, "_qc_tree_widths_settings_key", "")
    if app is None or settings_key == "":
        return

    header = tree_widget.header()
    header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Interactive)
    header.setStretchLastSection(False)

    minimum_widths = _normalized_tree_minimum_widths(minimum_widths)
    tree_widget._qc_restoring_tree_widths = True
    try:
        saved_widths = app.settings.get(settings_key, "")
        widths = []
        if saved_widths:
            try:
                widths = [int(value) for value in saved_widths.split(",") if value != ""]
            except ValueError:
                widths = []
        if len(widths) == tree_widget.columnCount() and not _tree_widths_look_uninitialized(
            tree_widget, widths, default_width_factors
        ):
            for index, width in enumerate(widths):
                if width > 0:
                    minimum_width = minimum_widths.get(index)
                    if minimum_width is not None:
                        width = max(width, minimum_width)
                    header.resizeSection(index, width)
            tree_widget._qc_tree_widths_ready = True
            tree_widget._qc_tree_widths_pending_restore = False
            return
        tree_widget._qc_tree_widths_ready = False
        tree_widget._qc_tree_widths_pending_restore = True
        tree_widget._qc_pending_tree_minimum_widths = minimum_widths
        tree_widget._qc_pending_tree_default_width_factors = default_width_factors
        QtCore.QTimer.singleShot(0, lambda: _apply_pending_tree_widths(tree_widget))
    finally:
        tree_widget._qc_restoring_tree_widths = False


def extract_epub_fulltext(filepath):
    """
    Fulltext of an EPUB, in reading (spine) order and without the navigation document.
    Shared by manage_files and the reference attachment import, so an EPUB entered through
    either route produces the same text.
    Args:
        filepath: path of the .epub file, String
    Returns:
        String fulltext
    """

    try:
        book = epub.read_epub(filepath)
    except epub.EpubException as err:
        logger.warning(f"EPUB bad format or corrupted error: {err}\n{filepath}")
        return ""
    documents = [d for d in book.get_items_of_type(ebooklib.ITEM_DOCUMENT)
                 if not isinstance(d, epub.EpubNav)]
    by_id = {}
    for d in documents:
        by_id[d.get_id()] = d
    ordered = []
    for entry in (book.spine or []):
        idref = entry[0] if isinstance(entry, (tuple, list)) else entry
        item = by_id.get(idref)
        if item is not None and item not in ordered:
            ordered.append(item)
    for d in documents:  # anything outside the spine goes last
        if d not in ordered:
            ordered.append(d)
    text_ = ""
    for d in ordered:
        try:
            # Paragraph spacing for visual format, as in manage_files.
            text_ += html_to_text(d.get_body_content().decode("utf-8")) + "\n\n"
        except TypeError as err:
            logger.debug(f"ebooklib get_body_content error: {err}")
    text_ = text_.replace("\r\n", "\n").replace("\r", "\n")
    if text_ and text_[0] == "\ufeff":
        text_ = text_[1:]
    return text_


def set_splitter_sizes(splitter, sizes):
    """ Set the sizes of a splitter. The last pane given no size is hidden, so its divider does not
    stay at the edge of the window. A size shows the pane again.
    Args:
        splitter : QSplitter
        sizes : List of Integer sizes, one for each pane """

    last = splitter.count() - 1
    if last < len(sizes):
        splitter.widget(last).setVisible(sizes[last] > 0)
    splitter.setSizes(sizes)


def hide_collapsed_last_pane(splitter):
    """ Hide the last pane of a splitter once it is dragged to no size. Connected to splitterMoved.
    The other panes keep their divider, to be dragged back. """

    last = splitter.widget(splitter.count() - 1)
    if splitter.sizes()[-1] == 0 and last.isVisible():
        last.hide()


class ComboWheelGuard(QtCore.QObject):
    """App-wide filter: the wheel never changes a closed combobox; it scrolls the parent instead."""

    def eventFilter(self, obj, event):
        if event.type() != QtCore.QEvent.Type.Wheel or not isinstance(obj, QtWidgets.QComboBox):
            return False
        if obj.view().isVisible():
            return False  # Popup open: the list handles the wheel
        # Forward to the nearest scroll area so page scrolling continues over the combo
        parent = obj.parentWidget()
        while parent is not None and not isinstance(parent, QtWidgets.QAbstractScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            viewport = parent.viewport()
            global_pos = event.globalPosition()
            local = QtCore.QPointF(viewport.mapFromGlobal(global_pos.toPoint()))
            forwarded = QtGui.QWheelEvent(local, global_pos, event.pixelDelta(), event.angleDelta(),
                                          event.buttons(), event.modifiers(), event.phase(),
                                          event.inverted())
            QtWidgets.QApplication.sendEvent(viewport, forwarded)
        return True


class ActionLog(QtWidgets.QTextBrowser):
    """Keep ordinary log entries from inheriting a selected link's formatting."""

    @QtCore.pyqtSlot(str)
    def append(self, text: str) -> None:
        """Append plain text or HTML without carrying over cursor formatting.

        Args:
            text: Log entry to append.
        """

        cursor = self.textCursor()
        original_position = cursor.position()
        original_anchor = cursor.anchor()
        restore_cursor = cursor.hasSelection() or not cursor.atEnd()
        self.moveCursor(QtGui.QTextCursor.MoveOperation.End)
        self.setCurrentCharFormat(QtGui.QTextCharFormat())
        super().append(text)
        if restore_cursor:
            cursor.setPosition(original_anchor)
            cursor.setPosition(original_position, QtGui.QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)


class ElidedLabel(QtWidgets.QLabel):
    """Keep the full text accessible while painting an ellipsis when necessary."""

    def __init__(self, parent: QtWidgets.QWidget = None):
        super().__init__(parent)
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, event):
        painter = QtWidgets.QStylePainter(self)
        style_option = QtWidgets.QStyleOption()
        style_option.initFrom(self)
        painter.drawPrimitive(QtWidgets.QStyle.PrimitiveElement.PE_Widget, style_option)
        visible_text = self.fontMetrics().elidedText(
            self.text(), QtCore.Qt.TextElideMode.ElideRight, self.contentsRect().width())
        painter.drawItemText(self.contentsRect(), self.alignment() | QtCore.Qt.TextFlag.TextSingleLine,
                             self.palette(), self.isEnabled(), visible_text, QtGui.QPalette.ColorRole.WindowText)


class Message(QtWidgets.QMessageBox):
    """ This is called a lot , but is styled to font size """

    def __init__(self, app, title, text, icon=None):
        QtWidgets.QMessageBox.__init__(self)

        self.setStyleSheet(f"* {{font-size:{app.settings['fontsize']}pt}} ")
        self.setWindowTitle(title)
        self.setText(text)
        if icon == "warning":
            self.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        if icon == "Information":
            self.setIcon(QtWidgets.QMessageBox.Icon.Information)
        if icon == "critical":
            self.setIcon(QtWidgets.QMessageBox.Icon.Critical)


# --- Shared file dialogs ---
def _dialog_start_directory(directory):
    """ Return the directory if it exists, otherwise the default user directory. """

    if directory and Path(directory).is_dir():
        return str(directory)
    return str(get_default_user_directory())


def select_file_to_open(app, title, file_filter="", parent=None, directory=None):
    """ Operating system dialog to select one existing file.
    Opens in the last folder used to import and remembers it, unless a directory is given.
    Args:
        app : App class
        title : String
        file_filter : String, Qt filter e.g. "Text (*.txt *.csv)"
        parent : QWidget or None
        directory : String or None
    Returns:
        String of file path, empty if cancelled """

    start_directory = getattr(app, "last_import_directory", "") if directory is None else directory
    filepath, _selected_filter = QtWidgets.QFileDialog.getOpenFileName(
        parent, title, _dialog_start_directory(start_directory), file_filter)
    if filepath and directory is None:
        app.last_import_directory = os.path.dirname(filepath)
    return filepath


def select_files_to_open(app, title, file_filter="", parent=None, directory=None):
    """ Operating system dialog to select one or more existing files.
    Opens in the last folder used to import and remembers it, unless a directory is given.
    Returns:
        List of file path Strings, empty if cancelled """

    start_directory = getattr(app, "last_import_directory", "") if directory is None else directory
    filepaths, _selected_filter = QtWidgets.QFileDialog.getOpenFileNames(
        parent, title, _dialog_start_directory(start_directory), file_filter)
    if filepaths and directory is None:
        app.last_import_directory = str(Path(filepaths[0]).parent)
    return filepaths


def select_folder(app, title, parent=None, directory=None, for_import=False):
    """ Operating system dialog to select a folder.
    Opens in the last folder used to export, or to import if for_import, and remembers it,
    unless a directory is given.
    Returns:
        String of folder path, empty if cancelled """

    last_directory_name = "last_import_directory" if for_import else "last_export_directory"
    start_directory = getattr(app, last_directory_name, "") if directory is None else directory
    options = QtWidgets.QFileDialog.Option.DontResolveSymlinks | QtWidgets.QFileDialog.Option.ShowDirsOnly
    folder = QtWidgets.QFileDialog.getExistingDirectory(
        parent, title, _dialog_start_directory(start_directory), options)
    if folder and directory is None:
        setattr(app, last_directory_name, folder)
    return folder


def confirm_replace_existing_files(app, filepaths):
    """ Ask before replacing files that already exist.
    Args:
        filepaths : List of file paths about to be written
    Returns:
        True if no file exists or the user accepts replacing them """

    existing = [str(filepath) for filepath in filepaths if Path(filepath).exists()]
    if not existing:
        return True
    msg = _("This file already exists. Do you want to replace it?")
    if len(existing) > 1:
        msg = _("These files already exist. Do you want to replace them?")
    msg += "\n" + "\n".join(existing[:10])
    if len(existing) > 10:
        msg += f"\n... ({len(existing)})"
    msg_box = Message(app, _("File exists"), msg, "warning")
    msg_box.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No)
    msg_box.setDefaultButton(QtWidgets.QMessageBox.StandardButton.No)
    return msg_box.exec() == QtWidgets.QMessageBox.StandardButton.Yes


def _filepath_with_extension(filepath, file_filter, selected_filter, default_extension):
    """ Add the extension when the file name does not end with one of the filter extensions. """

    extensions = re.findall(r'\*(\.\w+)', file_filter)
    if not extensions or filepath.lower().endswith(tuple(ext.lower() for ext in extensions)):
        return filepath
    selected_extensions = re.findall(r'\*(\.\w+)', selected_filter or "")
    if selected_extensions:
        return filepath + selected_extensions[0]
    if default_extension.lower() in [ext.lower() for ext in extensions]:
        return filepath + default_extension
    return filepath + extensions[0]


def _unused_filename(directory, filename, file_filter):
    """ Add _1, _2 ... before the extension when the directory already has a file with this name. """

    stem, extension = filename, ""
    filter_extensions = re.findall(r'\*(\.\w+)', file_filter)
    for filter_extension in filter_extensions:
        if filename.lower().endswith(filter_extension.lower()):
            stem, extension = filename[:-len(filter_extension)], filename[-len(filter_extension):]
            break
    # A name without extension gets one of the filter extensions when it is saved
    saved_extensions = [extension] if extension else [""] + filter_extensions
    unused_stem, counter = stem, 0
    while any(os.path.exists(os.path.join(directory, unused_stem + ext)) for ext in saved_extensions):
        counter += 1
        unused_stem = f"{stem}_{counter}"
    return unused_stem + extension


def _existing_file_can_be_replaced(filepath):
    """ False when an existing file cannot be written, e.g. it is read only or open in another program. """

    if not Path(filepath).is_file():
        return True
    try:
        with open(filepath, "ab"):
            return True
    except OSError:
        return False


def project_name_for_filenames(app, max_words=4):
    """ Project name without .qda, at most the first four words, to start suggested file names. """

    project_name = (getattr(app, "project_name", "") or "").strip()
    if project_name.lower().endswith(".qda"):
        project_name = project_name[:-4].strip()
    words_and_separators = re.split(r'([\s_-]+)', project_name)
    return "".join(words_and_separators[:max_words * 2 - 1])


def select_file_to_save(app, suggested_filename, title="", file_filter="", parent=None, add_project_name=True):
    """ Operating system Save dialog with an editable suggested file name.
    The suggested name starts with the project name. Opens in the last folder used to export.
    A number is added to the suggested name when that folder already has a file with the name.
    Adds the extension when it is missing.
    The system dialog asks before replacing an existing file. Declining returns to the dialog to edit the name.
    Args:
        app : App class
        suggested_filename : String of file name with extension, no path
        title : String
        file_filter : String, Qt filter. Default is built from the suggested file name extension.
        parent : QWidget or None
        add_project_name : Boolean, False to keep the suggested name as given
    Returns:
        String of file path, empty if cancelled """

    suggested_filename = str(suggested_filename)
    project_name = project_name_for_filenames(app)
    # No project name twice, e.g. for the project export itself
    has_project_name = suggested_filename.lower().startswith(project_name.lower()) and \
        not suggested_filename[len(project_name):len(project_name) + 1].isalnum()
    if add_project_name and project_name and not has_project_name:
        suggested_filename = f"{project_name}_{suggested_filename}"
    suggested_filename = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", suggested_filename).strip()
    default_extension = Path(suggested_filename).suffix
    if not re.fullmatch(r'\.\w+', default_extension):
        default_extension = ""  # A dot inside a name without extension, e.g. a chat title
    if not file_filter and default_extension:
        file_filter = f"{default_extension[1:].upper()} (*{default_extension})"
    if not title:
        title = _("Save file")
    directory = _dialog_start_directory(app.last_export_directory)
    while True:
        suggested_filename = _unused_filename(directory, suggested_filename, file_filter)
        filepath, selected_filter = QtWidgets.QFileDialog.getSaveFileName(
            parent, title, os.path.join(directory, suggested_filename), file_filter)
        if not filepath:
            return ""
        directory = str(Path(filepath).parent)
        app.last_export_directory = directory
        completed_filepath = _filepath_with_extension(filepath, file_filter, selected_filter, default_extension)
        suggested_filename = str(Path(completed_filepath).name)
        if not _existing_file_can_be_replaced(completed_filepath):
            msg = _("This file cannot be replaced. It may be open in another program.")
            Message(app, _("File exists"), f"{msg}\n{completed_filepath}", "warning").exec()
            continue
        # The system dialog only checked the name as typed, before the extension was added
        if completed_filepath == filepath or confirm_replace_existing_files(app, [completed_filepath]):
            return completed_filepath


class ExportDirectoryPathDialog:
    """ Save dialog with a suggested file name. Kept for existing callers, see select_file_to_save.
    The name is historic, it used to select a folder only and add a counter to the fixed file name. """

    def __init__(self, app, filename):
        """ Args:
                app : App class
                 filename: String of suggested filename with extension only"""

        self.filepath = select_file_to_save(app, filename) or None


class DialogGetStartAndEndMarks(QtWidgets.QDialog):
    """ This dialog gets the start and end mark text to allow text to be
    automatically assigned to the currently selected case or a code to be assigned when coding text.
    It requires the name of the selected case and filename(s) - for display purposes only.
    Methods return the user's choices for the startmark text and the endmark text.
    Called by:
        case_file_manager, code_text.
    """

    def __init__(self, title:str = "", filenames:str = ""):
        """ Args:
        title is a String.
        Filenames is a String """

        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_StartAndEndMarks()
        self.ui.setupUi(self)
        self.ui.label_title.setText(title)
        self.ui.label_files.setText(filenames)

    def get_start_mark(self):
        return str(self.ui.lineEdit_startmark.text())

    def get_end_mark(self):
        return str(self.ui.lineEdit_endmark.text())


class DialogCodeInText(QtWidgets.QDialog):
    """ View the coded text in context of the original text file in a modal dialog.

    Called by: DialogCodeInAllFiles.show_context_of_clicked_heading,
    reports.DialogReportCodes, when results are produced
    """

    def __init__(self, app, data):
        """ Prepare QDialog window.
        param:
            data : dictionary: codename, color, file_or_casename, pos0, pos1, text, coder, fid, file_or_case,
                textedit_start, textedit_end
            app : class containing app details such as database connection
        """

        self.app = app
        self.data = data
        self.code_resize_timer = datetime.datetime.now()
        self.event_filter_on = False
        QtWidgets.QDialog.__init__(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f"font: {self.app.settings['docfontsize']}pt "
        font += f'"{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.resize(400, 300)
        file_list = self.app.get_file_texts([data['fid'], ])
        file_text = file_list[0]
        title = ""
        if data['file_or_case'] == "File":
            title = _("File: ") + data['file_or_casename']
        if data['file_or_case'] == "Case":
            title = _("Case: ") + data['file_or_casename'] + ", " + file_text['name']
        self.setWindowTitle(title)
        self.te = QtWidgets.QTextEdit()
        self.te.setStyleSheet(font)
        self.te.setPlainText(file_text['fulltext'])
        self.text_positions = TextPositionMap(file_text['fulltext'])
        self.te.ensureCursorVisible()
        self.te.installEventFilter(self)
        self.te.setReadOnly(True)
        grid_layout = QtWidgets.QGridLayout(self)
        grid_layout.addWidget(self.te, 1, 0)
        self.resize(400, 300)
        self.draw_initial_coded_text()
        # Make marked text visible in view.
        text_cursor = self.te.textCursor()
        cur_pos = self.data['pos1']
        text_cursor.setPosition(self.text_positions.to_qt(cur_pos))
        self.te.setTextCursor(text_cursor)
        self.event_filter_on = True
        if self.event_filter_on:
            tt = _("Resize coding\nAlt+Left Arrow, Alt+Right Arrow\nShift+LeftArrow, Shift+Right Arrow")
            self.te.setToolTip(tt)

    def _emit_project_table_changes(self, tables):
        """Notify other open dialogs about changed project tables."""

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def draw_initial_coded_text(self):
        """ Can be called multiple times via keystrokes, so  initally set formatting to none. """

        cursor = self.te.textCursor()
        cursor.setPosition(0, QtGui.QTextCursor.MoveMode.MoveAnchor)
        cursor.setPosition(self.text_positions.to_qt(len(self.te.toPlainText()) - 1),
                           QtGui.QTextCursor.MoveMode.KeepAnchor)
        cursor.setCharFormat(QtGui.QTextCharFormat())

        cursor.setPosition(self.text_positions.to_qt(self.data['pos0']), QtGui.QTextCursor.MoveMode.MoveAnchor)
        cursor.setPosition(self.text_positions.to_qt(self.data['pos1']), QtGui.QTextCursor.MoveMode.KeepAnchor)
        fmt = QtGui.QTextCharFormat()
        brush = QtGui.QBrush(QtGui.QColor(self.data['color']))
        fmt.setBackground(brush)
        text_brush = QtGui.QBrush(QtGui.QColor(TextColor(self.data['color']).recommendation))
        fmt.setForeground(text_brush)
        fmt.setFontUnderline(True)
        fmt.setUnderlineColor(QtGui.QColor(self.data['color']))
        cursor.setCharFormat(fmt)

    def add_coded_text(self, data):
        """ Add a second coded segment to the text.
        Merge with the original. The original has an underline which is merged into this new format.
        Called in report_relations.show_context """

        self.event_filter_on = False
        cursor = self.te.textCursor()
        cursor.setPosition(self.text_positions.to_qt(data['pos0']), QtGui.QTextCursor.MoveMode.MoveAnchor)
        cursor.setPosition(self.text_positions.to_qt(data['pos1']), QtGui.QTextCursor.MoveMode.KeepAnchor)
        fmt = QtGui.QTextCharFormat()
        brush = QtGui.QBrush(QtGui.QColor(data['color']))
        fmt.setBackground(brush)
        text_brush = QtGui.QBrush(QtGui.QColor(TextColor(data['color']).recommendation))
        fmt.setForeground(text_brush)
        cursor.mergeCharFormat(fmt)
        # Make marked text visible, in view.
        text_cursor = self.te.textCursor()
        cur_pos = data['pos1']
        text_cursor.setPosition(self.text_positions.to_qt(cur_pos))

    def eventFilter(self, object_, event):
        """ To detect key events in the textedit.
        These are used to extend or shrink a text coding.
        Only works if clicked on a code (text cursor is in the coded text).
        Shrink start and end code positions using alt arrow left and alt arrow right
        Extend start and end code positions using shift arrow left, shift arrow right
        """

        if not self.event_filter_on:
            return False
        # Change start and end code positions using alt arrow left and alt arrow right
        # and shift arrow left, shift arrow right
        # QtGui.QKeyEvent = 7
        if type(event) == QtGui.QKeyEvent and self.te.hasFocus():
            key = event.key()
            mod = event.modifiers()
            # using timer for a lot of things
            now = datetime.datetime.now()
            diff = now - self.code_resize_timer
            if diff.microseconds < 100000:
                return False
            # Key event can be too sensitive, adjusted  for 150 millisecond gap
            self.code_resize_timer = datetime.datetime.now()
            if key == QtCore.Qt.Key.Key_Left and mod == QtCore.Qt.KeyboardModifier.AltModifier:
                self.shrink_to_left()
                return True
            if key == QtCore.Qt.Key.Key_Right and mod == QtCore.Qt.KeyboardModifier.AltModifier:
                self.shrink_to_right()
                return True
            if key == QtCore.Qt.Key.Key_Left and mod == QtCore.Qt.KeyboardModifier.ShiftModifier:
                self.extend_left()
                return True
            if key == QtCore.Qt.Key.Key_Right and mod == QtCore.Qt.KeyboardModifier.ShiftModifier:
                self.extend_right()
                return True
        return False

    def emit_code_text_change(self):
        """
        Notify the event bus that this coding was resized.
        """

        self._emit_project_table_changes(['code_text'])

    def extend_left(self):
        """ Shift left arrow. """

        if self.data['pos0'] < 1:
            return
        self.data['pos0'] -= 1
        cur = self.app.conn.cursor()
        text_sql = "select substr(fulltext,?,?) from source where id=?"
        cur.execute(text_sql, [self.data['pos0'] + 1, self.data['pos1'] - self.data['pos0'], self.data['fid']])
        seltext = cur.fetchone()[0]
        sql = "update code_text set pos0=?, seltext=? where ctid=?"
        cur.execute(sql, (self.data['pos0'], seltext, self.data['ctid']))
        self.app.conn.commit()
        self.emit_code_text_change()
        self.draw_initial_coded_text()

    def extend_right(self):
        """ Shift right arrow. """

        if self.data['pos1'] + 1 >= len(self.te.toPlainText()):
            return
        self.data['pos1'] += 1
        cur = self.app.conn.cursor()
        text_sql = "select substr(fulltext,?,?) from source where id=?"
        cur.execute(text_sql, [self.data['pos0'] + 1, self.data['pos1'] - self.data['pos0'], self.data['fid']])
        seltext = cur.fetchone()[0]
        sql = "update code_text set pos1=?, seltext=? where ctid=?"
        cur.execute(sql,
                    (self.data['pos1'], seltext, self.data['ctid']))
        self.app.conn.commit()
        self.emit_code_text_change()
        self.draw_initial_coded_text()

    def shrink_to_left(self):
        """ Alt left arrow, shrinks code from the right end of the code. """

        if self.data['pos1'] <= self.data['pos0'] + 1:
            return
        self.data['pos1'] -= 1
        cur = self.app.conn.cursor()
        text_sql = "select substr(fulltext,?,?) from source where id=?"
        cur.execute(text_sql, [self.data['pos0'] + 1, self.data['pos1'] - self.data['pos0'], self.data['fid']])
        seltext = cur.fetchone()[0]
        sql = "update code_text set pos1=?, seltext=? where ctid=?"
        cur.execute(sql, (self.data['pos1'], seltext, self.data['ctid']))
        self.app.conn.commit()
        self.emit_code_text_change()
        self.draw_initial_coded_text()

    def shrink_to_right(self):
        """ Alt right arrow shrinks code from the left end of the code. """

        if self.data['pos0'] >= self.data['pos1'] - 1:
            return
        self.data['pos0'] += 1
        cur = self.app.conn.cursor()
        text_sql = "select substr(fulltext,?,?) from source where id=?"
        cur.execute(text_sql, [self.data['pos0'] + 1, self.data['pos1'] - self.data['pos0'], self.data['fid']])
        seltext = cur.fetchone()[0]
        sql = "update code_text set pos0=?, seltext=? where ctid=?"
        cur.execute(sql, (self.data['pos0'], seltext, self.data['ctid']))
        self.app.conn.commit()
        self.emit_code_text_change()
        self.draw_initial_coded_text()


class DialogCodeInAV(QtWidgets.QDialog):
    """ View coded section in original image.
    Scalable and scrollable image. The slider values range from 10 to 99.

    Called by: DialogCodeInAllFiles.show_context_of_clicked_heading,
    reports.DialogReportCodes, when results are produced
    """

    def __init__(self, app, data):
        """ View audio/video segment in a dialog window.
        mediapath may be a link as: 'video:path'
        param:
            app : class containing app details such as database connection
            data : dictionary {codename, color, file_or_casename, pos0, pos1, coder, text,
                    mediapath, fid, memo, file_or_case}
        """

        self.app = app
        self.data = data
        QtWidgets.QDialog.__init__(self)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.resize(400, 300)
        # Enable custom window hint to enable customising window controls
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.WindowType.CustomizeWindowHint)
        self.setWindowTitle(self.data['file_or_casename'])
        self.gridLayout = QtWidgets.QGridLayout(self)
        self.frame = QtWidgets.QFrame(self)
        self.gridLayout.addWidget(self.frame, 0, 0, 0, 0)
        # filled by add_coded_segment (co-occurring codes on the same media)
        self.label_cooc = QtWidgets.QLabel(self)
        self.label_cooc.setWordWrap(True)
        self.label_cooc.hide()
        self.gridLayout.addWidget(self.label_cooc, 1, 0)
        self.extra_segments = []
        self.mediaplayer = None
        try:
            if self.app.settings.get('av_player', 'vlc') == 'qt' or vlc is None:
                # python-vlc missing or Qt chosen: use the Qt Multimedia backend <- L
                self.instance = QtMediaInstance()
            else:
                self.instance = make_vlc_instance(vlc)
                if self.instance is None:
                    raise NameError("libvlc not available")
        except (NameError, AttributeError):
            self.instance = QtMediaInstance()
        self.mediaplayer = self.instance.media_player_new()
        self.mediaplayer.video_set_mouse_input(False)
        self.mediaplayer.video_set_key_input(False)
        # Load media
        try:
            if self.data['mediapath'][0:6] in ('/audio', '/video'):
                self.media = self.instance.media_new(self.app.project_path + self.data['mediapath'])
            if self.data['mediapath'][0:6] in ('audio:', 'video:'):
                self.media = self.instance.media_new(self.data['mediapath'][6:])
        except Exception as err:
            msg = f"{err}\n{self.app.project_path}{self.data['mediapath']}"
            logger.warning(msg)
            print(msg)
            Message(self.app, _('Media not found'), msg,
                    "warning").exec()
            self.close()
            return
        self.mediaplayer.set_media(self.media)
        # Parse the metadata of the file
        self.media.parse()
        self.mediaplayer.video_set_mouse_input(False)
        self.mediaplayer.video_set_key_input(False)
        # The media player has to be connected to the QFrame (otherwise the
        # video would be displayed in it's own window). This is platform
        # specific, so we must give the ID of the QFrame (or similar object) to
        # vlc. Different platforms have different functions for this
        if hasattr(self.mediaplayer, 'set_video_host'):
            self.mediaplayer.set_video_host(self.frame)  # Qt backend embeds itself <- L
        elif platform.system() == "Linux":  # for Linux using the X Server
            # self.mediaplayer.set_xwindow(int(self.ui.frame.winId()))
            self.mediaplayer.set_xwindow(int(self.frame.winId()))
        elif platform.system() == "Windows":  # for Windows
            self.mediaplayer.set_hwnd(int(self.winId()))
        elif platform.system() == "Darwin":  # for macOS
            self.mediaplayer.set_nsobject(int(self.winId()))

        # The vlc MediaPlayer needs a float value between 0 and 1 for AV position,
        duration = self.mediaplayer.get_media().get_duration()
        pos = self.data['pos0'] / duration if duration > 0 else 0
        self.mediaplayer.play()  # Need to start play first
        self.mediaplayer.set_position(pos)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.update_ui)
        self.timer.start()

    def add_coded_segment(self, data):
        """ List another coded segment of the same media (e.g. a co-occurring code).
        data: dictionary with codename, color, pos0, pos1 and optional memo. """

        self.extra_segments.append(data)
        lines = []
        for d in self.extra_segments:
            line = (f'<span style="background-color:{d["color"]}">&nbsp;{d["codename"]}&nbsp;</span> '
                    f'{msecs_to_mins_and_secs(d["pos0"])} - {msecs_to_mins_and_secs(d["pos1"])}')
            if d.get('memo'):
                line += f' ({d["memo"]})'
            lines.append(line)
        self.label_cooc.setText(_("Co-occurring:") + "<br>" + "<br>".join(lines))
        self.label_cooc.show()

    def update_ui(self):
        """ Checks for end of playing segment. """

        if self.mediaplayer is None:
            return
        msecs = self.mediaplayer.get_time()
        msg = msecs_to_mins_and_secs(msecs)
        try:
            msg += f"\nMemo: {self.data['memo']}"
        except KeyError:
            pass
        self.setToolTip(msg)
        if self.data['pos1'] < msecs:
            self.mediaplayer.stop()

    def closeEvent(self, event):
        # Guard: a build without a media backend leaves mediaplayer unset <- L
        if getattr(self, 'mediaplayer', None) is not None:
            self.mediaplayer.stop()
            if type(self.mediaplayer).__module__.endswith('media_player_qt'):
                self.mediaplayer.release()  # free handle for later delete


class DialogCodeInImage(QtWidgets.QDialog):
    """ View coded section in original image.
    Called by: DialogCodeInAllFiles.show_context_of_clicked_heading,
    reports.DialogReportCodes, when results are produced
    """

    def __init__(self, app, data):
        """ Image_data contains details to show the image and the coded section.
        mediapath may be a link as: 'images:path'
        For pdf image coding - need to create an image
        Args:
            app : class containing app details such as database connection
            data : dictionary {codename, color, file_or_casename, x1, y1, width, height, coder,
                    mediapath, fid, memo, file_or_case}
        """

        self.app = app
        self.data = data
        self.scale = 1
        self.export_key_timer = datetime.datetime.now()
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_code_context_image()
        self.ui.setupUi(self)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}"; '
        self.setStyleSheet(font)
        abs_path = ""
        if "images:" in self.data['mediapath']:
            abs_path = self.data['mediapath'].split(':', 1)[1]  # Keeps a Windows drive letter
        else:
            abs_path = self.app.project_path + self.data['mediapath']
        self.setWindowTitle(abs_path)
        if not self.data['mediapath'].lower().endswith(".pdf"):
            image = QtGui.QImage(abs_path)
        else:  # A pdf, must create the image
            source_path = ""
            if self.data['mediapath'][:6] == "/docs/":
                source_path = f"{self.app.project_path}/documents/{self.data['mediapath'][6:]}"
            if self.data['mediapath'][:5] == "docs:":
                source_path = self.data['mediapath'][5:]
            # In-memory render of only the needed page, document always closed
            # (the old tmp_pdf_page.png pattern leaked the handle and went stale).
            image = QtGui.QImage()
            try:
                pymu_pdf = pymupdf.open(source_path)
                try:
                    # .get(): some callers build the dict by hand; a missing or NULL
                    # pdf_page falls back to page 0 instead of raising KeyError.
                    pdf_page_ = self.data.get('pdf_page') if self.data.get('pdf_page') is not None else 0
                    if 0 <= pdf_page_ < len(pymu_pdf):
                        page = pymu_pdf.load_page(pdf_page_)
                        pix = page.get_pixmap(alpha=False, annots=False)  # PDF highlights/notes not painted
                        image = QtGui.QImage(pix.samples, pix.width, pix.height, pix.stride,
                                             QtGui.QImage.Format.Format_RGB888).copy()
                finally:
                    pymu_pdf.close()
            except Exception as err:
                logger.warning(f"Pdf page image: {source_path} {err}")

        if image.isNull():
            Message(self.app, _('Image error'), _("Cannot open: ") + abs_path, "warning").exec()
            self.close()
            return
        self.scene = QtWidgets.QGraphicsScene()
        self.ui.graphicsView.setScene(self.scene)
        self.ui.graphicsView.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.graphicsView.customContextMenuRequested.connect(self.scene_context_menu)
        tt = _("R rotate clockwise\nL rotate anti-clockwise\n+ - zoom in and out\nE Export Image")
        self.ui.graphicsView.setToolTip(tt)
        self.degrees = 0
        self.ui.graphicsView.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        self.installEventFilter(self)
        self.pixmap = QtGui.QPixmap.fromImage(image)
        self.ui.horizontalSlider.setValue(99)
        self.ui.horizontalSlider.setToolTip(_("Key + or W zoom in. Key - or Q zoom out"))
        self.label = None
        self.ui.scrollArea.setWidget(self.label)
        self.ui.horizontalSlider.valueChanged[int].connect(self.draw_scene)
        # Scale initial picture by height to mostly fit inside scroll area
        # Tried other methods e.g. sizes of components, but nothing was correct.
        if self.pixmap.height() > self.height() - 30 - 80:  # slider 30 and textedit 80 heights
            self.scale = (self.height() - 30 - 80) / self.pixmap.height()
            slider_value = int(self.scale * 100)
            if slider_value > 100:
                slider_value = 100
            self.ui.horizontalSlider.setValue(slider_value)
        self.draw_scene()

    def add_coded_area(self, data):
        """ Show another coded area (e.g. a co-occurring code) on the same image.
        data: dictionary with codename, color, x1, y1, width, height and optional memo. """

        if not hasattr(self, 'extra_areas'):
            self.extra_areas = []
        self.extra_areas.append(data)
        self.draw_scene()

    def draw_coded_area(self):
        """ Draw the coded rectangle in the scene, plus any extra areas added with add_coded_area.
         The coded memo can be in the data as ['memo'] if data from DialogCodeText, DialogCodeImage, DialogCodeAV
         It is in the data as ['coded memo'] if data from DialogReportCodes.
         DialogReportCodes can produce various memos on output: source memo, coded memo, codename memo.
         Called by: draw_scene
         """

        for data in getattr(self, 'extra_areas', []):
            self._draw_area(data, QtCore.Qt.PenStyle.DotLine)
        self._draw_area(self.data, QtCore.Qt.PenStyle.DashLine)

    def _draw_area(self, data, pen_style):
        tooltip = data['codename']
        try:
            tooltip += "\nMemo: " + data['memo']
        except KeyError:
            pass
        try:
            tooltip += "\nMemo: " + data['coded memo']
        except KeyError:
            pass
        # Degrees 0
        x = data['x1'] * self.scale
        y = data['y1'] * self.scale
        width = data['width'] * self.scale
        height = data['height'] * self.scale
        if self.degrees == 90:
            y = (data['x1']) * self.scale
            x = (self.pixmap.height() - data['y1'] - data['height']) * self.scale
            height = data['width'] * self.scale
            width = data['height'] * self.scale
        if self.degrees == 180:
            x = (self.pixmap.width() - data['x1'] - data['width']) * self.scale
            y = (self.pixmap.height() - data['y1'] - data['height']) * self.scale
            width = data['width'] * self.scale
            height = data['height'] * self.scale
        if self.degrees == 270:
            y = (self.pixmap.width() - data['x1'] - data['width']) * self.scale
            x = (data['y1']) * self.scale
            height = data['width'] * self.scale
            width = data['height'] * self.scale
        rect_item = QtWidgets.QGraphicsRectItem(x, y, width, height)
        rect_item.setPen(QtGui.QPen(QtGui.QColor(data['color']), 2, pen_style))
        rect_item.setToolTip(tooltip)
        self.scene.addItem(rect_item)

    def draw_scene(self):
        """ Resize image. Triggered by user change in slider or + - keys
        Called by: draw_scene
        """

        if self.pixmap is None:
            return
        self.scale = (self.ui.horizontalSlider.value() + 1) / 100
        height = int(self.scale * self.pixmap.height())
        pixmap = self.pixmap.scaledToHeight(height, QtCore.Qt.TransformationMode.FastTransformation)
        transform = QtGui.QTransform().rotate(self.degrees)
        pixmap = pixmap.transformed(transform)
        pixmap_item = QtWidgets.QGraphicsPixmapItem(pixmap)
        pixmap_item.setPos(0, 0)
        self.scene.setSceneRect(QtCore.QRectF(0, 0, pixmap.width(), pixmap.height()))
        self.ui.scrollArea.resize(pixmap.width(), pixmap.height())
        self.scene.clear()
        self.scene.addItem(pixmap_item)
        self.draw_coded_area()
        self.ui.graphicsView.update()
        msg = _("Key + or W zoom in. Key - or Q zoom out") + "\n"
        msg += f'{_("Scale:")} {int(self.scale * 100)}%'
        self.ui.horizontalSlider.setToolTip(msg)

    def eventFilter(self, object_, event):
        """ Using this event filter for QGraphicsView.

        Key events on scene
        - reduce the scale
        + increase the scale
        L rotate left
        R rotate right
        E Export image
        """

        if type(event) == QtGui.QKeyEvent:
            key = event.key()
            # mod = event.modifiers()
            if key == QtCore.Qt.Key.Key_Minus or key == QtCore.Qt.Key.Key_Q:
                v = self.ui.horizontalSlider.value()
                v -= 3
                if v < self.ui.horizontalSlider.minimum():
                    return True
                self.ui.horizontalSlider.setValue(v)
                return True
            if key == QtCore.Qt.Key.Key_Plus or key == QtCore.Qt.Key.Key_W:
                v = self.ui.horizontalSlider.value()
                v += 3
                if v > self.ui.horizontalSlider.maximum():
                    return True
                self.ui.horizontalSlider.setValue(v)
                return True
            if key == QtCore.Qt.Key.Key_R:
                self.degrees -= 90
                if self.degrees < 0:
                    self.degrees = 270
                self.draw_scene()
                return True
            if key == QtCore.Qt.Key.Key_L:
                self.degrees += 90
                if self.degrees > 270:
                    self.degrees = 0
                self.draw_scene()
                return True
            if key == QtCore.Qt.Key.Key_E:
                # Prevent E key event double-activating
                now = datetime.datetime.now()
                overlap_diff = now - self.export_key_timer
                if overlap_diff.total_seconds() > 2:
                    self.export_image()
                self.export_key_timer = datetime.datetime.now()
                return True
        return False

    def scene_context_menu(self, pos):
        """ Scene context menu for rotation and image export. """

        global_pos = QtGui.QCursor.pos()
        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f'QMenu {{font-size:{self.app.settings["fontsize"]}pt}} ')
        action_rotate = menu.addAction(_("Rotate clockwise R"))
        action_rotate_counter = menu.addAction(_("Rotate counter-clockwise L"))
        action_highlight_gray = menu.addAction(_("Highlight area - gray"))
        action_highlight_solarize = menu.addAction(_("Highlight area - solarize"))
        action_highlight_blur = menu.addAction(_("Highlight area - blur"))
        action_export_image = menu.addAction(_("Export image E"))
        action = menu.exec(global_pos)
        if action is None:
            return

        if action == action_highlight_gray:
            self.image_highlight()
        if action == action_highlight_solarize:
            self.image_highlight("solarize")
        if action == action_highlight_blur:
            self.image_highlight("blur")
        if action == action_rotate:
            self.degrees += 90
            if self.degrees > 270:
                self.degrees = 0
            self.draw_scene()
        if action == action_rotate_counter:
            self.degrees -= 90
            if self.degrees < 0:
                self.degrees = 270
            self.draw_scene()
        if action == action_export_image:
            self.export_image()

    def image_highlight(self, background_op=""):
        """ Gray image with coloured coded highlight.
        Takes a few seconds to build and show image.
        """

        img = self.pixmap.toImage()
        buffer = QtCore.QBuffer()
        buffer.open(QtCore.QBuffer.ReadWrite)
        img.save(buffer, "PNG")
        pil_img = Image.open(BytesIO(buffer.data()))
        background = ImageOps.grayscale(pil_img)    # Default
        if background_op == "solarize":
            background = ImageOps.solarize(pil_img)  # Invert all pixel values above a threshold.
        if background_op == "blur":
            background = pil_img.filter(ImageFilter.GaussianBlur(radius=10))
        #background.convert('RGB')
        highlights = Image.new('RGB', (background.width, background.height))
        highlights.paste(background, (0, 0))
        try:
            # Needs tuple of left, top, right, bottom
            coded_img = pil_img.crop((self.data['x1'], self.data['y1'], self.data['x1'] + self.data['width'],
                                      self.data['y1'] + self.data['height']))
            img_with_border = ImageOps.expand(coded_img, border=3, fill=self.data['color'])
            # highlights.paste(coded_img, (int(ca['x1']), int(ca['y1']))) # No border
            highlights.paste(img_with_border, (int(self.data['x1']), int(self.data['y1'])))
        except SystemError as e_:
            logger.debug(e_)
        highlights.show()

    def export_image(self):
        """ Export the QGraphicsScene as a png image with transparent background.
        Called by key press E.
        """

        filename = "Image_with_code.png"
        e_dir = ExportDirectoryPathDialog(self.app, filename)
        filepath = e_dir.filepath
        if filepath is None:
            return
        width = self.scene.sceneRect().width()
        height = self.scene.sceneRect().height()
        rect_area = QtCore.QRectF(0.0, 0.0, width, height)
        image = QtGui.QImage(int(width), int(height), QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        painter = QtGui.QPainter(image)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        # Render method requires QRectF NOT QRect
        self.scene.render(painter, QtCore.QRectF(image.rect()), rect_area)
        painter.end()
        image.setText("Description", self.data['codename'])
        image.save(filepath)
        Message(self.app, _("Image exported"), filepath).exec()


class MarkdownHighlighter(QtGui.QSyntaxHighlighter):
    """ Text markdown highlighter.
    Used in journals and ? """

    highlighting_rules = []
    app = None

    def __init__(self, parent, app):
        """
        param:
            parent : QTextEdit
            app : App object, or None to size the headings from the editor font
        """
        QtGui.QSyntaxHighlighter.__init__(self, parent)
        self.parent = parent
        self.app = app
        self.highlighting_rules = []
        self.rules()

    def rules(self):
        """ Sets formatting rules for markdown text.
        H1 H2 H3 bold and italic
        """

        if self.app is not None:
            base_size = self.app.settings['docfontsize']
        else:
            base_size = self.document().defaultFont().pointSize()
        if base_size <= 0:  # A font sized in pixels
            base_size = 10
        # Heading 1
        h1_format = QtGui.QTextCharFormat()
        h1_format.setFontPointSize(base_size + 6)
        h1_format.setFontWeight(QtGui.QFont.Weight.Bold)
        self.highlighting_rules += [(QtCore.QRegularExpression("^# [^\n]*"), h1_format)]
        # Heading 2
        h2_format = QtGui.QTextCharFormat()
        h2_format.setFontPointSize(base_size + 4)
        h2_format.setFontWeight(QtGui.QFont.Weight.Bold)
        self.highlighting_rules += [(QtCore.QRegularExpression("^## [^\n]*"), h2_format)]
        # Heading 3
        h3_format = QtGui.QTextCharFormat()
        h3_format.setFontPointSize(base_size + 2)
        h3_format.setFontWeight(QtGui.QFont.Weight.Bold)
        self.highlighting_rules += [(QtCore.QRegularExpression("^### [^\n]*"), h3_format)]
        # Italic, bold and both: each marked part on its own, so the text between two of them stays plain
        italic_format = QtGui.QTextCharFormat()
        italic_format.setFontItalic(True)
        self.highlighting_rules += [(QtCore.QRegularExpression(
            r"(?<!\*)\*(?![\s*])[^*\n]+?(?<![\s*])\*(?!\*)"), italic_format)]
        bold_format = QtGui.QTextCharFormat()
        bold_format.setFontWeight(QtGui.QFont.Weight.Bold)
        self.highlighting_rules += [(QtCore.QRegularExpression(
            r"(?<!\*)\*\*(?![\s*])(?:[^*\n]|\*(?!\*))+?(?<![\s*])\*\*(?!\*)"), bold_format)]
        bold_italic_format = QtGui.QTextCharFormat(bold_format)
        bold_italic_format.setFontItalic(True)
        self.highlighting_rules += [(QtCore.QRegularExpression(
            r"(?<!\*)\*\*\*(?![\s*])[^*\n]+?(?<![\s*])\*\*\*(?!\*)"), bold_italic_format)]
        # Underline, added to bold or italic: _text_ but not snake_case names
        self.underline_rule = QtCore.QRegularExpression(r"(?<![\w_])_[^_\n]+_(?![\w_])")
        self.underline_format = QtGui.QTextCharFormat()
        self.underline_format.setFontUnderline(True)
        # URLs
        ul_format = QtGui.QTextCharFormat()
        ul_format.setUnderlineStyle(QtGui.QTextCharFormat.SingleUnderline)
        brush = QtWidgets.QApplication.instance().palette().brush(QtGui.QPalette.ColorRole.Link)
        ul_format.setForeground(brush)
        # HTTP HTTPS protocol
        self.highlighting_rules += [(QtCore.QRegularExpression(r"https?:\/\/(?:www\.)?[-a-zA-Z0-9@:%._\+~#=]{1,256}\.[a-zA-Z0-9()]{1,63}\b(?:[-a-zA-Z0-9()@:%_\+.~#?&\/=]*)"), ul_format)]
        # Protocol optional
        self.highlighting_rules += [(QtCore.QRegularExpression(r"www\.[a-zA-Z0-9()]{1,63}\b(?:[-a-zA-Z0-9()@:%_\+.~#?&\/=]*)"), ul_format)]
        # Links to coded segments in memos and journals: text quote, image area, A/V segment
        self.highlighting_rules += [(QtCore.QRegularExpression(r"\{quote:[0-9]{1,18}_[0-9]{1,18}_[0-9]{1,18}\}"),
                                     ul_format)]
        for pattern, color in ((r"\{imquote:[0-9]{1,18}\}", "#9B59B6"), (r"\{avquote:[0-9]{1,18}\}", "#B8860B")):
            link_format = QtGui.QTextCharFormat(ul_format)
            link_format.setForeground(QtGui.QBrush(QtGui.QColor(color)))
            self.highlighting_rules += [(QtCore.QRegularExpression(pattern), link_format)]
        # Links to deleted segments or files
        deleted_format = QtGui.QTextCharFormat()
        deleted_format.setForeground(QtGui.QBrush(QtGui.QColor("#808080")))
        deleted_format.setFontStrikeOut(True)
        self.highlighting_rules += [(QtCore.QRegularExpression(r"\{(?:quote|imquote|avquote)(?::[\d_]+)? deleted\}"),
                                     deleted_format)]

    def highlightBlock(self, text):
        formatted = []  # (start, end) of the text formatted by the rules
        for pattern, format_ in self.highlighting_rules:
            reg_exp = QtCore.QRegularExpression(pattern)
            i = reg_exp.globalMatch(text)
            while i.hasNext():
                match = i.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), format_)
                formatted.append((match.capturedStart(), match.capturedEnd()))
        formatted.sort()
        starts = [start for start, _end in formatted]
        furthest_ends = []  # Furthest end of the formatted ranges starting up to each one
        for _start, end in formatted:
            furthest_ends.append(max(end, furthest_ends[-1]) if furthest_ends else end)
        i = self.underline_rule.globalMatch(text)
        while i.hasNext():
            match = i.next()
            start, end = match.capturedStart(), match.capturedEnd()
            before = bisect.bisect_left(starts, end)
            if before == 0 or furthest_ends[before - 1] <= start:  # Plain text: one call
                self.setFormat(start, end - start, self.underline_format)
                continue
            for position in range(start, end):  # Add the underline to bold or italic
                format_ = self.format(position)
                format_.setFontUnderline(True)
                self.setFormat(position, 1, format_)


class NumberBar(QtWidgets.QFrame):
    """
    NumberBar is a QWidget subclass providing a sidebar with line numbers
    for a text editor widget. It visually aligns with the text editor to
    display line numbers alongside text content, offering a useful guide
    for text navigation.
    Loosely based on https://nachtimwald.com/2009/08/15/qtextedit-with-line-numbers/

    Attributes:
        text_edit (QTextEdit or QPlainTextEdit): The text editor widget that this NumberBar
                               is associated with.
    """    
    
    def __init__(self, text_edit: QtWidgets.QTextEdit, *args):
        super().__init__(*args)
        self.text_edit = text_edit
        self.is_plain_text = isinstance(self.text_edit, QtWidgets.QPlainTextEdit)
        background_color = text_edit.palette().color(QtGui.QPalette.ColorRole.Base)
        self.setStyleSheet(f"background-color: {background_color.name()};")
        # The highest line that is currently visible, used to update the width of the control
        self.highest_line = 0
        self.digits = 0
        self.first_line = 1

        # Install event filter
        class EventFilter(QtCore.QObject):
            def eventFilter(filter_self, source: QtCore.QObject, event: QtCore.QEvent):
                if source == self.text_edit or source == self.text_edit.viewport():
                    if event.type() in (QtCore.QEvent.Type.UpdateRequest, 
                                        QtCore.QEvent.Type.Paint, 
                                        QtCore.QEvent.Type.Resize, 
                                        QtCore.QEvent.Type.KeyPress, 
                                        QtCore.QEvent.Type.Wheel):
                        self.update()
                return super(EventFilter, filter_self).eventFilter(source, event)

        self.event_filter = EventFilter(self)
        self.text_edit.installEventFilter(self.event_filter)
        self.text_edit.viewport().installEventFilter(self.event_filter)
        if self.is_plain_text:
            self.text_edit.blockCountChanged.connect(self.adjust_width)
            self.text_edit.updateRequest.connect(self._on_update_request)

    def _on_update_request(self, rect, dy):
        """Keep the number bar in sync with QPlainTextEdit repaint/scroll events."""
        if dy:
            self.scroll(0, dy)
        else:
            self.update(0, rect.y(), self.width(), rect.height())
        self.adjust_width()

    def adjust_width(self):
        """ 
        Adjust the width of the NumberBar according to the length of the highest number.
        The minimum width is 3 digits.
        Will try to adjust the scrolling position accordingly so that the visible text is 
        not jumping too much.
        """
        if self.is_plain_text:
            total_lines = max(1, self.text_edit.blockCount())
            self.highest_line = max(self.highest_line, self.first_line + total_lines - 1)
        if self.first_line > self.highest_line:
            self.highest_line = self.first_line
        if self.highest_line < 1000:
            digits = 3  # minimum width 3 digits
        else:
            digits = len(str(self.highest_line)) 
        new_digits = digits - self.digits
        if new_digits <= 0:
            return  # no width adjustment needed
        self.digits = digits
        font = self.text_edit.font()
        font.setFamily('Monospace')
        font.setStyleHint(QtGui.QFont.StyleHint.TypeWriter)
        font_metrics = QtGui.QFontMetrics(font)
        width = font_metrics.boundingRect('0' * digits).width() + 16
        self.setFixedWidth(width)
        # adjust scroll position
        magic_number = 0.00947327480831203467051894654962
        new_pos = round(self.text_edit.verticalScrollBar().value() * (1 + new_digits * magic_number))
        if new_pos > 0:
            def _restore_scroll():  # <- L guard: the editor may close within the 100 ms delay
                if sip.isdeleted(self.text_edit):
                    return
                self.text_edit.verticalScrollBar().setValue(new_pos)
            QtCore.QTimer.singleShot(100, _restore_scroll)
        
    def showEvent(self, event):
        """Adjusts the width based on the current font size"""
        super().showEvent(event)
        self.adjust_width()

    def wheelEvent(self, event):
        """Forward mouse-wheel scrolling to the associated text editor."""

        QtWidgets.QApplication.sendEvent(self.text_edit.viewport(), event)
        if event.isAccepted():
            return
        super().wheelEvent(event)

    def update(self, *args):
        """
        Updates the number bar to display the current set of numbers.
        Also, adjusts the width of the number bar if necessary.
        """
        self.adjust_width()
        QtWidgets.QWidget.update(self, *args)
           
    def paintEvent(self, event):
        """Custom painting logic for rendering the line numbers
        based on the currently visible text blocks in the QTextEdit."""
        painter = QtGui.QPainter(self)
        font = self.text_edit.font()
        font.setFamily('Monospace')
        font.setStyleHint(QtGui.QFont.StyleHint.TypeWriter)
        text_color = self.palette().color(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.Text)
        painter.setPen(text_color)
        painter.setFont(font)
        font_metrics = painter.fontMetrics()
        text_edit_font_metrics = self.text_edit.fontMetrics()

        if self.is_plain_text:
            block = self.text_edit.firstVisibleBlock()
            block_number = block.blockNumber()
            top = self.text_edit.blockBoundingGeometry(block).translated(self.text_edit.contentOffset()).top()
            bottom = top + self.text_edit.blockBoundingRect(block).height()
            line_count = self.first_line + block_number

            while block.isValid() and top <= event.rect().bottom():
                if block.isVisible() and bottom >= event.rect().top():
                    line_number = str(line_count)
                    painter.drawText(
                        self.width() - font_metrics.boundingRect(line_number).width() - 8,
                        round(top) + text_edit_font_metrics.ascent(),
                        line_number
                    )
                    if line_count > self.highest_line:
                        self.highest_line = line_count
                block = block.next()
                top = bottom
                bottom = top + self.text_edit.blockBoundingRect(block).height()
                line_count += 1
        else:
            contents_y = self.text_edit.verticalScrollBar().value()
            page_bottom = contents_y + self.text_edit.viewport().height()
            line_count = self.first_line - 1
            block = self.text_edit.document().begin()

            while block.isValid():
                line_count += 1
                position = self.text_edit.document().documentLayout().blockBoundingRect(block).topLeft()
                if position.y() > page_bottom:
                    break

                line_number = str(line_count)
                painter.drawText(
                    self.width() - font_metrics.boundingRect(line_number).width() - 8,
                    round(position.y()) - contents_y + text_edit_font_metrics.ascent(),
                    line_number
                )

                block = block.next()
                if line_count > self.highest_line:
                    self.highest_line = line_count

        painter.end()
        QtWidgets.QWidget.paintEvent(self, event)
    
    def set_first_line(self, line: int, do_update=True):
        """
        Defines the number of the first line. 
        Used when loading long texts in chunks.
        """
        self.first_line = line
        if do_update:
            self.update()


class CodeResizeHandle(QtWidgets.QWidget):
    """ Overlay widget used as visual drag handles for text code resizing.
    Used in code_text, code_av, code_pdf. 
    code_items is a list of coded segments to resize. All codes must be same pos0 and pos1. """

    def __init__(self, parent_editor, is_start, code_items, main_dialog):
        super().__init__(parent_editor.viewport())
        self.editor = parent_editor
        self.is_start = is_start
        self.code_items = code_items
        #self.code_item = code_item
        self.main_dialog = main_dialog
        # Store original positions in case of cancel or error
        self.orig_pos0 = code_items[0]['pos0']
        self.orig_pos1 = code_items[0]['pos1']
        self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor)
        self.setFixedSize(20, 26)  # larger to fit the Android-style teardrop
        # transparent background so only the painted teardrop shape is visible
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._color = self.code_items[0].get('color', '#0078d7')  # store color for paintEvent
        self.dragging = False
        self.show()
        self.raise_()  # Ensure it stays on top of the text

    # Draw an Android-style text-selection teardrop handle.
    # Start handle points to the bottom-right, end handle points to the bottom-left
    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        radius = w / 2.0
        path = QtGui.QPainterPath()
        if self.is_start:
            # Pointed corner at top-right, round body below (points up-right toward text start)
            path.moveTo(w, 0)
            path.lineTo(w, radius)
            path.arcTo(0, 0, w, w, 0, -270)
        else:
            # Pointed corner at top-left, round body below (points up-left toward text end)
            path.moveTo(0, 0)
            path.lineTo(0, radius)
            path.arcTo(0, 0, w, w, 180, 270)
        path.closeSubpath()
        painter.setPen(QtGui.QPen(QtGui.QColor("#333333"), 1))
        painter.setBrush(QtGui.QBrush(QtGui.QColor(self._color)))
        painter.drawPath(path)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.dragging = True

    def mouseMoveEvent(self, event):
        if self.dragging:
            global_pos = event.globalPosition().toPoint()
            viewport_pos = self.editor.viewport().mapFromGlobal(global_pos)

            # Move the handle visually
            cursor = self.editor.cursorForPosition(viewport_pos)
            cursor_rect = self.editor.cursorRect(cursor)
            # keep teardrop tip aligned during drag (start->top-right, end->top-left)
            if self.is_start:
                self.move(cursor_rect.x() - self.width(), cursor_rect.y())
            else:
                self.move(cursor_rect.x(), cursor_rect.y())
            self.raise_()

            # Clamp new position to text boundaries
            new_pos = self.main_dialog.text_positions.from_qt(cursor.position()) + self.main_dialog.file_['start']
            max_pos = len(self.main_dialog.text) + self.main_dialog.file_['start']
            min_pos = self.main_dialog.file_['start']
            new_pos = max(min_pos, min(new_pos, max_pos))

            # Update position in memory for live highlight feedback
            if self.is_start:
                if new_pos < self.code_items[0]['pos1']:
                    for c in self.code_items:
                        c['pos0'] = new_pos
                    #self.code_item['pos0'] = new_pos
            else:
                if new_pos > self.code_items[0]['pos0']:
                    for c in self.code_items:
                        c['pos1'] = new_pos
                    #self.code_item['pos1'] = new_pos

            # Refresh the text highlighting
            self.main_dialog.unlight()
            self.main_dialog.highlight()

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.dragging = False
            viewport_pos = self.editor.viewport().mapFromGlobal(event.globalPosition().toPoint())
            cursor = self.editor.cursorForPosition(viewport_pos)
            new_pos = self.main_dialog.text_positions.from_qt(cursor.position()) + self.main_dialog.file_['start']
            # Pass original positions for potential revert
            self.main_dialog.update_code_position_from_handle(self.code_items, new_pos, self.is_start, self.orig_pos0,
                                                              self.orig_pos1)
            '''self.main_dialog.update_code_position_from_handle(self.code_item, new_pos, self.is_start, self.orig_pos0,
                                                                          self.orig_pos1)'''


LINK_ICON = 'mdi6.link-variant'
MEMO_ICON = 'mdi6.email-outline'
SYMBOLS_GAP = 3  # Pixels between the symbols and the code name


def segment_symbols(segment, linked_segment_keys, with_memo=True):
    """ Link and memo icon characters of a coded text segment or image area, to draw with the icon font.
    Args:
        segment : Dictionary with ctid or imid, and memo
        linked_segment_keys : Set of (type, id) from get_linked_segment_keys
    """

    key = ('ctid', segment['ctid']) if segment.get('ctid') is not None else ('imid', segment.get('imid'))
    symbols = qta.charmap(LINK_ICON) if key in linked_segment_keys else ""
    if with_memo and segment.get('memo'):
        symbols += qta.charmap(MEMO_ICON)
    return symbols


def segment_symbols_html(segment, linked_segment_keys, with_memo=True):
    """ Link and memo icons shown before the code name in html text, such as tooltips. """

    symbols = segment_symbols(segment, linked_segment_keys, with_memo)
    if not symbols:
        return ""
    family = qta.font('mdi6', 10).family()
    return f'<span style="font-family:\'{family}\'; font-style:normal">{symbols}</span> '


def symbol_icon_size(font_metrics):
    """ Pixel size of the symbols drawn next to code names in the font of font_metrics. """

    return font_metrics.height() - 1


def margin_label_width(font_metrics, symbols, name=""):
    """ Width of a coding margin label: the symbols, the gap and the code name. """

    width = font_metrics.horizontalAdvance(name)
    if symbols:
        width += len(symbols) * symbol_icon_size(font_metrics) + SYMBOLS_GAP
    return width


def symbols_that_fit(font_metrics, symbols, width):
    """ The link and memo symbols that fit in width; the memo symbol is dropped first. """

    while symbols and margin_label_width(font_metrics, symbols) > width:
        symbols = symbols[:-1]
    return symbols


def draw_margin_label(painter, x, top, symbols, name):
    """ Draws the symbols and the code name of a coding margin label, with the pen and font of the painter. """

    font_metrics = painter.fontMetrics()
    if symbols:
        name_font = painter.font()
        icon_size = symbol_icon_size(font_metrics)
        painter.setFont(qta.font('mdi6', icon_size))
        for symbol in symbols:
            painter.drawText(QtCore.QRect(x, top, icon_size, font_metrics.height()),
                             QtCore.Qt.AlignmentFlag.AlignCenter, symbol)
            x += icon_size
        painter.setFont(name_font)
        x += SYMBOLS_GAP
    painter.drawText(x, top + font_metrics.ascent(), name)


def coding_is_shown(dialog, segment):
    """ False when the important or the linked filter of a coding dialog hides the coded segment. """

    if getattr(dialog, 'important', False) and segment.get('important') != 1:
        return False
    if getattr(dialog, 'linked_only', False):
        key = ('ctid', segment['ctid']) if segment.get('ctid') is not None else ('imid', segment.get('imid'))
        return key in getattr(dialog, 'linked_segment_keys', ())
    return True


def set_linked_filter_button_state(button, active):
    """ Icon and tooltip of the button that shows only the linked codings. """

    if active:
        button.setToolTip(_("Showing linked codings"))
        button.setIcon(qta.icon('mdi6.link-box-variant', options=[{'scale_factor': 1.3}]))
    else:
        button.setToolTip(_("Show linked codings"))
        button.setIcon(qta.icon('mdi6.link-box-variant-outline', options=[{'scale_factor': 1.3}]))


def single_line_text(text):
    """ Text without line breaks or tabs, for names drawn on one line. """

    return " ".join(str(text or "").split())


def xlsx_cell_to_text(value):
    """ Text of an Excel cell value. Zero is kept, a date without time is yyyy-mm-dd. """

    if value is None:
        return ""
    if isinstance(value, datetime.datetime) and value.time() == datetime.time():
        value = value.date()
    return str(value)


def attribute_name_for_import(app, name, case_or_file):
    """ An attribute name can only be used once in a project.
    A name already used by the other type of attribute gets a prefix, e.g. case_Name or file_Name. """

    cur = app.conn.cursor()
    cur.execute("select caseOrFile from attribute_type where name=?", [name])
    res = cur.fetchone()
    if res is None or res[0] == case_or_file:
        return name
    return attribute_name_for_import(app, f"{case_or_file}_{name}", case_or_file)


class TableRowFilter:
    """ Rows hidden by the context menu filters of a table.
    The criteria are kept, to hide the rows again when the table is refilled. """

    def __init__(self, table):
        self.table = table
        self.criteria = []  # Tuples of column header, its occurrence, operator (= or like), text

    def add(self, column, operator, text_):
        """ Hide the rows that do not match this column text. """

        headers = self._headers()
        # An attribute may be named as another column, e.g. Name
        self.criteria.append((headers[column], headers[:column].count(headers[column]), operator, text_))
        self.hide_rows()

    def _headers(self):
        return [self.table.horizontalHeaderItem(column).text() for column in range(self.table.columnCount())]

    def clear(self):
        """ Show all rows. """

        self.criteria = []
        for row in range(self.table.rowCount()):
            self.table.setRowHidden(row, False)

    def hides_row(self, row):
        """ True when the row does not match every criterion. """

        if not self.criteria:
            return False
        headers = self._headers()
        for header, occurrence, operator, text_ in self.criteria:
            columns = [column for column, name in enumerate(headers) if name == header]
            if occurrence >= len(columns):  # Attribute renamed or deleted
                continue
            item = self.table.item(row, columns[occurrence])
            cell_text = item.text() if item is not None else ""
            if (operator == "=" and cell_text != text_) or (operator == "like" and text_ not in cell_text):
                return True
        return False

    def hide_rows(self):
        """ Hide the rows that do not match every criterion. """

        for row in range(self.table.rowCount()):
            if self.hides_row(row):
                self.table.setRowHidden(row, True)


def annotations_tooltip_html(annotations):
    """ Tooltip of the annotation icon in a coding margin. """

    text_ = ""
    for note in annotations:
        memo = str(note.get('memo', '') or '')
        if len(memo) > 300:
            memo = memo[:300] + "..."
        text_ += "<p>" + _("ANNOTATED") + " (" + html.escape(str(note.get('owner', ''))) + "): "
        text_ += html.escape(memo).replace("\n", "<br />") + "</p>"
    return text_


class ToolTipEventFilter(QtCore.QObject):
    """ Used to add a dynamic tooltip for the textEdit.
    The tool top text is changed according to its position in the text.
    If over a coded section the codename(s) or Annotation note are displayed in the tooltip.
    Used with: code_text, code_av, code_pdf
    """

    codes = None
    code_text = None
    annotations = None
    file_id = None
    offset = 0
    app = None
    linked_segment_keys = frozenset()  # Coded segments with links, set by the coding dialog
    text_positions = None  # Position map of the text edit, set by the coding dialog

    def set_codes_and_annotations(self, app, code_text, codes, annotations, file_):
        """ Code_text contains the coded text to be displayed in a tooltip.
        Annotations - a mention is made if current position is annotated

        param:
            code_text: List of dictionaries of the coded text contains: pos0, pos1, seltext, cid, memo
            codes: List of dictionaries contains id, name, color
            annotations: List of dictionaries of
            offset: integer 0 if all the text is loaded, other numbers mean a portion of the text is loaded,
            beginning at the offset
        """

        self.app = app
        self.code_text = code_text
        self.codes = codes
        self.annotations = annotations
        self.file_id = file_['id']
        self.offset = file_['start']
        for item in self.code_text:
            for c in self.codes:
                if item['cid'] == c['cid']:
                    item['name'] = c['name']
                    item['color'] = c['color']

    def eventFilter(self, receiver, event):
        # QtGui.QToolTip.showText(QtGui.QCursor.pos(), tip)
        if event.type() == QtCore.QEvent.Type.ToolTip:
            cursor = receiver.cursorForPosition(event.pos())
            pos = cursor.position()
            if self.text_positions is not None:
                pos = self.text_positions.from_qt(pos)
            receiver.setToolTip("")
            text_ = ""
            multiple_msg = '<p style="color:#f89407">' + _("Press O to cycle overlapping codes") + "</p>"
            multiple = 0
            # Occasional None type error
            if self.code_text is None:
                # Call Base Class Method to Continue Normal Event Processing
                return super(ToolTipEventFilter, self).eventFilter(receiver, event)
            for item in self.code_text:
                if item['pos0'] - self.offset <= pos <= item['pos1'] - self.offset and \
                        item['seltext'] is not None:
                    seltext = item['seltext']
                    seltext = seltext.replace("\n", "")
                    seltext = seltext.replace("\r", "")
                    # Selected text with a readable cut off, not cut off halfway through a word.
                    if len(seltext) > 90:
                        pre = seltext[0:40].split(' ')
                        post = seltext[len(seltext) - 40:].split(' ')
                        try:
                            pre = pre[:-1]
                        except IndexError:
                            pass
                        try:
                            post = post[1:]
                        except IndexError:
                            pass
                        seltext = " ".join(pre) + " ... " + " ".join(post)
                    try:
                        color = TextColor(item['color']).recommendation
                        text_ += '<p style="background-color:' + item['color'] + "; color:" + color + '"><em>'
                        text_ += segment_symbols_html(item, self.linked_segment_keys, with_memo=False)
                        text_ += item['name'] + "</em>"
                        if self.app.settings['showids']:
                            text_ += " [ctid:" + str(item['ctid']) + "]"
                        text_ += " (" + item['owner'] + ")"
                        text_ += "<br />" + seltext
                        if item['memo'] != "":
                            memo_text = item['memo']
                            if len(memo_text) > 150:
                                memo_text = memo_text[:150] + "..."
                            text_ += "<br /><em>" + _("MEMO: ") + memo_text + "</em>"
                        if item['important'] == 1:
                            text_ += "<br /><em>" + _("IMPORTANT") + "</em>"
                        text_ += "</p>"
                        multiple += 1
                    except Exception as err:
                        msg = f"Codes ToolTipEventFilter Exception\n{err} Possible key error: \n"
                        msg += str(item)
                        logger.error(msg)
            if multiple > 1:
                text_ = multiple_msg + text_
            # Check annotations
            for ann in self.annotations:
                if ann['pos0'] - self.offset <= pos <= ann['pos1'] - self.offset and self.file_id == ann['fid']:
                    text_ += "<p>" + _("ANNOTATED") + " (" + ann['owner'] + "): " + ann['memo'] + "</p>"
            if text_ != "":
                receiver.setToolTip(text_)
        # Call Base Class Method to Continue Normal Event Processing
        return super(ToolTipEventFilter, self).eventFilter(receiver, event)


class SearchShortcutsEventFilter(QtCore.QObject):
    """Event filter for search QLineEdit widgets providing keyboard shortcuts.

    - Enter / Return: triggers next_callback
    - Shift + Enter / Shift + Return: triggers prev_callback (or safe no-op if None)
    """

    def __init__(self, line_edit, next_callback=None, prev_callback=None, parent=None):
        super().__init__(parent or line_edit)
        self.line_edit = line_edit
        self.next_callback = next_callback
        self.prev_callback = prev_callback

    def eventFilter(self, watched, event):
        if watched == self.line_edit and event.type() == QtCore.QEvent.Type.KeyPress:
            key = event.key()
            modifiers = event.modifiers()

            # Enter / Return handling
            if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                if modifiers & QtCore.Qt.KeyboardModifier.ShiftModifier:
                    if callable(self.prev_callback):
                        self.prev_callback()
                    return True
                elif modifiers in (QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.KeyboardModifier.KeypadModifier):
                    if callable(self.next_callback):
                        self.next_callback()
                    return True

        return super().eventFilter(watched, event)


def setup_search_shortcuts(line_edit, next_callback=None, prev_callback=None, *, parent_widget,
                           before_find_callback=None):
    """Configure search box shortcuts for next/previous navigation and Ctrl+F.

    Ctrl+F is handled solely by a QShortcut on parent_widget with WidgetWithChildrenShortcut
    context, so it only fires while the focus is inside parent_widget (e.g. the dialog or
    an embedded tab). This replaces the former per-module keyPressEvent handlers.

    Without callbacks (a box that filters as you type) Enter and Shift+Enter are left to the dialog.

    Args:
        line_edit: QtWidgets.QLineEdit search box.
        next_callback: Callable triggered on Enter / Return.
        prev_callback: Callable triggered on Shift+Enter / Shift+Return (if available).
        parent_widget: QWidget (e.g. QDialog) that owns the Ctrl+F shortcut. Required.
            Only one search box per parent_widget may use it: two active shortcuts cancel each other.
        before_find_callback: Optional callable run before the search box receives focus,
            e.g. to unhide a container that was deliberately hidden (as report_codes does
            with its groupBox). Modules whose search box can be deliberately hidden and
            whose former Ctrl+F handler did not unhide it must not use this.
    """
    event_filter = None
    if next_callback is not None or prev_callback is not None:
        event_filter = SearchShortcutsEventFilter(line_edit, next_callback, prev_callback, parent=line_edit)
        line_edit.installEventFilter(event_filter)
        line_edit._search_event_filter = event_filter

    def _on_find_shortcut():
        if callable(before_find_callback):
            before_find_callback()
        line_edit.setFocus()
        line_edit.selectAll()

    shortcut = QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Find, parent_widget)
    shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
    shortcut.activated.connect(_on_find_shortcut)
    line_edit._find_shortcut = shortcut

    return event_filter

