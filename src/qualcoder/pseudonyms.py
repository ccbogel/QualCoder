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
import json
from pathlib import Path
import random
import re
import string
import unicodedata
from PyQt6 import QtCore, QtWidgets
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/

from .confirm_delete import DialogConfirmDelete
from .GUI.ui_dialog_pseudonyms import Ui_Dialog_pseudonyms
from .helpers import Message

logger = logging.getLogger(__name__)

# Signs that word processors change while typing
APOSTROPHES = "'\u2018\u2019\u02bc\u00b4\u2032`"
HYPHENS = "-\u2010\u2011"


def load_pseudonyms(app):
    """ Load the pseudonyms.json list of the project.
    Shows a message if the list cannot be used, so real names are not imported by mistake.
    Returns:
        List of dictionaries of 'original' and 'pseudonym', empty if there is no list. None if it cannot be used. """

    filepath = Path(app.project_path) / "pseudonyms.json"
    try:
        with open(filepath, "r", encoding="utf-8-sig") as file_:
            pseudonyms = json.load(file_)
        for pair in pseudonyms:
            if not pair['original'].strip() or not pair['pseudonym'].strip():
                raise ValueError(_("An entry has no original or no pseudonym."))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
        logger.warning(f"Cannot use {filepath}: {err}")
        msg = _("The pseudonyms list cannot be used, so nothing was done.\n"
                "Correct this file and save it as UTF-8, or remove it to work without pseudonyms:")
        Message(app, _("Pseudonyms"), f"{msg}\n{filepath}\n{err}", "warning").exec()
        return None
    return pseudonyms


def get_pseudonym_replacer(app):
    """ Returns:
        PseudonymReplacer with the list of the project, or None if the list cannot be used. """

    pseudonyms = load_pseudonyms(app)
    if pseudonyms is None:
        return None
    return PseudonymReplacer(pseudonyms)


class PseudonymReplacer:
    """ Replace names with their pseudonyms, in one pass and the longest name first.
    A pseudonym that is also a name in the list is not replaced again.
    Names are case sensitive, and are not replaced inside other words.
    Extra spaces, one line break, accents stored apart and the type of apostrophe or hyphen make no difference. """

    def __init__(self, pseudonyms):
        """
        Args:
            pseudonyms: List of dictionaries of 'original' and 'pseudonym' """

        self.pseudonyms = {}
        # Names as written in the list go before their other forms
        exact_names_first = sorted(pseudonyms, key=lambda pair: pair['original'] != pair['original'].strip())
        for get_name in (str.strip, self._get_plain_name):
            for pair in exact_names_first:
                self.pseudonyms.setdefault(get_name(pair['original']), pair['pseudonym'].strip())
        names = sorted(self.pseudonyms, key=lambda name: len(self._get_plain_name(name)), reverse=True)
        letter_or_digit = r"(?:[^\W_]|[\u0300-\u036f])"  # Or an accent stored apart from its letter
        not_inside_word = f"(?!(?<={letter_or_digit}){letter_or_digit})"
        any_name = "|".join(self._get_name_regex(name) for name in names)
        self._name_regex = re.compile(f"{not_inside_word}(?:{any_name}){not_inside_word}")
        self._line_break_before_label_regex = re.compile(rf"\n(?=[^\S\n]*(?:{any_name})[^\S\n]*:)")

    @staticmethod
    def _get_plain_name(name):
        """ The name with single spaces, joined accents and typed signs. """

        name = unicodedata.normalize("NFC", name)
        name = re.sub(f"[{APOSTROPHES}]", "'", name)
        name = re.sub(f"[{HYPHENS}]", "-", name)
        return " ".join(name.split())

    @staticmethod
    def _get_character_regex(char):
        """ Regex that finds a character of a name in all its forms. """

        if char == "'":
            return f"[{APOSTROPHES}]"
        if char == "-":
            return f"[{HYPHENS}]"
        accent_apart = unicodedata.normalize("NFD", char)
        if accent_apart != char:
            return f"(?:{re.escape(char)}|{re.escape(accent_apart)})"
        return re.escape(char)

    def _get_name_regex(self, name):
        """ Regex that finds a name, also with extra spaces or split by one line break. """

        words = ["".join(self._get_character_regex(char) for char in word) for word in name.split()]
        return r"(?:[^\S\n]+|[^\S\n]*\n[^\S\n]*)".join(words)

    def replace_names(self, text):
        """ Returns:
            Tuple of the text with the pseudonyms, and the number of names replaced """

        if not self.pseudonyms:
            return text, 0
        # A name is never joined to the speaker label of the next line
        parts = [self._name_regex.subn(self._get_pseudonym, part)
                 for part in self._line_break_before_label_regex.split(text)]
        return "\n".join(part[0] for part in parts), sum(part[1] for part in parts)

    def _get_pseudonym(self, match):
        """ Pseudonym of a name found in the text, in any of its forms. """

        name = match.group()
        return self.pseudonyms.get(name) or self.pseudonyms[self._get_plain_name(name)]


class Pseudonyms(QtWidgets.QDialog):
    """ Create pseudonyms for original data. e.g. person names.
    Saves a pseudonyms.json file inside the qda data folder.
    Load json file for display and review.
    Can add or delete original-pseudonym pairs.
    Case sensitive, so TOM != Tom != tom
    Must have unique original text, and unique pseudonym text.
    Minimum original length = 2 characters.
    """

    def __init__(self, app):
        self.app = app
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_pseudonyms()
        self.ui.setupUi(self)
        # Note: table - selection behaviour - select rows
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.ui.tableWidget.setHorizontalHeaderLabels([_("Original"), _("Pseudonym")])
        self.ui.label_2.setPixmap(qta.icon('mdi6.arrow-right').pixmap(24, 24))
        self.ui.pushButton_add.setIcon(qta.icon('mdi6.plus', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_add.clicked.connect(self.add_pseudonym)
        self.ui.tableWidget.cellClicked.connect(self.delete_pseudonym)
        self.data = []
        self.pseudonyms_filepath = Path(self.app.project_path) / "pseudonyms.json"
        self.fill_table()

    def add_pseudonym(self):
        """ Add pseudonym to json.
        Ensure the pseudonym has not been previously used. """

        original = self.ui.lineEdit_original.text().strip()
        if len(original) < 2:
            Message(self.app, _("Original"), _("Too short") + "        ").exec()
            return
        pseudonym = self.ui.lineEdit_pseudonym.text().strip()
        if 0 < len(pseudonym) < 3:
            Message(self.app, _("Original"), _("Too short, need 3 or more characters.\nLeave blank for random generated.")).exec()
            return
        if pseudonym == "":
            # Create random pseudonym
            characters = string.ascii_uppercase + string.digits
            pseudonym = ''.join(random.choices(characters, k=6))
        # Check if original used already, or pseudonym used already
        if any(d['original'] == original for d in self.data):
            Message(self.app, _("Original"), _("Original entry already exists.")).exec()
            return
        if any(d['pseudonym'] == pseudonym for d in self.data):
            Message(self.app, _("Pseudonym"), _("Pseudonym entry already exists.")).exec()
            return
        self.data.append({'original': original, 'pseudonym': pseudonym})
        # Save json
        with open(self.pseudonyms_filepath, 'w') as output_file:
            json.dump(self.data, output_file, indent=2)
        self.fill_table()

    def delete_pseudonym(self):
        """ Delete pseudonym from json data.
        It will be a single row with 2 items original, pseudonym, as single row selection is on.
        """

        row_items = self.ui.tableWidget.selectedItems()
        if not row_items:
            return
        item_to_remove = {"original": row_items[0].text(), "pseudonym": row_items[1].text()}
        ui = DialogConfirmDelete(self.app, f"{row_items[0].text()} --> {row_items[1].text()}")
        ok = ui.exec()
        if not ok:
            return
        self.data.remove(item_to_remove)
        # Save json
        with open(self.pseudonyms_filepath, 'w') as output_file:
            json.dump(self.data, output_file, indent=2)
        self.fill_table()

    def load_json(self):
        """ Pseudonyms stored in pseudonyms.json in qda data folder.
        Loads into list of dictionaries of 'original', ;pseudonym' keys.
        """

        self.data = load_pseudonyms(self.app) or []

    def fill_table(self):

        self.load_json()
        rows = self.ui.tableWidget.rowCount()
        for r in range(0, rows):
            self.ui.tableWidget.removeRow(0)
        for row, data in enumerate(self.data):
            self.ui.tableWidget.insertRow(row)
            original_item = QtWidgets.QTableWidgetItem(data['original'])
            original_item.setFlags(original_item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(row, 0, original_item)
            pseudonym_item = QtWidgets.QTableWidgetItem(data['pseudonym'])
            pseudonym_item.setFlags(pseudonym_item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(row, 1, pseudonym_item)
