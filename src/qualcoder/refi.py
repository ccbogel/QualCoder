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

from copy import copy
import datetime
import html
import logging
from operator import itemgetter
import os
from pathlib import Path
from PyQt6 import QtWidgets, QtCore
from random import randint
import re
import shutil
import sqlite3
import tempfile
from typing import Any
import uuid
import xml.etree.ElementTree as etree
import zipfile

from .color_selector import colors, color_matcher
# from .xsd import xsd_codebook, xsd_project  # Not used
from .GUI.ui_dialog_refi_export_endings import Ui_Dialog_refi_export_line_endings
from .helpers import Message, project_name_for_filenames, select_file_to_open, select_file_to_save
from .text_positions import (apply_legacy_position_changes, legacy_position_changes, legacy_position_changes_report,
                             report_journal_name, TextPositionMap, EMOJI_CHARACTER_GLOB, WIDE_CHARACTER_GLOB)

# If VLC not installed, it will not crash
vlc = None
try:
    import vlc
except Exception as e:
    print(e)

logger = logging.getLogger(__name__)

# Characters that XML 1.0 does not allow
INVALID_XML_CHARACTERS = re.compile("[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]")
RGB_COLOR = re.compile("#([A-Fa-f0-9]{6}|[A-Fa-f0-9]{3})")
DECIMAL_VALUE = re.compile(r"\s*[+-]?(\d+(\.\d*)?|\.\d+)\s*")
# A Link has no place for its memo, coder, date and strength, they go in a Note with this name and the strength
LINK_NOTE_NAME = "Link strength "
LINK_DIRECTIONS = {'forward': "OneWay", 'both': "Bidirectional", 'none': "Associative"}
# QualCoder 4.0 and earlier saved text positions as before database v21. 4.1 in development saved both ways
LAST_ORIGIN_BEFORE_V21 = (4, 0)
ORIGIN_OF_BOTH_WAYS = (4, 1)
LINE_CHARACTERS = str.maketrans('\n\t\r\u2029', '    ')  # As xml reads them in an attribute


def xml_escape(text) -> str:
    """ Escape text for xml element content. None gives an empty string.
    Characters that xml does not allow are removed. """

    if text is None:
        return ""
    return html.escape(INVALID_XML_CHARACTERS.sub("", str(text))).replace("\r", "&#13;")


def xml_attribute(text) -> str:
    """ Escape text for an xml attribute value, keeping line breaks and tabs. """

    return xml_escape(text).replace("\n", "&#10;").replace("\t", "&#9;")


class RefiImport:
    """ Import Rotterdam Exchange Format Initiative (refi) xml documents for codebook.xml
    and project.xml
    Validate using REFI-QDA Codebook.xsd or Project-mrt2019.xsd
    TODO load_audio_source - check it works: transcript synchpoints, transcript codings
    TODO load_video_source - check it works: transcript synchpoints, transcript codings
    Using: https://docs.python.org/3/library/xml.etree.elementtree.html
    """

    # Targets of the Case SelectionRef elements, filled by import_project
    case_selection_guids = frozenset()
    # Coded segment (ctid, imid or avid, id) of each selection and coding guid, for the Links
    coded_segments = None
    # Coded text as saved, by ctid, when the positions may be as saved before database v21
    saved_coded_text = None
    # True if the qdpx could not be read, nothing was imported
    project_not_readable = False

    def __init__(self, app, parent_textedit, import_type:str):

        self.app = app
        self.parent_textedit = parent_textedit
        self.import_type = import_type  # qdc codebook, qde project
        self.file_path = None
        self.folder_name = ""  # Temporary extract folder name
        self.sources_name = "/Sources"  # Sources folder can be named Sources or sources
        self.file_vars = []  # Values for each variable for each file Found within Cases Case tag
        self.annotations = []  # Text source annotation references
        self.links = []  # Links - using now for Nvivo to link Note with .txt or .docx to PlainTextSelection annotation
        self.tree = None
        self.codes = []
        self.users = []
        self.cases = []
        # Sources: name id fulltext mediapath memo owner date
        self.sources = []  # List of Dictionary of mediapath, guid, memo, owner, date, id, fulltext
        self.source_name_prefix = 0  # Used to add text prefix to source name. MaxQDA has multile same named text files.
        self.variables = []  # List of Variable guid, name, application (cases or files), last_insert_id, text or other
        self.xml = None  # The qdc qdpx xml
        self.base_path = ""
        self.software_name = ""
        self.xmlns_version = "1.0"
        # Progress dialog
        self.pd = None
        self.pd_value = 0
        if self.import_type == "qdc":
            self.file_path = select_file_to_open(self.app, _('Select REFI-QDA file'), "(*.qdc *.QDC)")
            if self.file_path == "":
                return
            self.import_codebook()
        else:
            self.file_path = select_file_to_open(self.app, _('Select REFI-QDA qdpx file'), "(*.qdpx *.QDPX)")
            if self.file_path == "":
                return
            self.import_project()

    def _emit_project_table_changes(self, tables):
        """Notify other open dialogs about changed project tables."""

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def _xml_root(self, xml_path:str):
        """ Parse an xml file and return its root element, or None if the file cannot be read.
        Exports from older versions may hold characters that xml does not allow, these are removed. """

        try:
            return etree.parse(xml_path).getroot()
        except (etree.ParseError, OSError) as err:
            logger.warning(f"{xml_path} {err}")
        try:
            with open(xml_path, encoding="utf-8-sig", errors="replace") as xml_file:
                xml = xml_file.read()
            return etree.fromstring(INVALID_XML_CHARACTERS.sub("", xml).encode("utf-8"))
        except (etree.ParseError, OSError) as err:
            msg = _("Cannot read the xml file: ") + f"{xml_path}\n{err}"
            logger.error(msg)
            self.parent_textedit.append(msg)
            Message(self.app, _('REFI-QDA import'), msg, "warning").exec()
        return None

    def import_codebook(self):
        """ Import REFI-QDA standard codebook into opened project.
        """

        # Get root element object
        root = self._xml_root(self.file_path)
        if root is None:
            return
        # Look for xmlns version. Have found 1.0, 0:4
        if self.import_type == "qdc":
            self.parent_textedit.append(_("Starting codebook import from: ") + self.file_path)
            for child in root:
                try:
                    c_tag = child.tag
                    temp = c_tag.split("{urn:QDA-XML:codebook:")[1]
                    self.xmlns_version = temp.split("}")[0]
                    logger.info(f"Codebook import: {child.tag}")
                    if 'Codes' in c_tag:
                        self.parent_textedit.append(f"{c_tag}")
                except Exception as e_:
                    print(e_)
                    self.parent_textedit.append(f"{e_}")
                    logger.error(f"{child.tag}")
                    logger.error(f"{e_}")
        # Look for the Codes tag, which contains each Code element
        for child in root:
            # print("CB:", child, "tag:", child.tag)  # 1 only , Codes
            if child.tag in (f"{{urn:QDA-XML:codebook:{self.xmlns_version}}}Codes",
                             f"{{urn:QDA-XML:project:{self.xmlns_version}}}Codes"):
                counter = 0
                code_elements = list(child)  # list of children of child element
                for el_ in code_elements:
                    # Recursive search through each Code element
                    counter += self.sub_codes(el_, None)  # <(pre-existing: pass each Code, not the <Codes> container)
                msg = str(counter) + _(" categories and codes imported from ") + self.file_path
                if counter > 0:
                    # Imported into an open project: one event for the whole codebook
                    self._emit_project_table_changes(['code_name', 'code_cat'])
                Message(self.app, _("Codebook imported"), msg).exec()
                self.parent_textedit.append(msg)
                return
        self.parent_textedit.append(_("Codebook not imported. "))
        Message(self.app, _("Codebook importation"), self.file_path + _(" NOT imported"), "warning").exec()

    def sub_codes(self, parent, cat_id:int|None, super_cid:int|None=None) -> int:
        """ Get subcode elements, if any.
        Determines whether the Code is a Category item or a Code item.

        Per the REFI-QDA standard, isCodable defaults to true; a node is treated as a
        CATEGORY only when it is explicitly isCodable="false". A codable node - even one
        that contains child Code elements - is a CODE, and its codable children are
        imported as sub-codes (code_name.supercid), reconstructing the nested-code
        hierarchy rather than flattening it into a category plus a mirror code.

        Linkage passed down the recursion:
          - cat_id    : parent category id (code_cat.catid) when the parent is a category
          - super_cid : parent code id (code_name.cid) when the parent is a code
        A code is linked to its parent code (super_cid) if present, otherwise to its
        parent category (cat_id); the two are mutually exclusive.

        Recursive, until no more child Codes found.
        Called from: import_project, import_codebook
        Note: urn difference between codebook.qdc and project.qdpx

        Args:
            parent element, cat_id, super_cid
        Return:
            counter of inserted codes and categories
        """

        counter = 0
        elements = list(parent)
        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        description = ""
        for el in elements:
            if el.tag in (f"{{urn:QDA-XML:codebook:{self.xmlns_version}}}Description",
                          f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description"):
                description = el.text

        # Child Code elements (potential sub-codes or sub-categories)
        child_code_elements = []
        for el in elements:
            if el.tag in (f"{{urn:QDA-XML:codebook:{self.xmlns_version}}}Code",
                          f"{{urn:QDA-XML:project:{self.xmlns_version}}}Code"):
                child_code_elements.append(el)

        # A node is a category only if explicitly non-codable. Everything else is a code.
        is_category = parent.get("isCodable") == "false"

        if is_category:
            last_insert_id = None
            name = parent.get("name")
            if name is not None:
                cur = self.app.conn.cursor()
                # Check for duplicate name and add suffix _n
                candidate, n = name, 1
                while cur.execute("select 1 from code_cat where name=? union select 1 from code_name where name=?",
                                  [candidate, candidate]).fetchone():
                    n += 1
                    candidate = f"{name}_{n}"
                if candidate != name:
                    self.parent_textedit.append(_("Duplicate category name, suffix added: ") + candidate)

                cur.execute("insert into code_cat (name, memo, owner, date, supercatid) values(?,?,'',?,?)",
                            [candidate, description, now_date, cat_id])
                self.app.conn.commit()
                cur.execute("select last_insert_rowid()")
                last_insert_id = cur.fetchone()[0]
                counter += 1
            # Children of a category attach to the category (cat_id), never to a code
            for el in child_code_elements:
                counter += self.sub_codes(el, last_insert_id, None)
            return counter

        # Otherwise this is a codable Code (a leaf, or a code with sub-codes)
        name = parent.get("name")
        color = parent.get("color")
        if color is None:
            color = colors[randint(0, 119)]
        else:
            # Convert other software hex color to a similar one listed in color_selector.py
            color = color_matcher(color)
        # A code nested under a parent code uses supercid; otherwise it sits in a category.
        if super_cid is not None:
            link_catid = None
            link_supercid = super_cid
        else:
            link_catid = cat_id
            link_supercid = None
        code_insert_id = None
        if name is not None:
            cur = self.app.conn.cursor()
            # Check for duplicate name and add suffix _n
            candidate, n = name, 1
            while cur.execute("select 1 from code_name where name=?", [candidate]).fetchone():
                n += 1
                candidate = f"{name}_{n}"
            if candidate != name:
                self.parent_textedit.append(_("Duplicate code name, suffix added: ") + candidate)
            cur.execute("insert into code_name (name,memo,owner,date,catid,color,supercid) values(?,?,'',?,?,?,?)",
                        [candidate, description, now_date, link_catid, color, link_supercid])
            self.app.conn.commit()
            cur.execute("select last_insert_rowid()")
            code_insert_id = cur.fetchone()[0]
            self.codes.append({'guid': parent.get('guid'), 'cid': code_insert_id})
            counter += 1
        # Child Codes of a codable code become its sub-codes (supercid)
        for el in child_code_elements:
            counter += self.sub_codes(el, None, code_insert_id)
        return counter

    def import_project(self):
        """ Import REFI-QDA standard project into a new project space.
        Unzip project folder and parse xml.
        Key project tags:
        {urn: QDA - XML: project:1.0}Users
        {urn: QDA - XML: project:1.0}CodeBook
        {urn: QDA - XML: project:1.0}Variables
        {urn: QDA - XML: project:1.0}Cases
        {urn: QDA - XML: project:1.0}Sources
        {urn: QDA - XML: project:1.0}Links
        {urn: QDA - XML: project:1.0}Sets  not implemented
        {urn: QDA - XML: project:1.0}Graphs  not implemented
        {urn: QDA - XML: project:1.0}Notes
        {urn: QDA - XML: project:1.0}Description

        Source files:
        Internal files are identified in the path attribute of the source element by the
        URL naming scheme internal:// /Sources folder
        plainTextPath="internal://8e7fddfe‐db36‐48dc‐b464‐80c3a4decd90.txt"
        richTextPath="internal://6f35c6f2‐bd8f‐4f08‐ad49‐6d62cb8442a5.docx" >

        path="internal://361bcdb8‐7d11‐4343‐a4cd‐4130693eff76.png"

        External files are identified in the path attribute of the source element by the URL
        They can be relative to the basePath of the project
        path="relative:///DF370983‐F009‐4D47‐8615‐711633FA9DE6.m4a"
        basePath='//PROJECT/Sources'

        Or they can be Absolute paths
        path="absolute:///hiome/username/Documents/DF370983‐F009‐4D47‐8615‐711633FA9DE6.m4a"
        """

        # Create temporary extract folder
        self.folder_name = self.file_path[:-4] + "_temporary"
        self.parent_textedit.append("<h2>REFI-QDA Project Import</h2>")
        self.parent_textedit.append(_("Reading from: ") + self.file_path)
        self.parent_textedit.append(_("Creating temporary directory: ") + self.folder_name)
        # Unzip qpdx folder
        try:
            with zipfile.ZipFile(self.file_path) as project_zip:
                project_zip.extractall(self.folder_name)
        except (zipfile.BadZipFile, OSError) as err:
            msg = _("Cannot read the file: ") + f"{self.file_path}\n{err}"
            logger.error(msg)
            self.parent_textedit.append(msg)
            Message(self.app, _('REFI-QDA import'), msg, "warning").exec()
            shutil.rmtree(self.folder_name, ignore_errors=True)
            self.project_not_readable = True
            return

        # Set up progress dialog
        # Source loading can be slow, so use this for the progress dialog
        # Sources folder name can be capital or lower case, check and get the correct one
        contents = os.listdir(self.folder_name)
        self.sources_name = "/Sources"
        for i in contents:
            if i == "sources":
                self.sources_name = "/sources"
        # Not all sources are in a sub-folder of the qpdx.
        try:
            num_sources = len(os.listdir(self.folder_name + self.sources_name))
        except FileNotFoundError:
            # Some sources may be relative - in another folder alongside the qpdx folder.
            num_sources = 1
        self.pd = QtWidgets.QProgressDialog(_("Project Import"), "", 0, num_sources, None)
        self.pd.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        self.pd_value = 0

        contents = os.listdir(self.folder_name)
        # Not all projects has a project.qde, it may have another name.qde
        projectqde = "project.qde"
        for c in contents:
            if Path(c).suffix == ".qde":
                projectqde = c
        # Parse xml for users, codebook, sources, journals, project description, variable names
        root = self._xml_root(os.path.join(self.folder_name, projectqde))  # get root element object
        if root is None:
            shutil.rmtree(self.folder_name, ignore_errors=True)
            self.pd.close()
            self.project_not_readable = True
            return
        with open(Path(self.folder_name) / projectqde, "r", encoding="utf8", errors="replace") as xml_file:
            self.xml = xml_file.read()
        '''result = self.xml_validation("project") # dont use
        self.parent_textedit.append(f"Project XML parsing successful: {result}")'''
        # Look for xmlns version. Have found 1.0, 0:4
        for child in root:
            try:
                c_tag = child.tag
                temp = c_tag.split("{urn:QDA-XML:project:")[1]
                self.xmlns_version = temp.split("}")[0]
                logger.info(f"Project import: {child.tag}")
            except Exception as e_:
                print(e_)
                logger.error(f"Project import: {child.tag}")
                logger.error(f"{e_}")

        # Must parse Project tag first to get software_name
        # This is used when importing - especially from ATLAS.ti
        self.parse_project_tag(root)
        self.coded_segments = {}
        origin = self._qualcoder_origin_version()
        if origin is not None and origin <= ORIGIN_OF_BOTH_WAYS:
            self.saved_coded_text = {}
        children = list(root)
        for c in children:
            # print(c.tag)
            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Users":
                count = self.parse_users(c)
                self.parent_textedit.append(_("Parse users. Loaded: ") + str(count))
            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}CodeBook":
                codes = list(c)[0]  # <Codes> tag is only element
                count = 0
                for code in codes:
                    # Recursive search through each Code in Codes
                    count += self.sub_codes(code, None)
                self.parent_textedit.append(_("Parse codes and categories. Loaded: ") + str(count))

            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Variables":
                count = self.parse_variables(c)
                self.parent_textedit.append(_("Parse variables. Loaded: ") + str(count))
            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description":
                self.parent_textedit.append(_("Parsing and loading project memo"))
                self.parse_project_description(c)
            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Links":
                self.parse_links(c)

        # Parse Notes to add plaintext to link for links between PlainTextSelection and Note .txt/.docx
        children = list(root)
        for c in children:
            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Notes":
                self.parse_notes_for_plaintextselection_link(c)

        # Parse Cases element for any file variable values (No case name and only one sourceref)
        # Fill list of dictionaries of these variable values
        self.parse_cases_for_file_variables(root)
        self.parent_textedit.append(_("Parsed cases for file variables. Loaded: ") + str(len(self.file_vars)))
        # A selection that a Case refers to is case text, not an annotation
        self.case_selection_guids = set()
        for el in root.iter(f"{{urn:QDA-XML:project:{self.xmlns_version}}}SelectionRef"):
            if el.get("targetGUID") is not None:
                self.case_selection_guids.add(el.get("targetGUID"))

        # Parse Sources element after the variables components parsed
        # Variables caseOrFile will be 'file' for ALL variables, to change later if needed
        children = list(root)  # root.getchildren()
        for c in children:
            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Sources":
                count = self.parse_sources(c)
                self.parent_textedit.append(_("Parsing sources. Loaded: ") + str(count))
                break
        self.link_or_create_transcripts()

        # Parse Notes after sources. Notes contain journals and also text annotations
        children = list(root)  # root.getchildren()
        for c in children:
            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Notes":
                # Parse for journals AND annotations. Multiple ways annotations ca nbe stored
                journal_count = self.parse_notes(c)
                self.parent_textedit.append(_("Parsing Notes. Journals loaded: ") + str(journal_count))
                break
        self._import_segment_links(root)

        # Fill attributes table for File variables drawn fom Cases.Case tags
        # After Sources are loaded
        self.fill_file_attribute_values()

        # Parse Cases element and update variables already assigned as 'file' if needed
        children = list(root)
        for c in children:
            # print(c.tag)
            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Cases":
                count = self.parse_cases(c)
                self.parent_textedit.append(_("Parsing cases. Loaded: ") + str(count))
        self.clean_up_case_codes_and_case_text()

        # Parse Sets element and update variables
        children = list(root)
        for c in children:
            # print(c.tag)
            if c.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Sets":
                self.parse_sets(c)
                self.parent_textedit.append(_("Parsing sets."))
        self._convert_positions_saved_before_v21()
        # Wrap up
        self.parent_textedit.append(self.file_path + _(" loaded."))
        # Remove temporary extract folder
        try:
            if self.folder_name != '':
                shutil.rmtree(self.folder_name)
        except OSError as err:
            logger.debug(f"{err} {self.folder_name}")
        # Update vectorstore
        self.app.vectorstore_update()
        
        self.pd.close()
        msg = _("REFI-QDA PROJECT IMPORT - NOT GUARANTEED TO IMPORT CORRECTLY\n")
        msg += _("Duplicate category or code names will have a suffix added during import.\n")
        msg += _("Set components may be imported as file attributes.\n")
        msg += _("Graphs not imported as QualCoder does not have this functionality.\n")
        msg += _("Boolean variables treated as character (text). Integer variables treated as floating point. \n")
        msg += _("All variables are stored as text. Cast as text or float for SQL operations.\n")
        msg += _("Relative paths to external files are untested.\n")
        msg += _("Select a coder name in Settings dropbox, otherwise coded text and media may appear uncoded.")
        Message(self.app, _('REFI-QDA Project import'), msg, "warning").exec()

    def _keep_coded_segment(self, selection, coding, kind:str, id_:int):
        """ Keep the coded segment made from a selection and its coding, for the Links between coded segments.
        Args:
            selection, coding : xml elements
            kind : String ctid, imid or avid
            id_ : Integer id of the coded segment """

        if self.coded_segments is None:
            return
        for guid in (selection.get("guid"), coding.get("guid")):
            if guid is not None:
                self.coded_segments.setdefault(guid, (kind, id_))

    def _import_segment_links(self, root):
        """ Links between two coded segments. The Note of the Link has its memo, coder, date and strength.
        Links to other elements are not loaded here, see parse_links. """

        ns = f"{{urn:QDA-XML:project:{self.xmlns_version}}}"
        notes = {note.get("guid"): note for note in root.iter(f"{ns}Note")}
        directions = {refi_name: name for name, refi_name in LINK_DIRECTIONS.items()}
        cur = self.app.conn.cursor()
        count = 0
        for link in root.iter(f"{ns}Link"):
            origin = self.coded_segments.get(link.get("originGUID"))
            target = self.coded_segments.get(link.get("targetGUID"))
            if origin is None or target is None or origin == target:
                continue
            memo = ""
            strength = 0
            owner = self.app.settings['codername']
            date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
            for note_ref in link.iter(f"{ns}NoteRef"):
                note = notes.get(note_ref.get("targetGUID"))
                if note is None:
                    continue
                for el in note:
                    if el.tag in (f"{ns}PlainTextContent", f"{ns}Description") and el.text and memo == "":
                        memo = el.text
                for u in self.users:
                    if u['guid'] == note.get("creatingUser"):
                        owner = u['name']
                if note.get("creationDateTime") is not None:
                    date = note.get("creationDateTime").replace('T', ' ').replace('Z', '')
                name = note.get("name") or ""
                if name.startswith(LINK_NOTE_NAME) and DECIMAL_VALUE.fullmatch(name[len(LINK_NOTE_NAME):]):
                    strength = min(1.0, max(-1.0, float(name[len(LINK_NOTE_NAME):])))
            cur.execute("insert or ignore into coded_links (fromtype, fromid, totype, toid, reltype, relstrength, "
                        "memo, date, owner, direction) values (?,?,?,?,?,?,?,?,?,?)",
                        [origin[0], origin[1], target[0], target[1], link.get("name") or "", strength, memo, date,
                         owner, directions.get(link.get("direction"), 'none')])
            count += cur.rowcount
        self.app.conn.commit()
        if count > 0:
            self.parent_textedit.append(_("Links between coded segments loaded: ") + str(count))

    def _qualcoder_origin_version(self):
        """ Version of the QualCoder that wrote the qdpx.
        Returns:
            Tuple of major and minor, (0, 0) if it wrote no version, None for other software """

        if not self.software_name.startswith("QualCoder"):
            return None
        version = re.search(r"(\d+)\.(\d+)", self.software_name)
        return (int(version.group(1)), int(version.group(2))) if version else (0, 0)

    def _convert_positions_saved_before_v21(self):
        """ A qdpx of a QualCoder earlier than database v21 has Qt positions and text positions mixed, in files
        with emojis or other characters that Qt counts twice. Convert them as when such a project is opened.
        The coded text, saved in the name of each selection, tells how its range was saved. """

        origin = self._qualcoder_origin_version()
        if self.saved_coded_text is None or origin is None:
            return
        cur = self.app.conn.cursor()
        self.app.conn.commit()
        try:
            cur.execute("select id, fulltext from source where fulltext glob ? or fulltext glob ?",
                        [WIDE_CHARACTER_GLOB, EMOJI_CHARACTER_GLOB])
            saved_as_qt = 0
            coded_text = []
            for fid, text in cur.fetchall():
                position_map = TextPositionMap(text)
                cur.execute("select ctid, pos0, pos1 from code_text where fid=?", [fid])
                for ctid, pos0, pos1 in cur.fetchall():
                    if ctid not in self.saved_coded_text:
                        continue
                    saved = self.saved_coded_text[ctid].translate(LINE_CHARACTERS)
                    if text[pos0:pos1].translate(LINE_CHARACTERS) == saved:
                        continue
                    as_qt = text[position_map.from_qt(pos0):position_map.from_qt(pos1)]
                    if as_qt.translate(LINE_CHARACTERS) == saved:
                        saved_as_qt += 1
                        coded_text.append((as_qt, ctid))
                    else:
                        coded_text.append((self.saved_coded_text[ctid], ctid))
            if origin > LAST_ORIGIN_BEFORE_V21 and saved_as_qt == 0:
                return
            cur.executemany("update code_text set seltext=? where ctid=?", coded_text)
            changes = legacy_position_changes(cur)
            apply_legacy_position_changes(cur, changes)
            rows_updated = sum(len(changes[kind]) for kind in ('code_text', 'seltext', 'annotation', 'case_text'))
            if rows_updated > 0 or changes['details']:
                now = datetime.datetime.now().astimezone()
                cur.execute("insert into journal (name, jentry, owner, date) values (?,?,?,?)",
                            [report_journal_name(cur, _("Text positions update"), now),
                             legacy_position_changes_report(changes), self.app.settings['codername'],
                             now.strftime("%Y-%m-%d %H:%M:%S")])
                self.parent_textedit.append(_("Text positions updated. See the journal for details."))
            self.app.conn.commit()
        except Exception:  # The import is complete, only these positions stay as they were saved
            self.app.conn.rollback()
            logger.exception("Text positions of the qdpx were not updated")
            self.parent_textedit.append(_("Text positions of files with emojis could not be updated. "
                                          "Please check the coded text of those files."))

    def parse_links(self, element):
        """ Parse Links element for each Link and add to list.
        Nvivo - Links PlainTextSelection to Note. Note contains the plaintext.txt annotation text.
        """

        for el in list(element):
            # print("LINK TAG", el.tag, "GUID", el.get("guid"), "origin", el.get("originGUID"), "target", el.get("targetGUID"))
            link = {"GUID": el.get("guid"), "originGUID": el.get("originGUID"), "targetGUID": el.get("targetGUID")}
            self.links.append(link)

    def parse_notes_for_plaintextselection_link(self, notes_element):
        """ Parse the Notes element to determine if the element is a originGUID
         Nvivo - Links PlainTextSelection to Note. Note contains the plaintext.txt annotation text.
         Add plain text to the link. """

        for el in list(notes_element):
            note_guid = el.get('guid')
            # Presumes these will be internal paths
            source_path = el.get("plainTextPath")
            if source_path is not None:
                try:
                    source_path = source_path.split('internal:/')[1]
                    source_path = self.folder_name + self.sources_name + source_path
                except IndexError:
                    print("IndexError notinternal: source path", source_path)
                    source_path = None
            if source_path:
                try:
                    with open(source_path, encoding='utf-8', errors='replace') as f:
                        fulltext = f.read()
                        for lnk in self.links:
                            # print(lnk['originGUID'], " link --- note", note_guid)
                            if note_guid == lnk['originGUID']:
                                lnk['text'] = fulltext
                except Exception as err:
                    print("Error Note text source", source_path, err)
                    logger.warning(str(err))
                    self.parent_textedit.append(_("Cannot read text source from Note: ") + f"{source_path}\n{err}")

    def parse_cases_for_file_variables(self, root):
        """ Parse Cases element for each Case. Look for any file variables (No case name and only one sourceref).
        Fill out file_vars list """

        self.file_vars = []
        children = list(root)
        for el in children:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Cases":
                # print(el.tag)
                for c in list(el):
                    self.parse_case_for_file_variables(c)

    def parse_case_for_file_variables(self, e_case):
        """ File variables and their values can be stored in the Case element
        Variables for files stored in Case have one SourceRef and no Case name.
        This approach is used by MAXQDA and Quirkos and ?

        <Case guid="d9001bcb-0803-4b06-b4d4-be0accd558a9">
        <VariableValue>
        <VariableRef targetGUID="3ba84074-e1af-4234-9773-1a71bb5c54de"/>
        <TextValue>0</TextValue>
        </VariableValue>
        <VariableValue>
        <VariableRef targetGUID="96868d37-d832-4d19-bf5e-9bd0792ab8e2"/>
        <TextValue>1</TextValue>
        </VariableValue>
        <SourceRef targetGUID="e92903a3-0fdb-473d-9ae2-58b8d1d68014"/>
        </Case>
        """

        if e_case.get("name") is not None:
            return
        ec = list(e_case)
        count = 0
        file_guid = None
        for el in ec:
            # A variable assigned to a source
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}SourceRef":
                # print("el source ref tag ", el.tag, el.get(("targetGUID")))
                count += 1
                file_guid = el.get("targetGUID")
        if file_guid is None or count != 1:
            return
        # Get variable details from tags
        ec = list(e_case)
        for el in ec:
            var_guid = None
            value = None
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableValue":
                for v_element in list(el):
                    value = None
                    if v_element.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableRef":
                        var_guid = v_element.get("targetGUID")
                    if v_element.tag in (
                            f"{{urn:QDA-XML:project:{self.xmlns_version}}}TextValue",
                            f"{{urn:QDA-XML:project:{self.xmlns_version}}}BooleanValue",
                            f"{{urn:QDA-XML:project:{self.xmlns_version}}}IntegerValue",
                            f"{{urn:QDA-XML:project:{self.xmlns_version}}}FloatValue",
                            f"{{urn:QDA-XML:project:{self.xmlns_version}}}DateValue",
                            f"{{urn:QDA-XML:project:{self.xmlns_version}}}DateTimeValue"):
                        value = v_element.text
                attr_val = {'file_guid': file_guid, 'var_guid': var_guid, 'value': value}
                # Get attribute name by linking guids
                for attr in self.variables:
                    if attr['guid'] == var_guid:
                        attr_val['name'] = attr['name']
                        break
                self.file_vars.append(attr_val)

    def fill_file_attribute_values(self):
        """ Fill file attributes from file_vars which were extracted from Cases.Case tag.
         Prepared with: parse_cases_for_file_variables. """

        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.app.conn.cursor()
        sql = "insert or ignore into attribute(name, attr_type, value,id,date,owner) values (?,?,?,?,?,?)"
        for s in self.sources:
            for v in self.file_vars:
                if v['file_guid'] in (s['guid'], s.get('pdf_guid')) and v.get('name') is not None:
                    value = "" if v['value'] is None else v['value']
                    cur.execute(sql, (v['name'], "file", value, s['id'], now_date, self.app.settings['codername']))
        self.app.conn.commit()

    def parse_variables(self, element):
        """ Parse the Variables element.
        Assign 'file' to the variable caseOrFile as a default position.
        NOTE: This is overwritten when it is later checked to be a case or file variable.
        In Cases Case element the SourceRef may refer to a file
        Example format:
        <Variable guid="51dc3bcd-5454-47ff-a4d6-ea699144410d" name="Cases:Age group" typeOfVariable="Text">
        <Description />
        </Variable>

        typeOfVariable: Text, Boolean, Integer, Float, Date, Datetime

        Args: element

        return: count of variables
        """

        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.app.conn.cursor()
        var_count = 0
        for el in list(element):  # element.getchildren():
            # print(el.tag, el.get("name"), el.get("guid"), el.get("typeOfVariable"))
            # <Variable name="Cases:something"> or ?
            name = el.get("name")
            valuetype = el.get("typeOfVariable")
            if valuetype in ("Text", "Boolean", "Date", "DateTime"):
                valuetype = "character"
            if valuetype in ("Integer", "Float"):
                valuetype = "numeric"
            # Default variable type to "file"
            variable = {"name": name, "caseOrFile": "file", "guid": el.get("guid"), "id": None, "memo": "",
                        "valuetype": valuetype}
            # Get the description text
            d_elements = list(el)
            for d in d_elements:
                # print("Memo ", d.tag)
                if d.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description" and d.text is not None:
                    variable["memo"] = d.text

            # Insert variable type into database
            # CaseOrFile is designated 'file'' - to be updated
            try:
                cur.execute(
                    "insert into attribute_type (name,date,owner,memo,caseOrFile, valuetype) values(?,?,?,?,?,?)",
                    (name, now_date, self.app.settings['codername'], variable["memo"], "file", valuetype))
                self.app.conn.commit()
                var_count += 1
                cur.execute("select last_insert_rowid()")
                variable['id'] = cur.fetchone()[0]
            except sqlite3.IntegrityError:
                Message(self.app, _("Variable import error"), _("Variable name already exists: ") + name,
                        "warning").exec()
            # Refer to the variables later
            # To update caseOrFile and to assign attributes
            self.variables.append(variable)
        return var_count

    def parse_cases(self, element):
        """ Parse the Cases element.
        Need to parse the element twice.
        First parse: enter Cases into database to generate caseids after insert.
        Enter empty values for Variables for each Case.
        Second parse: read variable values and update in attributes table.

        Quirkos - Case has no name attribute. Case is used to link variables to files

        Note: some Codes in CodeBook are Cases - they use the same guid

        Example xml format:
        <Case guid="4a463c0d-9263-494a-81d6-e9d5a229f227" name="Anna">
            <Description />
            <VariableValue>
                <VariableRef targetGUID="51dc3bcd-5454-47ff-a4d6-ea699144410d" />
                <TextValue>20-29</TextValue>
                </VariableValue>
            <VariableValue>
                <VariableRef targetGUID="d5ef65d5-bf84-425b-a1d6-ea69914df5ca" />
                <TextValue>Female</TextValue>
            </VariableValue>
        </Case>

        :param element - the Cases element:
        """

        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.app.conn.cursor()
        count = 0
        for el in list(element):
            # print("CASE TAG", el.tag, "CASE NAME", el.get("name"), "GUID", el.get("guid"))
            item = {"name": el.get("name"), "guid": el.get("guid"), "owner": self.app.settings['codername'], "memo": "",
                    "caseid": None}
            # Quirkos, MAXQDA: Cases have no name attribute
            if item['name'] is None:
                pass  # File variable, see parse_cases_for_file_variables
            else:
                # Get the description text
                d_elements = list(el)
                item['memo'] = ""
                for d in d_elements:
                    # print("Memo ", d.tag)
                    if d.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description" and d.text is not None:
                        # print("case memo")
                        item['memo'] = d.text

                # Enter Case into sqlite and keep a copy in  a list
                try:
                    cur.execute("insert into cases (name,memo,owner,date) values(?,?,?,?)",
                                (item['name'], item['memo'], item['owner'], now_date))
                    self.app.conn.commit()
                    cur.execute("select last_insert_rowid()")
                    item['caseid'] = cur.fetchone()[0]
                    self.cases.append(item)
                    count += 1
                except Exception as err:
                    self.parent_textedit.append(_('Error entering Case into database') + f'\n{err}')
                    logger.warning(f"item: {item}, {err}")

                # Use case_vars to update attribute-type from 'file' to 'case'
                case_vars = []
                # Look for VariableValue tag, extract and enter into attribute table
                for vv in d_elements:
                    guid = None
                    value = None
                    if vv.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableValue":
                        for v_element in list(vv):
                            value = None
                            if v_element.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableRef":
                                guid = v_element.get("targetGUID")
                                case_vars.append(guid)
                            if v_element.tag in (
                                    f"{{urn:QDA-XML:project:{self.xmlns_version}}}TextValue",
                                    f"{{urn:QDA-XML:project:{self.xmlns_version}}}BooleanValue",
                                    f"{{urn:QDA-XML:project:{self.xmlns_version}}}IntegerValue",
                                    f"{{urn:QDA-XML:project:{self.xmlns_version}}}FloatValue",
                                    f"{{urn:QDA-XML:project:{self.xmlns_version}}}DateValue",
                                    f"{{urn:QDA-XML:project:{self.xmlns_version}}}DateTimeValue"):
                                value = v_element.text
                        # print(item, guid, value)
                        # Get attribute name by linking guids
                        attr_name = ""
                        for attr in self.variables:
                            if attr['guid'] == guid:
                                attr_name = attr['name']
                        if attr_name == "" or item['caseid'] is None:
                            continue
                        if value is None:
                            value = ""
                        # Insert into the attribute table
                        sql = "insert or ignore into attribute (name, value, id, attr_type, date, owner) values (?,?,?,?,?,?)"
                        cur.execute(sql,
                                    (
                                        attr_name, value, item['caseid'], 'case', now_date,
                                        self.app.settings['codername']))
                        self.app.conn.commit()

                # Update attribute_type replace 'file' with 'case'
                case_vars = list(set(case_vars))
                sql = "update attribute_type set caseOrFile='case' where attribute_type.name=?"
                for case_var_guid in case_vars:
                    for attr in self.variables:
                        if attr['guid'] == case_var_guid:
                            cur.execute(sql, [attr['name']])
                # Link the whole files and the text segments of this case
                if item['caseid'] is not None:
                    for ref in d_elements:
                        if ref.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}SourceRef":
                            self._link_whole_file_to_case(item['caseid'], ref.get("targetGUID"), now_date)
                        if ref.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}SelectionRef":
                            self._link_selection_to_case(item['caseid'], ref.get("targetGUID"), now_date)
                self.app.conn.commit()
        return count

    def _link_selection_to_case(self, caseid:int, selection_guid:str|None, date:str):
        """ Insert a text segment link for a Case SelectionRef, without commit.
        The selection positions are stored when the sources are loaded.
        Called by: parse_cases
        """

        cur = self.app.conn.cursor()
        for s in self.sources:
            positions = s.get('case_selections', {}).get(selection_guid)
            if positions is None:
                continue
            cur.execute("select id from case_text where caseid=? and fid=? and pos0=? and pos1=?",
                        (caseid, s['id'], positions[0], positions[1]))
            if cur.fetchone() is None:
                cur.execute("insert into case_text (caseid,fid,pos0,pos1,owner,date,memo) values(?,?,?,?,?,?,?)",
                            (caseid, s['id'], positions[0], positions[1], self.app.settings['codername'], date, ""))
            return

    def _link_whole_file_to_case(self, caseid:int, source_guid:str|None, date:str):
        """ Insert a whole file link for a Case SourceRef, without commit.
        Text spans zero to the text length, files without text zero to zero.
        Called by: parse_cases
        """

        if source_guid is None:
            return
        cur = self.app.conn.cursor()
        for s in self.sources:
            # Older QualCoder exports use the guid of the internal file name as the SourceRef target
            if source_guid not in (s['guid'], s.get('pdf_guid'), s.get('path_guid')):
                continue
            cur.execute("select fulltext from source where id=?", [s['id']])
            res = cur.fetchone()
            if res is None:
                return
            text_length = 0 if res[0] is None else len(res[0])
            cur.execute("select id from case_text where caseid=? and fid=? and pos0=0 and pos1=?",
                        (caseid, s['id'], text_length))
            if cur.fetchone() is None:
                cur.execute("insert into case_text (caseid,fid,pos0,pos1,owner,date,memo) values(?,?,?,?,?,?,?)",
                            (caseid, s['id'], 0, text_length, self.app.settings['codername'], date, ""))
            return

    def clean_up_case_codes_and_case_text(self):
        """ Some Code guids match the Case guids. So remove these Codes.
        For text selection:
        Some Coding selections match the Case guid. So re-align to Case selections.
        """

        cur = self.app.conn.cursor()
        # Remove Code and code_text
        case_texts = []
        for case in self.cases:
            for code in self.codes:
                if case['guid'] == code['guid']:
                    cur.execute("delete from code_name where cid=?", (code['cid'],))
                    cur.execute("select ? as 'caseid', fid, pos0,pos1, owner, date, memo from code_text where cid=?",
                                (case['caseid'], code['cid']))
                    results = cur.fetchall()
                    for c in results:
                        case_texts.append(c)
                    cur.execute("delete from code_text where cid=?", (code['cid'],))
                    self.app.conn.commit()

        # Insert case text details into case_text
        for c in case_texts:
            sql = "insert into case_text (caseid,fid,pos0,pos1,owner, date, memo) values(?,?,?,?,?,?,?)"
            cur.execute(sql, c)
            self.app.conn.commit()

    def parse_sources(self, element):
        """ Parse the Sources element.
        This contains text and media sources as well as variables describing the source and coding information.
        Example format:
        <TextSource guid="a2b94468-80a5-412f-92d6-e900d97b55a6" name="Anna"
        richTextPath="internal://a2b94468-80a5-412f-92d6-e900d97b55a6.docx"
        plainTextPath="internal://a2b94468-80a5-412f-92d6-e900d97b55a6.txt"
        creatingUser="5c94bc9e-db8c-4f1d-9cd6-e900c7440860" creationDateTime="2019-06-04T05:25:16Z"
        modifyingUser="5c94bc9e-db8c-4f1d-9cd6-e900c7440860" modifiedDateTime="2019-06-04T05:25:16Z">

        If during import it detects that the external file is not found, it should
        check file location and if not found ask user for the new file location.
        This check occurs in qualcoder.py

        In MAXQDA qdpx folder - there has been one example of text sources wit hthe same name.
        To work around this: Add a suffix to the text source.

        param element: Sources element object

        return: count of sources
        """

        count = 0
        for el in list(element):
            # print(e.tag, e.get("name"))
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}TextSource":
                self.pd_value += 1
                self.pd.setValue(self.pd_value)
                self.load_text_source(el)
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}PictureSource":
                self.pd_value += 1
                self.pd.setValue(self.pd_value)
                self.load_picture_source(el)
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}AudioSource":
                self.pd_value += 1
                self.pd.setValue(self.pd_value)
                self.load_audio_source(el)
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VideoSource":
                self.pd_value += 1
                self.pd.setValue(self.pd_value)
                self.load_video_source(el)
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}PDFSource":
                self.pd_value += 1
                self.pd.setValue(self.pd_value)
                self.load_pdf_source(el)
            # One commit for the codings, annotations and variables of each source
            self.app.conn.commit()
            count += 1
        return count

    def name_creating_user_create_date_source_path_helper(self, element):
        """ Helper method to obtain name, guid, creating user, create date, path type from each source.
         The sources folder can be named: sources or Sources
         MAXQDA uses sources, NVIVO uses Sources.

         Args:
            element: xml element
        """

        name = element.get("name")
        # For audio, video in Atlas.ti, the Source name may be "". The associated transcript name is there.
        if name == "":
            try:
                for el in element:
                    print(el.tag, el.get("name"))
                    if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Transcript":
                        name = el.get("name")
                        # Get, and if needed, add suffix
                        suffix = Path(element.get("path")).suffix
                        if not name.endswith(suffix):
                            name = name + suffix
                        break
            except Exception as err:
                print(err)
                logger.error(err)

        creating_user_guid = element.get("creatingUser")
        if creating_user_guid is None:
            creating_user_guid = element.get("modifyingUser")
        creating_user = "default"
        for u in self.users:
            if u['guid'] == creating_user_guid:
                creating_user = u['name']
        create_date = element.get("creationDateTime")
        if create_date is None:
            create_date = element.get("modifiedDateTime")
        if create_date is None:
            # This occurs with the plain text representation of a PDF source.
            create_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%SZ")
        create_date = create_date.replace('T', ' ')
        create_date = create_date.replace('Z', '')
        # path_ starts with internal:// or relative:// (with<Project basePath or absolute
        path_ = element.get("path")
        # Sources folder name can be capital or lower case, check and get the correct one
        contents = os.listdir(self.folder_name)
        self.sources_name = "/Sources"
        for i in contents:
            if i == "sources":
                self.sources_name = "/sources"
        # Determine internal or external path
        source_path = ""
        rich_text_path = ""
        path_type = ""
        if path_ is None:
            plain_text_path = element.get("plainTextPath")
            if plain_text_path is not None and plain_text_path.find("internal://") == 0:
                source_path = self.folder_name + self.sources_name + plain_text_path.split('internal:/')[1]
            if plain_text_path is not None and plain_text_path.find("relative://") == 0:
                source_path = self.base_path + plain_text_path.split('relative://')[1]
            if plain_text_path is not None and plain_text_path.find("absolute://") == 0:
                source_path = plain_text_path.split('absolute://')[1]
            if element.get("richTextPath") is not None and element.get("richTextPath").find("internal://") == 0:
                rich_text_path = self.folder_name + self.sources_name + element.get("richTextPath").split('internal:/')[1]
            path_type = "internal"
        if path_ is not None and path_.find("internal://") == 0:
            path_ = element.get("path").split('internal:/')[1]
            source_path = self.folder_name + self.sources_name + path_
            if element.get("richTextPath") is not None and element.get("richTextPath").find("internal://") == 0:
                rich_text_path = self.folder_name + self.sources_name + element.get("richTextPath").split('internal:/')[1]
            path_type = "internal"
        if path_ is not None and path_.find("relative://") == 0:
            # print("RELATIVE PATH: ", path_)
            # print("BASE PATH: ", self.base_path)
            source_path = self.base_path + path_.split('relative://')[1]
            # print("SOURCE PATH: ", source_path)
            path_type = "relative"
        if path_ is not None and path_.find("absolute://") == 0:
            source_path = path_.split('absolute://')[1]
            path_type = "absolute"
        return name, creating_user, create_date, source_path, path_type, rich_text_path

    @staticmethod
    def _name_with_extension(name:str, path_:str) -> str:
        """ Add the extension of the path to the name, unless the name already ends with it. """

        extension = f".{path_.split('.')[-1]}"
        if name.lower().endswith(extension.lower()):
            return name
        return name + extension

    def unique_source_name(self, name):
        """ Add _2, _3 etc before file extension, if source name is already taken.
        Replace WindowsOS illegal filename characters.
        Illegal characters in Windows (Not Linux, macOS) filenames:
                backslash, forwardslash, pipe, quote, asterix, colon, question mark
        """        

        # Add extensions if source taken.
        stem, dot, ext = name.rpartition(".")
        if not dot:
            stem, ext = name, ""
        cur = self.app.conn.cursor()
        candidate, n = name, 1
        while cur.execute("select 1 from source where name=?", [candidate]).fetchone():
            n += 1
            candidate = f"{stem}_{n}{dot}{ext}"

        # Replace illegal characters " ? / * : |  for Windows
        name_Length = len(candidate)
        candidate = candidate.replace('"', '_QT_')
        candidate = candidate.replace('?', '_QM_')
        candidate = candidate.replace('/', '_SL_')
        candidate = candidate.replace('\\', '_BS_')
        candidate = candidate.replace('*', '_AS_')
        candidate = candidate.replace(':', '_CN_')
        candidate = candidate.replace('|', '_PP_')
        if len(candidate) != name_Length:
            self.parent_textedit.append(_("Replaced filename characters that are illegal on Windows: ") + candidate)
        return candidate

    def load_picture_source(self, element):
        """ Load this picture source.
         Load the description and codings into sqlite.
         Can manage internal and absolute source paths.
        Relative path sources are imported into the project folder

        Args:
            element: PictureSource element object
         """

        name, creating_user, create_date, source_path, path_type, rich_text_path = \
            self.name_creating_user_create_date_source_path_helper(element)
        name = self.unique_source_name(name)
        media_path = "/images/" + name  # Default
        if path_type == "internal":
            # Copy file into .qda images folder and rename into original name
            destination = Path(self.app.project_path) / "images" / name 
            media_path = "/images/" + name
            try:
                shutil.copyfile(source_path, destination)
            except (FileNotFoundError, PermissionError, shutil.SameFileError) as err:
                self.parent_textedit.append(
                    _('Cannot copy Image file from: ') + f"{source_path}\nto: {destination}\n{err}")
        if path_type == "absolute":
            media_path = "images:" + source_path
        if path_type == "relative":
            media_path = f"/images/{name}"
            # Copy file into .qda audio folder and rename into original name
            destination = Path(self.app.project_path) / "images" / name
            try:
                shutil.copyfile(source_path, destination)
            except (FileNotFoundError, PermissionError, shutil.SameFileError) as err:
                self.parent_textedit.append(
                    _('Cannot copy image file from: ') + f"{source_path}\nto: {destination}\n{err}")

        memo = ""
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description":
                memo = el.text
        cur = self.app.conn.cursor()
        cur.execute("insert into source(name,memo,owner,date, mediapath, fulltext) values(?,?,?,?,?,?)",
                    (name, memo, creating_user, create_date, media_path, None))
        self.app.conn.commit()
        cur.execute("select last_insert_rowid()")
        id_ = cur.fetchone()[0]
        source = {'name': name, 'id': id_, 'fulltext': "", 'mediapath': media_path, 'memo': memo,
                  'owner': creating_user, 'date': create_date, 'guid': element.get('guid'),
                  'path_guid': Path(str(element.get("path"))).stem}
        self.sources.append(source)
        # Parse PictureSelection and VariableValue elements to load codings and variables
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}PictureSelection":
                self.load_codings_for_picture(id_, el)
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableValue":
                self.parse_variable_value(el, id_, creating_user)

    def load_codings_for_picture(self, id_:int, element):
        """ Load coded rectangles for pictures
        Example format:
        <PictureSelection guid="04980e59-b290-4481-8cb6-e732824440a1"
        firstX="783" firstY="1238" secondX="1172" secondY="1788"
        name="some wording."
        creatingUser="70daf61c-b6f0-4b5e-8c2f-548fde3ad3d4" creationDateTime="2019-03-09T23:19:07Z">
        <Coding guid="7a7e80ca-ed8c-4006-86b3-731e36baca19" creatingUser="70daf61c-b6f0-4b5e-8c2f-548fde3ad3d4" >
        <CodeRef targetGUID="1b594544-2954-4b67-86ff-fb552f090ba8"/>
        </Coding></PictureSelection>
        """

        first_x = int(element.get("firstX"))
        first_y = int(element.get("firstY"))
        second_x = int(element.get("secondX"))
        second_y = int(element.get("secondY"))
        width = second_x - first_x
        height = second_y - first_y
        memo = element.get("name")
        if memo is None:
            memo = ""
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description" and el.text is not None:
                memo = el.text
        create_date = element.get("creationDateTime")
        if create_date is None:
            create_date = element.get("modifiedDateTime")
        if create_date is None:
            create_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%SZ")
        create_date = create_date.replace('T', ' ')
        create_date = create_date.replace('Z', '')
        creating_user_guid = element.get("creatingUser")
        if creating_user_guid is None:
            creating_user_guid = element.get("modifyingUser")
        creating_user = "default"
        for u in self.users:
            if u['guid'] == creating_user_guid:
                creating_user = u['name']
        cur = self.app.conn.cursor()
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Coding":
                # Get the code id from the CodeRef guid
                cid = None
                code_ref = list(el)[0]
                for c in self.codes:
                    if c['guid'] == code_ref.get("targetGUID"):
                        cid = c['cid']
                if cid is None:  # The code is not in the codebook
                    continue
                try:
                    cur.execute("insert into code_image (id,x1,y1,width,height,cid,memo,\
                        date, owner) values(?,?,?,?,?,?,?,?,?)", (id_, first_x, first_y,
                                                                  width, height, cid, memo, create_date, creating_user))
                    self._keep_coded_segment(element, el, 'imid', cur.lastrowid)
                except sqlite3.IntegrityError:
                    pass

    def load_audio_source(self, element):
        """ Load audio source into .
        Load the description and codings into sqlite.
        Can manage internal and absolute source paths.
        Relative path sources are imported into the project folder

        Args:
            element: AudioSource element object
        """

        name, creating_user, create_date, source_path, path_type, rich_text_path = \
            self.name_creating_user_create_date_source_path_helper(element)
        name = self.unique_source_name(name)
        media_path = "/audio/" + name  # Default
        if path_type == "internal":
            # Copy file into .qda audio folder and rename into original name
            destination = Path(self.app.project_path) / "audio" / name
            media_path = "/audio/" + name
            try:
                shutil.copyfile(source_path, destination)
            except Exception as err:
                self.parent_textedit.append(
                    _('Cannot copy Audio file from: ') + f"{source_path}\nto: {destination}\n{err}")
        if path_type == "absolute":
            media_path = "audio:" + source_path
        if path_type == "relative":
            media_path = f"/audio/{name}"
            # Copy file into .qda audio folder and rename into original name
            destination = Path(self.app.project_path) / "audio" / name
            try:
                shutil.copyfile(source_path, destination)
            except (FileNotFoundError, PermissionError, shutil.SameFileError) as err:
                self.parent_textedit.append(
                    _('Cannot copy Audio file from: ') + f"{source_path}\nto: {destination}\n{err}")
        memo = ""
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description":
                memo = el.text
        cur = self.app.conn.cursor()
        cur.execute("insert into source(name,memo,owner,date, mediapath, fulltext,av_text_id) values(?,?,?,?,?,?, null)",
                    (name, memo, creating_user, create_date, media_path, None))
        self.app.conn.commit()
        cur.execute("select last_insert_rowid()")
        id_ = cur.fetchone()[0]
        source = {'name': name, 'id': id_, 'fulltext': "", 'mediapath': media_path, 'memo': memo,
                  'owner': creating_user, 'date': create_date, 'guid': element.get('guid'),
                  'path_guid': Path(str(element.get("path"))).stem}
        self.sources.append(source)

        # Without a transcript, a text file is linked or an empty one is created, see link_or_create_transcripts
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Transcript":
                self.parse_transcript_with_codings_and_syncpoints(name, id_, el)
                break  # Get one transcript only
        # Parse AudioSelection and VariableValue elements to load codings and variables
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}AudioSelection":
                self.load_codings_for_audio_video(id_, el)
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableValue":
                self.parse_variable_value(el, id_, creating_user)

    def load_video_source(self, element):
        """ Load this video source into .
        Load the description and codings into sqlite.
        Can manage internal and absolute source paths.
        Relative path sources are imported into the project folder

        Args:
            element: VideoSource element object
        """

        name, creating_user, create_date, source_path, path_type, rich_text_path = \
            self.name_creating_user_create_date_source_path_helper(element)
        name = self.unique_source_name(name)
        media_path = f"/video/{name}"  # Default
        if path_type == "internal":
            # Copy file into .qda video folder and rename into original name
            destination = Path(self.app.project_path) / "video" / name
            media_path = f"/video/{name}"
            try:
                shutil.copyfile(source_path, destination)
            except (FileNotFoundError, PermissionError, shutil.SameFileError) as err:
                self.parent_textedit.append(
                    _('Cannot copy Video file from: ') + f"{source_path}\nto: {destination}\n{err}")
        if path_type == "absolute":
            media_path = f"video:{source_path}"
        if path_type == "relative":
            media_path = f"/video/{name}"
            # Copy file into .qda video folder and rename into original name
            destination = Path(self.app.project_path) /  "video" / name
            try:
                shutil.copyfile(source_path, destination)
            except (FileNotFoundError, PermissionError, shutil.SameFileError) as err:
                self.parent_textedit.append(
                    _('Cannot copy Video file from: ') + f"{source_path}\nto: {destination}\n{err}")

        memo = ""
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description":
                memo = el.text
        cur = self.app.conn.cursor()
        cur.execute("insert into source(name,memo,owner,date, mediapath, fulltext) values(?,?,?,?,?,?)",
                    (name, memo, creating_user, create_date, media_path, None))
        self.app.conn.commit()
        cur.execute("select last_insert_rowid()")
        av_id = cur.fetchone()[0]
        source = {'name': name, 'id': av_id, 'fulltext': "", 'mediapath': media_path, 'memo': memo,
                  'owner': creating_user, 'date': create_date, 'guid': element.get('guid'),
                  'path_guid': Path(str(element.get("path"))).stem}
        self.sources.append(source)

        # Without a transcript, a text file is linked or an empty one is created, see link_or_create_transcripts
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Transcript":
                self.parse_transcript_with_codings_and_syncpoints(name, av_id, el)

        # Parse VideoSelection and VariableValue elements to load codings and variables
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VideoSelection":
                self.load_codings_for_audio_video(av_id, el)
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableValue":
                self.parse_variable_value(el, av_id, creating_user)

    def link_or_create_transcripts(self):
        """ Each audio or video file that has no transcript yet needs a transcription text file.
        A text file with the transcription name of the media file is linked to it.
        Otherwise an empty transcription file is created.
        Called by: import_project, after all the sources are loaded
        """

        now_date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.app.conn.cursor()
        cur.execute("select id, name, owner from source where av_text_id is null and "
                    "(substr(mediapath,1,6) in ('/audio','audio:','/video','video:'))")
        for av_id, av_name, owner in cur.fetchall():
            cur.execute("select id from source where name in (?,?) and fulltext is not null and "
                        "(mediapath is null or substr(mediapath,1,6)='/docs/')",
                        [f"{av_name}.txt", f"{av_name}.transcribed"])
            res = cur.fetchone()
            if res is not None:
                transcript_id = res[0]
                # A transcription file has no mediapath
                cur.execute("update source set mediapath=null where id=?", [transcript_id])
            else:
                txt_name = self.unique_source_name(f"{av_name}.txt")
                cur.execute('insert into source(name,fulltext,mediapath,memo,owner,date) values(?,"",null,"",?,?)',
                            (txt_name, owner, now_date))
                transcript_id = cur.lastrowid
            cur.execute("update source set av_text_id=? where id=?", [transcript_id, av_id])
        self.app.conn.commit()

    def parse_transcript_with_codings_and_syncpoints(self, av_name:str, av_id:int, element):
        """ Load the transcript plain text file into source table.
        For now - this file MUST be internal to the project.
        Change transcript filename to match the audio/video name, unless .srt
        Add ".transcribed" suffix so QualCoder can interpret as a transcription for this a/v file.

        Transcription file is stored in documents folder or if an .srt then it is stored in audio or video folder.
        Load the transcript codings.
        Called by: load_audio_source, load_video_source
        Args:
            av_name : String
            av_id : source id in sqlite, Integer
            element : the Transcript element object
         """

        # Change transcript filename to match the audio/video name, unless .srt
        # Add ".transcribed" suffix so qualcoder can interpret as a transcription for this a/v file.
        creating_user_guid = element.get("creatingUser")
        if creating_user_guid is None:
            creating_user_guid = element.get("modifyingUser")
        creating_user = "default"
        for u in self.users:
            if u['guid'] == creating_user_guid:
                creating_user = u['name']
        create_date = element.get("creationDateTime")
        if create_date is None:
            create_date = element.get("modifiedDateTime")
        if create_date is None:
            create_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%SZ")
        create_date = create_date.replace('T', ' ')
        create_date = create_date.replace('Z', '')
        # guid = element.get("guid")  # Testing
        # print("guid", element.get("guid"))

        # Load the plain text transcript file into project.
        # Presumes the plain text file is internal
        # TODO rich text path import - UNSURE - IMPORT OR NOT?
        # rich_text_path = element.get("richTextPath")
        # print("rtpath", element.get("richTextPath"))
        plain_text_path = element.get("plainTextPath")
        if plain_text_path is not None and plain_text_path[0:11] == "internal://":
            plain_text_path = plain_text_path[11:]
        else:
            logger.debug(f"Cannot import plain text transcription file - not internal. {plain_text_path}")
            return

        # Copy plain text file into documents folder, or if .srt into audio or video folder.
        transcript_name = element.get("name")  # optional in the REFI-QDA XSD
        name = transcript_name if transcript_name else f"{av_name}.txt"
        # TODO use Path object
        destination = self.app.project_path + "/documents/" + name
        if name[-4:] == ".srt" and av_name[-3:] in ("mp4", "ogg", "mov"):
            destination = self.app.project_path + "/video/" + name
        elif name[-4:] == ".srt" and av_name[-3:] in ("mp3", "m4a", "wav"):
            destination = self.app.project_path + "/audio/" + name
        else:
            destination = self.app.project_path + "/documents/" + name
        # Sources folder name can be capital or lower case, check and get the correct one
        source_path = self.folder_name + self.sources_name
        if source_path[-1] != "/":
            source_path += "/"
        source_path += plain_text_path
        # print("Source path: ", source_path)
        # print("Destination: ", destination)
        try:
            shutil.copyfile(source_path, destination)
        except OSError as err:
            msg = _('Cannot copy transcript file from: ') + f"{source_path}\nto: {destination}\n{err}"
            logger.debug(msg)
            self.parent_textedit.append(msg)
        # Load transcription text into database with filename matching and suffixed with .txt
        text = ""
        try:
            # Can get UnicodeDecode Error on Windows so using error handler
            with open(destination, "r", encoding="utf-8-sig", errors="backslashreplace") as sourcefile:
                while 1:
                    line = sourcefile.readline()
                    if not line:
                        break
                    try:
                        text += line
                    except UnicodeDecodeError:
                        pass
                if text[0:6] == "\ufeff":  # Associated with notepad files
                    text = text[6:]
        except Exception as err:
            print(err)
            logger.debug(str(err))
            Message(self.app, _("Warning"), _("Cannot import") + f"{destination}\n{err}", "warning").exec()

        transcript_filename = self.unique_source_name(f"{av_name}.txt")
        memo = ""
        if transcript_name and transcript_name != transcript_filename:
            memo = f"Name: {transcript_name}\n"
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description":
                if el.text is not None:
                    memo += el.text
        cur = self.app.conn.cursor()
        sql = "insert into source (name, fulltext, mediapath, memo, owner, date) values (?,?,?,?,?,?)"
        cur.execute(sql, [transcript_filename, text, None, memo, creating_user, create_date])
        fid = cur.lastrowid
        # Link the transcript to its audio or video file
        cur.execute("update source set av_text_id=? where id=? and av_text_id is null", [fid, av_id])
        self.app.conn.commit()
        # Cases, file variables and annotations refer to the transcript by its guid
        transcript = {'name': transcript_filename, 'id': fid, 'fulltext': text, 'mediapath': None, 'memo': memo,
                      'owner': creating_user, 'date': create_date, 'guid': element.get('guid'), 'is_transcript': True}
        self.sources.append(transcript)

        # Syncpoints
        # TODO syncpoints are not stored in QualCoder - unsure how to make use of the timestamps
        # Perhaps add syncpoint timestamps from and to into the code_text table ?
        syncpoints = []
        """ Format:
        <SyncPoint guid="58716919-f62e-4f2a-b386-6ceb1ebbd859" position="3044" timeStamp="155000" />
        """
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}SyncPoint":
                syncpoints.append({"guid": el.get("guid"), "pos": el.get("position"), "timestamp": el.get("timeStamp")})

        """
        Transcript selections.
        Get a lot of details, av_id, fid (from text into source above), cid, memo, pos0,pos1, seltext, owner, date
        
        <TranscriptSelection guid="fea90668-ed71-4cd9-a47e-23d588f4207e" name="Brighton_Storm.mp4.transcribed" 
        fromSyncPoint="28b27114-5284-4481-837d-dc0d98a5a9a8" 
        toSyncPoint="a687db0f-d12d-401d-b9e3-405dcb2b7879">
        <Description>a note</Description>
        <Coding guid="7f0fa382-05fe-4c93-b0f7-182a4c2eb7b1" >
        <CodeRef targetGUID="a3825924-8bf7-47c1-a51b-be9196147a56" />
        </Coding>
        </TranscriptSelection>
        """

        sync_positions = {}
        for sp in syncpoints:
            if sp['pos'] is not None:
                sync_positions[sp['guid']] = int(sp['pos'])
        # QualCoder exports the python text position, which starts from 0
        # TODO test pos0 and 1 are correct for other software, added 1 for python as String starts from 0
        offset = 0 if "QualCoder" in self.software_name else 1
        sql = "insert or ignore into code_text (cid, fid, seltext, pos0, pos1, owner, date, memo) "
        sql += " values (?,?,?,?,?,?,?,?)"
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}TranscriptSelection":
                pos0 = 0
                pos1 = 0
                if el.get("fromSyncPoint") in sync_positions:
                    pos0 = sync_positions[el.get("fromSyncPoint")] + offset
                if el.get("toSyncPoint") in sync_positions:
                    pos1 = sync_positions[el.get("toSyncPoint")] + offset
                # Older QualCoder exports do not store the coder and date of the selection
                owner = creating_user
                for u in self.users:
                    if u['guid'] == el.get("creatingUser"):
                        owner = u['name']
                date = create_date
                if el.get("creationDateTime") is not None:
                    date = el.get("creationDateTime").replace('T', ' ').replace('Z', '')
                memo = ""
                for el_child in list(el):
                    if el_child.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description" and el_child.text is not None:
                        memo = el_child.text
                for el_child in list(el):
                    if el_child.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Coding":
                        code_ref = list(el_child)[0]
                        for c in self.codes:
                            if c['guid'] == code_ref.get("targetGUID"):
                                cur.execute(sql, [c['cid'], fid, text[pos0:pos1], pos0, pos1, owner, date, memo])
                                if cur.rowcount == 1:
                                    self._keep_coded_segment(el, el_child, 'ctid', cur.lastrowid)
                if el.get("guid") in self.case_selection_guids:
                    # A Case SelectionRef points to this selection, it is case text
                    transcript.setdefault('case_selections', {})[el.get("guid")] = (pos0, pos1)
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}NoteRef":
                self.annotations.append({"NoteRef": el.get("targetGUID"), "TextSource": element.get('guid')})
        self.app.conn.commit()

    def load_codings_for_audio_video(self, id_:int, element):
        """ Load coded segments for audio and video
        Example format:
        <VideoSelection begin="115" modifyingUser="5D2B49D0-9562-4DD3-9EE3-CE2B965E413C" end="1100"
        guid="BB652E1B-5CCC-4AA3-9C7F-E5D9BD99F6BF"
        creatingUser="5D2B49D0-9562-4DD3-9EE3-CE2B965E413C" creationDateTime="2020-11-10T18:01:23Z"
        name="(115,0),(1100,0)" modifiedDateTime="2020-11-10T18:01:23Z">
        <Description>Memo to video file</Description>
        <Coding guid="2E0A7A4D-453B-4A1B-9784-4FC5B8432816" creatingUser="5D2B49D0-9562-4DD3-9EE3-CE2B965E413C"
        creationDateTime="2020-11-10T18:01:23Z">
        <CodeRef targetGUID="86392BC1-A364-4904-A406-87A7E025EBF7"/>
        </Coding>
        </VideoSelection>
        """

        seg_start = int(element.get("begin"))
        seg_end = int(element.get("end"))
        create_date = element.get("creationDateTime")
        if create_date is None:
            create_date = element.get("modifiedDateTime")
        if create_date is None:
            # Older QualCoder exports store the date in the Coding element
            for el in element:
                if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Coding" and el.get("creationDateTime") is not None:
                    create_date = el.get("creationDateTime")
        if create_date is None:
            # Create another date if no element is found
            create_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%SZ")
        create_date = create_date.replace('T', ' ')
        create_date = create_date.replace('Z', '')
        creating_user_guid = element.get("creatingUser")
        if creating_user_guid is None:
            creating_user_guid = element.get("modifyingUser")
        creating_user = "default"
        for u in self.users:
            if u['guid'] == creating_user_guid:
                creating_user = u['name']

        cur = self.app.conn.cursor()
        memo = ""
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description":
                memo = el.text
                if memo is None:
                    memo = ""
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Coding":
                # Get the code id from the CodeRef guid
                cid = None
                code_ref = list(el)[0]
                for c in self.codes:
                    if c['guid'] == code_ref.get("targetGUID"):
                        cid = c['cid']
                if cid is None:  # The code is not in the codebook
                    continue
                try:
                    cur.execute("insert into code_av (id,pos0,pos1,cid,memo,\
                        date, owner) values(?,?,?,?,?,?,?)", (id_, seg_start, seg_end,
                                                              cid, memo, create_date, creating_user))
                    self._keep_coded_segment(element, el, 'avid', cur.lastrowid)
                except sqlite3.IntegrityError:
                    pass

    def load_pdf_source(self, element):
        """ Load the pdf and text representation into sqlite.
        Can manage internal and absolute source paths.
        Relative path sources are imported into the project folder.

        Args:
            element: PDFSource element object
        """

        name, creating_user, create_date, source_path, path_type, rich_text_path = \
            self.name_creating_user_create_date_source_path_helper(element)
        # pdf suffix may need to be added on
        if name.lower()[-4:] != ".pdf":
            name += ".pdf"
        name = self.unique_source_name(name)
        # print("source path: ", source_path, "name: ", name)
        media_path = f"/docs/{name}"  # Default
        if path_type == "internal":
            # Copy file into .qda documents folder and rename into original name
            destination = Path(self.app.project_path) / "documents" / name
            try:
                shutil.copyfile(source_path, destination)
            except Exception as err:
                self.parent_textedit.append(
                    _('Cannot copy PDF file from: ') + f"{source_path}\nto: {destination}\n{err}")
                #print("\nERROR PDF IMPORT", source_path, destination)
        if path_type == "absolute":
            media_path = f"docs:{source_path}"
        if path_type == "relative":
            media_path = f"/docs/{name}"
            # Copy file into .qda documents folder and rename into original name
            destination = Path(self.app.project_path) / "documents" / name
            try:
                shutil.copyfile(source_path, destination)
            except (FileNotFoundError, PermissionError, shutil.SameFileError) as err:
                self.parent_textedit.append(
                    _('Cannot copy PDF file from: ') + f"{source_path}\nto: {destination}\n{err}")

        """ The PDF source contains a text representation:
        <Representation plainTextPath="internal://142EB46D‐612E‐4593‐A385‐D0E5D04D1288.txt"
        modifyingUser="AD68FBE7‐E1EE‐4A82‐A279‐23CC698C89EB" modifiedDateTime="2018‐03‐27T18:01:07Z"
        creatingUser="AD68FBE7‐E1EE‐4A82‐A279‐23CC698C89EB" creationDateTime="2018‐03‐27T18:01:07Z"
        guid="142EB46D‐612E‐4593‐A385‐D0E5D04D1288" name="Representation_for_Pay de Limónpdf">

        The representation contains text codings:
        <PlainTextSelection startPosition="297" modifyingUser="AD68FBE7‐E1EE‐4A82‐A279‐
        23CC698C89EB" modifiedDateTime="2018‐03‐27T19:11:47Z" creatingUser="AD68FBE7‐E1EE‐4A82‐A279‐
        23CC698C89EB" creationDateTime="2018‐03‐27T19:11:47Z" endPosition="498" guid="95916796‐D0A0‐4B49‐
        80B0‐5A5C8B94AE13" name="favoritos. 2 horas 30 minuto Para la bas...">
        <Coding creatingUser="AD68FBE7‐E1EE‐4A82‐A279‐23CC698C89EB"
        creationDateTime="2018‐03‐27T19:11:47Z" guid="5C931701‐6CD4‐4A2B‐A553‐F1DDE2EAC46D">
        <CodeRef targetGUID="AE6D04CE‐D987‐4FC8‐AF97‐D72CA6FFD08F"/></Coding></PlainTextSelection>
        </Representation>
        """
        cur = self.app.conn.cursor()
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Representation":
                # print("PDF Representation element found")
                self.load_text_source(el, name, create_date, media_path)
                break
        # Coded areas over pages (PDFSelection): previously ignored, so area codings
        # were lost when importing a REFI-QDA project. Loaded after the Representation,
        # once the source row exists.
        cur.execute("select id from source where name=?", [name])
        res_id = cur.fetchone()
        if res_id is None:  # Extra check needed for some qdpx imports
            cur.execute("insert into source(name,fulltext,mediapath,memo,owner,date) values (?,?,?,?,?,?)",
                [name, "", media_path, "", creating_user, create_date])
            self.app.conn.commit()
        cur.execute("select id from source where name=?", [name])
        res_id = cur.fetchone()
        # The source dictionary holds the Representation guid, keep the PDFSource guid for Case SourceRef
        for s in self.sources:
            if s['id'] == res_id[0]:
                s['pdf_guid'] = element.get('guid')
                s['path_guid'] = Path(str(element.get("path"))).stem
                break
        else:
            self.sources.append({'name': name, 'id': res_id[0], 'fulltext': "", 'mediapath': media_path, 'memo': "",
                                 'owner': creating_user, 'date': create_date, 'guid': element.get('guid'),
                                 'path_guid': Path(str(element.get("path"))).stem})
        if creating_user != "default":
            cur.execute("update source set owner=? where id=?", [creating_user, res_id[0]])
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description" and el.text:
                cur.execute("update source set memo=? where id=?", [el.text, res_id[0]])
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}PDFSelection":
                self.load_codings_for_pdf_areas(res_id[0], el)
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableValue":
                self.parse_variable_value(el, res_id[0], creating_user)

    def load_codings_for_pdf_areas(self, id_:int, element):
        """ Loads coded areas over PDF pages (PDFSelection) into code_image with pdf_page.
        Coordinates in page points, top-left origin, 0-based page: the
        pdf_selection_xml convention.

        Example format:
        <PDFSelection guid="..." page="2" firstX="100" firstY="200" secondX="150"
        secondY="230" name="memo." creatingUser="..." creationDateTime="...">
        <Coding guid="..." creatingUser="..."><CodeRef targetGUID="..."/></Coding>
        </PDFSelection>
        """

        try:
            pdf_page = int(element.get("page"))
            first_x = int(element.get("firstX"))
            first_y = int(element.get("firstY"))
            second_x = int(element.get("secondX"))
            second_y = int(element.get("secondY"))
        except (TypeError, ValueError) as err:
            logger.warning(f"PDFSelection attributes: {err}")
            return
        width = second_x - first_x
        height = second_y - first_y
        if width <= 0 or height <= 0:
            return
        memo = element.get("name")
        if memo is None:
            memo = ""
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description" and el.text is not None:
                memo = el.text
        create_date = element.get("creationDateTime")
        if create_date is None:
            create_date = element.get("modifiedDateTime")
        if create_date is None:
            create_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%SZ")
        create_date = create_date.replace('T', ' ')
        create_date = create_date.replace('Z', '')
        creating_user_guid = element.get("creatingUser")
        if creating_user_guid is None:
            creating_user_guid = element.get("modifyingUser")
        creating_user = "default"
        for u in self.users:
            if u['guid'] == creating_user_guid:
                creating_user = u['name']
        cur = self.app.conn.cursor()
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Coding":
                # Get the code id from the CodeRef guid
                cid = None
                code_ref = list(el)[0]
                for c in self.codes:
                    if c['guid'] == code_ref.get("targetGUID"):
                        cid = c['cid']
                if cid is None:  # The code is not in the codebook
                    continue
                try:
                    cur.execute("insert into code_image (id,x1,y1,width,height,cid,memo,"
                                "date,owner,pdf_page) values(?,?,?,?,?,?,?,?,?,?)",
                                (id_, first_x, first_y, width, height, cid, memo,
                                 create_date, creating_user, pdf_page))
                    self._keep_coded_segment(element, el, 'imid', cur.lastrowid)
                except sqlite3.IntegrityError:
                    pass  # Duplicate area on re-import

    def load_text_source(self, element, pdf_rep_name:str="", pdf_rep_date:str="", mediapath:str|None=None):
        """ Load this text source into sqlite.
        Add the description and the text codings.
        When testing with Windows Nvivo export: import from docx or txt
        The text may need an additional line-ending character for Windows: \r\n
        Can import internal and absolute source paths.
        Relative path sources are imported into the project folder

        Args:
        :name element: TextSource element object
        :type element: etree element
        :name pdf_rep_name: Name of the PDF file
        :type pdf_rep_name: String
        :name pdf_rep_date: Creation date of the PDF file
        :type pdf_rep_date: String
        :name mediapath: Path to media
        :type mediapath: String
         """

        name, creating_user, create_date, source_path, path_type, rich_text_path = \
            self.name_creating_user_create_date_source_path_helper(element)
        if name is None and pdf_rep_name != "":
            name = pdf_rep_name  # The Representation name is optional
        if name is None:
            print(element, "\nName:", name, "Creating user:", creating_user, "Source path:", source_path, "Path type:", path_type)
            return
        for s in self.sources:
            if name == s['name']:
                if s.get('is_transcript') and "QualCoder" in self.software_name:
                    # Older QualCoder exports hold each transcript also as a TextSource
                    # Load its annotations and variables into the transcript
                    for el in list(element):
                        if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}NoteRef":
                            self.annotations.append({"NoteRef": el.get("targetGUID"), "TextSource": s['guid']})
                        if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableValue":
                            self.parse_variable_value(el, s['id'], creating_user)
                    return
                logger.warning(f"source name duplicated. Adding prefix: {name}")
                self.source_name_prefix += 1
                name = f"{self.source_name_prefix}_{name}"
                self.parent_textedit.append(f"source name duplicated. Adding prefix: {name}")
                break
        # Replace illegal filename characters for Windows
        name = name.replace('"', '_QT_')
        name = name.replace('?', '_QM_')
        name = name.replace('/', '_SL_')
        name = name.replace('\\', '_BS_')
        name = name.replace('*', '_AS_')
        name = name.replace(':', '_CN_')
        name = name.replace('|', '_PP_')

        if pdf_rep_name != "":
            # contains .pdf
            name = pdf_rep_name
        if pdf_rep_date != "":
            create_date = pdf_rep_date
        cur = self.app.conn.cursor()
        # Find Description to complete memo
        memo = ""
        for el in list(element): 
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description":
                memo = el.text
        source = {'name': name, 'id': -1, 'fulltext': "", 'mediapath': mediapath, 'memo': memo,
                  'owner': self.app.settings['codername'], 'date': create_date, 'guid': element.get('guid')}
        # A linked rich text file, outside of the project folder
        rich_text = element.get("richTextPath")
        if mediapath is None and rich_text is not None and rich_text.find("absolute://") == 0:
            source['mediapath'] = "docs:" + rich_text.split('absolute://')[1]
        # The text can be stored in the xml, instead of in a plain text file
        if source_path == "":
            for el in list(element):
                if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}PlainTextContent":
                    source_path = os.path.join(self.folder_name, f"plain_text_content_{len(self.sources)}.txt")
                    with open(source_path, "w", encoding="utf-8", newline="") as f:
                        f.write("" if el.text is None else el.text)

        # Check plain text file line endings for Windows 2 character \r\n
        add_ending = False
        try:
            with open(source_path, "rb") as f:
                while True:
                    c = f.read(1)
                    if not c or c == b'\n':
                        break
                    if c == b'\r':
                        if f.read(1) == b'\n':
                            add_ending = True
                        pass
        except OSError as err:
            logger.warning(str(err))
            self.parent_textedit.append(_("Cannot read from TextSource: ") + f"{name} {source_path}\n{err}")
            return

        """Atlas stored correct positions in the project.qde xml
        as though it is \n  - one character
        But the source.txt stores \r\n and in ATLAS is treated at one character 
        To test for docx also """
        if "ATLAS" in self.software_name:
            add_ending = False

        # Read the text and enter into sqlite source table
        try:
            # utf-8-sig drops a BOM if present, so a BOM never shifts position 0 (#1727).
            # A file without a BOM reads exactly as with utf-8.
            with open(source_path, encoding='utf-8-sig', errors='replace') as f:
                fulltext = f.read()
                # Replace fixes mismatched coding with line endings on import from Windows text files.
                # Due to 2 character line endings
                # QualCoder stores coding positions against \n text (one character per line
                # break), even when the exported file itself uses \r\n (old Windows exports,
                # or the MaxQDA line-endings option), so the extra space must not be added
                # for QualCoder-origin files (#1727). Other software keeps the old behaviour.
                if fulltext is not None and add_ending and "QualCoder" not in self.software_name:
                    fulltext = fulltext.replace('\n', '\n ')
                source['fulltext'] = fulltext
                cur.execute("insert into source(name,fulltext,mediapath,memo,owner,date) values(?,?,?,?,?,?)",
                            (name, fulltext, source['mediapath'], memo,
                             creating_user, create_date))
                self.app.conn.commit()
                cur.execute("select last_insert_rowid()")
                id_ = cur.fetchone()[0]
                source['id'] = id_
                self.sources.append(source)
        except sqlite3.IntegrityError as err:
            print("Text source: ",name , err)
            logger.warning(str(err))
            self.parent_textedit.append(_("Duplicated TextSource: ") + f"{source_path}\n{err}")
            return
        except Exception as err:
            logger.warning(str(err))
            self.parent_textedit.append(_("Cannot read from TextSource: ") + f"{source_path}\n{err}")
            return

        if path_type == "relative":
            media_path = f"/docs/{name}"  # Note not used
            # Copy file into .qda documents folder and rename into original name
            destination = Path(self.app.project_path) / "documents" / name
            try:
                shutil.copyfile(source_path, destination)
            except (FileNotFoundError, PermissionError, shutil.SameFileError) as err:
                self.parent_textedit.append(
                    _('Cannot copy text file from: ') + f"{source_path}\nto: {destination}\n{err}")

        if path_type == "internal":
            # Copy file into .qda documents folder and rename into original name
            text_name = self._name_with_extension(name, source_path)
            destination = f"{self.app.project_path}/documents/{text_name}"
            try:
                shutil.copyfile(source_path, destination)
                # As with a text file imported in Manage files, the mediapath is the copy in the documents folder
                if source['mediapath'] is None:
                    cur.execute("update source set mediapath=? where id=?", [f"/docs/{text_name}", source['id']])
            except Exception as err:
                logger.warning(str(err))
                self.parent_textedit.append(
                    _('Cannot copy TextSource file from: ') + f"{source_path}\nto: {destination}\n{err}")
                print("Source: ", source_path, "Destination:", destination)

            # If present, copy rich text file into .qda documents folder and rename into original name
            if rich_text_path != "":
                rich_name = self._name_with_extension(name, rich_text_path)
                rtf_destination = f"{self.app.project_path}/documents/{rich_name}"
                # print("rtf source", rich_text_path)
                # print("dest", rtf_destination)
                cur.execute("update source set mediapath=? where id=?", [f"/docs/{rich_name}", source['id']])
                self.app.conn.commit()
                try:
                    shutil.copyfile(rich_text_path, rtf_destination)
                except Exception as err:
                    logger.warning(str(err))
                    self.parent_textedit.append(
                        _('Cannot copy TextSource file from: ') + f"{rich_text_path}\nto: {rtf_destination}\n{err}")

        # Parse PlainTextSelection elements for Coding elements
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}PlainTextSelection":
                self.load_codings_for_text(source, el)
        # Parse PlainTextSelection elements for NoteRef (annotation) elements
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}NoteRef":
                self.annotations.append({"NoteRef": el.get("targetGUID"), "TextSource": source["guid"]})
        # Parse elements for VariableValues
        # This approach used by MAXQDA but not by QUIRKOS
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableValue":
                self.parse_variable_value(el, id_, creating_user)

    def parse_variable_value(self, element, id_:int, creating_user:str):
        """ Parse VariableValue element.
        Needs two parses - one to get the variable name and one to get the value.
        Enter details into attributes table.
        This is for when variables are stored within the Source element.
        Called from load_picture_source, load_text_source, load_audio_source, load_video_source
        Args:
            element : VariableValue xml element object
            id_ : File id of source, Integer
            creating_user : The user who created this source, String
        """

        value_types = [f"{{urn:QDA-XML:project:{self.xmlns_version}}}{value_type}" for value_type in
                       ("IntegerValue", "TextValue", "DateValue", "FloatValue", "DateTimeValue", "BooleanValue")]

        var_name = ""
        value = ""
        for var_el in list(element):
            if var_el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}VariableRef":
                guid = var_el.get("targetGUID")
                for v in self.variables:
                    if v['guid'] == guid:
                        var_name = v['name']
                        break
        # Need to parse the element children twice, otherwise may miss the needed element
        for var_el in list(element):
            if var_el.tag in value_types and var_el.text is not None:
                value = var_el.text
                value = value.strip()
        # print("Text attribute:", var_name, " value:",value)  # tmp
        if var_name == "":  # The variable is not listed in the Variables element
            return
        cur = self.app.conn.cursor()
        insert_sql = "insert or ignore into attribute (name, attr_type, value, id, date, owner) values(?,'file',?,?,?,?)"
        placeholders = [var_name, value, id_, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), creating_user]
        cur.execute(insert_sql, placeholders)

    def load_codings_for_text(self, source:dict[str,Any], element):
        """ These are PlainTextSelection elements.
        These elements contain a Coding element and a Description element.
        The Description element is treated as a coding memo.
        NOTE: MAXQDA. Some PlainTextSelection elements DO NOT have a Coding element, but DO HAVE a Description element.
        For these, load the Description text as an annotation.
        NOTE: Nvivo some PlainTextSelection elements linkto Link and Note as text annotations
        Some Coding guids match a Case guid. This is Case text.

        Example format:
        < PlainTextSelection guid = "08cbced0-d736-44c8-8fd6-eb4d29fe46c5" name = "" startPosition = "1967"
        endPosition = "2207" creatingUser = "5c94bc9e-db8c-4f1d-9cd6-e900c7440860"
        creationDateTime = "2019-06-07T03:36:36Z"
        modifyingUser = "5c94bc9e-db8c-4f1d-9cd6-e900c7440860" modifiedDateTime = "2019-06-07T03:36:36Z" >
        < Description / > or <Description>some text</Description>
        < Coding guid = "76414714-63c4-4a25-a47e-66fef80bd52e" creatingUser = "5c94bc9e-db8c-4f1d-9cd6-e900c7440860"
        creationDateTime = "2019-06-06T06:27:01Z" >
        < CodeRef targetGUID = "2dfba8c9-59f5-4424-99d6-ea9bce18134b" / >
        < / Coding >
        < / PlainTextSelection >
        Args:
            source - the source text dictionary
            element - the PlainTextSelection element
        """

        cur = self.app.conn.cursor()
        pos0 = int(element.get("startPosition"))
        pos1 = int(element.get("endPosition"))
        create_date = element.get("creationDateTime")
        if create_date is None:
            create_date = element.get("modifiedDateTime")
        if create_date is None:  # Still a problem getting the date, make a new one
            create_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%SZ")
        create_date = create_date.replace('T', ' ')
        create_date = create_date.replace('Z', '')
        creating_user_guid = element.get("creatingUser")
        if creating_user_guid is None:
            creating_user_guid = element.get("modifyingUser")
        creating_user = "default"
        for u in self.users:
            if u['guid'] == creating_user_guid:
                creating_user = u['name']
        seltext = source['fulltext'][pos0:pos1]

        # The Description element text inside a PlainTextSelection is a coding memo
        memo = ""
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description" and el.text is not None:
                memo = el.text
        annotation = True
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Coding":
                annotation = False
                # Get the code id from the CodeRef guid
                cid = None
                code_ref = list(el)[0]
                for c in self.codes:
                    if c['guid'] == code_ref.get("targetGUID"):
                        cid = c['cid']
                if cid is None:  # The code is not in the codebook
                    continue
                try:
                    cur.execute("insert into code_text (cid,fid,seltext,pos0,pos1,owner,\
                        memo,date) values(?,?,?,?,?,?,?,?)", (cid, source['id'],
                                                              seltext, pos0, pos1, creating_user, memo, create_date))
                    self._keep_coded_segment(element, el, 'ctid', cur.lastrowid)
                    if self.saved_coded_text is not None and element.get("name"):
                        self.saved_coded_text[cur.lastrowid] = element.get("name")
                except sqlite3.IntegrityError:
                    self.parent_textedit.append(_("Duplicated text coding for code and coder. Only one loaded.") +
                                                " cid:" + str(cid) + " fid: " + str(source['id']) + _(" Positions:") +
                                                str(pos0) + " - " + str(pos1))
        if element.get("guid") in self.case_selection_guids:
            # A Case SelectionRef points to this selection, it is case text
            source.setdefault('case_selections', {})[element.get("guid")] = (pos0, pos1)
            if memo == "":
                annotation = False
        if annotation:
            if memo == "":
                """ Nvivo stores text annotations as txt/docx documents. These are references in a Note.
                PlainTextSelection guid links to the Link targetGUID.
                The Link originGUID links to Note guid.
                The Note should contain the plainTextPath to the annotation text in a .txt file.
                """
                for lnk in self.links:
                    if lnk['targetGUID'] == element.get('guid'):
                        try:
                            memo = lnk['text']
                        except KeyError:
                            pass
            sql = "insert into annotation (fid,pos0,pos1,memo,owner,date) values (?,?,?,?,?,?)"
            try:
                cur.execute(sql, [source['id'], int(pos0), int(pos1), memo, creating_user, create_date])
            except sqlite3.IntegrityError:
                self.parent_textedit.append(_("Duplicated annotation skipped."))

    def parse_notes(self, notes_element):
        """ Parse the Notes element.
        Notes may be journal entries or text annotations.
        Example journal format:
        <Note guid="4691a8a0-d67c-4dcc-91d6-e9075dc230cc" name="Assignment Progress Memo"
        richTextPath="internal://4691a8a0-d67c-4dcc-91d6-e9075dc230cc.docx"
        plainTextPath="internal://4691a8a0-d67c-4dcc-91d6-e9075dc230cc.txt"
        creatingUser="5c94bc9e-db8c-4f1d-9cd6-e900c7440860"
        creationDateTime="2019-06-04T06:11:56Z"
        modifyingUser="5c94bc9e-db8c-4f1d-9cd6-e900c7440860"
        modifiedDateTime="2019-06-17T08:00:58Z">
        <Description>Steps towards completing the assignment</Description>
        </Note>

        Annotation Note:
        <Note guid="0f758eeb-d61d-4e91-b250-79861c3869a6" modifyingUser="df241da2-bca0-4ad9-83c1-b89c98d83567"
        modifiedDateTime="2021-01-15T23:37:54Z" >
        <PlainTextContent>Memo for only title coding in regulation</PlainTextContent>
        <PlainTextSelection guid="d61907b2-d0d4-48dc-b8b7-5e4f7ae5faa6" startPosition="455" endPosition="596" />
        </Note>

        called by: import_project

        Args: element Notes
        return: count of journals, count of annotations
        """

        cur = self.app.conn.cursor()
        journal_count = 0
        for el in list(notes_element):
            # print("Notes xml\n", el.tag, el.get("name"), el.get("plainTextPath"), el.get("guid"))
            name = el.get("name")
            create_date = el.get("creationDateTime")
            if create_date is None:
                create_date = el.get("modifiedDateTime")
            if create_date is None:
                create_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%SZ")
            create_date = create_date.replace('T', ' ')
            create_date = create_date.replace('Z', '')
            creating_user_guid = el.get("creatingUser")
            if creating_user_guid is None:
                creating_user_guid = el.get("modifyingUser")
            creating_user = "default"
            for u in self.users:
                if u['guid'] == creating_user_guid:
                    creating_user = u['name']

            # Check if the Note is a TextSource Annotation with Text stored in the Note
            # Text annotation can be as a plainTextPath from the note. This is obtained when getting Links
            annotation = False
            for a in self.annotations:
                if a['NoteRef'] == el.get("guid"):
                    annotation = True
                    self.insert_annotation(a['TextSource'], el)
                    break
            # Check annotations have not already be resolved via parsing PlainTextSelection Link to Notes
            for lnk in self.links:
                if lnk['targetGUID'] == el.get('guid'):
                    if lnk.get('text'):
                        annotation = True

            # Presumes Journal paths starts with internal://
            plain_text_path = el.get("plainTextPath")
            if plain_text_path is not None and plain_text_path.find("internal://") == 0 and not annotation and name:
                path_ = plain_text_path.split('internal:/')[1]
                # Folder can be named: sources or Sources
                path_ = self.folder_name + self.sources_name + path_
                jentry = ""
                try:
                    with open(path_, encoding="utf-8-sig", errors="replace") as f:
                        jentry = f.read()
                except Exception as err:
                    self.parent_textedit.append(_('Trying to read Note element: ') + f"{path_}\n{err}")
                # Check journal name does not exist. If it exists, add suffix _n, fix for Integrity Error
                candidate, n = name, 1
                while cur.execute("select 1 from journal where name=?", [candidate]).fetchone():
                    n += 1
                    candidate = f"{name}_{n}"
                name = candidate
                cur.execute("insert into journal(name,jentry,owner,date) values(?,?,?,?)",
                                (name, jentry, creating_user, create_date))
                self.app.conn.commit()
                journal_count += 1
        self.app.conn.commit()
        return journal_count

    def insert_annotation(self, source_guid:str, element):
        """ Insert annotation into database
        Annotation Note:
        <Note guid="0f758eeb-d61d-4e91-b250-79861c3869a6" modifyingUser="df241da2-bca0-4ad9-83c1-b89c98d83567"
        modifiedDateTime="2021-01-15T23:37:54Z" >
        <PlainTextContent>Memo for only title coding in regulation</PlainTextContent>
        <PlainTextSelection guid="d61907b2-d0d4-48dc-b8b7-5e4f7ae5faa6" startPosition="455" endPosition="596" />
        </Note>
        Args:
        source_guid : guid of the Text source
        element The Note element
        """

        user_guid = element.get("modifyingUser")
        owner = None
        for u in self.users:
            if u['guid'] == user_guid:
                owner = u['name']
        if owner is None:
            user_guid = element.get("creatingUser")
            for u in self.users:
                if u['guid'] == user_guid:
                    owner = u['name']
        if owner is None:
            owner = self.app.settings['codername']
        date = element.get("modifiedDateTime")
        if date is None:
            date = element.get("creationDateTime")
        if date is not None:
            date = date.replace('T', ' ')
            date = date.replace('Z', '')
        else:
            date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        memo = ""
        pos0 = None
        pos1 = None
        for el in element:
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}PlainTextContent" and el.text is not None:
                memo = el.text
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}PlainTextSelection":
                pos0 = el.get("startPosition")
                pos1 = el.get("endPosition")
        if pos0 is None or pos1 is None:
            return
        fid = None
        for s in self.sources:
            if source_guid == s['guid']:
                fid = s['id']
        if fid is None:
            return
        cur = self.app.conn.cursor()
        sql = "insert or ignore into annotation (fid,pos0,pos1,memo,owner,date) values (?,?,?,?,?,?)"
        cur.execute(sql, [fid, int(pos0), int(pos1), memo, owner, date])

    def parse_sets(self, element):
        """ Parse the Sets element

        <Sets>
        <Set name="Document group 1" guid="46467993-B426-49DD-9707-B5958EBA9870">
        <Description>Memo to document group</Description>
        <MemberSource targetGUID="631251CC-9FB4-4131-BEA8-35947084C409"/>
        <MemberSource targetGUID="9DDD19C4-168C-4103-BBAD-08D4BD10A145"/>
        </Set>
        </Sets>
        """

        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Set":
                self.parse_set(el)

    def parse_set(self, element):
        """ Parse the Set element

        <Set name="Document group 1" guid="46467993-B426-49DD-9707-B5958EBA9870">
        <Description>Memo to document group</Description>
        <MemberSource targetGUID="631251CC-9FB4-4131-BEA8-35947084C409"/>
        <MemberSource targetGUID="9DDD19C4-168C-4103-BBAD-08D4BD10A145"/>
        </Set>
        """

        name = element.get("name")
        memo = ""
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}Description":
                memo = el.text
                if memo is None:
                    memo = ""
                break
        set_sources = []  # List of sources associated with this Set
        for el in list(element):
            if el.tag == f"{{urn:QDA-XML:project:{self.xmlns_version}}}MemberSource":
                target_guid = el.get("targetGUID")
                for s in self.sources:
                    if target_guid is not None and target_guid in (s['guid'], s.get('pdf_guid')):
                        set_sources.append(s['id'])
        if set_sources:
            self.insert_set_source_variables(name, memo, set_sources)

    def insert_set_source_variables(self, name:str, memo:str, set_sources:list[int]):
        """ Insert the variable name and values for the set source.
        Assume the variable is a character type.
        Args:
            name : the variable name
            memo : variable memo
            set_sources : list of source ids """

        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.app.conn.cursor()
        try:
            cur.execute(
                "insert into attribute_type (name,date,owner,memo,caseOrFile, valuetype) values(?,?,?,?,?,?)",
                (name, now_date, self.app.settings['codername'], memo, "file", "character"))
            self.app.conn.commit()
            cur.execute("select last_insert_rowid()")
        except sqlite3.IntegrityError:
            Message(self.app, _("Variable import error"), _("Variable name already exists: ") + name, "warning").exec()
            return

        insert_sql = "insert into attribute (name, attr_type, value, id, date, owner) values(?,'file',?,?,?,?)"
        for id_ in set_sources:
            placeholders = [name, name, id_, now_date, self.app.settings['codername']]
            cur.execute(insert_sql, placeholders)
            self.app.conn.commit()

    def parse_project_description(self, element):
        """ Parse the Description element
        This might be an overall project description, at the end of the xml.
        Example format:
        <Description guid="4691a8a0-d67c-4dcc-91d6-e9075dc230cc" >
        </Description>

        :param element Description
        """

        memo = element.text
        if memo is None:
            memo = ""
        cur = self.app.conn.cursor()
        cur.execute("update project set memo = ?", (memo,))
        self.app.conn.commit()

    def parse_project_tag(self, element):
        """ Parse the Project tag.
        basePath used for relative linked sources.
        If the is not basePath element - create  on relative to the QPDX folder - at least - for ATLAS.ti
        Software name for ATLAS.ti for line endings issue where txt source is \r\n but within ATLAS it is just \n """
        self.base_path = element.get("basePath")
        # print("BASEPATH ", self.base_path)
        self.software_name = element.get("origin")
        if self.software_name is None:
            self.software_name = ""
        self.parent_textedit.append(f"QDPX created with: {self.software_name}")
        if self.base_path is None and "ATLAS" in self.software_name.upper():  # Create relative path to the QDPX folder
            # self.folder name is: qpdx_project_name._temporary
            self.base_path = self.folder_name[: -11] + " Media"  # Remove ._temporary, and add Media

    def parse_users(self, element):
        """ Parse Users element children, fill list with guid and name.
        There is no user table in QualCoder sqlite.
        Store each user in dictionary with name and guid.

        param element: Users element
        type element: xml tag

        return count of users
        """

        count = 0
        for el in list(element):
            # print(e.tag, el.get("name"), el.get("guid"))
            self.users.append({"name": el.get("name"), "guid": el.get("guid")})
            count += 1
        return count

    def xml_validation(self, xsd_type="codebook") -> bool:
        """ Verify that the XML complies with XSD
        NOT USED. Problems getting the original validator to work.
        Requires:
            file_xml, file_xsd
        Args:
             xsd_type codebook or project
        Return:
            true or false passing validation
        """

        return True


class RefiLineEndings(QtWidgets.QDialog):
    """ Refi line endings dialog."""

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.ui = Ui_Dialog_refi_export_line_endings()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {app.settings["fontsize"]}pt '
        font += f'"{app.settings["font"]}";'
        self.setStyleSheet(font)


class RefiExport(QtWidgets.QDialog):
    """ Create Rotterdam Exchange Format Initiative (refi) xml documents for
    codebook.xml and project.xml
    NOTES:
    https://stackoverflow.com/questions/299588/validating-with-an-xml-schema-in-python
    http://infohost.nmt.edu/tcc/help/pubs/pylxml/web/index.html
    """

    def __init__(self, app, parent_textedit, export_type:str):

        super().__init__()
        self.app = app
        self.parent_textedit = parent_textedit
        self.export_type = export_type
        self.xml = ""
        self.tree = None
        self.guids = set()
        self.note_files = []  # List of Dictionaries of guid.txt name and note text
        self.variables = []  # List of Dictionaries of variable xml, guid, name
        self.categories = []
        self.codes = []
        self.get_categories()
        self.get_codes()
        self.users = []
        self.get_users()
        self.sources = []
        self.get_sources()
        self.case_files = {}  # Whole file case links, caseid: list of source dictionaries
        self.case_segments = []  # Text segment case links, dictionaries of caseid, fid, pos0, pos1, owner, date, guid
        self.exported_cids = set()
        self.selection_guids = {}  # Selection guid of each coded segment, (ctid, imid or avid, id): guid
        self.link_notes = []  # Note xml of each link between coded segments
        self.vlc_warning_shown = False
        self.annotations = self.app.get_annotations()  # List of Dictionaries of anid, fid, pos0, pos1, memo, owner, date
        for a in self.annotations:
            a['memo'] = xml_escape(a['memo'])
        if self.export_type == "codebook":
            self.codebook_exchange_xml()
            self.xml_validation("codebook")
            self.export_codebook()
        if self.export_type == "project":
            self.get_case_links()
            self.project_xml()
            self.xml_validation("project")
            self.export_project()

    def export_project(self):
        """ Create a REFI-QDA project folder project.qdpx zipfile
        This contains the .qde project xml and a sources folder.

        Source types:
        Plain text, PDF,md, odt, docx, md, epub
        Images must be jpeg or png
        mp3, ogg, mp4, mov, wav

        Create an unzipped folder with a /sources folder and project.qde xml document
        Then create zip wih suffix .qdpx

        #TODO put file variables inside Cases.Case elements as with Quirkos
        """

        prep_path = tempfile.mkdtemp()
        try:
            # REFI-QDA standard (section 8.1) requires the sources folder to be named
            # "sources" (lowercase). ZIP entries are case-sensitive, so other software
            # (e.g. ATLAS.ti) rejects the project if the folder is capitalised.
            os.mkdir(os.path.join(prep_path, "sources"))
        except Exception as err:
            logger.error(_("Project export error ") + str(err))
            Message(self.app, _("Project"), _("Project not exported. Exiting. ") + str(err), "warning").exec()
            return
        try:
            with open(os.path.join(prep_path, 'project.qde'), 'w', encoding='utf-8') as f:  # FIX: era 'utf-8-sig' (anadia BOM antes de <?xml)
                f.write(self.xml)
        except Exception as err:
            Message(self.app, _("Project"), _("Project not exported. Exiting. ") + str(err), "warning").exec()
            logger.debug(str(err))
            return

        add_line_ending_for_maxqda = False
        ui = RefiLineEndings(self.app)
        ui.exec()
        if ui.ui.radioButton_maxqda.isChecked():
            add_line_ending_for_maxqda = True
        txt_errors = ""
        for s in self.sources:
            # print(s['id'], s['name'], s['mediapath'], s['filename'], s['plaintext_filename'], s['external'])
            destination = f"/sources/{s['filename']}"
            if s['mediapath'] is not None and s['mediapath'] != "" and s['external'] is None:
                # print("Source\n", self.app.project_path + s['mediapath'].replace("/docs/", "/documents/"))
                # print("dest\n", prep_path + destination)
                try:
                    shutil.copyfile(self.app.project_path + s['mediapath'].replace("/docs/", "/documents/"),
                                prep_path + destination)
                except OSError as err:
                    logger.warning(err)
                    txt_errors += f"{s['name']}: {err}\n"

            # An internal document. A transcript only needs its plain text file
            if (s['mediapath'] is None or s['mediapath'] == "") and s['external'] is None and not s['is_transcript']:
                try:
                    shutil.copyfile(os.path.join(self.app.project_path, 'documents', s['name']),
                                    prep_path + destination)
                except OSError:
                    with open(prep_path + destination, 'w', encoding="utf-8", newline="\n") as f:  # was: utf-8-sig
                        f.write(s['fulltext'])
            # Also need to export a plain text file as a source
            # plaintext has different guid from richtext, and also might be associated with media - eg transcripts
            if s['plaintext_filename'] is not None:
                with open(os.path.join(prep_path, 'sources', s['plaintext_filename']), "w",
                          encoding=self.text_file_encoding(s['fulltext']), newline='\n') as f:
                    try:
                        if add_line_ending_for_maxqda:
                            f.write(s['fulltext'].replace("\n", "\r\n"))
                        else:
                            f.write(s['fulltext'])
                    except Exception as err:
                        logger.error(f"{err}\nIn plaintext file export: {s['plaintext_filename']}")
                        print(err)

        for notefile in self.note_files:
            with open(os.path.join(prep_path, 'sources', notefile[0]), "w",
                      encoding=self.text_file_encoding(notefile[1]), newline='\n') as f:
                f.write(notefile[1])
        export_filepath = select_file_to_save(self.app, f"{project_name_for_filenames(self.app)}.qdpx")
        if export_filepath == "":
            shutil.rmtree(prep_path, ignore_errors=True)
            return

        # Clear any existing, identically named .zip and .qdpx files. Avoids File Exists error
        try:
            Path(f"{prep_path}.zip").unlink()
        except FileNotFoundError:
            pass
        try:
            Path(f"{prep_path}.qdpx").unlink()
        except FileNotFoundError:
            pass

        # Create the zip, and rename suffix to .qdpx
        shutil.make_archive(prep_path, 'zip', prep_path)
        os.rename(prep_path + ".zip", prep_path + ".qdpx")

        shutil.copyfile(f"{prep_path}.qdpx", export_filepath)
        try:
            if prep_path != '':
                shutil.rmtree(prep_path)
            Path(f"{prep_path}.qdpx").unlink()
        except FileNotFoundError as err:
            logger.warning(str(err))
        msg = export_filepath + "\n"
        msg += _("REFI-QDA PROJECT EXPORT EXPERIMENTAL FUNCTION.\n")
        msg += _("This project exchange is not guaranteed compliant with the exchange standard.\n")
        if txt_errors != "":
            msg += "\nErrors: "
            msg += txt_errors
        Message(self.app, _("Project exported"), _(msg)).exec()
        self.parent_textedit.append(_("Project exported") + "\n" + msg)

    def export_codebook(self):
        """ Export REFI format codebook. """

        filename = select_file_to_save(self.app, "Codebook.qdc")
        if filename == "":
            return
        try:
            with open(filename, 'w', encoding='utf-8') as f:  # Was utf-8-sig
                f.write(self.xml)
            msg = _("Codebook has been exported to ")
            msg += str(filename)
            Message(self.app, _("Codebook exported"), _(msg)).exec()
            self.parent_textedit.append(_("Codebook exported") + "\n" + msg)
        except Exception as err:
            logger.warning(str(err))
            Message(self.app, _("Codebook NOT exported"), str(err)).exec()
            self.parent_textedit.append(_("Codebook NOT exported") + f"\n{err}")

    def user_guid(self, username:str) -> str:
        """ Requires a username. returns matching guid.
        A name that is not listed yet is added to the users. """

        if username is None:
            username = ""
        for u in self.users:
            if u['name'] == username:
                return u['guid']
        user = {'name': username, 'guid': self.create_guid()}
        self.users.append(user)
        return user['guid']

    def code_guid(self, code_id:int) -> str:
        """ Requires a code id. returns matching guid """

        for c in self.codes:
            if c['cid'] == code_id:
                return c['guid']
        return ""

    def project_xml(self):
        """ Creates the xml for the .qde file.
        External files will be exported using absolute path
        So base path for external sources is not required.
        ? PDFSources ?
        No sets, No graphs.
        """

        self.xml = '<?xml version="1.0" encoding="utf-8"?>\n'
        self.xml += '<Project '
        self.xml += 'xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        self.xml += f'name="{xml_attribute(self.app.project_name)}" '
        self.xml += f'origin="{self.app.version}" '
        # There is no creating user in QualCoder
        guid = self.create_guid()
        self.xml += f'creatingUserGUID="{guid}" '
        cur = self.app.conn.cursor()
        cur.execute("select date from project")
        result = cur.fetchone()
        self.xml += f'creationDateTime="{self.convert_timestamp(result[0])}" '
        # self.xml += 'basePath="' + self.app.settings['directory'] + '" '
        self.xml += 'xmlns="urn:QDA-XML:project:1.0"'
        self.xml += '>\n'
        body = self.codebook_xml()
        body += self.variables_xml()
        body += self.cases_xml()
        body += self.sources_xml()
        links = self.links_xml()
        body += self.notes_xml()
        body += links
        body += self.project_description_xml()
        # Users go first in the file but are written last, coder names are added while the other elements are created
        if self.users:
            self.xml += "<Users>\n"
            for row in self.users:
                self.xml += f'<User guid="{row["guid"]}" name="{xml_attribute(row["name"])}" />\n'
            self.xml += "</Users>\n"
        self.xml += body
        self.xml += '</Project>'

    def variables_xml(self) -> str:
        """ Variables are associated with Sources and Cases.
        Stores a list of the variables with guids for later use.
        Called by project_xml.
        TODO not sure how to handle empty (N/A) numeric variables.
        TODO xs:decimal schema does not allow for null values
        TODO I do not insert the floatvalue tag
        <VariableRef targetGUID="7d936548-f82a-4819-9315-a7aa81b61bc3" />
        <FloatValue></FloatValue></VariableValue>

        Return:
            xml string
        """

        self.variables = []
        xml = ""
        cur = self.app.conn.cursor()
        cur.execute("select name, memo, caseOrFile,valuetype from attribute_type")
        results = cur.fetchall()
        if not results:
            return xml
        xml = '<Variables>\n'
        for r in results:
            guid = self.create_guid()
            xml += f'<Variable guid="{guid}" '
            xml += f'name="{xml_attribute(r[0])}" '
            xml += 'typeOfVariable="'
            # Only two variable options in QualCoder
            if r[3] == 'numeric':
                xml += 'Float" '
            else:
                xml += 'Text" '
            xml += '>\n'
            # Add variable memo in description
            if r[1] == "" or r[1] is None:
                xml += '<Description />\n'
            else:
                xml += f"<Description>{xml_escape(r[1])}</Description>\n"
            xml += '</Variable>\n'
            self.variables.append({'guid': guid, 'name': r[0], 'caseOrFile': r[2], 'type': r[3]})
        xml += '</Variables>\n'
        return xml

    def project_description_xml(self) -> str:
        """ Create overall project description memo xml.
        Return:
             xml string of project description
        """

        cur = self.app.conn.cursor()
        cur.execute("select memo from project")
        results = cur.fetchall()
        if not results:  # this should not happen
            return '<Description />\n'
        xml = f"<Description>{xml_escape(results[0][0])}</Description>\n"
        return xml

    def create_journal_note_xml(self, journal) -> str:
        """ Create a Note xml for journal entries
        To be appended to the in notes list. To add to the Notes element
        Appends file name and journal text in notes_files list. This is exported to Sources folder.
        Called by: notes_xml
        Format:
        <Note guid="4691a8a0-d67c-4dcc-91d6-e9075dc230cc" name="Assignment Progress Memo"
        richTextPath="internal://4691a8a0-d67c-4dcc-91d6-e9075dc230cc.docx"
        plainTextPath="internal://4691a8a0-d67c-4dcc-91d6-e9075dc230cc.txt"
        creatingUser="5c94bc9e-db8c-4f1d-9cd6-e900c7440860"
        creationDateTime="2019-06-04T06:11:56Z"
        modifyingUser="5c94bc9e-db8c-4f1d-9cd6-e900c7440860"
        modifiedDateTime="2019-06-17T08:00:58Z">
       <Description></Description>
       </Note>

        Args:
         journal: [0] name is the name of the journal entry
        [1] the text of the journal entry
        [2] the creation datetime of the entry
        [3] user is the user who created the entry
        :type journal: List

        Return:
            guid for a NoteRef
        """

        guid = self.create_guid()
        xml = f'<Note guid="{guid}" '
        xml += f'creatingUser="{self.user_guid(journal[3])}" '
        xml += f'creationDateTime="{self.convert_timestamp(journal[2])}" '
        xml += f'name="{xml_attribute(journal[0])}" '
        xml += f' plainTextPath="internal://{guid}.txt" >\n'
        # xml += '<PlainTextContent>' + text + '</PlainTextContent>\n'
        # Add blank Description tag for the journal entry, as these are not memoed
        xml += '<Description />'
        xml += '</Note>\n'
        self.note_files.append([f"{guid}.txt", journal[1]])
        return xml

    def create_annotation_note_xml(self, ann: dict[str,Any]) -> str:
        """ Create a Note xml for text source annotations
        Appends xml in notes list.
        Appends to the annotations list
        Called by: notes_xml
        Format:
        Annotation Note:
        <Note guid="0f758eeb-d61d-4e91-b250-79861c3869a6" modifyingUser="df241da2-bca0-4ad9-83c1-b89c98d83567"
        modifiedDateTime="2021-01-15T23:37:54Z" >
        <PlainTextContent>Memo for only title coding in regulation</PlainTextContent>
        <PlainTextSelection guid="d61907b2-d0d4-48dc-b8b7-5e4f7ae5faa6" startPosition="455" endPosition="596" />
        </Note>

        Inside <TextSource> is <NoteRef targetGUID="0f758eeb-d61d-4e91-b250-79861c3869a6"/>
        Links to the annotation detail.

        Args:
             ann: Dictionaries of anid, fid, pos0, pos1, memo, owner, date,  NoteRef_guid
        Return:
             a guid for a NoteRef
        """

        # Temporary hack fix for NoteRef_guid, unsure of the cuase so far, might be ajournal entry
        try:
            ann['NoteRef_guid']
        except KeyError:
            ann['NoteRef_guid'] = self.create_guid()

        xml = f'<Note guid="{ann["NoteRef_guid"]}" '
        xml += f'creatingUser="{self.user_guid(ann["owner"])}" '
        xml += f'creationDateTime="{self.convert_timestamp(ann["date"])}" >\n'
        xml += f"<PlainTextContent>{ann['memo']}</PlainTextContent>\n"
        guid = self.create_guid()
        xml += f'<PlainTextSelection guid="{guid}" startPosition="{ann["pos0"]}" '
        xml += f'endPosition="{ann["pos1"]}" />\n'
        xml += '</Note>\n'
        return xml

    def selection_guid(self, kind:str, id_:int) -> str:
        """ New guid for the selection of a coded segment, kept for the Links between coded segments.
        Args:
            kind : String ctid, imid or avid
            id_ : Integer id of the coded segment
        Return: guid """

        guid = self.create_guid()
        self.selection_guids[(kind, id_)] = guid
        return guid

    def links_xml(self) -> str:
        """ Links between coded segments, as Link elements between their selections.
        A Link has no place for the memo, coder, date and strength, they go in a Note that the Link refers to.
        Called by: project_xml, after sources_xml and before notes_xml

        Return: xml
        """

        cur = self.app.conn.cursor()
        cur.execute("select fromtype, fromid, totype, toid, ifnull(reltype,''), relstrength, ifnull(memo,''), date, "
                    "owner, direction from coded_links")
        xml = ""
        for row in cur.fetchall():
            origin = self.selection_guids.get((row[0], row[1]))
            target = self.selection_guids.get((row[2], row[3]))
            if origin is None or target is None:  # A coded segment that is not exported
                continue
            try:
                strength = float(row[5])
            except (TypeError, ValueError):
                strength = 0.0
            note_guid = self.create_guid()
            note = f'<Note guid="{note_guid}" name="{LINK_NOTE_NAME}{strength}" '
            note += f'creatingUser="{self.user_guid(row[8])}" '
            note += f'creationDateTime="{self.convert_timestamp(row[7])}" >\n'
            note += f"<PlainTextContent>{xml_escape(row[6])}</PlainTextContent>\n"
            note += '</Note>\n'
            self.link_notes.append(note)
            xml += f'<Link guid="{self.create_guid()}" name="{xml_attribute(row[4])}" '
            xml += f'direction="{LINK_DIRECTIONS.get(row[9], "OneWay")}" '
            xml += f'originGUID="{origin}" targetGUID="{target}">\n'
            xml += f'<NoteRef targetGUID="{note_guid}" />\n'
            xml += '</Link>\n'
        if xml == "":
            return ""
        return f"<Links>\n{xml}</Links>\n"

    def notes_xml(self) -> str:
        """ Get journal entries and store them as Notes.
        Collate note_xml list into final xml
        <Notes><Note></Note></Notes>
        Note xml requires a NoteRef in the source or case.
        Called by: project_xml

        Return: xml
        """

        # Get journal entries
        cur = self.app.conn.cursor()
        sql = "select name, jentry, date, owner from journal where jentry is not null"
        cur.execute(sql)
        j_results = cur.fetchall()
        if j_results == [] and self.annotations == [] and self.link_notes == []:
            return ""
        xml = '<Notes>\n'
        for j in j_results:
            xml += self.create_journal_note_xml(j)
        for ann in self.annotations:
            xml += self.create_annotation_note_xml(ann)
        xml += "".join(self.link_notes)
        xml += '</Notes>\n'
        return xml

    def cases_xml(self) -> str:
        """ Create xml for cases.
        Put case memo into description tag.
        Called by: project_xml
        Return: xml """

        xml = ''
        cur = self.app.conn.cursor()
        cur.execute("select caseid, name, ifnull(memo,''), owner, date from cases")
        result = cur.fetchall()
        transcript_cases = self.transcript_variable_cases_xml()
        if not result and transcript_cases == "":
            return xml
        xml = '<Cases>\n'
        for r in result:
            xml += f'<Case guid="{self.create_guid()}" '
            xml += f'name="{xml_attribute(r[1])}">\n'
            if r[2] != "":
                description = xml_escape(r[2])
                xml += f"<Description>{description}</Description>\n"
            else:
                xml += '<Description />\n'
            xml += self.case_variables_xml(r[0])
            xml += self.case_source_ref_xml(r[0])
            xml += '</Case>\n'
        xml += transcript_cases
        xml += '</Cases>\n'
        return xml

    def transcript_variable_cases_xml(self) -> str:
        """ File variables of a transcript are stored in a Case without a name, with one SourceRef.
        A Transcript element cannot hold VariableValue elements.
        Called by: cases_xml
        Return:
            xml string
        """

        xml = ""
        cur = self.app.conn.cursor()
        for s in self.sources:
            if not s['is_transcript']:
                continue
            cur.execute("select count(*) from attribute where attr_type='file' and id=? and ifnull(value,'') != ''",
                        [s['id']])
            if cur.fetchone()[0] == 0:
                continue
            xml += f'<Case guid="{self.create_guid()}">\n'
            xml += self.source_variables_xml(s['id'])
            xml += f'<SourceRef targetGUID="{s["guid"]}"/>\n'
            xml += '</Case>\n'
        return xml

    def get_case_links(self):
        """ Sort the case links into whole files and text segments.
        A whole file link has pos0 of zero and pos1 of zero or the text length.
        Each text segment gets the guid of its selection, for the Case SelectionRef.
        """

        self.case_files = {}
        self.case_segments = []
        cur = self.app.conn.cursor()
        cur.execute("select caseid, fid, pos0, pos1, owner, date from case_text order by caseid, fid, pos0")
        for row in cur.fetchall():
            source = None
            for s in self.sources:
                if s['id'] == row[1]:
                    source = s
                    break
            if source is None or source['element'] == "" or row[2] is None or row[3] is None:
                continue
            text_length = 0 if source['fulltext'] is None else len(source['fulltext'])
            pos1 = min(row[3], text_length)
            if row[2] == 0 and pos1 in (0, text_length):
                files = self.case_files.setdefault(row[0], [])
                if source not in files:
                    files.append(source)
            elif 0 <= row[2] < pos1:
                self.case_segments.append({'caseid': row[0], 'fid': row[1], 'pos0': row[2], 'pos1': pos1,
                                           'owner': row[4], 'date': row[5], 'guid': self.create_guid()})

    def variable_value_xml(self, name:str, value:str|None) -> str:
        """ Create the VariableValue xml for one attribute value.
        A numeric attribute with a value that is not a number is stored as text.
        Called by: case_variables_xml, source_variables_xml
        Return:
            xml string, empty if the attribute has no attribute type
        """

        guid = ''
        var_type = 'character'
        for v in self.variables:
            if v['name'] == name:
                guid = v['guid']
                var_type = v['type']
        if guid == '':
            return ""
        value = "" if value is None else str(value)
        xml = '<VariableValue>\n'
        xml += f'<VariableRef targetGUID="{guid}" />\n'
        if var_type == 'numeric' and DECIMAL_VALUE.fullmatch(value):
            xml += f"<FloatValue>{value.strip()}</FloatValue>\n"
        elif var_type == 'character' or value != '':
            xml += f"<TextValue>{xml_escape(value)}</TextValue>\n"
        xml += '</VariableValue>\n'
        return xml

    def case_variables_xml(self, caseid:int) -> str:
        """ Get the variables, name, type and value for this case and create xml.
        Case variables are stored like this:
        <VariableValue>
        <VariableRef targetGUID="51dc3bcd-5454-47ff-a4d6-ea699144410d" />
        <TextValue>20-29</TextValue>
        </VariableValue>

        Args:
            caseid integer
        Return:
             xml string for case variables
        """

        xml = ""
        cur = self.app.conn.cursor()
        sql = "select attribute.name, ifnull(value,'') from attribute where attr_type='case' and id=?"
        cur.execute(sql, (caseid,))
        attributes = cur.fetchall()
        for a in attributes:
            xml += self.variable_value_xml(a[0], a[1])
        return xml

    def case_source_ref_xml(self, caseid:int) -> str:
        """ SourceRef for each whole file of this case and SelectionRef for each text segment.
        Prepared with: get_case_links
        Called by: cases_xml
        Args:
            caseid Integer
        Return:
             xml String
        """

        xml = ''
        for s in self.case_files.get(caseid, []):
            xml += f'<SourceRef targetGUID="{s["guid"]}"/>\n'
        for segment in self.case_segments:
            if segment['caseid'] == caseid:
                xml += f'<SelectionRef targetGUID="{segment["guid"]}"/>\n'
        return xml

    def source_variables_xml(self, sourceid:int) -> str:
        """ Get the variables, name, type and value for this source and create xml.
        Source variables are stored like this:
        <VariableValue>
        <VariableRef targetGUID="51dc3bcd-5454-47ff-a4d6-ea699144410d" />
        <TextValue>20-29</TextValue>
        </VariableValue>

        Args:
        sourceid: Integer
        Return:
            xml String for case variables
        """

        xml = ""
        cur = self.app.conn.cursor()
        sql = "select attribute.name, value from attribute where attr_type='file' and id=?"
        cur.execute(sql, (sourceid,))
        attributes = cur.fetchall()
        for a in attributes:
            xml += self.variable_value_xml(a[0], a[1])
        return xml

    def sources_xml(self) -> str:
        """ Create xml for sources: text, pictures, pdf, audio, video.
         Also add selections to each source.

        Audio and video source file size:
        The maximum size in bytes allowed for an internal file is 2,147,483,647 bytes (2^31−1 bytes, or 2 GiB
        minus 1 byte). An exporting application must detect file size limit during export and inform the
        user.

        Internal files are identified in the path attribute of the source element by the
        URL naming scheme internal:// /Sources folder
        plainTextPath="internal://8e7fddfe‐db36‐48dc‐b464‐80c3a4decd90.txt"
        richTextPath="internal://6f35c6f2‐bd8f‐4f08‐ad49‐6d62cb8442a5.docx" >

        path="internal://361bcdb8‐7d11‐4343‐a4cd‐4130693eff76.png"

        currentPath="absolute://E:/Data/David/Video/Transana/Images/ch130214.gif" >

        External files are identified in the path attribute of the source element by the URL
        They can be relative to the basePath of the project
        path="relative:///DF370983‐F009‐4D47‐8615‐711633FA9DE6.m4a"
        basePath='//PROJECT/Sources'

        Or they can be Absolute paths - USE THIS APPROACH AS EASIER TO MANAGE
        path="absolute:///hiome/username/Documents/DF370983‐F009‐4D47‐8615‐711633FA9DE6.m4a"

        Audio and video source file size:
        The maximum size in bytes allowed for an internal file is 2,147,483,647 bytes (2^31−1 bytes, or 2 GiB
        minus 1 byte). An exporting application must detect file size limit during export and inform the
        user.

        Need to replace xml special characters in filenames
        e.g. & to &#038;

        Source types:
        Plain text, PDF
        Images must be jpeg or png

        Create an unzipped folder with a /Sources folder and project.qde xml document
        Then create zip wih suffix .qdpx

        Called by: project_xml

        Returns:
             xml String
        """

        # TODO after Coding: NoteRef and VariableValue for each Source element
        xml = ""
        for s in self.sources:
            guid = s['guid']  # Same guid as the Case SourceRef target
            # Text document
            if s['element'] == "TextSource":
                xml += '<TextSource '
                # Only declare a richTextPath for a genuine rich-text file (e.g. docx/odt/rtf).
                # For a plain-text source the "rich" file would be a .txt, which other software
                # (e.g. ATLAS.ti) tries to parse as rich text; it fails, loads an empty document
                # and rejects the whole import ("range start larger than document length").
                # In that case emit only plainTextPath, exactly as MAXQDA does.
                # Without the document file there is no rich text to refer to.
                rich_name = s['external'] if s['external'] is not None else s['filename']
                if rich_name is not None and not rich_name.lower().endswith('.txt'):
                    if s['external'] is not None:
                        xml += f'richTextPath="absolute://{xml_attribute(s["external"])}" '
                    elif s['document_file'] is not None:
                        # Internal filename is a guid identifier
                        xml += f'richTextPath="internal://{s["filename"]}" '
                # Internal filename is a guid identifier
                xml += f'plainTextPath="internal://{s["plaintext_filename"]}" '
                xml += f'creatingUser="{self.user_guid(s["owner"])}" '
                xml += f'creationDateTime="{self.convert_timestamp(s["date"])}" '
                xml += f'guid="{guid}" '
                xml += f'name="{xml_attribute(s["name"])}">\n'
                memo = xml_escape(s['memo'])
                if memo != "":
                    xml += f"<Description>{memo}</Description>\n"
                xml += self.text_selection_xml(s['id'])
                # REFI-QDA TextSourceType sequence requires NoteRef BEFORE VariableValue
                xml += self.note_ref_xml(s['id'])
                xml += self.source_variables_xml(s['id'])
                xml += '</TextSource>\n'
            # PDF document
            if s['element'] == "PDFSource":
                xml += '<PDFSource '
                if s['external'] is None:
                    # Internal filename is a guid identifier
                    xml += f'path="internal://{s["filename"]}" '
                else:
                    xml += f'path="absolute://{xml_attribute(s["external"])}" '
                xml += f'creatingUser="{self.user_guid(s["owner"])}" '
                xml += f'creationDateTime="{self.convert_timestamp(s["date"])}" '
                xml += f'guid="{guid}" '
                xml += f'name="{xml_attribute(s["name"])}">\n'
                memo = xml_escape(s['memo'])
                if memo != "":
                    xml += f"<Description>{memo}</Description>\n"
                # Coded areas over pages (code_image with pdf_page): without this they
                # were silently lost in REFI-QDA interchange.
                # REFI-QDA PDFSourceType sequence requires PDFSelection BEFORE Representation
                xml += self.pdf_selection_xml(s['id'])
                xml += f'<Representation guid="{self.create_guid()}" '
                # Internal filename is a guid identifier
                xml += f'plainTextPath="internal://{s["plaintext_filename"]}" '
                xml += f'creatingUser="{self.user_guid(s["owner"])}" '
                xml += f'name="{xml_attribute(s["name"])}">\n'
                xml += self.text_selection_xml(s['id'])
                xml += self.note_ref_xml(s['id'])
                xml += '</Representation>\n'
                xml += self.source_variables_xml(s['id'])
                xml += '</PDFSource>\n'
            # Images
            if s['element'] == "PictureSource":
                xml += '<PictureSource '
                xml += f'creatingUser="{self.user_guid(s["owner"])}" '
                xml += f'creationDateTime="{self.convert_timestamp(s["date"])}" '
                if s['external'] is None:
                    # Internal filename is a guid identifier
                    xml += f'path="internal://{s["filename"]}" '
                else:
                    xml += f'path="absolute://{xml_attribute(s["external"])}" '
                xml += f'guid="{guid}" '
                xml += f'name="{xml_attribute(s["name"])}" >\n'
                memo = xml_escape(s['memo'])
                if memo != '':
                    xml += f"<Description>{memo}</Description>\n"
                xml += self.picture_selection_xml(s['id'])
                xml += self.source_variables_xml(s['id'])
                xml += '</PictureSource>\n'
            # Audio
            if s['element'] == "AudioSource":
                xml += '<AudioSource '
                xml += f'creatingUser="{self.user_guid(s["owner"])}" '
                xml += f'creationDateTime="{self.convert_timestamp(s["date"])}" '
                if s['external'] is None:
                    # Internal filename is a guid identifier
                    xml += f'path="internal://{s["filename"]}" '
                else:
                    xml += f'path="absolute://{xml_attribute(s["external"])}" '
                xml += f'guid="{guid}" '
                xml += f'name="{xml_attribute(s["name"])}" >\n'
                memo = xml_escape(s['memo'])
                if memo != '':
                    xml += f"<Description>{memo}</Description>\n"
                xml += self.transcript_xml(s)
                xml += self.av_selection_xml(s['id'], 'Audio')
                xml += self.source_variables_xml(s['id'])
                xml += '</AudioSource>\n'
            # Video
            if s['element'] == "VideoSource":
                xml += '<VideoSource '
                xml += f'creatingUser="{self.user_guid(s["owner"])}" '
                xml += f'creationDateTime="{self.convert_timestamp(s["date"])}" '
                if s['external'] is None:
                    # Internal filename is a guid identifier
                    xml += f'path="internal://{xml_attribute(s["filename"])}" '
                else:
                    xml += f'path="absolute://{xml_attribute(s["external"])}" '
                xml += f'guid="{guid}" '
                xml += f'name="{xml_attribute(s["name"])}" >\n'
                memo = xml_escape(s['memo'])
                if memo != '':
                    xml += f"<Description>{memo}</Description>\n"
                xml += self.transcript_xml(s)
                xml += self.av_selection_xml(s['id'], 'Video')
                xml += self.source_variables_xml(s['id'])
                xml += '</VideoSource>\n'
        if xml == "":
            return xml
        return f"<Sources>\n{xml}</Sources>\n"

    def note_ref_xml(self, fid:int) -> str:
        """ NoteRef for each annotation of this text. The Note is created by notes_xml.
        Called by: sources_xml, transcript_xml
        Args:
            fid file id integer
        Return:
            xml string
        """

        xml = ""
        for a in self.annotations:
            if a['fid'] == fid:
                a['NoteRef_guid'] = self.create_guid()
                xml += f'<NoteRef targetGUID="{a["NoteRef_guid"]}" />\n'
        return xml

    def text_selection_xml(self, id_:int) -> str:
        """ Get and complete text selection xml.
        xml is in form:
        <PlainTextSelection><Description></Description><Coding><CodeRef/></Coding></PlainTextSelection>
        Called by: sources_xml
        Args:
            id_ file id integer
        Return:
            xml string
        """

        xml = ""
        sql = "select cid, seltext, pos0, pos1, owner, date, ifnull(memo,''), ctid from code_text "
        sql += "where fid=?"
        cur = self.app.conn.cursor()
        cur.execute(sql, [id_, ])
        results = cur.fetchall()
        for r in results:
            code_guid = self.code_guid(r[0])
            if code_guid != "":  # Need a coding for this selection
                xml += f'<PlainTextSelection guid="{self.selection_guid("ctid", r[7])}" '
                xml += f'startPosition="{r[2]}" '
                xml += f'endPosition="{r[3]}" '
                xml += f'name="{xml_attribute(r[1])}" '
                xml += f'creatingUser="{self.user_guid(r[4])}" '
                xml += f'creationDateTime="{self.convert_timestamp(r[5])}">\n'
                if r[6] != "":  # Description element comes before coding element
                    memo = xml_escape(r[6])
                    xml += f"<Description>{memo}</Description>\n"
                xml += f'<Coding guid="{self.create_guid()}" '
                xml += f'creatingUser="{self.user_guid(r[4])}" >\n'
                xml += f'<CodeRef targetGUID="{code_guid}" />\n'
                xml += '</Coding>\n'
                xml += '</PlainTextSelection>\n'
        # Text segments assigned to a case, the Case SelectionRef points to them
        for segment in self.case_segments:
            if segment['fid'] == id_:
                xml += f'<PlainTextSelection guid="{segment["guid"]}" '
                xml += f'startPosition="{segment["pos0"]}" '
                xml += f'endPosition="{segment["pos1"]}" '
                xml += f'creatingUser="{self.user_guid(segment["owner"])}" '
                xml += f'creationDateTime="{self.convert_timestamp(segment["date"])}" />\n'
        return xml

    def picture_selection_xml(self, id_:int) -> str:
        """ Get and complete picture selection xml.
        Called by: sources_xml
        <PictureSelection><Description></Description><Coding><CodeRef/></Coding></PictureSelection>
        Args:
            id_ is the source id
        Returns xml string
        """

        xml = ""
        sql = "select imid, cid, x1,y1, width, height, owner, date, ifnull(memo,'') from code_image "
        sql += "where id=?"
        cur = self.app.conn.cursor()
        cur.execute(sql, [id_, ])
        results = cur.fetchall()
        for r in results:
            code_guid = self.code_guid(r[1])
            if code_guid == "":  # Need a coding for this selection
                continue
            xml += f'<PictureSelection guid="{self.selection_guid("imid", r[0])}" '
            xml += f'firstX="{int(r[2])}" '
            xml += f'firstY="{int(r[3])}" '
            xml += f'secondX="{int(r[2] + r[4])}" '
            xml += f'secondY="{int(r[3] + r[5])}" '
            xml += f'name="{xml_attribute(r[8])}" '
            xml += f'creatingUser="{self.user_guid(r[6])}" '
            xml += f'creationDateTime="{self.convert_timestamp(r[7])}">\n'
            if r[8] != "":
                memo = xml_escape(r[8])
                xml += f"<Description>{memo}</Description>\n"
            xml += f'<Coding guid="{self.create_guid()}" '
            xml += f'creatingUser="{self.user_guid(r[6])}" >\n'
            xml += f'<CodeRef targetGUID="{code_guid}"/>\n'
            xml += '</Coding>\n'
            xml += '</PictureSelection>\n'
        return xml

    def pdf_selection_xml(self, id_:int) -> str:
        """
        Coded areas over PDF pages as PDFSelection elements (REFI-QDA).
        Coordinates in page points (top-left origin, page already rotated), the same
        convention QualCoder stores and displays them with; page is 0-based.
        Called by: sources_xml (PDFSource block).

        :param id_ is the source id
        :returns xml string
        """

        xml = ""
        sql = "select imid, cid, x1, y1, width, height, owner, date, memo, pdf_page " \
              "from code_image where id=? and pdf_page is not null"
        cur = self.app.conn.cursor()
        cur.execute(sql, [id_, ])
        results = cur.fetchall()
        for r in results:
            code_guid = self.code_guid(r[1])
            if code_guid == "":  # Need a coding for this selection
                continue
            memo_ = r[8] if r[8] is not None else ""
            xml += f'<PDFSelection guid="{self.selection_guid("imid", r[0])}" '
            xml += f'page="{int(r[9])}" '
            xml += f'firstX="{int(r[2])}" '
            xml += f'firstY="{int(r[3])}" '
            xml += f'secondX="{int(r[2] + r[4])}" '
            xml += f'secondY="{int(r[3] + r[5])}" '
            xml += f'name="{xml_attribute(memo_)}" '
            xml += f'creatingUser="{self.user_guid(r[6])}" '
            xml += f'creationDateTime="{self.convert_timestamp(r[7])}">\n'
            if memo_ != "":
                xml += f"<Description>{xml_escape(memo_)}</Description>\n"
            xml += f'<Coding guid="{self.create_guid()}" '
            xml += f'creatingUser="{self.user_guid(r[6])}" >\n'
            xml += f'<CodeRef targetGUID="{code_guid}"/>\n'
            xml += '</Coding>\n'
            xml += '</PDFSelection>\n'
        return xml

    def av_selection_xml(self, id_: int, mediatype:str) -> str:
        """ Get codings and complete av selection xml.
        Called by: sources_xml.
        Video Format:
        <VideoSelection end="17706" modifyingUser="AD68FBE7‐E1EE‐4A82‐A279‐23CC698C89EB"
        begin="14706" creatingUser="AD68FBE7‐E1EE‐4A82‐A279‐23CC698C89EB" creationDateTime="2018‐03‐
        27T19:34:32Z" modifiedDateTime="2018‐03‐27T19:34:55Z" guid="0EF270BA‐47AD‐4107‐B78F‐7697362BCA44"
        name="00:14.70 – 00:17.70">
        <Description></Description>
        <Coding creatingUser="AD68FBE7‐E1EE‐4A82‐A279‐23CC698C89EB"
        creationDateTime="2018‐03‐27T19:36:01Z" guid="04EBEC7D‐EAB4‐43FC‐8167‐ADB14F921143">
        <CodeRef targetGUID="9F43FE32‐C2CB‐4BA8‐B766‐A0734C826E49"/>
        </Coding>
        </VideoSelection>
        Args:
            id_ is the source id Integer
            mediatype : is the String of Audo or Video
        Return: xml String Audio or Video
        """

        xml = ""
        sql = "select avid, cid, pos0, pos1, owner, date, ifnull(memo,'') from code_av "
        sql += "where id=?"
        cur = self.app.conn.cursor()
        cur.execute(sql, [id_, ])
        results = cur.fetchall()
        for r in results:
            code_guid = self.code_guid(r[1])
            if code_guid == "":  # Need a coding for this selection
                continue
            xml += f'<{mediatype}Selection guid="{self.selection_guid("avid", r[0])}" '
            xml += f'begin="{int(r[2])}" '
            xml += f'end="{int(r[3])}" '
            xml += f'name="{xml_attribute(r[6])}" '
            xml += f'creatingUser="{self.user_guid(r[4])}" '
            xml += f'creationDateTime="{self.convert_timestamp(r[5])}">\n'
            if r[6] != "":
                memo = xml_escape(r[6])
                xml += f"<Description>{memo}</Description>\n"
            xml += f'<Coding guid="{self.create_guid()}" '
            xml += f'creatingUser="{self.user_guid(r[4])}" '
            xml += f'creationDateTime="{self.convert_timestamp(r[5])}">\n'
            xml += f'<CodeRef targetGUID="{code_guid}"/>\n'
            xml += '</Coding>\n'
            xml += f"</{mediatype}Selection>\n"
        return xml

    def transcript_xml(self, source: dict[str,Any]) -> str:
        """ Find any transcript of media source.
        Need to add timestamp synchpoints.
        Either PlainTextContent or plainTextPath MUST be filled, not both

        <Transcript>
        <Description></Description>
            <TranscriptSelection>
            <Description></Description>
            <Coding></Coding>
            <NoteRef></NoteRef>
            </TranscriptSelection>
        </Transcript>
        Called by: sources_xml
        ArgS:
            source  is this media source dictionary.
        Returns: xml String
        """

        xml = ""
        if source['av_text_id'] is None:
            return xml
        for t in self.sources:
            if t['id'] == source['av_text_id'] and t['element'] == "Transcript" and not t.get('transcript_exported'):
                t['transcript_exported'] = True  # Once, if two media files share a transcript
                # Internal filename is a guid identifier
                xml = '<Transcript plainTextPath="internal://'
                xml += xml_attribute(t['plaintext_filename']) + '" '
                xml += f'creatingUser="{self.user_guid(t["owner"])}" '
                xml += f'creationDateTime="{self.convert_timestamp(t["date"])}" '
                xml += f'guid="{t["guid"]}" '  # Same guid as a Case SourceRef target
                xml += f'name="{xml_attribute(t["name"])}" >\n'
                memo = xml_escape(t['memo'])
                if memo != "":
                    xml += f"<Description>{memo}</Description>\n"
                # Get and add xml for syncpoints
                sync_list = self.get_transcript_syncpoints(t)
                for s in sync_list:
                    xml += s[1]
                xml += self.get_transcript_selections(t, sync_list)
                xml += self.note_ref_xml(t['id'])
                xml += '</Transcript>\n'
                break
        return xml

    def get_transcript_selections(self, media: dict[str,Any], sync_list) -> str:
        """ Add transcript selections with syncpoints.
        Cannot accurately match the millisecond transcript selections used here as the
        syncpoint msecs are calculated from transcript textual timestamps.
        Start end character text positions are accurate.

        Format:
        <TranscriptSelection guid="ecdbd559‐e5d2‐45b4‐bb60‐54e2530de054" name="English Clip 1"
        fromSyncPoint="d7c91d8c‐77f6‐4058‐b21e‐010a157ba027" toSyncPoint="01809d1d‐40a9‐4941‐8685‐c5eafa9de319">
        <Description>English Clip Comment 1</Description>
        <Coding guid="f1d221e5‐fa3a‐4b9a‐865c‐7712cd428c62">
        <CodeRef targetGUID="d342cd5e‐52d1‐4894‐a342‐7d42ed947797" />
        </Coding>
        <Coding
        guid="ee856ef0‐6296‐4fd3‐8e5a‐5e3d202a145c">
        <CodeRef targetGUID="0bd904ef‐7dff‐47d6‐a94e‐f47e9134a596" />
        </Coding>
        </TranscriptSelection>
        Args:
            media dictionary containing id, name, owner, date, fulltext, memo, mediapath
            sync_list  list of guid, xml and char positions
        Return: xml for transcript selections
        """

        xml = ''
        sync_guids = {sp[2]: sp[0] for sp in sync_list}
        sql = "select pos0,pos1,cid,owner, date, ifnull(memo,''), ctid from code_text "
        sql += "where fid=? and pos0 is not null and pos1 is not null order by pos0"
        cur = self.app.conn.cursor()
        cur.execute(sql, [media['id'], ])
        results = cur.fetchall()
        for coded in results:
            code_guid = self.code_guid(coded[2])
            if code_guid == "":  # Need a coding for this selection
                continue
            xml += f'<TranscriptSelection guid="{self.selection_guid("ctid", coded[6])}" '
            xml += f'name="{xml_attribute(media["name"])}" '
            xml += f'fromSyncPoint="{sync_guids[coded[0]]}" '
            xml += f'toSyncPoint="{sync_guids[coded[1]]}" '
            xml += f'creatingUser="{self.user_guid(coded[3])}" '
            xml += f'creationDateTime="{self.convert_timestamp(coded[4])}">\n'
            if coded[5] != "":
                xml += f"<Description>{xml_escape(coded[5])}</Description>\n"
            xml += f'<Coding guid="{self.create_guid()}" >\n'
            xml += f'<CodeRef targetGUID="{code_guid}" />\n'
            xml += '</Coding>\n'
            xml += '</TranscriptSelection>\n'
        # Text segments assigned to a case, the Case SelectionRef points to them
        for segment in self.case_segments:
            if segment['fid'] == media['id']:
                xml += f'<TranscriptSelection guid="{segment["guid"]}" '
                xml += f'fromSyncPoint="{sync_guids[segment["pos0"]]}" '
                xml += f'toSyncPoint="{sync_guids[segment["pos1"]]}" />\n'
        return xml

    def get_transcript_syncpoints(self, media:dict[str,Any]):
        """
        Need to get all the transcription codings, start, end positions, code, coder.
        For each of these and create a syncpoint.
        Look through sll the textual timepoints to find the closest needed to create the syncpoints.
        The milliseconds syncs will be approximate only, based on the start and end media milliseconds and any
        in-text detected timestamps.
        Args:
            media dictionary containing id, name, owner, date, fulltext, memo, mediapath

        :return: list containing guid, syncpoint xml, character position
        """

        tps = self.get_transcript_timepoints(media)  # ordered list of charpos, msecs
        sql = "select pos0,pos1 from code_text where fid=? and pos0 is not null and pos1 is not null"
        cur = self.app.conn.cursor()
        cur.execute(sql, [media['id'], ])
        positions = {0}  # Starting syncpoint
        for r in cur.fetchall():
            positions.update(r)
        for segment in self.case_segments:
            if segment['fid'] == media['id']:
                positions.update((segment['pos0'], segment['pos1']))
        sync_list = []
        # One syncpoint for each text position, with the time of the closest timestamp before it
        for position in sorted(positions):
            msecs = 0
            for t in tps:
                if t[0] <= position:
                    msecs = t[1]
            guid = self.create_guid()
            xml = f'<SyncPoint guid="{guid}" position="{position}" timeStamp="{msecs}" />\n'
            sync_list.append([guid, xml, position])
        return sync_list

    def get_transcript_timepoints(self, media:dict[str,Any]):
        """ Get a list of starting/ending character positions and time in milliseconds
        from transcribed text file.
        Example formats:  [00:34:12] [45:33] [01.23.45] [02.34] #00:12:34.567#
        09:33:04,100 --> 09:33:09,600
        Converts hh mm ss to milliseconds with text positions for xml SyncPoint
        Format:
        <SyncPoint guid="c32d0ae1‐7f16‐4bbe‐93a1‐537e2dc0fb66"
        position="94" timeStamp="45000" />
        Args:
            media: Dictionary
        Return: list of time points as [character position, milliseconds]
        """

        text = media['fulltext']
        if text is None or len(text) == 0:
            return []

        mmss1 = r"\[[0-9]?[0-9]:[0-9][0-9]\]"
        hhmmss1 = r"\[[0-9][0-9]:[0-9][0-9]:[0-9][0-9]\]"
        mmss2 = r"\[[0-9]?[0-9]\.[0-9][0-9]\]"
        hhmmss2 = r"\[[0-9][0-9]\.[0-9][0-9]\.[0-9][0-9]\]"
        hhmmss_sss = r"#[0-9][0-9]:[0-9][0-9]:[0-9][0-9]\.[0-9]{1,3}#"  # allow for 1 to 3 msecs digits
        srt = r"[0-9][0-9]:[0-9][0-9]:[0-9][0-9],[0-9][0-9][0-9]\s-->\s[0-9][0-9]:[0-9][0-9]:[0-9][0-9],[0-9][0-9][0-9]"

        time_pos = [[0, 0]]
        for match in re.finditer(mmss1, text):
            stamp = match.group()[1:-1]
            s = stamp.split(':')
            try:
                msecs = (int(s[0]) * 60 + int(s[1])) * 1000
                time_pos.append([match.span()[0], msecs])
            except KeyError:
                pass
        for match in re.finditer(hhmmss1, text):
            stamp = match.group()[1:-1]
            s = stamp.split(':')
            try:
                msecs = (int(s[0]) * 3600 + int(s[1]) * 60 + int(s[2])) * 1000
                time_pos.append([match.span()[0], msecs])
            except KeyError:
                pass
        for match in re.finditer(mmss2, text):
            stamp = match.group()[1:-1]
            s = stamp.split('.')
            try:
                msecs = (int(s[0]) * 60 + int(s[1])) * 1000
                time_pos.append([match.span()[0], msecs])
            except KeyError:
                pass
        for match in re.finditer(hhmmss2, text):
            stamp = match.group()[1:-1]
            s = stamp.split('.')
            try:
                msecs = (int(s[0]) * 3600 + int(s[1]) * 60 + int(s[2])) * 1000
                time_pos.append([match.span()[0], msecs])
            except KeyError:
                pass
        for match in re.finditer(hhmmss_sss, text):
            # Format #00:12:34.567#
            stamp = match.group()[1:-1]
            text_hms = stamp.split(':')
            text_secs = text_hms[2].split('.')[0]
            text_msecs = text_hms[2].split('.')[1]
            # Adjust msecs to 1000's for 1 or 2 digit strings
            if len(text_msecs) == 1:
                text_msecs += "00"
            if len(text_msecs) == 2:
                text_msecs += "0"
            try:
                msecs = (int(text_hms[0]) * 3600 + int(text_hms[1]) * 60 + int(text_secs)) * 1000 + int(text_msecs)
                time_pos.append([match.span()[0], msecs])
            except KeyError:
                pass
        for match in re.finditer(srt, text):
            # Format 09:33:04,100 --> 09:33:09,600  skip the arrow and second time position
            stamp = match.group()[0:12]
            s = stamp.split(':')
            s2 = s[2].split(',')
            try:
                msecs = (int(s[0]) * 3600 + int(s[1]) * 60 + int(s2[0])) * 1000 + int(s2[1])
                time_pos.append([match.span()[0], msecs])
            except KeyError:
                pass

        # Get the end of text position to match to end of media, requires media length
        media_length = 0
        cur = self.app.conn.cursor()
        cur.execute("select mediapath from source where av_text_id=?", (media['id'],))
        # TODO what if linked media
        res = cur.fetchone()
        if not res:
            logger.warning(f"{media} mediapath not found for linked media")
            return time_pos
        media_path = res[0]
        if not(media_path.startswith("video:") or media_path.startswith("audio:")):
            media_path = self.app.project_path + media_path
        if vlc:
            try:
                instance = vlc.Instance()
                vlc_media = instance.media_new(media_path)
                vlc_media.parse()
                media_length = vlc_media.get_duration() - 1
                if media_length == -1:
                    media_length = 0
            except Exception as err:
                # Error: None type object is not subscriptable
                msg_ = f"{err}\nMedia: {media}\nMedia path: {media_path}"
                Message(self.app, _("A/V Media not found"), msg_, "warning").exec()
                logger.warning(msg_)
        else:
            msg_ = _("VLC not installed, final end character timepoint will be inaccurate")
            if not self.vlc_warning_shown:  # Once per export, not once per transcript
                self.vlc_warning_shown = True
                Message(self.app, _("VLC not found"), msg_, "warning").exec()
            logger.warning(msg_)
        time_pos.append([len(text) - 1, media_length])
        # Order the list by character positions
        time_pos = sorted(time_pos, key=itemgetter(0))
        return time_pos

    @staticmethod
    def text_file_encoding(text:str) -> str:
        """ Encoding for an exported plain text file.
        The import drops one BOM. A text that starts with the character U+FEFF is written with a BOM before it,
        so that character stays in the text and the positions do not move. """

        if text and text.startswith("\ufeff"):
            return "utf-8-sig"
        return "utf-8"

    @staticmethod
    def convert_timestamp(time_in:str) -> str:
        """ Convert yyyy-mm-dd hh:mm:ss to REFI-QDA yyyy-mm-ddThh:mm:ssZ
        I have found one instance of an underscore where the space should be.
        A missing date, or text that is not a date, is replaced with the current date and time. """

        time_in = str(time_in or "")
        try:
            datetime.datetime.strptime(f"{time_in[0:10]} {time_in[11:19]}", "%Y-%m-%d %H:%M:%S")
        except ValueError:
            try:
                datetime.datetime.strptime(time_in[0:10], "%Y-%m-%d")
                time_in = f"{time_in[0:10]} 00:00:00"
            except ValueError:
                time_in = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        return f"{time_in[0:10]}T{time_in[11:19]}Z"

    def get_sources(self):
        """ Add text sources, picture sources, pdf sources, audio sources, video sources.
        Add a .txt suffix to unsuffixed text sources.

        The filename below is also used for the richTextPath for INTERNAL text documents.
        Each text source also needs a plain text file with a separate unique guid..
        plainTextPath = guid + .txt and consists of fulltext

        Files over the 2GiB-1 size must be stored externally, these will be located in the
        qualcoder settings directory. They are not imported into QualCoder but must be linked as an external resource.
        Other files that are linked externally will hav ethe external key replaced with the absolute path.
        """

        self.sources = []
        cur = self.app.conn.cursor()
        cur.execute("SELECT id, name, fulltext, mediapath, ifnull(memo,''), owner, date, av_text_id FROM source")
        results = cur.fetchall()
        for r in results:
            guid = self.create_guid()
            suffix = "txt"
            if r[3] is not None:
                suffix = r[3].split('.')[-1]
            else:
                if '.' in r[1]:
                    suffix = r[1].split('.')[-1]
            if suffix == 'transcribed':  # Legacy
                suffix = 'txt'
            filename = guid + '.' + suffix

            plaintext_filename = None
            if r[2] is not None:
                plaintext_filename = self.create_guid() + ".txt"
            source = {'id': r[0], 'name': r[1], 'fulltext': r[2], 'mediapath': r[3],
                      'memo': r[4], 'owner': r[5], 'date': r[6], 'av_text_id': r[7], 'guid': guid,
                      'filename': filename, 'plaintext_filename': plaintext_filename,
                      'external': None}
            # external is an absolute path
            # Make it so that no media > 2Gb to be imported internally into the project
            if source['mediapath'] is not None:
                # fileinfo = os.stat(self.app.project_path + source['mediapath'])
                # f fileinfo.st_size >= 2147483647:
                if source['mediapath'][0:5] == 'docs:':
                    source['external'] = source['mediapath'][5:]
                if source['mediapath'][0:7] == 'images:':
                    source['external'] = source['mediapath'][7:]
                if source['mediapath'][0:6] in ('audio:', 'video:'):
                    source['external'] = source['mediapath'][6:]
            self.sources.append(source)
        # A transcript is exported inside its audio or video source, not as a text source
        transcript_ids = set()
        for s in self.sources:
            if s['av_text_id'] is not None and s['mediapath'] is not None \
                    and s['mediapath'][0:6] in ('/audio', 'audio:', '/video', 'video:'):
                transcript_ids.add(s['av_text_id'])
        for s in self.sources:
            s['is_transcript'] = s['id'] in transcript_ids and s['mediapath'] is None
            s['element'] = self.source_element_name(s)
            if s['element'] in ("TextSource", "PDFSource", "Transcript") and s['fulltext'] is None:
                s['fulltext'] = ""
                s['plaintext_filename'] = self.create_guid() + ".txt"
            # The document file of a text source, if it is in the project folder
            s['document_file'] = None
            if s['element'] == "TextSource" and s['external'] is None:
                document_name = s['name'] if s['mediapath'] is None else s['mediapath'][6:]
                document_file = os.path.join(self.app.project_path, 'documents', document_name)
                if os.path.isfile(document_file):
                    s['document_file'] = document_file

    @staticmethod
    def source_element_name(s:dict[str,Any]) -> str:
        """ The REFI-QDA element used to export a source.
        Return:
            TextSource, PDFSource, PictureSource, AudioSource, VideoSource or Transcript.
            An empty string if the source is not exported.
        """

        if s['is_transcript']:
            return "Transcript"
        mediapath = s['mediapath']
        if mediapath is None or mediapath[0:6] == '/docs/' or mediapath[0:5] == 'docs:':
            if s['name'][-4:].lower() == '.pdf':
                return "PDFSource"
            return "TextSource"
        if mediapath[0:7] in ('/images', 'images:'):
            return "PictureSource"
        if mediapath[0:6] in ('/audio', 'audio:'):
            return "AudioSource"
        if mediapath[0:6] in ('/video', 'video:'):
            return "VideoSource"
        return ""

    def get_users(self):
        """ Get all users and assign guid.
        QualCoder sqlite does not actually keep a separate list of users.
        Usernames are drawn from coded text, images and a/v."""

        self.users = []
        sql = "select distinct owner from code_image union select owner from code_text union \
        select owner from source union select owner from code_av"
        cur = self.app.conn.cursor()
        cur.execute(sql)
        result = cur.fetchall()
        for row in result:
            if row[0] is not None:
                self.users.append({'name': row[0], 'guid': self.create_guid()})

    def get_codes(self):
        """ get all codes and assign guid """

        self.codes = []
        cur = self.app.conn.cursor()
        cur.execute("select name, ifnull(memo,''), owner, date, cid, catid, color, supercid from code_name")
        result = cur.fetchall()
        for row in result:
            c = {'name': row[0], 'memo': row[1], 'owner': row[2], 'date': str(row[3]).replace(' ', 'T'),
                 'cid': row[4], 'catid': row[5], 'color': row[6], 'supercid': row[7], 'guid': self.create_guid()}
            xml = f'<Code guid="{c["guid"]}" '
            xml += f'name="{xml_attribute(c["name"])}" '
            xml += 'isCodable="true" '
            xml += f'color="{c["color"]}"'
            memo = xml_escape(c['memo'])
            if memo != "":
                xml += '>\n'
                xml += f"<Description>{memo}</Description>\n"
                xml += '</Code>\n'
            else:  # no description element, so wrap up code as <code />
                xml += ' />\n'
            c['xml'] = xml
            self.codes.append(c)

    def code_xml(self, code_):
        """ Recursive XML for a code and any sub-codes nested under it (supercid).
        A code with children is exported as <Code isCodable="true"> ... </Code>
        containing its child <Code> elements - valid REFI-QDA understood by other QDA software. """

        # Each code is exported once, this also stops a loop of parent codes
        if code_['cid'] in self.exported_cids:
            return ""
        self.exported_cids.add(code_['cid'])
        children = [c for c in self.codes if c.get('supercid') == code_['cid']]
        memo = xml_escape(code_['memo'])
        xml = f'<Code guid="{code_["guid"]}" '
        xml += f'name="{xml_attribute(code_["name"])}" '
        xml += 'isCodable="true"'
        if RGB_COLOR.fullmatch(str(code_['color'])):
            xml += f' color="{code_["color"]}"'
        if memo == "" and not children:
            xml += ' />\n'
            return xml
        xml += '>\n'
        if memo != "":
            xml += f"<Description>{memo}</Description>\n"
        for child in children:
            xml += self.code_xml(child)
        xml += '</Code>\n'
        return xml

    def get_categories(self):
        """ get categories and assign guid.
        examine is set to true and then to false when creating the xml through recursion.
        """

        self.categories = []
        cur = self.app.conn.cursor()
        cur.execute("select name, catid, owner, date, ifnull(memo,''), supercatid from code_cat")
        result = cur.fetchall()
        for row in result:
            self.categories.append({'name': row[0], 'catid': row[1], 'owner': row[2],
                                    'date': str(row[3]).replace(' ', 'T'), 'memo': row[4], 'supercatid': row[5],
                                    'guid': self.create_guid(), 'examine': True})

    def codebook_xml(self) -> str:
        """ Top level items are main categories and unlinked codes
        Create xml for codes and categories.
        codes within categories are does like this: <code><code></code></code>

        Returns: xml string
        """

        if not self.codes and not self.categories:
            return ""
        self.exported_cids = set()
        xml = '<CodeBook>\n'
        xml += '<Codes>\n'
        cats = copy(self.categories)

        # Add unlinked codes as top level items (codes without a category AND without a parent code)
        for code_ in self.codes:
            if code_['catid'] is None and code_.get('supercid') is None:
                xml += self.code_xml(code_)
        # Add top level categories
        for ca in cats:
            if ca['supercatid'] is None and ca['examine']:
                xml += self.category_xml(ca, cats)
        # Categories not reached have a missing parent or are in a loop, add them as top level items
        for ca in cats:
            if ca['examine']:
                xml += self.category_xml(ca, cats)
        # Codes not reached have a missing category or parent code, add them as top level items
        for code_ in self.codes:
            xml += self.code_xml(code_)
        xml += '</Codes>\n'
        xml += '</CodeBook>\n'
        return xml

    def category_xml(self, category:dict[str,Any], cats) -> str:
        """ Returns recursive xml of a category, with its codes and sub-categories.
        Args:
            category  the category dictionary
            cats  a list of categories
        Returns xml string
        """

        category['examine'] = False
        xml = f'<Code guid="{category["guid"]}" '
        xml += f'name="{xml_attribute(category["name"])}" '
        xml += 'isCodable="false">\n'
        memo = xml_escape(category['memo'])
        if memo != "":
            xml += f"<Description>{memo}</Description>\n"
        # Add codes in this category (each emits its own sub-codes recursively)
        for code_ in self.codes:
            if code_['catid'] == category['catid']:
                xml += self.code_xml(code_)
        xml += self.add_sub_categories(category['catid'], cats)
        xml += '</Code>\n'
        return xml

    def add_sub_categories(self, cid:int, cats) -> str:
        """ Returns recursive xml of the sub-categories of a category.
        Categories have isCodable=true in exports from other software.
        Args:
            cid  is this cid
            cats  a list of categories
        Returns xml string
        """

        xml = ""
        for c in cats:
            if c['examine'] and cid == c['supercatid']:
                xml += self.category_xml(c, cats)
        return xml

    def create_guid(self) -> str:
        """ Create globally unique guid for each component. 128-bit integer, 32 chars
        Format:
        ([0‐9a‐fA‐F]{8}‐[0‐9a‐fA‐F]{4}‐[0‐9a‐fA‐F]{4}‐[0‐9a‐fA‐F]{4}‐[0‐9a‐fA‐F]{12})|(backslash{[0‐9a‐fA‐F]{8}‐[0‐9a‐fA‐F]{4}‐[0‐9a‐fA‐F]{4}‐[0‐9a‐fA‐F]{4}‐[0‐9a‐fA‐F]{12}backslash})

        :returns guid string
        """

        v = uuid.uuid4().hex
        guid = "-".join([v[0:8], v[8:12], v[12:16], v[16:20], v[20:33]])
        duplicated = True
        while duplicated:
            duplicated = False
            if guid in self.guids:
                duplicated = True
            if duplicated:
                v = uuid.uuid4().hex
                guid = "-".join([v[0:8], v[8:12], v[12:16], v[16:20], v[20:33]])
        self.guids.add(guid)
        return guid

    def codebook_exchange_xml(self):
        """ See: https://www.qdasoftware.org/wp-content/uploads/2019/03/QDAS-XML-1-0.pdf
        GUID: 128-bit integer used to identify resources, globally unique
        lxml parser: error occurs when defining UTF-8 encoding in first line
        ValueError:
        Unicode strings with encoding declaration are not supported.
        Please use bytes input or XML fragments without declaration.
        """

        self.xml = '<?xml version="1.0" encoding="utf-8"?>\n'
        self.xml += '<CodeBook xmlns="urn:QDA-XML:codebook:1.0" '
        self.xml += 'xsi:schemaLocation="urn:QDA-XML:codebook:1.0 Codebook.xsd" '
        self.xml += 'origin="QualCoder" '
        self.xml += 'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        codebook = self.codebook_xml()
        if codebook == "":  # No codes or categories
            codebook = '<CodeBook>\n<Codes>\n</Codes>\n</CodeBook>\n'
        self.xml += codebook[10:]

    def xml_validation(self, xsd_type="codebook"):
        """ Verify that the XML complies with XSD.
        NOT USED could not get implementation of xmlschema to work
        See:
        https://stackoverflow.com/questions/299588/validating-with-an-xml-schema-in-python
        Arguments:
            1. file_xml: Input xml file
            2. file_xsd: xsd file which needs to be validated against xml
        Return:
            No return value
        """
        return True
