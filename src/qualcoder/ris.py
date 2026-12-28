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
import logging
import os
from pathlib import Path
import re
import rispy
import sqlite3
from PyQt6 import QtCore, QtWidgets

from .helpers import select_files_to_open
from .manage_references_import import ATTACHMENT_EXTENSIONS, ATTACHMENT_TAGS, SNAPSHOT_EXTENSIONS, \
    existing_reference_signatures, file_names_for_log, has_document, import_progress_dialog, is_web_address, \
    reference_signature, without_redundant_snapshots
from .text_decoding import decode_text_with_best_encoding

logger = logging.getLogger(__name__)

country_names = [
    "Afghanistan", "Albania", "Algeria", "Andorra", "Angola", "Antigua & Deps", "Argentina", "Armenia", "Australia",
    "Austria", "Azerbaijan", "Bahamas", "Bahrain", "Bangladesh", "Barbados", "Belarus", "Belgium", "Belize", "Benin",
    "Bhutan", "Bolivia", "Bosnia Herzegovina", "Botswana", "Brazil", "Brunei", "Bulgaria", "Burkina", "Burundi",
    "Cambodia", "Cameroon", "Canada", "Cape Verde", "Central African Republic", "Chad", "Chile", "China", "Colombia",
    "Comoros","Congo", "Costa Rica", "Croatia", "Cuba", "Cyprus", "Czech Republic", "Denmark", "Djibouti", "Dominica",
    "Dominican Republic", "East Timor", "Ecuador", "Egypt", "El Salvador", "Equatorial Guinea", "Eritrea", "Estonia",
    "Ethiopia", "Fiji", "Finland", "France", "Gabon", "Gambia", "Georgia", "Germany", "Ghana", "Greece", "Grenada",
    "Guatemala", "Guinea", "Guinea-Bissau", "Guyana", "Haiti", "Honduras", "Hungary", "Iceland", "India", "Indonesia",
    "Iran", "Iraq", "Ireland", "Israel", "Italy", "Ivory Coast", "Jamaica", "Japan", "Jordan", "Kazakhstan", "Kenya",
    "Kiribati", "North Korea", "South Korea", "Kosovo", "Kuwait", "Kyrgyzstan", "Laos", "Latvia", "Lebanon", "Lesotho",
    "Liberia", "Libya", "Liechtenstein", "Lithuania", "Luxembourg", "Macedonia", "Madagascar", "Malawi", "Malaysia",
    "Maldives", "Mali", "Malta", "Marshall Islands", "Mauritania", "Mauritius", "Mexico", "Micronesia", "Moldova",
    "Monaco", "Mongolia", "Montenegro", "Morocco", "Mozambique", "Myanmar", "Namibia", "Nauru", "Nepal",
    "Netherlands", "New Zealand", "Nicaragua", "Niger", "Nigeria", "Norway", "Oman", "Pakistan", "Palau", "Panama",
    "Papua New Guinea", "Paraguay", "Peru", "Philippines", "Poland", "Portugal", "Qatar", "Romania",
    "Russian Federation", "Rwanda", "St Kitts & Nevis", "St Lucia", "Saint Vincent & the Grenadines",
    "Samoa", "San Marino", "Sao Tome & Principe", "Saudi Arabia", "Senegal", "Serbia", "Seychelles", "Sierra Leone",
    "Singapore", "Slovakia", "Slovenia", "Solomon Islands", "Somalia", "South Africa", "South Sudan", "Spain",
    "Sri Lanka", "Sudan", "Suriname", "Swaziland", "Sweden", "Switzerland", "Syria", "Taiwan", "Tajikistan",
    "Tanzania", "Thailand", "Togo", "Tonga", "Trinidad & Tobago", "Tunisia", "Turkey", "Turkmenistan", "Tuvalu",
    "Uganda", "Ukraine", "United Arab Emirates", "United Kingdom", "United States", "Uruguay", "Uzbekistan",
    "Vanuatu", "Vatican City", "Venezuela", "Vietnam", "Yemen", "Zambia", "Zimbabwe"]


# Longest first, so 'Papua New Guinea' is matched before 'Guinea'.
COUNTRY_NAMES_LONGEST_FIRST = sorted(country_names, key=len, reverse=True)

REFERENCE_FILE_ATTRIBUTES = {'Ref_Authors': 'character', 'Ref_Title': 'character', 'Ref_Type': 'character',
                             'Ref_Year': 'numeric', 'Ref_Journal': 'character'}


def create_reference_file_attributes(app) -> list[str]:
    """ Create the Ref_ file attributes and their empty value for each file, where missing.
    Shared by the RIS and Zotero imports and by linking a reference to a file.
    Returns the names of the changed tables, for the project event. """

    names = list(REFERENCE_FILE_ATTRIBUTES)
    now_date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    owner = app.settings['codername']
    changed_tables = []
    cur = app.conn.cursor()
    try:
        cur.execute("select name from attribute_type where name in (?,?,?,?,?)", names)
        existing_types = {row[0] for row in cur.fetchall()}
        new_types = [(name, now_date, owner, "", 'file', REFERENCE_FILE_ATTRIBUTES[name])
                     for name in names if name not in existing_types]
        if new_types:
            cur.executemany("insert into attribute_type (name,date,owner,memo,caseOrFile, valuetype) values(?,?,?,?,?,?)",
                            new_types)
            changed_tables.append('attribute_type')
        cur.execute("select id from source")
        source_ids = [row[0] for row in cur.fetchall()]
        cur.execute("select id, name from attribute where name in (?,?,?,?,?)", names)
        existing_values = set(cur.fetchall())
        placeholders = [(name, source_id, now_date, owner) for source_id in source_ids for name in names
                        if (source_id, name) not in existing_values]
        if placeholders:
            # One batch and one commit, a commit per row is slow on large projects.
            cur.executemany("insert into attribute (name, attr_type, value, id, date, owner) values(?,'file','',?,?,?)",
                            placeholders)
            changed_tables.append('attribute')
        if changed_tables:
            app.conn.commit()
    except sqlite3.Error:
        app.conn.rollback()
        raise
    return changed_tables


def reference_year(value:str) -> str:
    """ Four digit year of a RIS or PubMed date, e.g. '2022 Nov 1' or '2022/11/01/'.
    Returns the stripped value when it has no four digit year. """

    match = re.search(r"\d{4}", value)
    return match.group(0) if match else value.strip()


class Ris:
    """ Load ris list of dictionaries.
        Format RIS to Vancouver or APA for display.
        References in RIS can be poorly created often due to how the researcher created them. """

    app = None
    refs = []

    def __init__(self, app):
        self.app = app

    def get_references(self, selected_ris:int|None=None):
        """ As list of dictionaries with risid and summary.
        Args:
            selected_ris: Integer risid
        """

        self.refs = []
        cur = self.app.conn.cursor()
        if not selected_ris:
            cur.execute("select risid, tag, longtag, value from ris order by risid, rowid")
        else:
            cur.execute("select risid, tag, longtag, value from ris where risid=? order by rowid", [selected_ris])
        # One query for all references, grouped here. A query per reference scans the table each time.
        rows_by_risid = {}
        for row in cur.fetchall():
            rows_by_risid.setdefault(row[0], []).append(row[1:])
        # May be empty if selected_ris is incorrect or no references present
        for risid, ris_result in rows_by_risid.items():
            ref = {'risid': risid}
            details = str(risid) + " "
            jnl_or_secondary_title = ""
            for tpl in ris_result:
                ref[tpl[0]] = tpl[2]
                ref[tpl[1]] = tpl[2]
                details += f"{tpl[0]} - {tpl[1]} - {tpl[2]}\n"
                if tpl[0] == 'JO':
                    jnl_or_secondary_title = tpl[2]
                if jnl_or_secondary_title == "" and tpl[0] == 'JF':
                    jnl_or_secondary_title = tpl[2]
                if jnl_or_secondary_title == "" and tpl[0] == 'T2':
                    jnl_or_secondary_title = tpl[2]
            ref['details'] = details
            ref['journal_or_secondary'] = jnl_or_secondary_title
            # This is use in Manage files display
            ref['journal_vol_issue'] = jnl_or_secondary_title + " "
            # Volume and issue
            volume = None
            issue = None
            ref['volume'] = ""
            ref['issue'] = ""
            for tpl in ris_result:
                if 'VL' in tpl:
                    volume = tpl[2]
                    ref['volume'] = tpl[2]
                if volume is None and 'VO' in tpl:
                    volume = tpl[2]
                    ref['volume'] = tpl[2]
                if 'IS' in tpl:
                    issue = tpl[2]
                    ref['issue'] = tpl[2]
            if volume and issue:
                ref['journal_vol_issue'] += f"{volume} ({issue})"
            # Without these defaults, a reference lacking title or type broke get_data, tooltips
            # and the manager's sorts (KeyError on ref['TI'] / ref['TY']).
            if 'TI' not in ref:
                ref['TI'] = ""
            if 'TY' not in ref:
                ref['TY'] = ""
            if 'PY' not in ref:
                ref['PY'] = ""
            if 'authors' not in ref:
                ref['authors'] = ""
            if 'keywords' not in ref:
                ref['keywords'] = ""
            ref['vancouver'], ref['apa'] = self.format_vancouver_and_apa(ref)
            self.refs.append(ref)

    def format_vancouver_and_apa(self, ref:dict[str,str]):
        """ Format items in list for display as Vancouver style and APA style.
            Vancouver:
            Title.  authors (or editor)
            journal name, year, date, volume, issue, pages
            publisher (and place) issn, url
            APA:
            authors (year). title, journal volume issue (page numbers) URL
        Args:
            ref : Dictionary
         """

        title = ""
        authors = ""
        published_year = ""
        periodical_name = ""
        volume = None
        issue = None
        editor = None
        translator = None
        edition = None
        pages = None
        end_page = None
        publisher = None
        issn = None
        url = None
        doi = None

        # Get the first title based on this order
        for tag in ("TI", "T1", "ST", "TT"):
            try:
                title = ref[tag] if ref[tag].endswith(".") else f"{ref[tag]}."
                title += "\n"
                break
            except KeyError:
                pass
        authors = reference_authors(ref)
        if authors != "":
            authors += "\n"
        # Editors and translators
        editors = reference_editors(ref)
        translators = "" if ref.get('TY', "") in types_without_translator_tag else ref.get('A4', "")
        editors_label = "Eds." if ";" in editors else "Ed."
        if editors:
            editor = f"{'Editors' if ';' in editors else 'Editor'}: {editors} \n"
        if translators:
            translator = f"{'Translators' if ';' in translators else 'Translator'}: {translators} \n"
        # Publication year
        if 'PY' in ref:
            published_year = ref['PY']
        if published_year == "" and 'Y1' in ref:
            published_year = ref['Y1']
        # Publisher
        if 'PB' in ref:
            publisher = ref['PB']
            if 'PP' in ref:
                publisher += f" {ref['PP']}"
        # ISSN
        if 'SN' in ref:
            issn = f"ISSN: {ref['SN']}"
        # Journal name, T2 tag is often used for this
        for tag in ("JO", "JF", "T2", "JA", "J1", "J2"):
            try:
                if periodical_name == "":
                    periodical_name = f"{ref[tag]} "
                    continue
            except KeyError:
                pass
        # Edition
        if 'ET' in ref:
            edition = ref['ET']
        # Volume and issue
        if 'VL' in ref:
            volume = f" Vol.{ref['VL']}"
        if volume is None and 'VO' in ref:
            volume = " Vol." + ref['VO']
        if 'IS' in ref:
            issue = ref['IS']
        volume_and_or_issue = ""
        if volume and issue:
            volume_and_or_issue = volume + f"({issue}) "
        if volume is None and issue:
            volume_and_or_issue += " " + issue + " "
        if volume_and_or_issue == "" and edition:
            volume_and_or_issue = "Edn. " + edition
        # Pages
        if 'SP' in ref:
            pages = ref['SP']
        if 'EP' in ref:
            end_page = ref['EP']
        if pages and end_page is not None:
            pages += "-" + end_page
        if pages:
            pages = " pp." + pages
            pages = pages.strip()
        # URL
        if 'UR' in ref:
            url = ref['UR']
            if 'Y2' in ref:
                url += f" Accessed: {ref['Y2']}"
        if 'DO' in ref:
            doi = f"doi: {ref['DO']}"

        # Wrap up Vancouver style reference
        vancouver = title + authors
        if editor:
            vancouver += editor
        if translator:
            vancouver += translator
        # Periodicals
        vancouver += periodical_name + published_year + " " + volume_and_or_issue
        if pages:
            vancouver += pages
        vancouver += "\n"
        # Other published
        if publisher:
            vancouver += publisher + " "
        # Extra information
        if issn:
            vancouver += issn + "\n"
        # Links
        if url:
            vancouver += url + "\n"
        if doi:
            vancouver += doi
        # Clean up
        vancouver = vancouver.replace("  ", " ")
        vancouver = vancouver.strip()

        # Wrap up APA style, American Psychological Association reference style v 7
        # authors(year).title, journal volume issue(page numbers) URL
        apa = authors.replace(";", ",")
        apa_editors = editors.replace(";", ",")
        if apa == "" and apa_editors:  # Edited work: the editors take the place of the authors
            apa, apa_editors = f"{apa_editors} ({editors_label}).", ""
        apa += " "
        if published_year != "":
            apa += f"({published_year}). "
        # Editors of the book a chapter is in go before the book title, other editors and translators
        # after the title: Title (K. Kukil, Ed.).
        in_book = ref.get('TY', "") in editor_tags_in_book and periodical_name != ""
        credits = []
        if apa_editors and not in_book:
            credits.append(f"{apa_editors}, {editors_label}")
        if translators:
            credits.append(f"{translators.replace(';', ',')}, Trans.")
        if title != "":
            apa_title = self.apa_title(title)
            if credits:
                apa_title = f"{apa_title.rstrip('.')} ({'; '.join(credits)})."
            apa += apa_title
        if in_book and apa_editors:
            apa += f" In {apa_editors} ({editors_label}), "
        if periodical_name != "":
            apa += f"{periodical_name}, "
        if volume_and_or_issue != "":
            apa += f"{volume_and_or_issue}. "
        if pages:
            apa += f"({pages})"
        if url is not None:
            apa += f" {url}"
        if doi is not None:
            apa += f" {doi}"
        # Clean up
        apa = apa.replace(" ,", ",")
        apa = apa.replace(" .", ".")
        apa = apa.replace("  ", " ")
        apa = apa.strip()
        return vancouver, apa

    def apa_title(self, title:str) -> str:
        """ APA 7 Sentence case. And after . : -
         Keep names Titled - not easy to do, but have added country names. """

        if title == "":
            return ""
        text_list = title.split()
        # Ignore the first word, should be sentence case already.
        for i in range(1, len(text_list)):
            # Keep uppercase acronyms as is, and keep Sentence case after . : -
            if len(text_list[i]) > 1 and text_list[i].isupper():
                continue
            if text_list[i - 1][-1] in ('.', ':', '-'):
                text_list[i] = text_list[i].capitalize()
                continue
            text_list[i] = text_list[i].lower()
        apa_title = " ".join(text_list)
        # Find and capitalise country names
        for country_name in COUNTRY_NAMES_LONGEST_FIRST:
            if country_name.lower() in apa_title:
                # Whole words, also with a demonym ending (indian), not inside a word (woman).
                apa_title = re.sub(rf"\b{re.escape(country_name.lower())}(?=(?:n|s|ns|an|ans|ian|ians|i|is)?\b)",
                                   country_name, apa_title)
        return apa_title


class RisImport:
    """ Import an RIS format bibliography and store in database.
    References in RIS can be poorly created often due to how the researcher created them.
    Also, get PubMed Nbib file and convert to RIS to import.

    Create these variables for the sources
    Ref_Type (Type of Reference) – character variable
    Ref_Author (authors list) – character
    Ref_Title – character
    Ref_Year (of publication) – numeric
    Ref_journal
    """

    def __init__(self, app, parent_text_edit, refs_dialog=None):
        """ Args:
            refs_dialog: DialogReferenceManager, used for the preview dialog, duplicate detection
                and attachment import. Without it, everything is imported without asking.
        """

        self.app = app
        self.parent_text_edit = parent_text_edit
        self.refs_dialog = refs_dialog
        imports = select_files_to_open(self.app, _('Select RIS or NBIB references file'),
                                       "(*.ris *.RIS *.nbib *.NBIB *.txt)")
        if imports:
            self.import_ris_files(imports)

    def _emit_project_table_changes(self, tables):
        """Notify other open dialogs about changed project tables."""

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def create_file_attributes(self):
        """ Creates the attributes for Ref_Authors, Ref_Title, Ref_Type, Ref_Year, Ref_Journal
        and their empty value for each file. """

        changed_tables = create_reference_file_attributes(self.app)
        self.app.delete_backup = False
        if changed_tables:
            self._emit_project_table_changes(changed_tables)

    def import_ris_files(self, file_paths):
        """
        Reads the .ris/.nbib files and opens the import dialog to choose which references to
        import. Inserts only the chosen ones and links all their attachments (if requested).
        Without the reference manager dialog, every reference not yet in the project is
        imported, without attachments.
        Args:
            file_paths: List of String
        """

        files = []
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            for original_path in file_paths:
                converted_path = None  # Temporary ris file of a PubMed file
                try:
                    if self._is_pubmed_file(original_path):
                        converted_path = self.nbib_to_ris(original_path)
                    rows, skipped_records = self._read_references(converted_path or original_path,
                                                                  str(Path(original_path).parent), len(files))
                except Exception as err:
                    # rispy raises KeyError and others on malformed records, e.g. loose text after TY.
                    logger.warning(f"References file not read: {original_path} : {err!r}")
                    self.parent_text_edit.append(_("The references file could not be read: ") + original_path +
                                                 "\n========")
                    continue
                finally:
                    if converted_path is not None:
                        converted_path.unlink(missing_ok=True)
                if skipped_records:
                    self.parent_text_edit.append(_("Records skipped, no TY line: ") +
                                                 f"{skipped_records} ({Path(original_path).name})")
                if not rows:
                    self.parent_text_edit.append(_("No references found in: ") + original_path + "\n========")
                    continue
                files.append({"name": Path(original_path).name, "path": original_path, "rows": rows})
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if not files:
            return

        existing_sigs = self.project_signatures()
        if self.refs_dialog:
            from .manage_references_import import DialogRisImport
            dialog = DialogRisImport(self.app, self.refs_dialog, existing_sigs, files)
            accepted = dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted
            chosen = sorted(dialog.chosen_rows(), key=lambda row: row["id"])  # File order
            want_attachments = dialog.import_attachments()
            dialog.deleteLater()  # One per import, not kept.
            if not accepted:
                return
        else:
            # No dialog: everything that is not a duplicate
            chosen = []
            want_attachments = False
            for file_ in files:
                for row in file_["rows"]:
                    if row["signature"] and row["signature"] in existing_sigs:
                        continue
                    chosen.append(row)
                    if row["signature"]:
                        existing_sigs.add(row["signature"])
        if not chosen:
            return
        self.create_file_attributes()

        # Insert the chosen references, one commit.
        cur = self.app.conn.cursor()
        cur.execute("select coalesce(max(risid), 0) from ris")
        max_risid = cur.fetchone()[0]
        pairs = []  # (risid, [attachment paths]).
        try:
            for row in chosen:
                max_risid += 1
                for tag, longtag, value in row["triples"]:
                    cur.execute("insert into ris (risid,tag,longtag,value) values (?,?,?,?)",
                                [max_risid, tag, longtag, value])
                pairs.append((max_risid, row["attachment_paths"]))
            self.app.conn.commit()
        except (sqlite3.Error, UnicodeError) as err:
            self.app.conn.rollback()  # All or nothing
            logger.warning(f"References import failed: {err}")
            self.parent_text_edit.append(_("References not imported: ") + str(err) + "\n========")
            return
        new_entries = len(pairs)
        self._emit_project_table_changes(['ris'])
        if self.refs_dialog:
            self.refs_dialog.get_data()

        # Link all attachments of each chosen reference if requested; repeated names become
        # numbered copies.
        linked = 0
        failed = []  # Attachments that could not be read.
        if want_attachments and self.refs_dialog:
            to_link = [(risid, paths) for risid, paths in pairs if paths]
            total = sum(len(paths) for _risid, paths in to_link)
            if total:
                first_name = Path(to_link[0][1][0].replace("\\", "/")).name
                progress = import_progress_dialog(self.refs_dialog, total, first_name)
                done = 0
                try:
                    for risid, paths in to_link:
                        for path_ in paths:
                            QtWidgets.QApplication.processEvents()
                            done += 1
                            progress.setValue(done)
                            progress.setLabelText(Path(path_.replace("\\", "/")).name)
                            try:
                                fid = self.refs_dialog._import_attachment_file(path_, progress,
                                                                               notify=False)
                                if fid is not None:
                                    # No event and no table reload per file: once after the batch
                                    self.refs_dialog.link_reference_to_files(risid, fid, notify=False,
                                                                             refresh=False)
                            except Exception as err:  # One file must not stop the batch
                                logger.warning(f"Attachment not imported: {path_} : {err}")
                                self.app.conn.rollback()
                                fid = None
                            if fid is None:
                                failed.append(path_)
                                continue
                            linked += 1
                finally:
                    # No autoClose: close it, in a finally so a failure midway does not leave the
                    # bar stuck on screen.
                    progress.close()
                    progress.deleteLater()
            if linked > 0 and getattr(self.app, "project_events", None) is not None:
                # One event for the whole attachment batch, not one per file
                self.app.project_events.emit_table_changes(['source', 'attribute'], source=None)
            self.refs_dialog.get_data()

        msg = _("Bibliography loaded from: ") + ", ".join(file_["path"] for file_ in files) + "\n"
        msg += _("References imported: ") + str(new_entries)
        if want_attachments:
            msg += "\n" + _("Attachments linked: ") + str(linked)
            # What did not make it is reported, instead of vanishing without a trace.
            if failed:
                msg += "\n" + _("Attachments not imported: ") + str(len(failed)) + file_names_for_log(failed)
        # Files of the references imported, when attachments were asked for or none was found to ask
        none_found = not any(row["attachment_paths"] for file_ in files for row in file_["rows"])
        not_found = [value for row in chosen for value in row["missing_attachments"]]
        if not_found and (want_attachments or none_found):
            msg += "\n" + _("Attachment files not found: ") + str(len(not_found)) + file_names_for_log(not_found)
        self.parent_text_edit.append(msg + "\n========")

    def _read_references(self, ris_path, attachments_dir, file_index):
        """
        Reads a RIS file into reference rows for the import dialog. A reference may have several
        attachments (e.g. PDF and EPUB, or two L1 lines); all of them are kept.
        Args:
            ris_path: RIS file to read, String
            attachments_dir: folder that relative attachment paths start from, String
            file_index: position of the file among the files being imported, Integer
        Returns:
            List of rows. A row is a dict with the keys the dialog shows plus triples [(tag, longtag,
            value)], attachment_paths, and missing_attachments (values of files not found).
            Number of records left out for having no TY line, Integer
        """

        # List tags: rispy defaults plus the link tags (attachments) and author addresses, so
        # repeated lines are captured as a list instead of rispy keeping only the first one.
        default_list_tags = getattr(rispy.RisParser, "DEFAULT_LIST_TAGS",
                                    ['A1', 'A2', 'A3', 'A4', 'AU', 'KW', 'N1', 'UR'])
        list_tags = list(default_list_tags) + list(ATTACHMENT_TAGS) + ['AD']
        longtag_to_tag = dict((v, k) for k, v in rispy.TAG_KEY_MAPPING.items())
        # Older reference managers write ris files in the Windows encoding, not in UTF-8
        text = decode_text_with_best_encoding(ris_path, trust_language=False)[0]
        # rispy fails on a blank line after TY, and merges or drops a record that lacks its ER line.
        lines = []
        record_open = False
        for line in text.splitlines():
            if not line.strip():
                continue
            if line.startswith("TY  -"):
                if record_open:
                    lines.append("ER  - ")
                record_open = True
            elif line.startswith("ER  -"):
                record_open = False
            lines.append(line)
        if record_open:
            lines.append("ER  - ")
        entries = rispy.loads("\n".join(lines), list_tags=list_tags)
        # rispy drops a record without TY.
        skipped_records = max(sum(line.startswith("ER  -") for line in lines) - len(entries), 0)
        rows = []
        pending = []  # (row, raw value) of attachments that are not at their path
        for entry in entries:
            entry.pop('id', None)
            # Of the tags rispy has no name for, editors (ED) and files (L3) are kept
            unknown_tags = entry.pop('unknown_tag', None) or {}
            fields = [(longtag_to_tag.get(longtag), longtag, raw) for longtag, raw in entry.items()]
            fields += [(tag, "", unknown_tags[tag]) for tag in ("ED", "L3") if unknown_tags.get(tag)]
            triples = []  # For the ris table.
            attach_values = []  # Individual attachment values.
            for tag, longtag, raw in fields:
                if not tag:
                    continue  # Unknown tag: skip the field.
                # Collect each attachment separately (do not join). Detection is by link TAG, not
                # by long name: Zotero writes PDFs in L1 and EPUBs in L4, whose long name is
                # 'figure'. No extension filter here either: the raw value may carry spaces,
                # description suffixes or URL escapes.
                if tag in ATTACHMENT_TAGS:
                    for v in (raw if isinstance(raw, list) else [raw]):
                        if isinstance(v, str) and v.strip():
                            attach_values.append(v)
                # Join lists for the ris table.
                value = "; ".join(str(x) for x in raw) if isinstance(raw, list) else raw
                if not isinstance(value, str):
                    continue
                triples.append((tag, longtag, value))
            if all(tag == "TY" for tag, _longtag, _value in triples):
                continue  # Nothing but the reference type.
            tagvals = {}
            for tag, _longtag, value in triples:
                tagvals.setdefault(tag, value)
            # The editors of an edited work when it has no authors, as Zotero shows it
            names = tagvals.get('AU') or tagvals.get('A1') or reference_editors(tagvals)
            authors = [a.strip() for a in names.split(";") if a.strip()]
            creator = authors[0].split(",")[0].strip() if authors else ""
            if len(authors) > 1:
                creator += " et al."
            year = re.search(r"\d{4}", tagvals.get('PY') or tagvals.get('Y1') or "")
            type_code = tagvals.get('TY', "")
            row = {"id": (file_index, len(rows)),
                   "title": tagvals.get('TI') or tagvals.get('T1') or tagvals.get('ST') or _("(untitled)"),
                   "creator": creator, "year": year.group(0) if year else "",
                   "type": ref_types.get(type_code, type_code), "attachment": "",
                   "signature": reference_signature([(t, v) for t, _lt, v in triples]),
                   "triples": triples, "attachment_paths": [], "missing_attachments": []}
            rows.append(row)
            # Attachments found at the path written in the file, without repeating paths
            if self.refs_dialog:
                for v in attach_values:
                    p = self.refs_dialog._resolve_attachment_path(v, attachments_dir)
                    if p and p not in row["attachment_paths"]:
                        row["attachment_paths"].append(p)
                    elif p is None and not is_web_address(v):  # A web link is not a missing file
                        pending.append((row, v))

        # The rest by file name, never a file that another reference cites by its own path
        if pending:
            paths_by_name = self._files_by_name(attachments_dir)
            claimed_paths = set(path_ for row in rows for path_ in row["attachment_paths"])
            for row, value in pending:
                found = self.refs_dialog._find_attachment_by_name(value, paths_by_name, claimed_paths)
                if found is None:
                    row["missing_attachments"].append(value)
                    continue
                row["attachment_paths"].append(found)
                claimed_paths.add(found)
        for row in rows:
            if has_document(row["attachment_paths"]):  # A missing snapshot would have been left out anyway
                row["missing_attachments"] = [value for value in row["missing_attachments"]
                                              if not value.strip().lower().endswith(SNAPSHOT_EXTENSIONS)]
            row["attachment_paths"] = without_redundant_snapshots(row["attachment_paths"])
            # Attachment column: the file types, each once ("PDF, EPUB")
            extensions = []
            for path_ in row["attachment_paths"]:
                extension = Path(path_.replace("\\", "/")).suffix[1:].upper()
                if extension not in extensions:
                    extensions.append(extension)
            row["attachment"] = ", ".join(extensions)
        return rows, skipped_records

    def _files_by_name(self, folder, max_depth=4):
        """
        Files under a folder that can be imported as attachments, grouped by name. The depth is
        limited: the folder of the .ris may be a whole documents folder.
        Args:
            folder: String
            max_depth: levels of subfolders looked into, Integer
        Returns:
            Dictionary of lowercase file name and the list of paths with that name
        """

        paths_by_name = {}
        base_depth = folder.rstrip("/\\").count(os.sep)
        for root, dirs, names in os.walk(folder):
            if root.count(os.sep) - base_depth >= max_depth:
                dirs[:] = []
            for name in names:
                if name.lower().endswith(ATTACHMENT_EXTENSIONS):
                    paths_by_name.setdefault(name.lower(), []).append(os.path.join(root, name))
        return paths_by_name

    def project_signatures(self):
        """
        Signatures already in the project.
        """

        if self.refs_dialog:
            return self.refs_dialog._existing_reference_signatures()
        return existing_reference_signatures(self.app.conn)

    def entry_exists(self, entry):
        """
        Check if this entry already exists in the project. Signature based detection
        (title|year|authors), tolerant to accents, punctuation, case, and to the imported
        reference carrying more or fewer fields than the stored one. The previous version
        required ALL fields to match and ran one query per field, so a single differing datum
        (or an added DOI) made it look new. A reference without a title has no signature and
        counts as new.
        Args:
            entry: dictionary of longtag and value, as returned by rispy
        Returns:
            Boolean
        """

        longtag_to_tag = dict((v, k) for k, v in rispy.TAG_KEY_MAPPING.items())
        pairs = []
        for longtag, raw in entry.items():
            tag = longtag_to_tag.get(longtag)
            if not tag:
                continue
            value = "; ".join(str(x) for x in raw) if isinstance(raw, list) else raw
            if isinstance(value, str):
                pairs.append((tag, value))
        sig = reference_signature(pairs)
        if not sig:
            return False
        return sig in self.project_signatures()

    def nbib_to_ris(self, nbib_filepath):
        """ Create a temporary ris file from the PubMed nbib file.
         Stored in .qualcoder """

        ris_lines = []
        for record in self._read_nbib_records(nbib_filepath):
            record_lines = self._nbib_record_to_ris(record)
            if len(record_lines) > 1:  # More than the type line
                ris_lines += record_lines + ["ER  - ", ""]
        ris_file_path = Path(self.app.confighome) / "temp_nbib_to_ris.ris"
        with open(ris_file_path, "w", encoding="utf-8") as ris_data_file:
            ris_data_file.write("\n".join(ris_lines) + "\n")
        return ris_file_path

    def _nbib_record_to_ris(self, record):
        """ One PubMed or ERIC record as ris lines, without the end of record line.
        Args:
            record: List of [tag, value]
        Returns:
            List of String """

        values = {}
        for tag, value in record:
            if value:
                values.setdefault(tag, []).append(value)
        title = values.get("TI", [""])[0]
        translated_title = ""
        in_brackets = re.fullmatch(r"\[(.+)\]\.?", title)
        if in_brackets and "TT" in values:
            # Not in English: PubMed gives the title translated, in brackets, and the original in TT
            title, translated_title = values["TT"][0], in_brackets.group(1)
        book_title = values.get("BTI", [""])[0]
        container_title = values.get("JT", [""])[0]
        publisher = values.get("PB", [""])[0]
        eric_number = next((id_ for id_ in values.get("OID", []) if re.fullmatch(r"E[JD]\d+", id_)), "")
        reference_type = self._nbib_reference_type(values.get("PT", []), bool(title), bool(book_title),
                                                    eric_number.startswith("EJ"))
        if reference_type == "CHAP":
            container_title = book_title or container_title
        elif reference_type == "BOOK":
            title = title or book_title
        if reference_type in ("BOOK", "RPRT", "THES"):
            # ERIC writes the publisher, institution or thesis archive where a journal goes
            university = re.search(r",\s*([^,]+ University)", values.get("SO", [""])[0])
            if reference_type == "THES" and university:
                publisher = university.group(1)
            publisher, container_title = publisher or container_title, ""
        ris_lines = ["TY  - " + reference_type]
        if title:
            if title.endswith(".") and not title.endswith(".."):
                title = title[:-1]  # Citation styles add their own full stop
            ris_lines.append("TI  - " + title)
        if translated_title:
            ris_lines.append("TT  - " + translated_title)
        # Full names when the record has them, as in a ris file. Group authors last
        authors = values.get("FAU") or [self._nbib_short_name(name) for name in values.get("AU", [])]
        ris_lines += ["AU  - " + author for author in authors + values.get("CN", [])]
        editors = values.get("FED") or [self._nbib_short_name(name) for name in values.get("ED", [])]
        # Editors in the tag Zotero gives them for the type, else in ED
        editor_tag = (editor_tags_by_type.get(reference_type) or ("ED",))[0] or "ED"
        ris_lines += [f"{editor_tag}  - {editor}" for editor in editors]
        if "DP" in values:
            ris_lines += self._nbib_date_to_ris(values["DP"][0])
        if container_title:
            ris_lines.append("T2  - " + container_title)
        if publisher:
            ris_lines.append("PB  - " + publisher)
        if "PL" in values and reference_type in ("BOOK", "CHAP", "RPRT", "THES"):
            ris_lines.append("CY  - " + values["PL"][0])  # In a journal article, the country of the journal
        for tag, ris_tag in nbib_tags.items():
            if tag in values:
                ris_lines.append(ris_tag + values[tag][0])
        identifiers = values.get("LID", []) + values.get("AID", [])
        # A publisher id of digits only is an internal number, not an article number
        article_number = next((id_[:-5].strip() for id_ in identifiers if id_.endswith("[pii]")
                               and re.fullmatch(r"[A-Za-z]{1,2}\d{1,8}", id_[:-5].strip())), "")
        if "PG" in values:
            ris_lines += self._nbib_pages_to_ris(values["PG"][0])
        elif article_number:  # Online only journals give an article number instead of pages
            ris_lines.append("SP  - " + article_number)
        serial_number = self._nbib_serial_number(values.get("ISBN", [])) or \
            self._nbib_serial_number(values.get("IS", []) + values.get("ISSN", []))
        if serial_number:
            ris_lines.append("SN  - " + serial_number)
        doi = next((id_[:-5].strip() for id_ in identifiers if id_.endswith("[doi]")), "")
        url = next((id_ for id_ in identifiers if id_.startswith("http")), "")
        doi_link = re.match(r"https?://(?:dx\.)?doi\.org/(.+)", url)
        if not doi and doi_link:  # ERIC gives the doi as a link
            doi = doi_link.group(1)
        if doi:
            ris_lines.append("DO  - " + doi)
        book_accession = next((id_[:-15].strip() for id_ in identifiers if id_.endswith("[bookaccession]")), "")
        if not url and book_accession:
            url = f"https://www.ncbi.nlm.nih.gov/books/{book_accession}/"
        if url:
            ris_lines.append("UR  - " + url)
        if "LA" in values:
            ris_lines.append("LA  - " + "; ".join(values["LA"]))
        if "PT" in values:
            ris_lines.append("M3  - " + "; ".join(values["PT"]))
        affiliations = list(dict.fromkeys(values.get("AD", [])))  # Each one once, in order
        if affiliations:
            ris_lines.append("AD  - " + "; ".join(affiliations))
        # MeSH terms without the major topic marks, then the author keywords
        listed = set()
        for keyword in values.get("MH", []) + values.get("OT", []) + values.get("KW", []):
            keyword = keyword.replace("*", "").strip()
            if keyword and keyword.lower() not in listed:
                listed.add(keyword.lower())
                ris_lines.append("KW  - " + keyword)
        if "PMC" in values:
            ris_lines.append("N1  - PMCID: " + values["PMC"][0])
        if "PMID" in values:
            ris_lines += ["AN  - " + values["PMID"][0], "DB  - PubMed"]
        elif eric_number:
            ris_lines += ["AN  - " + eric_number, "DB  - ERIC"]
        return ris_lines

    @staticmethod
    def _nbib_reference_type(publication_types, has_title, has_book_title, is_eric_journal):
        """ The ris reference type for the publication types of a record. Journal article if none
        says otherwise.
        Args:
            publication_types: List of String
            has_title, has_book_title: Boolean
            is_eric_journal: Boolean, ERIC number of a journal article
        Returns:
            String """

        reference_type = ""
        journal = False
        report = False
        for publication_type in publication_types:
            publication_type = publication_type.lower()
            if nbib_types.get(publication_type) == "JOUR":
                journal = True
            elif publication_type in nbib_types:
                reference_type = reference_type or nbib_types[publication_type]
            elif "dissertation" in publication_type:
                reference_type = reference_type or "THES"
            elif "report" in publication_type:
                report = True
        if reference_type:
            return reference_type
        if has_book_title and not journal:  # Bookshelf: a chapter has its own title and the book title
            return "CHAP" if has_title else "BOOK"
        if report and not journal and not is_eric_journal:
            return "RPRT"
        return "JOUR"

    @staticmethod
    def _nbib_short_name(name):
        """ Short PubMed name, e.g. Ruini C or Smith JA Jr, with the commas of a ris name:
        Ruini, C and Smith, JA, Jr. """

        parts = re.fullmatch(r"(.+?)\s([A-Z]+)(?:\s(Jr|Sr|2nd|3rd|4th|II|III|IV))?", name)
        if "," in name or not parts:
            return name
        return f"{parts.group(1)}, {parts.group(2)}" + (f", {parts.group(3)}" if parts.group(3) else "")

    @staticmethod
    def _nbib_serial_number(number_lines):
        """ One ISSN or ISBN from the lines of a record, e.g. 0011-4162 (Linking) or
        ISSN-1042-1629. Print first, then electronic. """

        by_kind = {}
        for line in number_lines:
            number, _space, kind = re.sub(r"^E?IS[SB]N-", "", line).partition(" ")
            if number:
                by_kind.setdefault(kind.strip("()").lower(), number)
        for kind in ("print", "electronic", "linking"):
            if kind in by_kind:
                return by_kind[kind]
        return next(iter(by_kind.values()), "")

    @staticmethod
    def _read_nbib_records(nbib_filepath):
        """ Read the records of a PubMed nbib file. A blank line ends a record, and a line
        without a tag continues the field above it.
        Returns:
            List of records, each a list of [tag, value] """

        text = decode_text_with_best_encoding(nbib_filepath, trust_language=False)[0]
        records = []
        record = []
        for line in text.splitlines():
            line = line.rstrip()
            tag_line = re.match(r"([A-Z][A-Z0-9]{1,3})\s*-(?:\s|$)(.*)", line)  # Tags have up to four characters
            if line == "":
                if record:
                    records.append(record)
                record = []
            elif tag_line:
                # Next record without a blank line between: a PubMed id, or a second ERIC owner line
                if record and (tag_line.group(1) == "PMID" or
                               (tag_line.group(1) == "OWN" and any(tag == "OWN" for tag, _value in record))):
                    records.append(record)
                    record = []
                record.append([tag_line.group(1), tag_line.group(2).strip()])
            elif record:
                record[-1][1] = (record[-1][1] + " " + line.strip()).strip()
        if record:
            records.append(record)
        return records

    @staticmethod
    def _nbib_date_to_ris(publication_date):
        """ PubMed publication date, e.g. 2022 Nov 1 or 2014 Jan-Mar, as ris year and date lines. """

        year = re.search(r"\d{4}", publication_date)
        if not year:
            return ["DA  - " + publication_date]
        ris_lines = ["PY  - " + year.group(0)]
        rest = publication_date.replace(year.group(0), "", 1).strip()
        if rest:
            months = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
            month_day = re.fullmatch(r"([A-Za-z]{3})(?: (\d{1,2}))?", rest)
            if month_day and month_day.group(1).lower() in months:
                month = months.index(month_day.group(1).lower()) + 1
                day = f"{int(month_day.group(2)):02d}" if month_day.group(2) else ""
                ris_lines.append(f"DA  - {year.group(0)}/{month:02d}/{day}/")
            else:  # Season or range of months
                ris_lines.append(f"DA  - {year.group(0)}///{rest}")
        return ris_lines

    @staticmethod
    def _nbib_pages_to_ris(pages):
        """ PubMed pages, e.g. 61-5 or 111-6; discussion 116-7, as ris start and end page lines. """

        first_range = re.split(r"[;,]", pages)[0].strip() or pages
        start_page, _hyphen, end_page = first_range.partition("-")
        start_page, end_page = start_page.strip(), end_page.strip()
        if not start_page or not end_page:
            return ["SP  - " + first_range]
        if start_page.isdigit() and end_page.isdigit() and len(end_page) < len(start_page):
            end_page = start_page[:len(start_page) - len(end_page)] + end_page  # 61-5 is 61 to 65
        return ["SP  - " + start_page, "EP  - " + end_page]

    @staticmethod
    def _is_pubmed_file(file_path):
        """ A .nbib file, or a text file saved from PubMed or ERIC in the same format. """

        if file_path.lower().endswith(".nbib"):
            return True
        try:
            with open(file_path, "r", encoding="utf-8-sig", errors="backslashreplace") as file_:
                for line in file_:
                    if line.strip():
                        return re.match(r"PMID\s*-|OWN\s*-", line) is not None
        except OSError as err:
            logger.debug(f"References file not opened: {file_path} : {err}")
        return False


# PubMed nbib tags copied as they are to a ris tag. The rest is converted in _nbib_record_to_ris
nbib_tags = {
            "TA": "J2  - ",  # Journal Abbreviation
            "VI": "VL  - ",  # Volume
            "IP": "IS  - ",  # Issue
            "EN": "ET  - ",  # Edition
            "CTI": "T3  - ",  # Collection Title
            "AB": "AB  - "  # Abstract
        }
# PubMed and ERIC publication types, as ris reference types
nbib_types = {"journal article": "JOUR", "journal articles": "JOUR", "case reports": "JOUR", "case report": "JOUR",
              "preprint": "JOUR", "book": "BOOK", "books": "BOOK", "book chapter": "CHAP", "newspaper article": "NEWS",
              "technical report": "RPRT", "video-audio media": "VIDEO", "legal case": "CASE", "legislation": "STAT"}


# Reference types whose editors Zotero writes in their own tag: (editor tag, series editor tag)
editor_tags_by_type = {"BOOK": ("A3", "A2"), "EBOOK": ("A3", "A2"), "EDBOOK": ("A3", "A2"), "RPRT": (None, "A2"),
                       "JOUR": ("A2", None), "EJOUR": ("A2", None), "GEN": ("A2", None), "CHAP": ("A2", "A3"),
                       "ECHAP": ("A2", "A3"), "CONF": ("A2", "A3"), "CPAPER": ("A2", "A3"), "DICT": ("A2", "A3"),
                       "ENCYC": ("A2", "A3")}
# Types that are part of a book, whose editors are the editors of that book
editor_tags_in_book = ("CHAP", "ECHAP", "CONF", "CPAPER", "DICT", "ENCYC")
# Types whose A4 tag Zotero uses for counsel or contributors, not for translators
types_without_translator_tag = ("CASE", "CONF", "CPAPER", "MPCT", "DATA")


def reference_authors(ref):
    """ Authors of a reference, "; " separated, leaving out translators, and editors in the types
    listed in editor_tags_by_type.
    """

    ref_type = ref.get('TY', "")
    if ref_type in editor_tags_by_type:
        author_tags = ("AU", "A1")
    else:
        translator_tag = "" if ref_type in types_without_translator_tag else "A4"
        author_tags = tuple(tag for tag in ("AU", "A1", "A2", "A3", "A4") if tag != translator_tag)
    return "; ".join(ref[tag] for tag in author_tags if ref.get(tag))


def reference_editors(ref):
    """ Editors of a reference, "; " separated: ED, and the editor tag of its type. """

    editor_tag = (editor_tags_by_type.get(ref.get('TY', "")) or (None,))[0]
    return "; ".join(ref[tag] for tag in ("ED", editor_tag) if tag and ref.get(tag))


# ris reference tags, ordered for common to lesser
ref_types = {
'JOUR': 'Journal',
'BOOK': 'Whole book',
'CHAP': 'Book chapter',
'CPAPER': 'Conference paper',
'THES': 'Thesis/Dissertation',
'RPRT': 'Report',
'NEWS': 'Newspaper',
'WEB': 'Web Page',
'ABST': 'Abstract',
'ADVS': 'Audiovisual material',
'AGGR': 'Aggregated Database',
'ANCIENT': 'Ancient Text',
'ART': 'Art Work',
'BILL': 'Bill',
'BLOG': 'Blog',
'CASE': 'Case',
'CHART': 'Chart',
'CLSWK': 'Classical Work',
'COMP': 'Computer program',
'CONF': 'Conference proceeding',
'CTLG': 'Catalog',
'DATA': 'Data file',
'DBASE': 'Online Database',
'DICT': 'Dictionary',
'EBOOK': 'Electronic Book',
'ECHAP': 'Electronic Book Section',
'EDBOOK': 'Edited Book',
'EJOUR': 'Electronic Article',
'ELEC': 'Electronic Citation',
'ENCYC': 'Encyclopedia',
'EQUA': 'Equation',
'FIGURE': 'Figure',
'GEN': 'Generic',
'GOVDOC': 'Government Document',
'GRANT': 'Grant',
'HEAR': 'Hearing',
'ICOMM': 'Internet Communication',
'INPR': 'In Press',
'JFULL': 'Journal (full)',
'LEGAL': 'Legal Rule or Regulation',
'MANSCPT': 'Manuscript',
'MAP': 'Map',
'MGZN': 'Magazine article',
'MPCT': 'Motion picture',
'MULTI': 'Online Multimedia',
'MUSIC': 'Music score',
'PAMP': 'Pamphlet',
'PAT': 'Patent',
'PCOMM': 'Personal communication',
'SER': 'Serial publication',
'SLIDE': 'Slide',
'SOUND': 'Sound recording',
'STAND': 'Standard',
'STAT': 'Statute',
'UNBILL': 'Unenacted Bill',
'UNPB': 'Unpublished work',
'VIDEO': 'Video recording'
}


