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

import pymupdf
import logging
from pathlib import Path
import PIL
from PIL import Image
from PIL.ExifTags import TAGS
import qtawesome as qta
from PyQt6 import QtCore, QtWidgets, QtGui
import re

from .GUI.ui_dialog_report_file_summary import Ui_Dialog_file_summary
from .helpers import doc_end_position, file_typer, msecs_to_hours_mins_secs, Message, setup_search_shortcuts
from .report_attributes import DialogSelectAttributeParameters
from .ribbon_bar import RibbonBar
from .select_items import DialogSelectItems
from .stopwords import *
from .text_positions import TextPositionMap

# If VLC not installed, it will not crash
vlc = None
meta_keys = []
try:
    import vlc
    meta_keys = [vlc.Meta.Actors, vlc.Meta.Album, vlc.Meta.AlbumArtist, vlc.Meta.Artist,
                 vlc.Meta.ArtworkURL, vlc.Meta.Copyright, vlc.Meta.Date, vlc.Meta.Description,
                 vlc.Meta.Director, vlc.Meta.DiscTotal, vlc.Meta.EncodedBy,
                 vlc.Meta.Episode, vlc.Meta.Genre, vlc.Meta.Language, vlc.Meta.NowPlaying, vlc.Meta.Publisher,
                 vlc.Meta.Rating, vlc.Meta.Season, vlc.Meta.Setting, vlc.Meta.ShowName, vlc.Meta.Title,
                 vlc.Meta.TrackID, vlc.Meta.TrackNumber, vlc.Meta.TrackTotal, vlc.Meta.URL]
except Exception as e:
    print(e)

logger = logging.getLogger(__name__)


class DialogReportFileSummary(QtWidgets.QDialog):
    """ Provide a summary report for selected file. """

    def __init__(self, app, parent_text_edit):
        self.app = app
        self.parent_textEdit = parent_text_edit
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_file_summary()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        docfont = f'font: {self.app.settings["docfontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.textEdit.setStyleSheet(docfont)
        treefont = f'font: {self.app.settings["treefontsize"]}pt "{self.app.settings["font"]}";'
        try:
            s0 = int(self.app.settings['dialogreport_file_summary_splitter0'])
            s1 = int(self.app.settings['dialogreport_file_summary_splitter1'])
            self.ui.splitter.setSizes([s0, s1])
        except KeyError:
            pass
        languages = ["  ", "Deutsch de", "English en", "Español es", "Français fr", "Italiano it", "Português pt"]
        for lang in languages:
            self.ui.comboBox_stopwords.addItem(lang)
        self.ui.splitter.splitterMoved.connect(self.splitter_sizes)
        self.ui.pushButton_search_next.setIcon(qta.icon('mdi6.arrow-right'))
        self.ui.lineEdit_search_results.setPlaceholderText(_("Search results"))
        self.ui.pushButton_search_next.pressed.connect(self.search_results_next)
        self.ui.label_search_case_sensitive.setPixmap(qta.icon('mdi6.format-letter-case').pixmap(22, 22))
        self.ui.lineEdit_search_results.returnPressed.connect(self.search_results_next)
        self.ribbon = RibbonBar(self.ui.groupBox)
        setup_search_shortcuts(
            self.ui.lineEdit_search_results,
            next_callback=self.search_results_next,
            prev_callback=None,
            parent_widget=self
        )
        self.ui.listWidget.setStyleSheet(treefont)
        self.ui.listWidget.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.ui.listWidget.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.listWidget.customContextMenuRequested.connect(self.file_menu)
        self.files = []
        self.attributes = []  # Active attribute filter
        self.filter_file_ids = []  # Active file filter, empty for all files
        self.filter_case_id = None  # Case of the active file filter, if any
        self.get_files()
        self.ui.listWidget.itemClicked.connect(self.fill_text_edit)
        self.ui.comboBox_stopwords.currentTextChanged.connect(self.fill_text_edit)
        self.ui.textEdit.setTabChangesFocus(True)
        self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

    def _on_project_data_changed(self, tables, source):
        """ Handle project change events from other dialogs.
        Args:
            tables: Changed database table names.
            source: Event emitter, ignored when it is this dialog.
        """

        if source is self or not isinstance(tables, list):
            return
        if self.attributes and {"attribute", "attribute_type", "case_text"}.intersection(tables):
            self._update_files_from_attributes()
        if self.filter_case_id is not None and "case_text" in tables:
            self._update_case_files()

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def splitter_sizes(self):
        """ Detect size changes in splitter and store in app.settings variable. """

        sizes = self.ui.splitter.sizes()
        self.app.settings['dialogreport_file_summary_splitter0'] = sizes[0]
        self.app.settings['dialogreport_file_summary_splitter1'] = sizes[1]

    def file_menu(self, position):
        """ Context menu for listWidget files for Sorting files.
        Each file dictionary item in self.filenames contains:
        {'id', 'name', 'memo', 'characters'= number of characters in the file,
        'start' = showing characters from this position, 'end' = showing characters to this position}

        Args:
            position :
        """

        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        action_show_files_like = menu.addAction(_("Show files like"))
        action_show_by_attribute = menu.addAction(_("Show files by attributes"))
        action_show_case_files = menu.addAction(_("Show case files"))
        action_sort_name_asc = menu.addAction(_("Sort by name ascending"))
        action_sort_name_desc = menu.addAction(_("Sort by name descending"))
        action_sort_case_asc = menu.addAction(_("Sort by case ascending"))
        action_sort_case_desc = menu.addAction(_("Sort by case descending"))
        action_sort_date_asc = menu.addAction(_("Sort by date ascending"))
        action_sort_date_desc = menu.addAction(_("Sort by date descending"))
        action = menu.exec(self.ui.listWidget.mapToGlobal(position))
        if action is None:
            return
        if action == action_show_files_like:
            self.show_files_like()
        if action == action_show_case_files:
            self.show_case_files()
        if action == action_show_by_attribute:
            self.get_files_from_attributes()
        if action == action_sort_name_asc:
            self.get_files(None, "name asc")
        if action == action_sort_name_desc:
            self.get_files(None, "name desc")
        if action == action_sort_case_asc:
            self.get_files(None, "case asc")
        if action == action_sort_case_desc:
            self.get_files(None, "case desc")
        if action == action_sort_date_asc:
            self.get_files(None, "date asc")
        if action == action_sort_date_desc:
            self.get_files(None, "date desc")

    def show_case_files(self):
        """ Show files of specified case.
        Or show all files. """

        cases = self.app.get_casenames()
        cases.insert(0, {"name": _("Show all files"), "id": -1})
        ui = DialogSelectItems(self.app, cases, _("Select case"), "single")
        ok = ui.exec()
        if not ok:
            return
        selection = ui.get_selected()
        if not selection:
            return
        if selection['id'] == -1:
            self._show_all_files()
            return
        cur = self.app.conn.cursor()
        cur.execute('select fid from case_text where caseid=?', [selection['id']])
        res = cur.fetchall()
        self._show_only_files([r[0] for r in res], selection['id'])

    def _update_case_files(self):
        """ The files linked to the case of the active file filter changed. """

        case_id = self.filter_case_id
        cur = self.app.conn.cursor()
        cur.execute('select fid from case_text where caseid=?', [case_id])
        file_ids = [r[0] for r in cur.fetchall()] or [-1]
        if set(file_ids) != set(self.filter_file_ids):
            self.get_files(file_ids)
            self.filter_case_id = case_id

    def _show_all_files(self):
        """ Remove any file filter. """

        self.attributes = []
        self.get_files([])

    def _show_only_files(self, file_ids, case_id=None):
        """ Limit the file list to these files, in place of any other file filter.
        Called by: show_case_files, show_files_like """

        project_file_ids = {f['id'] for f in self.app.get_filenames()}
        if project_file_ids.isdisjoint(file_ids):
            Message(self.app, _("Nothing found") + " " * 20, _("No matching files found")).exec()
            return
        self.attributes = []
        self.get_files(file_ids)
        self.filter_case_id = case_id

    def show_files_like(self):
        """ Show files that contain specified filename text.
        If blank, show all files. """

        dialog = QtWidgets.QInputDialog(self)
        dialog.setStyleSheet(f"* {{font-size:{self.app.settings['fontsize']}pt}} ")
        dialog.setWindowTitle(_("Show files like"))
        dialog.setWindowFlags(dialog.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        dialog.setInputMode(QtWidgets.QInputDialog.InputMode.TextInput)
        dialog.setLabelText(_("Show files containing the text. (Blank for all)"))
        dialog.resize(200, 20)
        ok = dialog.exec()
        if not ok:
            return
        text_ = str(dialog.textValue())
        if text_ == "":
            self._show_all_files()
            return
        cur = self.app.conn.cursor()
        cur.execute('select id from source where name like ?', ['%' + text_ + '%'])
        res = cur.fetchall()
        self._show_only_files([r[0] for r in res])

    def get_files_from_attributes(self):
        """ Select files based on attribute selections.
        Attribute results are a dictionary of:
        first item is a Boolean AND or OR list item
        Followed by each attribute list item
        """

        ui = DialogSelectAttributeParameters(self.app)
        ui.fill_parameters(self.attributes)
        ok = ui.exec()
        if not ok:
            return
        if len(ui.parameters) == 1:  # Boolean parameter, no attributes
            self._show_all_files()
            return
        if not ui.result_file_ids:
            Message(self.app, _("Nothing found") + " " * 20, _("No matching files found")).exec()
            return
        self.attributes = ui.parameters
        self.get_files(ui.result_file_ids)

    def _update_files_from_attributes(self):
        """ Match the attributes again, as their values or the files of the cases changed.
        Called by: _on_project_data_changed """

        ui = DialogSelectAttributeParameters(self.app)
        ui.match_parameters(self.attributes)
        if len(ui.parameters) == 1:  # Boolean parameter, the attributes no longer exist
            self._show_all_files()
            return
        file_ids = ui.result_file_ids if ui.result_file_ids else [-1]
        if set(file_ids) != set(self.filter_file_ids):
            self.get_files(file_ids)

    def get_files(self, ids:list[int]|None=None, sort:str="name asc"):
        """ Get source files with additional details and fill list widget.
        Args:
            ids : list of ids to limit the files. Empty for all files, None to keep the active file filter.
            sort : String Sort options, name asc, name, desc, case asc, case desc
        """

        self.ui.listWidget.clear()
        if ids is None:
            ids = self.filter_file_ids
        else:
            self.filter_case_id = None
        self.filter_file_ids = ids
        self.files = self.app.get_filenames(ids)
        # Fill additional details about each file in the memo
        cur = self.app.conn.cursor()
        sql = "select length(fulltext), mediapath from source where id=?"
        sql_text_codings = "select count(cid) from code_text where fid=?"
        sql_av_codings = "select count(cid) from code_av where id=?"
        sql_image_codings = "select count(cid) from code_image where id=?"
        for file_ in self.files:
            cur.execute(sql, [file_['id'], ])
            res = cur.fetchone()
            if res is None:  # safety catch
                res = [0]
            tt = f"{file_['date'].split()[0]}\n"
            file_type = file_typer(res[1])
            tt += file_type
            if file_type == "text":
                tt += "\n" + _("Characters: ") + str(res[0])
            cur.execute(sql_text_codings, [file_['id']])
            txt_res = cur.fetchone()
            cur.execute(sql_av_codings, [file_['id']])
            av_res = cur.fetchone()
            cur.execute(sql_image_codings, [file_['id']])
            img_res = cur.fetchone()
            sql_case = "SELECT group_concat(cases.name) from cases join case_text on case_text.caseid=cases.caseid " \
                       "where case_text.fid=?"
            cur.execute(sql_case, [file_['id']])
            res_cases = cur.fetchone()
            file_['case'] = ""
            if res_cases and res_cases[0] is not None:
                tt += "\n" + _("Case: ") + f"{res_cases[0]}\n"
                file_['case'] = str(res_cases[0])
            tt += _("\nCodings: ")
            if file_type == "text":
                tt += str(txt_res[0])
            if file_type in ("audio", "video"):
                tt += str(av_res[0])
            if img_res[0] > 0 and file_type == "image":
                tt += str(img_res[0])
            if img_res[0] > 0 and file_type == "text":
                tt += f"\nImage codings: {img_res[0]}"
            if file_['memo'] != "":
                tt += _("\nMemo: ") + file_['memo']
            file_['tooltip'] = tt
        # Sorting the file list
        if sort == "name asc":
            self.files = sorted(self.files, key=lambda x: x['name'])
        if sort == "name desc":
            self.files = sorted(self.files, key=lambda x: x['name'], reverse=True)
        if sort == "case asc":
            self.files = sorted(self.files, key=lambda x: x['case'])
        if sort == "case desc":
            self.files = sorted(self.files, key=lambda x: x['case'], reverse=True)
        if sort == "date asc":
            self.files = sorted(self.files, key=lambda x: x['date'])
        if sort == "date desc":
            self.files = sorted(self.files, key=lambda x: x['date'], reverse=True)
        # Fill list widget
        for file_ in self.files:
            item = QtWidgets.QListWidgetItem(file_['name'])
            item.setToolTip(file_['tooltip'])
            self.ui.listWidget.addItem(item)

    def fill_text_edit(self):
        """ Get data about file and fill text edit. """

        file_ = {}
        current_item = self.ui.listWidget.currentItem() # <- L
        if current_item is None:
            return
        file_name = current_item.text()
        for f in self.files:
            if f['name'] == file_name:
                file_ = f
                break
        if file_ == "":
            return
        cur = self.app.conn.cursor()
        text_ = f"{file_name}\n\n"
        if file_['memo'] != "":
            text_ += _("MEMO: ") + f"\n{file_['memo']}\n"
        text_ += self.get_attributes(file_['id'])
        text_ += self.get_case_assignment(file_['id'])
        cur.execute("select date, owner, fulltext, mediapath from source where id=?", [file_['id']])
        res = cur.fetchone()
        text_ += f"ID: {file_['id']}  " + _("Date: ") + f"{res[0]}  " + _("Owner: ") + f"{res[1]}\n"
        media_path = ""
        if res[3] is None or res[3] == "" or res[3][:6] == "/docs/":
            media_path = _("Internal text document")
        elif res[3][0:5] == "docs:":
            media_path = _("External text document: ") + res[3][5:]
        elif res[3][0:6] == "audio:":
            media_path = _("External audio file: ") + res[3][6:]
        elif res[3][0:7] == "/audio/":
            media_path = _("Internal audio file")
        elif res[3][0:6] == "video:":
            media_path = _("External video file: ") + res[3][6:]
        elif res[3][0:7] == "/video/":
            media_path = _("Internal video file")
        elif res[3][0:7] == "images:":
            media_path = _("External image file: ") + res[3][7:]
        elif res[3][0:8] == "/images/":
            media_path = _("Internal image file")
        text_ += _("Media path: ") + f"{media_path}\n"

        file_type = file_typer(res[3])
        if file_type == "text":
            text_ += self.text_statistics(file_['id'])
        if file_type == "text" and res[3] is not None and res[3][-4:].lower() == ".pdf":
            text_ += self.image_statistics(file_['id'])
        if file_type == "image":
            text_ += self.image_statistics(file_['id'])
        if file_type == "audio":
            text_ += self.audio_statistics(file_['id'])
        if file_type == "video":
            text_ += self.video_statistics(file_['id'])
        self.ui.textEdit.setText(text_)

    def get_case_assignment(self, id_:int):
        """ Get case or cases associated with this file.
        Show text positions if a text file.
        Args: id_ : Integer """

        text_ = "\n" + _("CASE:") + "\n"
        cur = self.app.conn.cursor()
        sql = "select cases.name, pos0, pos1 from case_text \
              join cases on cases.caseid=case_text.caseid \
              where case_text.fid=?"
        cur.execute(sql, [id_])
        result = cur.fetchall()
        for row in result:
            if row[1] == 0 and row[2] == 0:
                text_ += f"{row[0]}\n"
            else:
                text_ += f"{row[0]} [{row[1]} - {row[2]}]\n"
        if not result:
            text_ += _("No case assignment") + "\n"
        text_ += "\n"
        return text_

    def get_attributes(self, id_:int):
        """ Get attributes and return text representation.
        Args: id_ : Integer """

        text_ = _("ATTRIBUTES:") + "\n"
        cur = self.app.conn.cursor()
        sql = "select attribute.name, value from attribute join attribute_type on \
            attribute_type.name=attribute.name where attribute_type.caseOrFile='file' and \
            id=? order by attribute.name"
        cur.execute(sql, [id_])
        result = cur.fetchall()
        if not result:
            return ""
        for row in result:
            text_ += f"{row[0]}: {row[1]} | "
        text_ += "\n"
        return text_

    def video_statistics(self, id_:str):
        """ Get video statistics for image file
        Args: id_ : Integer """

        text_ = _("METADATA:") + "\n"
        cur = self.app.conn.cursor()
        cur.execute("select mediapath from source where id=?", [id_])
        mediapath = cur.fetchone()[0]
        abs_path = ""
        if 'video:' == mediapath[0:6]:
            abs_path = mediapath[6:]
        else:
            abs_path = self.app.project_path + mediapath
        msecs = None
        if vlc:
            try:
                instance = vlc.Instance()
            except NameError as name_err:
                logger.error(f"vlc.Instance: {name_err}")
                text_ += f"Duration cannot obtain. vlc.Instance: {name_err}\n"
                instance = None
            if instance:
                mediaplayer = instance.media_player_new()
                media = instance.media_new(abs_path)
                media.parse()
                mediaplayer.play()
                mediaplayer.pause()
                msecs = media.get_duration()
                text_ += _("Duration: ") + msecs_to_hours_mins_secs(msecs) + "\n"
                for meta_key in meta_keys:
                    meta = media.get_meta(meta_key)
                    if meta is not None:
                        text_ += f"{meta_key}:  {meta}\n"
        else:
            text_ += _("Duration: Cannot obtain. VLC not installed.")

        # Codes
        sql = "select code_name.name, code_av.cid, count(code_av.cid), round(avg(pos1 - pos0)), sum(pos1-pos0) "
        sql += " from code_av join code_name "
        sql += "on code_name.cid=code_av.cid where id=? "
        sql += "group by code_name.name, code_av.cid order by count(code_av.cid) desc"
        cur.execute(sql, [id_])
        res = cur.fetchall()
        text_ += "\n\n" + _("CODE COUNTS:") + "\n"
        for r in res:
            text_ += f"{r[0]}  " + _("Count: ") + f"{r[2]}  "
            if msecs:
                text_ += _("Percent: ") + f"{round(r[4] / msecs * 100, 2)}%  "
            text_ += _("Average segment: ") + f"{int(r[3]):,d}" + _(" msecs") + "\n"

        # Transcript
        cur.execute("select av_text_id from source where id=?", [id_])
        av_text_id = cur.fetchone()[0]
        if av_text_id is not None:
            cur.execute("select name, id from source where id=?", [av_text_id])
            trans_res = cur.fetchone()
            text_ += "\n" + _("TRANSCRIPT:") + f"\n━━━━━━━━━━\n{trans_res[0]}\n"
            text_ += self.text_statistics(trans_res[1])
            text_ += _("END OF TRANSCRIPT")

        return text_

    def audio_statistics(self, id_:int):
        """ Get audio statistics for audio file
        Args: id_: int """

        text_ = _("METADATA:") + "\n"
        cur = self.app.conn.cursor()
        cur.execute("select mediapath from source where id=?", [id_])
        mediapath = cur.fetchone()[0]
        abs_path = ""
        if 'audio:' == mediapath[0:6]:
            abs_path = mediapath[6:]
        else:
            abs_path = self.app.project_path + mediapath
        msecs = None
        if vlc:
            try:
                instance = vlc.Instance()
            except NameError as name_err:
                logger.error(f"vlc.Instance: {name_err}")
                text_ += f"Duration cannot obtain. vlc.Instance: {name_err}\n"
                instance = None
            if instance:
                mediaplayer = instance.media_player_new()
                media = instance.media_new(abs_path)
                media.parse()
                msecs = media.get_duration()
                text_ += _("Duration: ") + msecs_to_hours_mins_secs(msecs) + "\n"
                for meta_key in meta_keys:
                    meta = media.get_meta(meta_key)
                    if meta is not None:
                        text_ += f"{meta_key}:  {meta}\n"
        else:
            text_ = _("Duration: Cannot obtain. VLC not installed.")

        # Codes
        sql = "select code_name.name, code_av.cid, count(code_av.cid), round(avg(pos1 - pos0)), sum(pos1 - pos0) "
        sql += " from code_av join code_name "
        sql += "on code_name.cid=code_av.cid where id=? "
        sql += "group by code_name.name, code_av.cid order by count(code_av.cid) desc"
        cur.execute(sql, [id_])
        res = cur.fetchall()
        text_ += "\n\n" + _("CODE COUNTS:") + "\n"
        for r in res:
            text_ += f"{r[0]}  " + _("Count: ") + f"{r[2]}  "
            if msecs:
                text_ += _("Percent: ") + f"{round(r[4] / msecs * 100, 2)}%  "
            text_ += _("Average segment: ") + f"{int(r[3]):,d}" + _(" msecs") + "\n"
        # Transcript
        cur.execute("select av_text_id from source where id=?", [id_])
        av_text_id = cur.fetchone()[0]
        if av_text_id is not None:
            cur.execute("select name, id from source where id=?", [av_text_id])
            trans_res = cur.fetchone()
            text_ += "\n" + _("TRANSCRIPT:") + f"\n━━━━━━━━━━\n{trans_res[0]}\n"
            text_ += self.text_statistics(trans_res[1])
            text_ += _("END OF TRANSCRIPT") + "\n"

        return text_

    def image_statistics(self, id_:int):
        """ Get image statistics for image file, or from image of pdf page.
        param: id: Integer """

        text_ = "\n" + _("METADATA:") + "\n"
        cur = self.app.conn.cursor()
        cur.execute("select mediapath from source where id=?", [id_])
        mediapath = cur.fetchone()[0]
        abs_path = ""
        if 'images:' == mediapath[0:7]:
            abs_path = mediapath[7:]
        else:
            abs_path = self.app.project_path + mediapath
        # Pdf image codings
        pdf_path = ""
        if mediapath[:6] == "/docs/":
            pdf_path = f"{self.app.project_path}/documents/{mediapath[6:]}"
        if mediapath[:5] == "docs:":
            pdf_path = mediapath[5:]
        w, h = 1, 1
        if mediapath[-4:].lower() == ".pdf":
            text_ = "\n\n" + _("PDF IMAGE DETAILS") + ":" + text_
            # In-memory dimensions with the document always closed: the previous code
            # never closed the handle (blocked PDF deletion on Windows while the
            # report was open) and wrote a residual tmp_pdf_page.png just to read its
            # size back with PIL. PIL and EXIF are skipped for pdfs below (the temp
            # png never had metadata anyway); w and h feed the code counts.
            try:
                pymu_pdf = pymupdf.open(pdf_path)
                try:
                    text_ += _("Pages") + f": {len(pymu_pdf)}\n"
                    if len(pymu_pdf) > 0:
                        pix = pymu_pdf[0].get_pixmap()  # Use first page and assume the remainder are the same size
                        w, h = pix.width, pix.height
                        text_ += _("Width: ") + f"{w:,d}" + "  " + _("Height: ") + \
                            f"{h:,d}  " + _("Area: ") + f"{w * h:,d}" + _(" pixels") + "\n"
                finally:
                    pymu_pdf.close()
            except Exception as err:
                logger.warning(f"Pdf metadata: {pdf_path} {err}")

        # Image size and metadata
        if mediapath[-4:].lower() != ".pdf":
            try:
                image = Image.open(abs_path)
                w, h = image.size
                text_ += _("Width: ") + f"{w:,d}" + "  " + _("Height: ") + f"{h:,d}  " + _("Area: ") + f"{w * h:,d}" + \
                        _(" pixels") + "\n"
                image_type = abs_path[-3:].lower()
                # From: www.thepythoncode.com/article/extracting-image-metadata-in-python
                if image_type in ("jpg", "peg"):
                    exifdata = image.getexif()
                    # iterating over the EXIF data fields
                    for tag_id in exifdata:
                        # get the tag name, instead of human unreadable tag id
                        tag = TAGS.get(tag_id, tag_id)
                        data = exifdata.get(tag_id)
                        # Decode bytes
                        if isinstance(data, bytes):
                            try:
                                data = data.decode()
                                text_ += f"{tag:25}: {data}\n"
                            except UnicodeDecodeError as e_:
                                logger.debug(e_)
                # From: www.vice.com/en/article/aekn58/hack-this-extra-image-metadata-using-python
                if image_type == "png":
                    for tag, value in image.info.items():
                        key = TAGS.get(tag, tag)
                        text_ += f"{key} {value}\n"
            except (FileNotFoundError, PIL.UnidentifiedImageError) as err:
                logger.warning(str(err))
                text_ += _("Cannot locate media. ") + abs_path + "\n"
            except Image.DecompressionBombError:
                w = 1
                h = 1
                Message(self.app, _("Image too large"), _("Cannot open image with PIL module to ge t size and details.\n(DecompressionBombError)")).exec()

        # Codes
        sql = "select code_name.name, code_image.cid, count(code_image.cid), round(avg(width)), round(avg(height)), "
        sql += "sum(width*height) "
        sql += " from code_image join code_name "
        sql += "on code_name.cid=code_image.cid where id=? "
        sql += "group by code_name.name, code_image.cid order by count(code_image.cid) desc"
        cur.execute(sql, [id_])
        res = cur.fetchall()
        if len(res) == 0:
            text_ += "\n" + _("CODE COUNT:") + " 0"
            return text_
        text_ += "\n" + _("CODE COUNTS:") + "\n"
        # Calculate statistics
        for r in res:
            area = int(r[3] * r[4])
            text_ += r[0] + "  " + _("Count: ") + f"{r[2]}  "
            if w * h > 1:  # Image size is known
                text_ += _("Percent: ") + f"{round(r[5] / (w * h) * 100, 2)}%  "
            text_ += _("Average area: ") + f"{area:,d}" + _(" pixels") + "\n"
        return text_

    def text_statistics(self, id_:int):
        """ Get details of text file statistics
        Args: id Integer
        """

        text_ = _("STATISTICS:") + "\n"
        cur = self.app.conn.cursor()
        cur.execute("select fulltext from source where id=?", [id_])
        fulltext = cur.fetchone()[0]
        if fulltext is None:
            fulltext = ""
        text_ += _("Characters: ") + f"{len(fulltext):,d}\n"

        # Get stopwords from user created list or default to stopwords
        stopwords = []
        stopwords_file_path = Path('~').expanduser() / ".qualcoder" / "stopwords.txt"
        user_created_stopwords = []
        try:
            # Can get UnicodeDecode Error on Windows so using error handler
            with open(stopwords_file_path, "r", encoding="utf-8-sig", errors="backslashreplace") as stopwords_file:
                while 1:
                    stopword = stopwords_file.readline()
                    if stopword[0:6] == "\ufeff":  # Associated with notepad files
                        stopword = stopword[6:]
                    if not stopword:
                        break
                    user_created_stopwords.append(stopword.strip())  # Remove line ending
            stopwords = user_created_stopwords
        except FileNotFoundError:
            pass
        if not user_created_stopwords:
            stopwords = []
            language = self.ui.comboBox_stopwords.currentText()
            if language.endswith("de"):
                stopwords = de.splitlines()
            if language.endswith("en"):
                stopwords = en.splitlines()
            if language.endswith("es"):
                stopwords = es.splitlines()
            if language.endswith("fr"):
                stopwords = fr.splitlines()
            if language.endswith("pt"):
                stopwords = pt.splitlines()

        # Remove punctuation. Convert to lower case
        chars = ""
        for c in range(0, len(fulltext)):
            if fulltext[c].isalpha() or fulltext[c] == "'":
                chars += fulltext[c]
            else:
                chars += " "
        chars = chars.lower()
        word_list_with_stopwords = chars.split()
        word_list = []
        for word in word_list_with_stopwords:
            if word not in stopwords:
                word_list.append(word)

        msg = _("Word calculations: Words use alphabet characters and include the apostrophe. All other characters are word separators")
        text_ += f"\n{msg}\n"
        text_ += "\n" + _("Words: ") + f"{len(word_list):,d}\n"
        # Word frequency
        d = {}
        for word in word_list:
            d[word] = d.get(word, 0) + 1  # get(key, value if not present)
        # https://codeburst.io/python-basics-11-word-count-filter-out-punctuation-dictionary-manipulation-and-sorting-lists-3f6c55420855
        word_freq = []
        for key, value in d.items():
            word_freq.append((value, key))
        word_freq.sort(reverse=True)
        text_ += _("Unique words: ") + f"{len(word_freq)}\n"
        # Top 100 or maximum of less than 100
        max_count = len(word_freq)
        if max_count > 100:
            max_count = 100
        text_ += _("Top 100 words") + ". "
        if self.ui.comboBox_stopwords.currentText() != "  " and not user_created_stopwords:
            text_ += _("Applying stopwords: ") + self.ui.comboBox_stopwords.currentText()
        if user_created_stopwords:
            text_ += _("Applying stopwords from: .qualcoder/stopwords.txt")
        text_ += "\n"
        for i in range(0, max_count):
            text_ += f"{word_freq[i][1]}   {word_freq[i][0]} | "
        # Codes
        sql = "select code_name.name, code_text.cid, count(code_text.cid), sum(length(code_text.seltext)), "
        sql += "round(avg(length(code_text.seltext))) from code_text join code_name "
        sql += "on code_name.cid=code_text.cid where fid=? "
        sql += "group by code_name.name, code_text.cid order by count(code_text.cid) desc"
        cur.execute(sql, [id_])
        res = cur.fetchall()
        if len(res) == 0:
            text_ += "\n\n" + _("CODE COUNT:") + " 0"
            return text_
        text_ += "\n\n" + _("CODE COUNTS:") + "\n"
        # Calculate code statistics
        for r in res:
            text_ += r[0] + "  " + _("Count: ") + f"{r[2]}  " + _("Total characters: ") + f"{r[3]:,d}"
            text_ += "  " + _("Percent: ") + f"{round((r[3] / len(fulltext)) * 100, 2)}%"
            text_ += "  " + _("Average characters: ") + f"{int(r[4])}\n"
        return text_

    def search_results_next(self):
        """ Search textedit for text """

        search_text = self.ui.lineEdit_search_results.text()
        if search_text == "":
            return
        if self.ui.textEdit.toPlainText() == "":
            return
        if self.ui.textEdit.textCursor().position() >= doc_end_position(self.ui.textEdit):
            cursor = self.ui.textEdit.textCursor()
            cursor.setPosition(0, QtGui.QTextCursor.MoveMode.MoveAnchor)
            self.ui.textEdit.setTextCursor(cursor)
        te_text = self.ui.textEdit.toPlainText()
        pattern = None
        flags = 0
        if not self.ui.checkBox_search_case.isChecked():
            flags |= re.IGNORECASE
        try:
            pattern = re.compile(search_text, flags)
        except re.error as e_:
            logger.warning('re error Bad escape ' + str(e_))
        if pattern is None:
            return
        text_positions = TextPositionMap(te_text)
        for match in pattern.finditer(te_text):
            match_start = text_positions.to_qt(match.start())
            if match_start > self.ui.textEdit.textCursor().position():
                cursor = self.ui.textEdit.textCursor()
                cursor.setPosition(match_start, QtGui.QTextCursor.MoveMode.MoveAnchor)
                cursor.setPosition(text_positions.to_qt(match.start() + len(search_text)),
                                   QtGui.QTextCursor.MoveMode.KeepAnchor)
                self.ui.textEdit.setTextCursor(cursor)
                break
