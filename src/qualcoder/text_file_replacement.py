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

import datetime
import sqlite3

from pathlib import Path
from pdfminer.layout import LTTextLine
from PyQt6 import QtCore
from PyQt6.QtWidgets import QProgressDialog
from shutil import copyfile
from striprtf.striprtf import rtf_to_text
from typing import Any, Iterable
import unicodedata
import zipfile

from .docx import opendocx, getdocumenttext
from .helpers import extract_epub_fulltext, Message
from .html_parser import *
from .latex_import import LatexImportError, tex_file_to_plain_text
from .pdf_utils import extract_pdf_fulltext
from .pseudonyms import get_pseudonym_replacer
from .select_linked_coded import delete_segment_links
from .text_decoding import decode_text_with_best_encoding as decode_text_with_best_encoding_helper


logger = logging.getLogger(__name__)


class ReplaceTextFile:
    """ Replace an older text file with a new text file.
     Attempt to adjust case, annotation and code segment positions. """

    def __init__(self, app, old_file:dict[str,Any], new_file_path:str):
        """ Update codings, annotations in new file
        Args:
            app: App object
            old_file: Dictionary of {name, id, fulltext}
            new_file_path: String filepath """

        self.app = app
        self.old_file = old_file
        self.new_file_path = new_file_path
        self.annotations = []  # Existing annotation segments
        self.codings = []  # Existing coded text segments
        self.case_assign = []  # List of Dict id, caseid, pos0, pos1
        self.new_file = {}  # name,  id: old_fileid, fulltext, mediapath, memo, owner, date
        self.case_id_full_file = None  # None or the caseid
        self.matching_filename = False
        self.pdf_page_text = ""  # Used when loading pdf text

        # PDF sources are not replaceable: the stored fulltext must match the page
        # extraction (same no-editing policy as code_text and Manage Files).
        cur_ = self.app.conn.cursor()
        cur_.execute("select mediapath from source where id=?", [self.old_file['id']])
        res_mp = cur_.fetchone()
        if res_mp is not None and res_mp[0] is not None and res_mp[0].lower().endswith(".pdf"):
            Message(self.app, _("PDF file"),
                    _("PDF files cannot be replaced: their stored text must match the "
                      "text extracted from the pages. Use Manage Files > "
                      "'Extract pdf text to new file' to work with an editable copy."),
                    "warning").exec()
            return
        self.pseudonym_replacer = get_pseudonym_replacer(self.app)
        if self.pseudonym_replacer is None:
            return
        # Check for matching file name
        name_split = self.new_file_path.split("/")
        new_filename = name_split[-1]
        if self.old_file['name'] == new_filename:
            self.matching_filename = True
        filenames = self.app.get_filenames()
        for f in filenames:
            if f['name'] == new_filename and not self.matching_filename:
                msg = _(" New file name matches another existing file name")
                Message(self.app, _("Warning"), msg, "warning").exec()
                return
        self.get_codings_annotations_case()
        read_success = self.load_file_text()
        if not read_success:
            logger.warning("Text file replacement - failed")
            Message(self.app, _("Text file replacement"), _("Failed")).exec()
            return
        if read_success:
            errs = self.update_annotation_positions()
            errs += self.update_code_positions()
            errs += self.update_case_positions()
            self._emit_project_table_changes(['source', 'code_text', 'annotation', 'case_text', 'coded_links'])
            msg = _("Reload the other tabs.\nCheck accuracy of codings and annotations.\n")
            msg += _("Function works by identifying the first matching text segment for each coding and annotation.")
            msg += f"\n{errs}"
            Message(self.app, _("File replaced"), msg).exec()

    def _emit_project_table_changes(self, tables):
        """Notify other open dialogs about changed project tables."""

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def update_case_positions(self):
        """ Update case if all file is assigned to case or portions assigned to case. """

        if len(self.case_assign) == 0:
            return ""
        # Entire file assigned to case
        if self.case_id_full_file is not None:
            cur = self.app.conn.cursor()
            cur.execute("update case_text set pos1=? where caseid=?", [len(self.new_file['fulltext']) - 1,
                                                                       self.case_id_full_file])
            self.app.conn.commit()
            return ""
        # Find matching text segments and assign to case
        to_delete = []
        err_msg = ""
        cur = self.app.conn.cursor()
        for c in self.case_assign:
            count = self.new_file['fulltext'].count(c['seltext'])
            if count == 0:
                to_delete.append(c['id'])
            if count > 1:
                err_msg += _("\nFound ") + str(count) + _(" of ") + c['seltext']
            pos = self.new_file['fulltext'].find(c['seltext'])
            c_len = c['pos1'] - c['pos0']
            if pos > -1:
                cur.execute("update case_text set pos0=?, pos1=? where id=?", [pos, pos + c_len, c['id']])
                self.app.conn.commit()
        for id_ in to_delete:
            cur.execute("delete from case_text where id=?", [id_])
            self.app.conn.commit()
        if err_msg != "":
            return f"\n{err_msg}"
        return err_msg

    def update_code_positions(self):
        """ Find matching text and update pos0 and pos1.
         codings are order from lowest to highest pos0 """

        to_delete = []
        err_msg = ""
        cur = self.app.conn.cursor()
        for c in self.codings:
            count = self.new_file['fulltext'].count(c['seltext'])
            if count == 0:
                to_delete.append(c['ctid'])
            if count > 1:
                err_msg += _("\nFound ") + str(count) + _(" of ") + c['seltext']
            pos = self.new_file['fulltext'].find(c['seltext'].replace("\u2029","\n"))
            c_len = c['pos1'] - c['pos0']
            if pos > -1:
                try:
                    cur.execute("update code_text set pos0=?, pos1=? where ctid=?", [pos, pos + c_len, c['ctid']])
                    self.app.conn.commit()
                except sqlite3.IntegrityError as err:
                    msg = f" - pos0:{pos} pos1:{pos+c_len} ctid:{c['ctid']}\nseltext:\n{c['seltext']}"
                    print(err, msg)
        delete_segment_links(self.app, 'ctid', to_delete)
        for ctid in to_delete:
            cur.execute("delete from code_text where ctid=?", [ctid])
            self.app.conn.commit()
        if len(to_delete) > 0:
            err_msg += _("\nDeleted ") + str(len(to_delete)) + _(" unmatched codings")
        if err_msg != "":
            return err_msg
        return err_msg

    def update_annotation_positions(self):
        """ Find matching text and update pos0 and pos1.
        annotations are ordered from lowest to highest pos0"""

        to_delete = []
        err_msg = ""
        cur = self.app.conn.cursor()
        for an in self.annotations:
            count = self.new_file['fulltext'].count(an['seltext'])
            if count == 0:
                to_delete.append(an['anid'])
            if count > 1:
                err_msg += _("\nFound ") + str(count) + _(" of ") + an['seltext']
            pos = self.new_file['fulltext'].find(an['seltext'])
            a_len = an['pos1'] - an['pos0']
            if pos > -1:
                cur.execute("update annotation set pos0=?, pos1=? where anid=?", [pos, pos + a_len, an['anid']])
                self.app.conn.commit()
        for anid in to_delete:
            cur.execute("delete from annotation where anid=?", [anid])
            self.app.conn.commit()
        if len(to_delete) > 0:
            err_msg += _("\nDeleted ") + str(len(to_delete)) + _(" unmatched codings")
        if err_msg != "":
            return f"{err_msg}\n"
        return err_msg

    def get_codings_annotations_case(self):
        """ Get codings and annotations for old file. """

        cur = self.app.conn.cursor()
        # Get annotations
        cur.execute("select anid, pos0, pos1 from annotation where fid=? order by pos0",
                    [self.old_file['id'], ])
        a_result = cur.fetchall()
        self.annotations = []
        keys = 'anid', 'pos0', 'pos1'
        for row in a_result:
            self.annotations.append(dict(zip(keys, row)))
        for r in self.annotations:
            a_len = r['pos1'] - r['pos0']
            a_st = r['pos0'] + 1  # First str pos is 1 in sqlite
            cur.execute("select substr(fulltext,?,?) from source where id=?",
                        [a_st, a_len, self.old_file['id']])
            res = cur.fetchone()
            r['seltext'] = res[0]
        # Get coded segments
        cur.execute("select ctid, pos0, pos1, seltext from code_text where fid=? order by pos0",
                    [self.old_file['id'], ])
        c_result = cur.fetchall()
        self.codings = []
        keys = 'ctid', 'pos0', 'pos1', 'seltext'
        for row in c_result:
            self.codings.append(dict(zip(keys, row)))
        # Get case assignment(s)
        cur.execute("select id, caseid,pos0,pos1 from case_text where fid=?", [self.old_file['id']])
        case_result = cur.fetchall()
        self.case_assign = []
        keys = 'id', 'caseid', 'pos0', 'pos1'
        for r in case_result:
            self.case_assign.append(dict(zip(keys, r)))
        for r in self.case_assign:
            ca_len = r['pos1'] - r['pos0']
            ca_st = r['pos0'] + 1  # First str pos is 1 in sqlite
            cur.execute("select substr(fulltext,?,?) from source where id=?",
                        [ca_st, ca_len, self.old_file['id']])
            res1 = cur.fetchone()
            r['seltext'] = res1[0]
        self.case_id_full_file = None
        if len(self.case_assign) == 1 and self.case_assign[0]['pos0'] == 0 and \
                self.case_assign[0]['pos1'] == len(self.old_file['fulltext']):
            self.case_id_full_file =  self.case_assign[0]['caseid']


    def load_file_text(self):
        """ Import from file types of odt, docx, rtf, pdf, epub, txt, html, htm, md.
        Implement character detection for txt imports.
        Do not link the new text, load it instead.
        Delete old project folder file, insert new file int project folder.
        Update database entry and keep same id.

        import_file: filepath of file to be imported, String
        link_path:  filepath of file to be linked, String
        """

        text_ = ""
        suffix = Path(self.new_file_path).suffix.lower()
        # Import from odt
        if suffix == ".odt":
            text_ = self.convert_odt_to_text(self.new_file_path)
            text_ = text_.replace("\n", "\n\n")  # add line to paragraph spacing for visual format
            if text_ == "":
                Message(self.app, _("Cannot import"),
                        f"{self.new_file_path}\n" + _("Please check if the file is empty."),
                        "warning").exec()
                return False
        # Import from docx
        if suffix == ".docx":
            try:
                document = opendocx(self.new_file_path)
                list_ = getdocumenttext(document)
                text_ = "\n\n".join(list_)  # add line to paragraph spacing for visual format
            except zipfile.BadZipFile as err:
                logger.warning(f"DOCX import error: {self.new_file_path} {err}")
                Message(self.app, _("Cannot import DOCX"),
                        _("unreadable DOCX not imported") + f":\n{Path(self.new_file_path).name}\n{err}",
                        "warning").exec()
                return False
            if text_ == "":
                Message(self.app, _("Cannot import"),
                        f"{self.new_file_path}\n" + _("Please check if the file is empty."),
                        "warning").exec()
                return False
        # Import from rtf
        if suffix == ".rtf":
            with open(self.new_file_path, "r", encoding="latin-1") as sourcefile:
                text_ = ""
                try:
                    rtf = sourcefile.read()
                    text_ = rtf_to_text(rtf)
                except Exception as err:
                    msg = "Importing rtf. Expecting characters encoded as latin-1. Import failed."
                    logger.debug(f"rtf_to_text error Not Latin-1: {err}")
                    Message(self.app, "rtf to text error", msg).exec()
                    return False
                if text_ == "":
                    Message(self.app, _("Cannot import"),
                            f"{self.new_file_path}\n" + _("Please check if the file is empty."),
                            "warning").exec()
                    return False
        # Import from epub
        if suffix.lower() == ".epub":
            # Extraction shared with the reference attachment import.
            text_ = extract_epub_fulltext(self.new_file_path)
            if text_ == "":
                Message(self.app, _("Cannot import"),
                        f"{self.new_file_path}\n" + _("Please check if the file is empty."),
                        "warning").exec()
                return False
        # Import from html
        if suffix in (".html", ".htm"):
            import_errors = 0
            with open(self.new_file_path, "r", encoding="utf-8", errors="surrogateescape") as sourcefile:
                html_text = ""
                while 1:
                    line = sourcefile.readline()
                    if not line:
                        break
                    html_text += line
                text_ = html_to_text(html_text)
                if import_errors > 0:
                    Message(self.app, _("Warning"), str(import_errors) + _(" lines not imported"),
                            "warning").exec()
            if text_ == "":
                Message(self.app, _("Cannot import"),
                        f"{self.new_file_path}\n" + _("Please check if the file is empty."),
                        "warning").exec()
                return False
        # Import PDF
        if suffix == '.pdf':
            # Extraction with the SAME extractor as the viewer (code_pdf.extract_pdf_fulltext),
            # otherwise coding positions do not map onto the PDF pages.
            progress_ = QProgressDialog()
            def pdf_progress(current_page, total_pages):
                if progress_ is not None:
                    progress_.setLabelText(f"{Path(self.new_file_path).name} p:{current_page}/{total_pages}")
                QtCore.QCoreApplication.processEvents()
            try:
                # Paragraph layout; the viewer also verifies the classic line
                # layout, so older imports keep working.
                text_ = extract_pdf_fulltext(self.new_file_path, pdf_progress, join_lines=True)
            except ValueError as err:
                Message(self.app, _("Cannot import PDF"),
                        f"{Path(self.new_file_path).name}\n{err}", "warning").exec()
                return False
            except Exception as err:
                # Damaged or unreadable PDF
                logger.warning(f"PDF import error: {self.new_file_path} {err}")
                Message(self.app, _("Cannot import PDF"),
                        _("Damaged or unreadable PDF") + f":\n{Path(self.new_file_path).name}\n{err}",
                        "warning").exec()
                return False
        # LaTex
        if suffix == ".tex":
            try:
                text_ = tex_file_to_plain_text(self.new_file_path)
            except LatexImportError as err:
                logger.warning(f"LaTeX import error: {Path(self.new_file_path).name} {err}")
                Message(self.app, _("Cannot import LaTeX file"),
                        _("Could not convert LaTeX to readable text") + f":\n{Path(self.new_file_path).name}",
                        "warning").exec()
                return False
        # Try importing as a plain text file, if in these formats:
        if text_ == "" and suffix in ('.txt', '.md', '.log', '.text', '.asc', '.rst', '.err', '.lst'):
            try:
                text_, detected_encoding = decode_text_with_best_encoding_helper(self.new_file_path)
                logger.debug(f"Importing plain text file: {self.new_file_path} decoded as {detected_encoding}")
                if text_ and text_[0] == "\ufeff":  # associated with notepad files
                    text_ = text_[1:]
            except Exception as err:
                logger.warning(str(err))
                Message(self.app, _("Warning"), _("Cannot import") + f"{self.new_file_path}\n{err}",
                        "warning").exec()
                return False
        # Import of text file did not work
        if text_ == "":
            Message(self.app, _("Cannot import"),
                    f"{self.new_file_path}\n" + _("Please check if the file is empty."),
                    "warning").exec()
            return False

        # Normalise line endings and strip BOM: Qt converts \r\n/\r to \n on
        # setPlainText, so mismatches make stored positions drift.
        if suffix != '.pdf':  # skip PDF
            text_ = text_.replace("\r\n", "\n").replace("\r", "\n")
            if text_ and text_[0] == "\ufeff":
                text_ = text_[1:]

        # Normalize text to NFC (Normalization Form C)
        # An accented letter can be é or as the letter plus an accent (e plus ´), and both look the same.
        text_ = unicodedata.normalize("NFC", text_)

        # Final checks: check for duplicated filename and update model, widget and database
        name_split = self.new_file_path.split("/")
        filename = name_split[-1]

        # Apply pseudonym text replacement
        if suffix != '.pdf':
            text_ = self.pseudonym_replacer.replace_names(text_)[0]

        cur = self.app.conn.cursor()
        # Remove old file from project folder
        cur.execute("select mediapath from source where id=?", [self.old_file['id']])
        res = cur.fetchone()
        if res[0] is None:  # Internal file
            old_filepath = f"{self.app.project_path}/documents/{self.old_file['name']}"
            try:
                Path(old_filepath).unlink()
            except FileNotFoundError as e:
                logger.warning(_("Deleting file error: ") + str(e))
        # Insert new file into project folder
        copyfile(self.new_file_path, f"{self.app.project_path}/documents/{filename}")
        # Update old file entry to new file
        mediapath = None
        self.new_file = {'name': filename, 'id': self.old_file['id'], 'fulltext': text_, 'mediapath': mediapath,
            'memo': self.old_file['memo'], 'owner': self.app.settings['codername'],
            'date': datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        cur.execute("update source set name=?,fulltext=?,mediapath=?,owner=?,date=? where id=?",
            (self.new_file['name'],  self.new_file['fulltext'], self.new_file['mediapath'],
             self.new_file['owner'], self.new_file['date'],
             self.old_file['id']))
        self.app.conn.commit()
        # Update vectorstore
        self.app.vectorstore_import_document(
            self.old_file['id'], self.new_file['name'], self.new_file['fulltext']
        )
        return True

    @staticmethod
    def decode_text_with_best_encoding(import_file:str):
        """ Decode text file bytes using robust encoding detection and fallbacks. """

        return decode_text_with_best_encoding_helper(import_file)

    def convert_odt_to_text(self, import_file:str):
        """ Convert odt to very rough equivalent with headings, list items and tables for
        html display in qTextEdits.
        Args:
            import_file: String """

        try:
            odt_file = zipfile.ZipFile(import_file)
        except zipfile.BadZipFile:
            logger.warning("Text file replacement - ODT IMPORT ERROR - Bad Zip File")
            Message(self.app, _("Cannot import"),
                   f"{import_file}\n" + _("ODT has a bad zip file format."),
                   "warning").exec()
            return ""
        data = str(odt_file.read('content.xml'))  # bytes class to string
        # https://stackoverflow.com/questions/18488734/python3-unescaping-non-ascii-characters
        data = str(bytes([ord(char) for char in data.encode("utf_8").decode("unicode_escape")]), "utf_8")
        data_start = data.find("</text:sequence-decls>")
        if data_start == -1:  # pandoc created odt
            data_start = data.find("<office:text>") - 22 + 14
        data_end = data.find("</office:text>")
        if data_start == -1 or data_end == -1:
            logger.warning("Text file replacement - ODT IMPORT ERROR")
            return ""
        data = data[data_start + 22: data_end]
        data = data.replace('</text:index-title-template>', '')
        data = data.replace('</text:index-entry-span>', '')
        data = data.replace('</text:table-of-content-entry-template>', '')
        data = data.replace('</text:index-title>', '')
        data = data.replace('</text:index-body>', '')
        data = data.replace('</text:table-of-contents>', '')
        data = data.replace('</text:table-of-content-source>', '')
        data = data.replace('<text:h', '\n<text:h')
        data = data.replace('</text:h>', '\n\n')
        data = data.replace('</text:list-item>', '\n')
        data = data.replace('</text:span>', '')
        data = data.replace('</text:p>', '\n')
        data = data.replace('</text:a>', ' ')
        data = data.replace('</text:list>', '')
        data = data.replace('</text:sequence>', '')
        data = data.replace('<text:list-item>', '')
        data = data.replace('<table:table table:name=', '\n=== TABLE ===\n<table:table table:name=')
        data = data.replace('</table:table>', '=== END TABLE ===\n')
        data = data.replace('</table:table-cell>', '\n')
        data = data.replace('</table:table-row>', '')
        data = data.replace('<draw:image', '\n=== IMG ===<draw:image')
        data = data.replace('</draw:frame>', '\n')
        text_ = ""
        tagged = False
        for i in range(0, len(data)):
            if data[i: i + 6] == "<text:" or data[i: i + 7] == "<table:" or data[i: i + 6] == "<draw:":
                tagged = True
            if not tagged:
                text_ += data[i]
            if data[i] == ">":
                tagged = False
        text_ = text_.replace("&apos;", "'")
        text_ = text_.replace("&quot;", '"')
        text_ = text_.replace("&gt;", '>')
        text_ = text_.replace("&lt;", '<')
        text_ = text_.replace("&amp;", '&')
        return text_
