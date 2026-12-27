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

import logging

from PyQt6 import QtCore, QtGui, QtWidgets

from .helpers import Message

logger = logging.getLogger(__name__)

LINKED_MEDIA_PREFIXES = ("images:", "audio:", "video:", "docs:")


def media_file_path(app, mediapath):
    """ Absolute path of an imported or linked media file. """

    for prefix in LINKED_MEDIA_PREFIXES:
        if mediapath.startswith(prefix):
            return mediapath[len(prefix):]
    if mediapath.startswith("/docs/"):
        return f"{app.project_path}/documents/{mediapath[6:]}"
    return app.project_path + mediapath


def segment_is_pdf(segment):
    """ True for a coded segment in a PDF file. """

    return str(segment.get('mediapath') or '').lower().endswith('.pdf')


def go_to_coded_segment(app, main_window, segment):
    """ Open the coding dialog for the segment's file, show the segment and bring the main window forward.
    Args:
        app : App class
        main_window : MainWindow
        segment : coded segment dictionary, as from select_linked_coded.load_coded_segments
    """

    try:
        if segment['kind'] == 'text':
            main_window.text_coding(task='documents', doc_id=segment['fid'],
                                    doc_sel_start=segment['pos0'], doc_sel_end=segment['pos1'])
            if not segment_is_pdf(segment):  # Code PDF reports a missing file itself
                _check_text_file_shown(app, main_window, segment['fid'])
        elif segment['kind'] == 'image' and segment_is_pdf(segment):
            _go_to_pdf_area(main_window, segment)
        elif segment['kind'] == 'image':
            _go_to_image_area(app, main_window, segment)
        else:
            _go_to_av_segment(app, main_window, segment)
    except Exception as err:
        logger.warning(f"Go to segment: {err}")
        Message(app, _("Go to segment"), str(err), "warning").exec()
        return
    if main_window.isMinimized():
        main_window.showNormal()
    main_window.raise_()
    main_window.activateWindow()


def _find_coding_dialog(main_window, dialog_class):
    """ The live coding dialog of this class in the Coding tab, or None. """

    layout = main_window.ui.tab_coding.layout()
    if layout is None:
        return None
    for i in range(layout.count()):
        widget = layout.itemAt(i).widget()
        if not isinstance(widget, dialog_class):
            continue
        try:
            widget.objectName()  # Detects a deleted C++ object
        except RuntimeError:
            continue
        return widget
    return None


def _check_text_file_shown(app, main_window, fid):
    """ Code text silently keeps its current file when the file is hidden by a file filter. """

    from .code_text import DialogCodeText

    dialog = _find_coding_dialog(main_window, DialogCodeText)
    if dialog is not None and (dialog.file_ is None or dialog.file_['id'] != fid):
        Message(app, _("Go to segment"),
                _("The file is not in the file list of the coding dialog. Clear any file filter.")).exec()


def _file_row(app, dialog, fid):
    """ Row of the file in a coding dialog's file list, or -1 with a message. """

    row = next((i for i, file_ in enumerate(dialog.files) if file_['id'] == fid), -1)
    if row == -1:
        Message(app, _("Go to segment"),
                _("The file is not in the file list of the coding dialog. Clear any file filter.")).exec()
    return row


def _go_to_pdf_area(main_window, segment):
    """ Coded PDF area: open Code PDF at the file and scroll to the area. """

    from .code_pdf import DialogCodePdf

    main_window.pdf_coding(doc_id=segment['fid'])
    dialog = _find_coding_dialog(main_window, DialogCodePdf)
    if dialog is not None:
        QtCore.QTimer.singleShot(80, lambda: _scroll_pdf_to_area(dialog, segment))


def _scroll_pdf_to_area(dialog, segment):
    """ Runs after Code PDF has placed its pages. """

    try:
        if dialog.file_ is None or int(dialog.file_['id']) != int(segment['fid']):
            return  # The file could not be opened; Code PDF already said so
        page = segment['pdf_page'] or 0
        if page >= len(dialog.view.items_):
            return
        rect = QtCore.QRectF(segment['x1'], segment['y1'], segment['width'], segment['height'])
        dialog.view.scroll_to_scene_rect(dialog.view.items_[page].mapRectToScene(rect))
    except (AttributeError, IndexError, RuntimeError) as err:
        logger.debug(f"Scroll to pdf area: {err}")


def _go_to_image_area(app, main_window, segment):
    """ Coded image area: open Code image at the file, center and flash the area. """

    from .view_image import DialogCodeImage

    dialog = _find_coding_dialog(main_window, DialogCodeImage)
    if dialog is None:
        main_window.image_coding()
        dialog = _find_coding_dialog(main_window, DialogCodeImage)
    if dialog is None:
        return
    main_window.ui.tabWidget.setCurrentWidget(main_window.ui.tab_coding)
    row = _file_row(app, dialog, segment['fid'])
    if row == -1:
        return
    if dialog.ui.listWidget.currentRow() != row:
        dialog.ui.listWidget.setCurrentRow(row)  # Loads the file
    if dialog.file_ is None or dialog.file_['id'] != segment['fid']:
        dialog.file_ = dialog.files[row]
        dialog.load_file()
    QtCore.QTimer.singleShot(0, lambda: _center_image_area(dialog, segment))


def _center_image_area(dialog, segment):
    """ Center the coded area and outline it briefly. """

    try:
        scale = dialog.scale
        rect = QtCore.QRectF(segment['x1'] * scale, segment['y1'] * scale,
                             segment['width'] * scale, segment['height'] * scale)
        dialog.ui.graphicsView.centerOn(rect.center())
        scene = dialog.scene
        flash = QtWidgets.QGraphicsRectItem(rect)
        flash.setPen(QtGui.QPen(QtGui.QColor(segment['color']), 5))
        flash.setZValue(900)
        scene.addItem(flash)
    except (AttributeError, RuntimeError) as err:
        logger.debug(f"Center image area: {err}")
        return

    def remove_flash():
        try:
            if flash.scene() is scene:
                scene.removeItem(flash)
        except RuntimeError:
            pass

    QtCore.QTimer.singleShot(1600, remove_flash)


def _go_to_av_segment(app, main_window, segment):
    """ Coded A/V segment: open Code A/V at the file and seek to the segment start. """

    from .code_av import DialogCodeAV

    dialog = _find_coding_dialog(main_window, DialogCodeAV)
    if dialog is None:
        main_window.av_coding()
        dialog = _find_coding_dialog(main_window, DialogCodeAV)
    if dialog is None:
        return
    main_window.ui.tabWidget.setCurrentWidget(main_window.ui.tab_coding)
    row = _file_row(app, dialog, segment['fid'])
    if row == -1:
        return
    if dialog.ui.listWidget.currentRow() != row:
        dialog.ui.listWidget.setCurrentRow(row)  # Loads the media
    elif dialog.file_ is None or dialog.file_['id'] != segment['fid']:
        dialog.file_selection_changed()
    _seek_when_media_ready(dialog, segment['pos0'], 25)


def _seek_when_media_ready(dialog, msecs, attempts):
    """ Media duration is only known after loading; retry for a few seconds. """

    try:
        player = dialog.mediaplayer
        media = player.get_media() if player is not None else None
        if media is not None and media.get_duration() > 0:
            dialog.seek_to_ms(msecs)
            return
    except (AttributeError, RuntimeError):
        return
    if attempts > 0:
        QtCore.QTimer.singleShot(200, lambda: _seek_when_media_ready(dialog, msecs, attempts - 1))
