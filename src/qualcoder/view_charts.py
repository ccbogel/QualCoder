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
https://qualcoder.org/
"""

from collections import Counter
from copy import copy, deepcopy
import kaleido
import logging
from pathlib import Path
import tempfile  # Create a temporary file
import pandas as pd
import plotly.express as px
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtWidgets import QDialog
from PyQt6.QtGui import QIcon
import shutil
import textwrap

from .GUI.ui_dialog_charts import Ui_DialogCharts
from .helpers import ExportDirectoryPathDialog, Message, select_file_to_open, select_file_to_save
from .report_attributes import DialogSelectAttributeParameters
from .simple_wordcloud import Wordcloud
from . import stopwords

logger = logging.getLogger(__name__)


class ViewCharts(QDialog):
    """ Dialog to view various charts of codes and categories. """

    def __init__(self, app):
        """ Set up the dialog. """

        QDialog.__init__(self)
        self.app = app
        self.settings = app.settings
        self.conn = app.conn
        self.attribute_file_ids = []  # For filtering based on attribute selection
        self.attribute_parameters = []  # Parameters of the attribute selection
        self.case_id = -1
        self.attributes_msg = ""  # Tooltip msg for filtering based on attribute selection
        self.attribute_case_ids_and_names = []  # Used for Case heatmaps based on attribute selection
        self.stopwords_filepath = None
        self.code_names = _("Code names")  # Used for translations in data frame and plot display
        self.code_count = _("Code count")  # Used for translations in data frame and plot display
        self.total_characters = _("Total characters")  # Used for translations in data frame and plot display
        self.total_pixels = _("Total pixels")  # Used for translations in data frame and plot display
        # Set up the user interface from Designer.
        self.ui = Ui_DialogCharts()
        self.ui.setupUi(self)
        integers = QtGui.QIntValidator()
        self.ui.lineEdit_filter.setValidator(integers)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        self.ui.pushButton_attributes.pressed.connect(self.select_attributes)
        # Get coder names from all tables
        sql = "select owner from  code_image union select owner from code_text union select owner from code_av "
        sql += " union select owner from cases union select owner from journal union select owner from attribute "
        sql += "union select owner from source union select owner from annotation union select owner from code_name "
        sql += "union select owner from code_cat"
        coders = [""]
        cur = self.app.conn.cursor()
        cur.execute(sql)
        results = cur.fetchall()
        for row in results:
            if row[0] != "":
                coders.append(row[0])
        self.ui.comboBox_coders.addItems(coders)
        self.attributes = []  # For charts of attributes
        self._load_attributes()
        self.fill_combobox_attributes()
        self.ui.radioButton_file.clicked.connect(self.fill_combobox_attributes)
        self.ui.radioButton_case.clicked.connect(self.fill_combobox_attributes)

        self.files = self.app.get_filenames()
        self.fill_files_combobox()
        self.ui.comboBox_file.currentIndexChanged.connect(self.clear_combobox_cases)
        self.ui.comboBox_file.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.comboBox_file.customContextMenuRequested.connect(self.combobox_file_menu)
        self.cases = self.app.get_casenames()
        self.fill_cases_combobox()
        self.ui.comboBox_case.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.comboBox_case.customContextMenuRequested.connect(self.combobox_case_menu)
        self.ui.comboBox_case.currentIndexChanged.connect(self.clear_combobox_files)
        self.categories, self.codes = [], []
        self.get_selected_categories_and_codes()
        self.fill_categories_combobox()
        self.ui.comboBox_category.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.comboBox_category.customContextMenuRequested.connect(self.combobox_category_menu)

        self.ui.comboBox_pie_charts.currentIndexChanged.connect(self.show_pie_chart)
        pie_combobox_list = ['', _('Code frequency'),
                             _('Code by characters'),
                             _('Code by image area'),
                             _('Code by audio/video segments'),
                             ]
        self.ui.comboBox_pie_charts.addItems(pie_combobox_list)
        self.ui.comboBox_sunburst_charts.currentIndexChanged.connect(self.show_hierarchy_chart)
        sunburst_combobox_list = ['', _('Code frequency sunburst'),
                                  _('Code frequency treemap'),
                                  _('Code by characters sunburst'),
                                  _('Code by characters treemap'),
                                  _('Code by image area sunburst'),
                                  _('Code by image area treemap'),
                                  _('Code by A/V sunburst'),
                                  _('Code by A/V treemap')
                                  ]
        self.ui.comboBox_sunburst_charts.addItems(sunburst_combobox_list)
        self.ui.comboBox_bar_charts.currentIndexChanged.connect(self.show_bar_chart)
        bar_combobox_list = ['', _('Code frequency'),
                             _('Code by characters'),
                             _('Code by image area'),
                             _('Code by audio/video segments')
                             ]
        self.ui.comboBox_bar_charts.addItems(bar_combobox_list)
        stacked_bar_combobox_list = ['', _('Files by codes'),
                            _('Codes by files'),
                            _('Cases by codes'),
                            _("Codes by cases")
                             ]
        self.ui.comboBox_cumulative_bar.addItems(stacked_bar_combobox_list)
        self.ui.comboBox_cumulative_bar.currentIndexChanged.connect(self.show_cumulative_bar_chart)

        # QIntValidator does not use upper limits, it is based on number of digits entered. eg 99 possible
        self.ui.lineEdit_count_limiter.setValidator(QtGui.QIntValidator(0, 50))
        self.ui.lineEdit_count_limiter.setText("0")

        self.ui.label_word_clouds.setToolTip(_("Word cloud made from coded text segments"))
        wordcloud_backgrounds = [
            ("Black", _("Black")),
            ("White", _("White")),
        ]
        for key_, label_ in wordcloud_backgrounds:
            self.ui.comboBox_wordcloud_background.addItem(label_, key_)
        wordcloud_foregrounds = [
            ("white", _("white")), ("grey", _("grey")), ("black", _("black")),
            ("yellow", _("yellow")), ("green", _("green")), ("red", _("red")),
            ("cyan", _("cyan")), ("magenta", _("magenta")), ("deepskyblue", _("deepskyblue")),
            ("indigo", _("indigo")), ("lightcoral", _("lightcoral")), ("olive", _("olive")), ("tan", _("tan")),
            ("greys", _("greys")), ("greens", _("greens")), ("oranges", _("oranges")),
            ("pinks", _("pinks")), ("reds", _("reds")), ("yellows", _("yellows")), ("blues", _("blues")),
            ("blue to yellow", _("blue to yellow")), ("blue to orange", _("blue to orange")),
            ("blue to red", _("blue to red")), ("blue to aqua", _("blue to aqua")),
            ("grey to red", _("grey to red")), ("black to pink", _("black to pink")),
            ("orange to purple", _("orange to purple")), ("salmon to aqua", _("salmon to aqua")),
            ("green to blue", _("green to blue")), ("yellow to green", _("yellow to green")),
            ("aqua to pink", _("aqua to pink")), ("river nights", _("river nights")),
            ("random", _("random")),
        ]
        for key_, label_ in wordcloud_foregrounds:
            self.ui.comboBox_wordcloud_foreground.addItem(label_, key_)
        wordcloud_ngram_options = ["1", "2", "3", "4"]
        self.ui.comboBox_ngrams.addItems(wordcloud_ngram_options)
        self.ui.pushButton_stopwords.clicked.connect(self.set_stopwords_filepath)
        languages = ["  ", "Deutsch de", "English en", "Español es", "Français fr", "Italiano it", "Português pt"]
        for lang in languages:
            lang_code = lang[-2:]
            self.ui.comboBox_stopwords.addItem(lang, lang_code)
        # QIntValidator does not use upper limits, it is based on number of digits entered. eg 999 possible
        self.ui.lineEdit_max_words.setValidator(QtGui.QIntValidator(50, 500))
        self.ui.lineEdit_max_words.setText("200")
        # QIntValidator does not use upper limits, it is based on number of digits entered. eg 9999 possible
        self.ui.lineEdit_height.setValidator(QtGui.QIntValidator(100, 2000))
        self.ui.lineEdit_width.setText("800")
        self.ui.lineEdit_width.setValidator(QtGui.QIntValidator(100, 2000))
        self.ui.lineEdit_height.setText("600")
        self.ui.pushButton_wordcloud.setIcon(qta.icon('mdi6.play', options=[{'scale_factor': 2}]))
        self.ui.pushButton_wordcloud.pressed.connect(self.show_word_cloud)

        # Attributes comboboxes. Initial radio button checked is Files
        self.ui.comboBox_char_attributes.currentIndexChanged.connect(self.character_attribute_charts)
        self.ui.comboBox_num_attributes.currentIndexChanged.connect(self.numeric_attribute_charts)
        # Heatmaps
        # Canonical keys in userData, labels translatable
        for key, label in [("", ""), ("File", _("File")), ("Case", _("Case"))]:
            self.ui.comboBox_heatmap.addItem(label, key)
        self.ui.comboBox_heatmap.currentIndexChanged.connect(self.make_heatmap)
        # Word cloud default stopwords based on default language
        index = self.ui.comboBox_stopwords.findText(self.app.settings['language'],
                                                   QtCore.Qt.MatchFlag.MatchEndsWith)
        if index == -1:
            index = 0
        self.ui.comboBox_stopwords.setCurrentIndex(index)
        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

        self.ui.label_export.setPixmap(qta.icon('mdi6.export').pixmap(26, 26))
        self.ui.checkBox_wrap.setIcon(qta.icon('mdi6.wrap', options=[{'scale_factor': 1.3}]))

        self.label_breaks = False

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        
        super().keyPressEvent(event)

    def _load_attributes(self):
        """Load the cached attribute definitions used by the chart controls."""

        cur = self.app.conn.cursor()
        cur.execute("select name, ifnull(memo,''), caseOrFile, valuetype from attribute_type")
        result = cur.fetchall()
        self.attributes = []
        keys = 'name', 'memo', 'caseOrFile', 'valuetype'
        for row in result:
            self.attributes.append(dict(zip(keys, row)))

    def _refresh_attribute_controls(self):
        """Refresh cached attribute controls without re-rendering charts."""

        selected_char = self.ui.comboBox_char_attributes.currentText()
        selected_num = self.ui.comboBox_num_attributes.currentText()
        self._load_attributes()
        self.fill_combobox_attributes()
        self.ui.comboBox_char_attributes.blockSignals(True)
        self.ui.comboBox_num_attributes.blockSignals(True)
        char_index = self.ui.comboBox_char_attributes.findText(selected_char)
        if char_index >= 0:
            self.ui.comboBox_char_attributes.setCurrentIndex(char_index)
        num_index = self.ui.comboBox_num_attributes.findText(selected_num)
        if num_index >= 0:
            self.ui.comboBox_num_attributes.setCurrentIndex(num_index)
        self.ui.comboBox_char_attributes.blockSignals(False)
        self.ui.comboBox_num_attributes.blockSignals(False)

    def _on_project_data_changed(self, tables, source):
        """Refresh chart attribute options when attribute metadata changes elsewhere."""

        if source is self or not isinstance(tables, list):
            return
        changed_tables = set(tables)
        self._refresh_filter_comboboxes(changed_tables)
        if self.attribute_parameters and changed_tables.intersection({"attribute", "attribute_type", "case_text"}):
            self._update_files_from_attributes()
        if not changed_tables.intersection({"attribute", "attribute_type"}):
            return
        self._refresh_attribute_controls()

    def _refresh_filter_comboboxes(self, changed_tables):
        """Reload the file, case and category lists changed elsewhere, keeping the selection."""

        if "source" in changed_tables:
            self.files = self.app.get_filenames()
            self._refill_combobox_keeping_selection(self.ui.comboBox_file, self.files)
        if "cases" in changed_tables:
            self.cases = self.app.get_casenames()
            self._refill_combobox_keeping_selection(self.ui.comboBox_case, self.cases)
        if "code_cat" in changed_tables:
            categories = self.app.get_codes_categories()[1]
            self._refill_combobox_keeping_selection(self.ui.comboBox_category, categories)

    @staticmethod
    def _refill_combobox_keeping_selection(combobox, named_items):
        """Refill a filter combobox, a selection that no longer exists goes back to blank."""

        selected = combobox.currentText()
        combobox.blockSignals(True)
        combobox.clear()
        combobox.addItems([""] + [item['name'] for item in named_items])
        combobox.setCurrentIndex(max(combobox.findText(selected), 0))
        combobox.blockSignals(False)

    def fill_files_combobox(self, text=""):
        files_combobox_list = [""]
        for f in self.files:
            files_combobox_list.append(f['name'])
        self.ui.comboBox_file.addItems(files_combobox_list)

    def combobox_file_menu(self, position):
        menu = QtWidgets.QMenu(self)
        action_filter = menu.addAction(_("Text filter"))
        action = menu.exec(self.ui.comboBox_file.mapToGlobal(position))
        if action == action_filter:
            text, ok = QtWidgets.QInputDialog.getText(self, _('File filter'), _('Text:'))
            if not ok: return
            items = [self.ui.comboBox_file.itemText(i) for i in range(self.ui.comboBox_file.count())]
            view = self.ui.comboBox_file.view()
            for row, item in enumerate(items):
                if text in item:
                    view.setRowHidden(row, False)
                else:
                    view.setRowHidden(row, True)

    def fill_cases_combobox(self):
        cases_combobox_list = [""]
        for f in self.cases:
            cases_combobox_list.append(f['name'])
        self.ui.comboBox_case.addItems(cases_combobox_list)

    def combobox_case_menu(self, position):
        menu = QtWidgets.QMenu(self)
        action_filter = menu.addAction(_("Text filter"))
        action = menu.exec(self.ui.comboBox_case.mapToGlobal(position))
        if action == action_filter:
            text, ok = QtWidgets.QInputDialog.getText(self, _('Case filter'), _('Text:'))
            if not ok: return
            items = [self.ui.comboBox_case.itemText(i) for i in range(self.ui.comboBox_case.count())]
            view = self.ui.comboBox_case.view()
            for row, item in enumerate(items):
                if text in item:
                    view.setRowHidden(row, False)
                else:
                    view.setRowHidden(row, True)

    def fill_categories_combobox(self):
        categories_combobox_list = [""]
        for c in self.categories:
            categories_combobox_list.append(c['name'])
        self.ui.comboBox_category.addItems(categories_combobox_list)

    def combobox_category_menu(self, position):
        menu = QtWidgets.QMenu(self)
        action_filter = menu.addAction(_("Text filter"))
        action = menu.exec(self.ui.comboBox_category.mapToGlobal(position))
        if action == action_filter:
            text, ok = QtWidgets.QInputDialog.getText(self, _('Text filter'), _('Text:'))
            if not ok: return
            items = [self.ui.comboBox_category.itemText(i) for i in range(self.ui.comboBox_category.count())]
            view = self.ui.comboBox_category.view()
            for row, item in enumerate(items):
                if text in item:
                    view.setRowHidden(row, False)
                else:
                    view.setRowHidden(row, True)

    def get_selected_stopwords_path(self):
        """ Determina de forma segura qué archivo de exclusión enviar a la Nube de Palabras.
        Determine which stopwords file to send to the Word Cloud. """

        # 1. Si el usuario subió uno manualmente (botón Stop Words), tiene prioridad
        if self.stopwords_filepath:
            return self.stopwords_filepath
        
        # 2. Get language code or "" from combobox. Obtener el código de idioma (ej. "es") del combo box
        idx = self.ui.comboBox_stopwords.currentIndex()
        lang_code = self.ui.comboBox_stopwords.itemData(idx)
        if lang_code:
            # OPCIÓN A: Use stopwords from stopwords.py Intentar usar el módulo interno stopwords.py
            try:
                words_string = getattr(stopwords, lang_code, None)
                if words_string:
                    temp_path = Path(tempfile.gettempdir()) / f"qc_stopwords_{lang_code}.txt"
                    with open(temp_path, 'w', encoding='utf-8') as f:
                        f.write("\n".join(words_string.split()))
                    return temp_path
            except (ImportError, AttributeError):
                pass
                
            # OPCIÓN B: Buscar en la carpeta Examples como plan de respaldo
            #examples_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "Examples")
            examples_dir = Path(__file__).resolve().parent.parent / "Examples"
            example_file = Path(examples_dir) / f"stopwords_{lang_code}.txt"
            if Path(example_file).exists():
                return example_file

        # 3. FALLBACK: Prevenir crashes creando un archivo temporal vacío si no hay nada seleccionado
        fallback_file = Path(tempfile.gettempdir()) / "qc_vacio_seguridad.txt"  # 
        if not Path(fallback_file).exists():
            try:
                with open(fallback_file, 'w', encoding='utf-8') as f:
                    f.write("") 
            except Exception as e:
                logger.error("Unable to create backup file: " + str(e))
        return fallback_file

    # DATA FILTERS SECTION
    def select_attributes(self):
        """ Select files based on attribute selections using DialogSelectAttributeParameters.
        Attribute selection results are a list of:

        DialogSelectAttributeParameters returns lists for each parameter selected of:
        attribute name, file or case, character or numeric, operator, list of one or two comparator values
        two comparator values are used with the 'between' operator
        ['source', 'file', 'character', '==', ["'interview'"]]
        ['case name', 'case', 'character', '==', ["'ID1'"]]

        [0] boolean or OR boolean and
        [1] ...[n] each select attribute
        [['BOOLEAN_OR'], ['Age', 'case', 'numeric', '>', ['10']], ['source', 'file', 'character', '=', ["'internal'"]]]
        Each selected attribute contains:
        [0] attribute name,
        [1] case or file
        [2] attribute type: character, numeric
        [3] modifier: > < == != like between
        [4] comparison value as list, one item or two items for between

        Results from multiple parameters are intersected, an AND boolean function.
        Results stored in attribute_file_ids as list of file_id integers
        """

        ui = DialogSelectAttributeParameters(self.app)
        ok = ui.exec()
        if not ok:
            return
        if len(ui.parameters) > 1 and not ui.result_file_ids:
            Message(self.app, _("Nothing found") + " " * 20, _("No matching files found")).exec()
        if not ui.result_file_ids:
            self._clear_attribute_selection()
            return
        self._set_files_from_attributes(ui)
        # Attributes replace any file or case selection
        for combobox in (self.ui.comboBox_file, self.ui.comboBox_case):
            combobox.blockSignals(True)
            combobox.setCurrentIndex(0)
            combobox.blockSignals(False)

    def _set_files_from_attributes(self, ui):
        """ Limit the charts to the files that match the attributes, using file and case parameters.
        Args:
            ui : DialogSelectAttributeParameters
        """

        self.attribute_parameters = ui.parameters
        self.attribute_file_ids = ui.result_file_ids or [-1]  # An empty list is all files, no file has id -1
        self.attributes_msg = ui.tooltip_msg.replace(_("Show files:"), "")
        self.ui.pushButton_attributes.setIcon(qta.icon('mdi6.variable'))
        self.ui.pushButton_attributes.setToolTip(self.attributes_msg)
        # Cases with text in the selected files, for the Case heatmap
        file_ids = ",".join(str(id_) for id_ in self.attribute_file_ids)
        cur = self.app.conn.cursor()
        cur.execute("select distinct cases.caseid, cases.name from cases join case_text on "
                    f"case_text.caseid=cases.caseid where case_text.fid in ({file_ids}) order by cases.name")
        self.attribute_case_ids_and_names = cur.fetchall()

    def _update_files_from_attributes(self):
        """ Match the attributes again, as their values changed.
        Called by: _on_project_data_changed """

        ui = DialogSelectAttributeParameters(self.app)
        ui.match_parameters(self.attribute_parameters)
        if len(ui.parameters) == 1:  # Boolean parameter, the attributes no longer exist
            self._clear_attribute_selection()
            return
        self._set_files_from_attributes(ui)

    def _clear_attribute_selection(self):
        """ Remove the attribute selection, charts are no longer limited by attributes. """

        self.attribute_parameters = []
        self.attribute_file_ids = []
        self.attribute_case_ids_and_names = []
        self.attributes_msg = ""
        self.ui.pushButton_attributes.setToolTip("")
        self.ui.pushButton_attributes.setIcon(QtGui.QIcon())

    def clear_combobox_files(self):
        """ Clear file selection if a case is selected.
        Clear any attributes selected.
        Called on combobox_case index change. """
        self.ui.comboBox_file.blockSignals(True)
        self.ui.comboBox_file.setCurrentIndex(0)
        self.ui.comboBox_file.blockSignals(False)
        self._clear_attribute_selection()

    def clear_combobox_cases(self):
        """ Clear case selection if a file is selected.
        Clear any attributes selected.
        Called on combobox_file index change. """

        self.ui.comboBox_case.blockSignals(True)
        self.ui.comboBox_case.setCurrentIndex(0)
        self.ui.comboBox_case.blockSignals(False)
        self._clear_attribute_selection()
        self.case_id = -1

    def set_stopwords_filepath(self):
        """ Set stopwords from a user selected file for the word cloud.
         This overrides existing stops words in the simple stopwords,
         and overrides stops words file in .qualcoder configuration folder."""

        stopwords_filepath = select_file_to_open(self.app, _('Select stopwords file'), "Text Files (*.txt)")
        if stopwords_filepath == "":
            self.stopwords_filepath = None
            self.ui.pushButton_stopwords.setIcon(QIcon())
            # Si se cancela, resetear al combo box por defecto
            return
        self.stopwords_filepath = stopwords_filepath
        self.ui.pushButton_stopwords.setToolTip(stopwords_filepath)
        self.ui.pushButton_stopwords.setIcon(qta.icon('mdi6.file-check-outline', options=[{'scale_factor': 1.3}]))

    def get_file_ids(self):
        """ Get file ids based on file selection or case selection.
        Also returns attribute-selected file ids.
        Called by: pie, bar, hierarchy charts
        return two String values:
            attributes, case or file name;
            sql string of '' or file_ids comma separated as in (,,,) or =id
        """

        self.case_id = -1  # Only set below, for a case selection
        if self.attribute_file_ids:
            file_ids = ""
            for id_ in self.attribute_file_ids:
                file_ids += "," + str(id_)
            return _("Attributes: ") + self.attributes_msg + " ", f" in ({file_ids[1:]})"

        file_name = self.ui.comboBox_file.currentText()
        case_name = self.ui.comboBox_case.currentText()
        if file_name == "" and case_name == "":
            return "", ""
        if file_name != "":
            for f in self.files:
                if f['name'] == file_name:
                    return _("File: ") + file_name + " ", f"={f['id']}"
        for c in self.cases:
            if c['name'] == case_name:
                self.case_id = c['id']
                break
        cur = self.app.conn.cursor()
        sql = "select distinct fid from case_text where caseid=?"
        cur.execute(sql, [self.case_id, ])
        res = cur.fetchall()
        file_ids = ""
        for r in res:
            file_ids += "," + str(r[0])
        if file_ids == "":
            # Case without files, match no file instead of the whole project
            return _("Case: ") + case_name + " ", " in (-1)"
        return _("Case: ") + case_name + " ", f" in ({file_ids[1:]})"

    def get_selected_categories_and_codes(self):
        """ The base state contains all categories and codes.
        A selected category, via combo box selection, restricts the categories and codes.
        """

        self.codes, self.categories = self.app.get_codes_categories()
        # Extra keys for hierarchy charts
        for code in self.codes:
            code['count'] = 0
            code['parentname'] = ""
        for cat in self.categories:
            cat['count'] = 0
            cat['parentname'] = ""

        node = self.ui.comboBox_category.currentText()
        if node == "":
            return
        for category in self.categories:
            if category['name'] == node:
                node = category
                node['supercatid'] = None
                break
        if not isinstance(node, dict):  # Category no longer exists
            return
        """ Create a list of this category (node) and all its category children.
        Note, maximum depth of 100. """
        selected_categories = [node]
        i = 0  # Ensure an exit from loop
        new_model_changed = True
        while self.categories != [] and new_model_changed and i < 100:
            new_model_changed = False
            append_list = []
            for n in selected_categories:
                for m in self.categories:
                    if m['supercatid'] == n['catid']:
                        append_list.append(m)
            for n in append_list:
                selected_categories.append(n)
                self.categories.remove(n)
                new_model_changed = True
            i += 1
        self.categories = selected_categories
        # Remove codes that are not associated with these categories
        selected_codes = []
        for cat in self.categories:
            for code in self.codes:
                if code['catid'] == cat['catid']:
                    selected_codes.append(code)
        # Include descendant sub-codes (supercid) of the selected codes, cascading, so a
        # category selection also charts the sub-codes nested under its codes.
        selected_cids = {c['cid'] for c in selected_codes}
        changed = True
        while changed:
            changed = False
            for code in self.codes:
                if code['cid'] not in selected_cids and code.get('supercid') in selected_cids:
                    selected_codes.append(code)
                    selected_cids.add(code['cid'])
                    changed = True
        self.codes = selected_codes

    # CODING CHARTS SECTION
    def owner_and_subtitle_helper(self):
        """ Create subtitle with owner, selected files, cases, attributes
         return:
            String owner
            String subtitle of owner, category, case selected
         """

        subtitle = "<br><sup>"
        owner = self.ui.comboBox_coders.currentText()
        if owner == "":
            owner = '%'
            subtitle += _("Coders: all") + " "
        else:
            subtitle += _("Coder: ") + owner + " "
        if self.ui.comboBox_category.currentText() != "":
            subtitle += _("Category: ") + self.ui.comboBox_category.currentText() + " "
        if self.ui.comboBox_file.currentText() != "":
            subtitle += _("File: ") + self.ui.comboBox_file.currentText() + " "
        if self.ui.comboBox_case.currentText() != "":
            subtitle += _("Case: ") + self.ui.comboBox_case.currentText()
        if self.ui.pushButton_attributes.toolTip() != "":
            subtitle += " " + _("Attributes: ") + self.ui.pushButton_attributes.toolTip()
        return owner, subtitle

    def _get_filter_cutoff_text(self):
        """ Cut off value from the filter box, empty if it is not a whole number. """

        cutoff_text = self.ui.lineEdit_filter.text()
        try:
            int(cutoff_text)
        except ValueError:
            return ""
        return cutoff_text

    def helper_export(self, fig, chart_name):
        """ Export chart as html and/or higer resolution png. Used for all created charts.
        Args:
            fig : plotly figure
            chart_name : String of chart type for the suggested file name, e.g. Pie_chart_code_count """

        if self.ui.checkBox_export_html.isChecked():
            export_path = ExportDirectoryPathDialog(self.app, f"{chart_name}.html")
            filepath = export_path.filepath
            if filepath is None:
                return
            fig.write_html(filepath)
        if self.ui.checkBox_export_png.isChecked():
            export_path = ExportDirectoryPathDialog(self.app, f"{chart_name}.png")
            filepath = export_path.filepath
            if filepath is None:
                return
            # Might get Chrome / Chromium not installed error
            try:
                #fig.write_image(filepath, width=1200, height=800, scale=2)
                fig.write_image(filepath, width=1800, height=1200, scale=2)
                #fig.write_image(filepath, width=2400, height=1600, scale=2)
            except Exception as err:  #BrowserFailedError:
                logger.warning(err)
                Message(self.app, _("PNG export error"), err, "warning").exec()
        
    def show_word_cloud(self):
        """ Show word cloud.
         Can be by file and/or by category. """

        owner, subtitle = self.owner_and_subtitle_helper()
        self.get_selected_categories_and_codes()
        cur = self.app.conn.cursor()
        values = []
        case_file_name, file_ids = self.get_file_ids()
        if case_file_name != "":
            subtitle += case_file_name
        for c in self.codes:
            sql = "select seltext from code_text where cid=? and owner like ?"
            if file_ids != "":
                sql = "select seltext from code_text where cid=? and owner like ? and fid" + file_ids
            cur.execute(sql, [c['cid'], owner])
            # fetchall: include every coded segment, not only the first one per code
            res_text = cur.fetchall()
            for row in res_text:
                if row[0]:
                    values.append(row[0])

        # Create image
        text = " ".join(values)
        background = self.ui.comboBox_wordcloud_background.currentData() or self.ui.comboBox_wordcloud_background.currentText()
        foreground = self.ui.comboBox_wordcloud_foreground.currentData() or self.ui.comboBox_wordcloud_foreground.currentText()
        try:
            width = int(self.ui.lineEdit_width.text())
        except ValueError:
            width = 800
            self.ui.lineEdit_width.setText("800")
        try:
            height = int(self.ui.lineEdit_height.text())
        except ValueError:
            height = 600
            self.ui.lineEdit_height.setText("600")
        try:
            max_words = int(self.ui.lineEdit_max_words.text())
        except ValueError:
            max_words = 200
            self.ui.lineEdit_max_words.setText("200")
        reverse_colors = self.ui.checkBox_reverse_range.isChecked()
        ngrams = int(self.ui.comboBox_ngrams.currentText())
        stopwords_path = str(self.get_selected_stopwords_path())  # Must be string object for wordcloud

        # Ventana de confirmación de guardado. Save confirmation window. 
        try:
            # For wordcloud filepaths must be String
            tmp_path = Path(self.app.confighome) / "wordcloud.png"
            Wordcloud(self.app, text, width=width, height=height, max_words=max_words, background_color=background,
                      text_color=foreground, reverse_colors=reverse_colors, ngrams=ngrams,
                      stopwords_filepath2=stopwords_path, save_filepath=str(tmp_path))
        except Exception as e:
            logger.error(f"Error generating Wordcloud: {str(e)}")
            Message(self.app, _("Error"), _("Error loading stopwords or generating wordcloud: ") + str(e)).exec()
            return

        # Export the wordcloud
        file_path = select_file_to_save(self.app, "QualCoder_Wordcloud.png")
        if not file_path:
            return
        try:
            # Copy, the image viewer opened by Wordcloud still shows tmp_path
            shutil.copyfile(tmp_path, file_path)
            Message(self.app, _("Image saved"), _("Wordcloud saved successfully to:\n") + str(file_path)).exec()
        except Exception as err:
            logger.error(err)
            Message(self.app, _("Error"), str(err), "warning").exec()

    def codes_of_category_helper(self, category_name):
        """ Get child categories and codes of this category node.
        Only keep the category or code name. Used to reposition TextGraphicsItems on moving a category.

        Args:
             node : Dictionary of category
        Return:
            child_names : List
        """

        if category_name['cid'] is not None:
            return []
        child_names = []
        codes, categories = self.app.get_codes_categories()
        """ qdpx import quirk, but category names and code names can match. (MAXQDA, Nvivo)
        This causes hierarchy to not work correctly (eg when moving a category).
        Solution, add spaces after the code_name to separate it out. """
        for code in codes:
            for cat in categories:
                if code['name'] == cat['name']:
                    code['name'] = code['name'] + " "

        """ Create a list of this category (node) and all its category children.
        Maximum depth of 200. """
        selected_categories = [category_name]
        i = 0  # Ensure an exit from loop
        new_model_changed = True
        while categories != [] and new_model_changed and i < 200:
            new_model_changed = False
            append_list = []
            for n in selected_categories:
                for m in categories:
                    if m['supercatid'] == n['catid']:
                        append_list.append(m)
                        child_names.append(m['name'])
            for n in append_list:
                selected_categories.append(n)
                categories.remove(n)
                new_model_changed = True
            i += 1
        categories = selected_categories
        # Remove codes that are not associated with these categories
        selected_codes = []
        for cat in categories:
            for code in codes:
                if code['catid'] == cat['catid']:
                    selected_codes.append(code)
        codes = selected_codes
        for c in codes:
            child_names.append(c['name'])
        return child_names

    def show_cumulative_bar_chart(self):
        """ Cumulative bar chart of codes by files/cases or
         conversely, files/cases by codes. """

        chart_type_index = self.ui.comboBox_cumulative_bar.currentIndex()
        if chart_type_index < 1:
            return
        self.get_selected_categories_and_codes()
        if chart_type_index == 1:
            self.stacked_barchart_files_by_codes()
        if chart_type_index == 2:
            self.stacked_barchart_codes_by_files()
        if chart_type_index == 3:
            self.stacked_barchart_cases_by_codes()
        if chart_type_index == 4:
            self.stacked_barchart_codes_by_cases()
        self.ui.comboBox_cumulative_bar.setCurrentIndex(0)

    def stacked_barchart_codes_by_cases(self):
        """ Frequency of codes in each case (file collection), cumulative, for each case row.
        Index numbering matches order of options, set up in init. Need this to avoid translation issues.

        Sample data frame for cumulative bar chart display
        data = {
            'Cases': ['A', 'A', 'A', 'B', 'B', 'B', 'C', 'C', 'C'],
            'Codes': ['X', 'Y', 'Z', 'X', 'Y', 'Z', 'X', 'Y', 'Z'],
            'Counts': [10, 15, 7, 12, 10, 8, 15, 12, 10]
        }
        """

        title = _('Cumulative code count in cases by case')
        owner, subtitle = self.owner_and_subtitle_helper()
        title += subtitle
        # if a case or file selection is made: file_ids is comma separated string of file ids
        case_file_name, file_ids = self.get_file_ids()

        # Calculate
        cur = self.app.conn.cursor()
        codes = []
        cases = []
        counts = []
        for c in self.codes:
            # Text codings inside the text portion assigned to each case, as in the pie and bar charts
            sql = "select cases.name from cases join (select distinct case_text.caseid, code_text.ctid from case_text " \
                  "join code_text on code_text.fid=case_text.fid and code_text.pos0 >= case_text.pos0 " \
                  "and code_text.pos1 <= case_text.pos1 where code_text.cid=? and code_text.owner like ?"
            if file_ids != "":
                sql += " and code_text.fid" + file_ids
            sql += ") coded on coded.caseid=cases.caseid order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_text = cur.fetchall()
            sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                  " join code_image on code_image.id=case_text.fid where \
             cid=? and code_image.owner like ? order by cases.name asc"
            if file_ids != "":
                sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                      "join code_image on code_image.id=case_text.fid where " \
                      "cid=? and code_image.owner like ? and code_image.id" + file_ids + " order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchall()
            sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
            " join code_av on case_text.fid=code_av.id where \
            cid=? and code_av.owner like ? order by cases.name asc"
            if file_ids != "":
                sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                "join code_av on code_av.id=case_text.fid where " \
                "cid=? and code_av.owner like ? and code_av.id" + file_ids + " order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_av = cur.fetchall()
            file_names_long = []
            for r in res_text:
                file_names_long.append(r[0])
            for r in res_image:
                file_names_long.append(r[0])
            for r in res_av:
                file_names_long.append(r[0])
            file_code_counts = Counter(file_names_long)

            for item in file_code_counts.items():
                trimmed_name = c['name']
                if len(c['name']) > 100:
                    trimmed_name = f"{c['name'][:100]}…"
                codes.append(trimmed_name)
                #codes.append(c['name'])
                cases.append(item[0])
                counts.append(item[1])

        # Create stacked bar chart
        data = {
            _('Cases'): cases,
            _('Codes'): codes,
            _('Counts'): counts
        }
        df = pd.DataFrame(data)
        fig = px.bar(df,
                     x=_("Counts"),
                     y=_("Cases"),
                     color=_("Codes"),
                     orientation='h',
                     title=title
                     )
        fig.show()
        self.helper_export(fig, "Stacked_bar_chart_codes_by_cases")

    def stacked_barchart_cases_by_codes(self):
        """ Frequency of codes in each case (file collection), cumulative across codes, for each code row.
        Index numbering matches order of options, set up in init. Need this to avoid translation issues.

        Sample data frame for cumulative bar chart display
        data = {
            'Codes': ['A', 'A', 'A', 'B', 'B', 'B', 'C', 'C', 'C'],
            'Cases': ['X', 'Y', 'Z', 'X', 'Y', 'Z', 'X', 'Y', 'Z'],
            'Counts': [10, 15, 7, 12, 10, 8, 15, 12, 10]
        }
        """

        title = _('Cumulative code count in cases by code')
        owner, subtitle = self.owner_and_subtitle_helper()
        title += subtitle
        # if a case or file selection is made: file_ids is comma separated string of file ids
        case_file_name, file_ids = self.get_file_ids()

        # Calculate
        cur = self.app.conn.cursor()
        codes = []
        cases = []
        counts = []
        for c in self.codes:
            # Text codings inside the text portion assigned to each case, as in the pie and bar charts
            sql = "select cases.name from cases join (select distinct case_text.caseid, code_text.ctid from case_text " \
                  "join code_text on code_text.fid=case_text.fid and code_text.pos0 >= case_text.pos0 " \
                  "and code_text.pos1 <= case_text.pos1 where code_text.cid=? and code_text.owner like ?"
            if file_ids != "":
                sql += " and code_text.fid" + file_ids
            sql += ") coded on coded.caseid=cases.caseid order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_text = cur.fetchall()
            sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                  " join code_image on code_image.id=case_text.fid where \
             cid=? and code_image.owner like ? order by cases.name asc"
            if file_ids != "":
                sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                      "join code_image on code_image.id=case_text.fid where " \
                      "cid=? and code_image.owner like ? and code_image.id" + file_ids + " order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchall()
            sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
            " join code_av on case_text.fid=code_av.id where \
            cid=? and code_av.owner like ? order by cases.name asc"
            if file_ids != "":
                sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                "join code_av on code_av.id=case_text.fid where " \
                "cid=? and code_av.owner like ? and code_av.id" + file_ids + " order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_av = cur.fetchall()
            file_names_long = []
            for r in res_text:
                file_names_long.append(r[0])
            for r in res_image:
                file_names_long.append(r[0])
            for r in res_av:
                file_names_long.append(r[0])
            file_code_counts = Counter(file_names_long)

            for item in file_code_counts.items():
                trimmed_name = c['name']
                if len(c['name']) > 100:
                    trimmed_name = f"{c['name'][:100]}…"
                codes.append(trimmed_name)
                #codes.append(c['name'])
                cases.append(item[0])
                counts.append(item[1])

        # Create stacked bar chart
        data = {
            _('Codes'): codes,
            _('Cases'): cases,
            _('Counts'): counts
        }
        df = pd.DataFrame(data)
        fig = px.bar(df,
                     x=_("Counts"),
                     y=_("Codes"),
                     color=_("Cases"),
                     orientation='h',
                     title=title
                     )
        fig.show()
        self.helper_export(fig, "Stacked_bar_chart_cases_by_codes")

    def stacked_barchart_files_by_codes(self):
        """ Frequency of codes in each file, cumulative across codes, for each code row.
        Index numbering matches order of options, set up in init. Need this to avoid translation issues.

        Sample data frame for cumulative bar chart display
        data = {
            'Codes': ['A', 'A', 'A', 'B', 'B', 'B', 'C', 'C', 'C'],
            'File': ['X', 'Y', 'Z', 'X', 'Y', 'Z', 'X', 'Y', 'Z'],
            'Counts': [10, 15, 7, 12, 10, 8, 15, 12, 10]
        }
        """

        title = _('Cumulative code count in files by code')
        owner, subtitle = self.owner_and_subtitle_helper()
        title += subtitle
        # if a case or file selection is made: file_ids is comma separated string of file ids
        case_file_name, file_ids = self.get_file_ids()

        # Calculate
        cur = self.app.conn.cursor()
        codes = []
        files = []
        counts = []
        for c in self.codes:
            sql = "select source.name from code_text join source on id=code_text.fid where" \
                  " cid=? and code_text.owner like ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_text join source on id=code_text.fid where" \
                      " cid=? and code_text.owner like ? and fid" + file_ids + " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_text = cur.fetchall()
            sql = "select source.name from code_image join source on source.id=code_image.id where \
             cid=? and code_image.owner like ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_image join source on source.id=code_image.id where \
                 cid=? and code_image.owner like ? and source.id" + file_ids + " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchall()
            sql = "select source.name from code_av join source on source.id=code_av.id where \
            cid=? and code_av.owner like ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_av join source on source.id=code_av.id where \
                cid=? and code_av.owner like ? and source.id" + file_ids + " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_av = cur.fetchall()
            file_names_long = []
            for r in res_text:
                file_names_long.append(r[0])
            for r in res_image:
                file_names_long.append(r[0])
            for r in res_av:
                file_names_long.append(r[0])
            file_code_counts = Counter(file_names_long)
            for item in file_code_counts.items():
                trimmed_name = c['name']
                if len(c['name']) > 100:
                    trimmed_name = f"{c['name'][:100]}…"
                codes.append(trimmed_name)
                #codes.append(c['name'])
                files.append(item[0])
                counts.append(item[1])
        # Create stacked bar chart
        data = {
            _('Codes'): codes,
            _('Files'): files,
            _('Counts'): counts
        }
        df = pd.DataFrame(data)
        fig = px.bar(df,
                     x=_("Counts"),
                     y=_("Codes"),
                     color=_("Files"),
                     orientation='h',
                     title=title
                     )
        fig.show()
        self.helper_export(fig, "Stacked_bar_chart_files_by_codes")

    def stacked_barchart_codes_by_files(self):
        """ Frequency of codes in each file, cumulative across files, for each code row.
        Index numbering matches order of options, set up in init. Need this to avoid translation issues.

        Sample data frame for cumulative bar chart display
        data = {
            'Files': ['A', 'A', 'A', 'B', 'B', 'B', 'C', 'C', 'C'],
            'Codes': ['X', 'Y', 'Z', 'X', 'Y', 'Z', 'X', 'Y', 'Z'],
            'Counts': [10, 15, 7, 12, 10, 8, 15, 12, 10]
        }
        """

        title = _('Cumulative code count in codes by file')
        owner, subtitle = self.owner_and_subtitle_helper()
        title += subtitle
        # if a case or file selection is made: file_ids is comma separated string of file ids
        case_file_name, file_ids = self.get_file_ids()

        # Calculate
        cur = self.app.conn.cursor()
        codes = []
        files = []
        counts = []
        for c in self.codes:
            sql = "select source.name from code_text join source on id=code_text.fid where" \
                  " cid=? and code_text.owner like ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_text join source on id=code_text.fid where" \
                      " cid=? and code_text.owner like ? and fid" + file_ids + " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_text = cur.fetchall()
            sql = "select source.name from code_image join source on source.id=code_image.id where \
             cid=? and code_image.owner like ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_image join source on source.id=code_image.id where \
                 cid=? and code_image.owner like ? and source.id" + file_ids + " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchall()
            sql = "select source.name from code_av join source on source.id=code_av.id where \
            cid=? and code_av.owner like ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_av join source on source.id=code_av.id where \
                cid=? and code_av.owner like ? and source.id" + file_ids + " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_av = cur.fetchall()
            file_names_long = []
            for r in res_text:
                file_names_long.append(r[0])
            for r in res_image:
                file_names_long.append(r[0])
            for r in res_av:
                file_names_long.append(r[0])
            file_code_counts = Counter(file_names_long)
            for item in file_code_counts.items():
                trimmed_name = c['name']
                if len(c['name']) > 100:
                    trimmed_name = f"{c['name'][:100]}…"
                codes.append(trimmed_name)
                #codes.append(c['name'])
                files.append(item[0])
                counts.append(item[1])
        # Create stacked bar chart
        data = {
            _('Files'): files,
            _('Codes'): codes,
            _('Counts'): counts
        }
        df = pd.DataFrame(data)
        fig = px.bar(df,
                     x=_("Counts"),
                     y=_("Files"),
                     color=_("Codes"),
                     orientation='h',
                     title=title
                     )
        fig.show()
        self.helper_export(fig, "Stacked_bar_chart_codes_by_files")

    def show_bar_chart(self):
        """ https://www.tutorialspoint.com/plotly/plotly_bar_and_pie_chart.htm
        Index numbering matches order of options, set up in init. Need this to avoid translation issues.
        """

        chart_type_index = self.ui.comboBox_bar_charts.currentIndex()
        if chart_type_index < 1:
            return
        self.get_selected_categories_and_codes()
        if chart_type_index == 1:  # Code frequency
            self.barchart_code_frequency()
        if chart_type_index == 2:  # Code by characters
            self.barchart_code_volume_by_characters()
        if chart_type_index == 3:  # Code by image area
            self.barchart_code_volume_by_area()
        if chart_type_index == 4:  # Code by audio/video segments
            self.barchart_code_volume_by_segments()
        self.ui.comboBox_bar_charts.setCurrentIndex(0)

    def barchart_code_frequency(self):
        """ Count of codes across text, images and A/V.
        By owner.
        """

        title = _('Code count - text, images and Audio/Video')
        owner, subtitle = self.owner_and_subtitle_helper()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        case_file_name, file_ids = self.get_file_ids()
        
        for c in self.codes:
            if file_ids == "":
                sql = "select count(cid) from code_text where cid=? and owner like ?"
                cur.execute(sql, [c['cid'], owner])
                res_text = cur.fetchone()
            if file_ids != "" and self.case_id == -1:  
                sql = "select count(cid) from code_text where cid=? and owner like ? and fid" + file_ids
                cur.execute(sql, [c['cid'], owner])
                res_text = cur.fetchone()
             # This is for a case selection. Particularly if a portion (or all) of text file(s) are assigned to a case. 
            if file_ids != "" and self.case_id > 0:
                sql = "select count(code_text.cid) from code_text "
                sql += "join case_text on case_text.fid=code_text.fid "
                sql += "where code_text.cid=? and code_text.owner like ? and case_text.caseid=? and case_text.fid " + file_ids + " "
                sql += "and code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1 "
                cur.execute(sql, [c['cid'], owner, self.case_id])
                res_text = cur.fetchone()      

            sql = "select count(cid) from code_image where cid=? and owner like ?"
            if file_ids != "":
                sql = "select count(cid) from code_image where cid=? and owner like ? and id " + file_ids

            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchone()
            sql = "select count(cid) from code_av where cid=? and owner like ?"
            if file_ids != "":
                sql = "select count(cid) from code_av where cid=? and owner like ? and id " + file_ids
            cur.execute(sql, [c['cid'], owner])
            res_av = cur.fetchone()
            # Tried textwrap but with lots of labels this overlaps into a mess
            trimmed_name = c['name']
            if len(c['name']) > 100:
                trimmed_name = f"{c['name'][:100]}…"
            labels.append(trimmed_name)
            #labels.append(c['name'])
            values.append(res_text[0] + res_image[0] + res_av[0])
        # Create pandas DataFrame
        #data = {'Code names': labels, 'Count': values}
        data = {self.code_names: labels, self.code_count: values}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        #mask = df['Count'] != 0
        mask = df[self.code_count] != 0
        if cutoff != "":
            #mask = df['Count'] >= int(cutoff)
            mask = df[self.code_count] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        #fig = px.bar(df[mask], y='Code names', x='Count', orientation='h', title=title + subtitle)
        fig = px.bar(df[mask], y=self.code_names, x=self.code_count, orientation='h', title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Bar_chart_code_count")

    def barchart_code_volume_by_characters(self):
        """ Count of codes in files text by character volume. """

        title = _('Code text by character count')
        owner, subtitle = self.owner_and_subtitle_helper()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        case_file_name, file_ids = self.get_file_ids()
        for c in self.codes:
            if file_ids == "":
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_text where cid=? and owner like ?"
                cur.execute(sql, [c['cid'], owner])
                res = cur.fetchone()
            if file_ids != "" and self.case_id == -1:
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_text where cid=? and owner like ? and fid" + file_ids
                cur.execute(sql, [c['cid'], owner])
                res = cur.fetchone()
            # This is for a case selection. Particularly if a portion (or all) of text file(s) are assigned to a case. 
            if file_ids != "" and self.case_id > 0:
                sql = "select ifnull(sum(code_text.pos1 - code_text.pos0), 0) from code_text "
                sql += "join case_text on case_text.fid=code_text.fid "
                sql += "where code_text.cid=? and code_text.owner like ? and case_text.caseid=? and case_text.fid " + file_ids + " "
                sql += "and code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1 "
                cur.execute(sql, [c['cid'], owner, self.case_id])
                res = cur.fetchone()   
            # Tried textwrap but with lots of labels this overlaps into a mess
            trimmed_name = c['name']
            if len(c['name']) > 100:
                trimmed_name = f"{c['name'][:100]}…"
            labels.append(trimmed_name)
            #labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        #data = {'Code names': labels, 'Total characters': values}
        data = {self.code_names: labels, self.total_characters: values}
        df = pd.DataFrame(data)
        #mask = df['Total characters'] != 0
        mask = df[self.total_characters] != 0
        cutoff = self._get_filter_cutoff_text()
        if cutoff != "":
            #mask = df['Total characters'] >= int(cutoff)
            mask = df[self.total_characters] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        #fig = px.bar(df[mask], x='Total characters', y='Code names', orientation='h', title=title + subtitle)
        fig = px.bar(df[mask], x=self.total_characters, y=self.code_names, orientation='h', title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Bar_chart_code_text_characters")

    def barchart_code_volume_by_area(self):
        """ Codes by image area volume. """

        title = _('Code volume by image area (pixels)')
        owner, subtitle = self.owner_and_subtitle_helper()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        case_file_name, file_ids = self.get_file_ids()
        for c in self.codes:
            sql = "select ifnull(sum(cast(width as int) * cast(height as int)), 0) from code_image where cid=? and owner like ?"
            if file_ids != "":
                sql = "select ifnull(sum(cast(width as int) * cast(height as int)), 0) from code_image where cid=? and owner like ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res = cur.fetchone()
            # Tried textwrap but with lots of labels this overlaps into a mess
            trimmed_name = c['name']
            if len(c['name']) > 100:
                trimmed_name = f"{c['name'][:100]}…"
            labels.append(trimmed_name)
            #labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        #data = {'Code names': labels, 'Pixels': values}
        data = {self.code_names: labels, self.total_pixels: values}
        df = pd.DataFrame(data)
        #mask = df['Pixels'] != 0
        mask = df[self.total_pixels] != 0
        cutoff = self._get_filter_cutoff_text()
        if cutoff != "":
            #mask = df['Pixels'] >= int(cutoff)
            mask = df[self.total_pixels] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        #fig = px.bar(df[mask], x='Pixels', y='Code names', orientation='h', title=title + subtitle)
        fig = px.bar(df[mask], x=self.total_pixels, y=self.code_names, orientation='h', title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Bar_chart_code_image_area")

    def barchart_code_volume_by_segments(self):
        """ Codes by audio/video segment volume. """

        title = _('Code volume by audio/video segments (milliseconds)')
        owner, subtitle = self.owner_and_subtitle_helper()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        case_file_name, file_ids = self.get_file_ids()
        for c in self.codes:
            sql = "select ifnull(sum(pos1 - pos0), 0) from code_av where cid=? and owner like ?"
            if file_ids != "":
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_av where cid=? and owner like ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res = cur.fetchone()
            # Tried textwrap but with lots of labels this overlaps into a mess
            trimmed_name = c['name']
            if len(c['name']) > 100:
                trimmed_name = f"{c['name'][:100]}…"
            labels.append(trimmed_name)
            #labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        #data = {'Code names': labels, 'Total millisecs': values}
        data = {self.code_names: labels, 'Total millisecs': values}
        df = pd.DataFrame(data)
        mask = df['Total millisecs'] != 0
        cutoff = self._get_filter_cutoff_text()
        if cutoff != "":
            mask = df['Total millisecs'] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        #fig = px.bar(df[mask], x='Total millisecs', y='Code names', orientation='h', title=title + subtitle)
        fig = px.bar(df[mask], x='Total millisecs', y=self.code_names, orientation='h', title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Bar_chart_code_av_segments")

    def show_pie_chart(self):
        """ Various pie chart options.
        Index numbering matches order of options, set up in init
        """

        chart_type_index = self.ui.comboBox_pie_charts.currentIndex()
        if chart_type_index < 1:
            return
        self.get_selected_categories_and_codes()
        if chart_type_index == 1:  # Code frequency
            self.piechart_code_frequency()
        if chart_type_index == 2:  # Code by characters
            self.piechart_code_volume_by_characters()
        if chart_type_index == 3:  # Code by image area
            self.piechart_code_volume_by_area()
        if chart_type_index == 4:  # Code by audio/video segments
            self.piechart_code_volume_by_segments()
        self.ui.comboBox_pie_charts.setCurrentIndex(0)

    def piechart_code_frequency(self):
        """ Count of codes across text, images and A/V.
        """

        title = _('Code count - text, images and Audio/Video')
        owner, subtitle = self.owner_and_subtitle_helper()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        case_file_name, file_ids = self.get_file_ids()
        for c in self.codes:
            if file_ids == "":
                sql = "select count(cid) from code_text where cid=? and owner like ?"
                cur.execute(sql, [c['cid'], owner])
                res_text = cur.fetchone()
            if file_ids != "" and self.case_id == -1:  
                sql = "select count(cid) from code_text where cid=? and owner like ? and fid" + file_ids
                cur.execute(sql, [c['cid'], owner])
                res_text = cur.fetchone()
            # This is for a case selection. Particularly if a portion (or all) of text file(s) are assigned to a case. 
            if file_ids != "" and self.case_id > 0:
                sql = "select count(code_text.cid) from code_text "
                sql += "join case_text on case_text.fid=code_text.fid "
                sql += "where code_text.cid=? and code_text.owner like ? and case_text.caseid=? and case_text.fid " + file_ids + " "
                sql += "and code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1 "
                cur.execute(sql, [c['cid'], owner, self.case_id])
                res_text = cur.fetchone()   
            sql = "select count(cid) from code_image where cid=? and owner like ?"
            if file_ids != "":
                sql = "select count(cid) from code_image where cid=? and owner like ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchone()
            sql = "select count(cid) from code_av where cid=? and owner like ?"
            if file_ids != "":
                sql = "select count(cid) from code_av where cid=? and owner like ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res_av = cur.fetchone()
            # Tried textwrap but with lots of labels this overlaps into a mess
            trimmed_name = c['name']
            if len(c['name']) > 100:
                trimmed_name = f"{c['name'][:100]}…"
            labels.append(trimmed_name)
            #labels.append(c['name'])
            values.append(res_text[0] + res_image[0] + res_av[0])
        # Create pandas DataFrame

        #data = {'Code names': labels, 'Count': values}
        data = {self.code_names: labels, self.code_count: values}
        df = pd.DataFrame(data)
        #mask = df['Count'] != 0
        mask = df[self.code_count] != 0
        cutoff = self._get_filter_cutoff_text()
        if cutoff != "":
            #mask = df['Count'] >= int(cutoff)
            mask = df[self.code_count] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        #fig = px.pie(df[mask], values='Count', names='Code names', title=title + subtitle)
        fig = px.pie(df[mask], values=self.code_count, names=self.code_names, title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Pie_chart_code_count")

    def piechart_code_volume_by_characters(self):
        """ Count of codes in files text by character volume. """

        title = _('Code text by character count')
        owner, subtitle = self.owner_and_subtitle_helper()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        case_file_name, file_ids = self.get_file_ids()
        for c in self.codes:
            if file_ids == "":
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_text where cid=? and owner like ?"
                cur.execute(sql, [c['cid'], owner])
                res = cur.fetchone()
            if file_ids != "" and self.case_id == -1:
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_text where cid=? and owner like ? and fid" + file_ids
                cur.execute(sql, [c['cid'], owner])
                res = cur.fetchone()
            # This is for a case selection. Particularly if a portion (or all) of text file(s) are assigned to a case. 
            if file_ids != "" and self.case_id > 0:
                sql = "select ifnull(sum(code_text.pos1 - code_text.pos0), 0) from code_text "
                sql += "join case_text on case_text.fid=code_text.fid "
                sql += "where code_text.cid=? and code_text.owner like ? and case_text.caseid=? and case_text.fid " + file_ids + " "
                sql += "and code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1 "
                cur.execute(sql, [c['cid'], owner, self.case_id])
                res = cur.fetchone()   
            # Tried textwrap but with lots of labels this overlaps into a mess
            trimmed_name = c['name']
            if len(c['name']) > 100:
                trimmed_name = f"{c['name'][:100]}…"
            labels.append(trimmed_name)
            #labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        #data = {'Code names': labels, 'Total characters': values}
        data = {self.code_names: labels, self.total_characters: values}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        #mask = df['Total characters'] != 0
        mask = df[self.total_characters] != 0
        if cutoff != "":
            #mask = df['Total characters'] >= int(cutoff)
            mask = df[self.total_characters] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        #fig = px.pie(df[mask], values='Total characters', names='Code names', title=title + subtitle)
        fig = px.pie(df[mask], values=self.total_characters, names=self.code_names, title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Pie_chart_code_text_characters")

    def piechart_code_volume_by_area(self):
        """ Codes by image area volume. """

        title = _('Code volume by image area (pixels)')
        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        for c in self.codes:
            sql = "select ifnull(sum(cast(width as int) * cast(height as int)), 0) from code_image where cid=? and owner like ?"
            if file_ids != "":
                sql = "select ifnull(sum(cast(width as int) * cast(height as int)), 0) from code_image where cid=? and owner like ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res = cur.fetchone()
            # Tried textwrap but with lots of labels this overlaps into a mess
            trimmed_name = c['name']
            if len(c['name']) > 100:
                trimmed_name = f"{c['name'][:100]}…"
            labels.append(trimmed_name)
            #labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        #data = {'Code names': labels, 'Total pixels': values}
        data = {self.code_names: labels, self.total_pixels: values}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        #mask = df['Total pixels'] != 0
        mask = df[self.total_pixels] != 0
        if cutoff != "":
            #mask = df['Total pixels'] >= int(cutoff)
            mask = df[self.total_pixels] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        #fig = px.pie(df[mask], values='Total pixels', names='Code names', title=title + subtitle)
        fig = px.pie(df[mask], values=self.total_pixels, names=self.code_names, title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Pie_chart_code_image_area")

    def piechart_code_volume_by_segments(self):
        """ Codes by audio/video segment volume. """

        title = _('Code volume by audio/video segments (milliseconds)')
        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()
        values = []
        labels = []
        cur = self.app.conn.cursor()
        for c in self.codes:
            sql = "select ifnull(sum(pos1 - pos0), 0) from code_av where cid=? and owner like ?"
            if file_ids != "":
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_av where cid=? and owner like ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res = cur.fetchone()
            # Tried textwrap but with lots of labels this overlaps into a mess
            trimmed_name = c['name']
            if len(c['name']) > 100:
                trimmed_name = f"{c['name'][:100]}…"
            labels.append(trimmed_name)
            #labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        #data = {'Code names': labels, 'Total millisecs': values}
        data = {self.code_names: labels, 'Total millisecs': values}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        mask = df['Total millisecs'] != 0
        if cutoff != "":
            mask = df['Total millisecs'] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        #fig = px.pie(df[mask], values='Total millisecs', names='Code names', title=title + subtitle)
        fig = px.pie(df[mask], values='Total millisecs', names=self.code_names, title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Pie_chart_code_av_segments")

    def show_hierarchy_chart(self):
        """ Disp;lay treemaps and sunburst charts.
        https://plotly.com/python/sunburst-charts/
        Index numbering matches order of options, set up in init
        """

        chart_type_index = self.ui.comboBox_sunburst_charts.currentIndex()
        if chart_type_index < 1:
            return
        self.get_selected_categories_and_codes()
        self.helper_for_matching_category_and_code_name()
        if chart_type_index == 1:  # Code frequency sunburst
            self.hierarchy_code_frequency("sunburst")
        if chart_type_index == 2:  # Code frequency treemap
            self.hierarchy_code_frequency("treemap")
        if chart_type_index == 3:  # Code by characters sunburst
            self.hierarchy_code_volume_by_characters("sunburst")
        if chart_type_index == 4:  # Code by characters treemap
            self.hierarchy_code_volume_by_characters("treemap")
        if chart_type_index == 5:  # Code by image area sunburst
            self.hierarchy_code_volume_by_area("sunburst")
        if chart_type_index == 6:  # Code by image area treemap
            self.hierarchy_code_volume_by_area("treemap")
        if chart_type_index == 7:  # Code by A/V sunburst
            self.hierarchy_code_volume_by_segments("sunburst")
        if chart_type_index == 8:  # Code by A/V treemap
            self.hierarchy_code_volume_by_segments("treemap")
        self.ui.comboBox_sunburst_charts.setCurrentIndex(0)

    def helper_for_matching_category_and_code_name(self):
        """ This is for qdpx imported projects.
        Might be a quirk of importation, but category names and code names can match.
         e.g. Maxqda, Nvivo allows a category name and a code name to be the same. (the same node).
         This causes hierarchy charts to not display.
         Solution, add spaces after the code_name to separate it out. """

        for code in self.codes:
            for cat in self.categories:
                if code['name'] == cat['name']:
                    code['name'] = code['name'] + " "

    @staticmethod
    def _contrast_text(hex_colour):
        """ Black or white label for readability over a given sector colour. """
        h = (hex_colour or '').lstrip('#')
        if len(h) != 6:
            return '#000000'
        try:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            return '#000000'
        luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
        return '#000000' if luminance > 0.5 else '#FFFFFF'

    def _apply_code_colours(self, fig, colours_map):
        """ Colour each sunburst/treemap sector with its code colour (neutral grey for
        categories) and set a black or white label per sector for readable contrast.
        Sectors are matched by name read from the trace, so the order stays correct. """
        try:
            labels = list(fig.data[0].labels)
        except (IndexError, AttributeError, TypeError):
            return
        text_colours = [self._contrast_text(colours_map.get(lbl, '#BFBFBF')) for lbl in labels]
        fig.update_traces(insidetextfont_color=text_colours)

    def _rollup_subcodes_into_parent_codes(self):
        """ Hierarchy charts: nest sub-codes under their parent code.
        Sub-codes have a null catid, so the category roll-up leaves them parentless and they
        float at the root. Here each sub-code count is rolled up the code hierarchy (deepest
        first) so a parent code total includes its descendants, and each sub-code parentname
        is set to its parent code name. Run AFTER own counts and BEFORE the category roll-up,
        so categories receive each top code complete subtree total. Used with
        branchvalues='total': a parent code arc then spans own + descendants, its own codings
        shown as the inner remainder and sub-codes as outer ring segments. """
        code_by_cid = {c['cid']: c for c in self.codes}

        def _depth(c):
            d, seen, cur = 0, set(), c
            while cur is not None and cur.get('supercid') is not None and cur['cid'] not in seen:
                seen.add(cur['cid'])
                d += 1
                cur = code_by_cid.get(cur['supercid'])
            return d

        for code_ in sorted(self.codes, key=_depth, reverse=True):
            sup = code_.get('supercid')
            if sup is not None and sup in code_by_cid:
                parent_code = code_by_cid[sup]
                parent_code['count'] += code_['count']
                code_['parentname'] = parent_code['name']

    def hierarchy_code_frequency(self, chart="sunburst"):
        """ Count of codes across text, images and A/V.
        Calculates code count and category count and displays in sunburst or treemap chart.
        """

        label_breaks = False
        if self.ui.checkBox_wrap.isChecked():
            label_breaks = True

        title = chart + _(' chart of counts of codes and categories')
        owner, subtitle = self.owner_and_subtitle_helper()
        # Get all the coded data
        case_file_name, file_ids = self.get_file_ids()
        coded_data = []
        cur = self.app.conn.cursor()
        if file_ids == "":
            sql_t = "select cid from code_text where owner like ?"
            cur.execute(sql_t, [owner])
            result = cur.fetchall()
        if file_ids != "" and self.case_id == -1:
            sql_t = "select cid from code_text where owner like ? and fid" + file_ids
            cur.execute(sql_t, [owner])
            result = cur.fetchall()
        # This is for a case selection. Particularly if a portion (or all) of text file(s) are assigned to a case. 
        if file_ids != "" and self.case_id > 0:
            sql = "select code_text.cid from code_text "
            sql += "join case_text on case_text.fid=code_text.fid "
            sql += "where code_text.owner like ? and case_text.caseid=? and case_text.fid " + file_ids + " "
            sql += "and code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1 "
            cur.execute(sql, [owner, self.case_id])
            result = cur.fetchall()   
        
        for row in result:
            coded_data.append(row)
        sql_i = "select cid from code_image where owner like ?"
        if file_ids != "":
            sql_i = "select cid from code_image where owner like ? and id" + file_ids
        cur.execute(sql_i, [owner])
        result = cur.fetchall()
        for row in result:
            coded_data.append(row)
        sql_av = "select cid from code_av where owner like ?"
        if file_ids != "":
            sql_av = "select cid from code_av where owner like ? and id" + file_ids
        cur.execute(sql_av, [owner])
        result = cur.fetchall()
        for row in result:
            coded_data.append(row)
        # Calculate the frequency of each code
        for code_ in self.codes:
            for coded_item in coded_data:
                if coded_item[0] == code_['cid']:
                    code_['count'] += 1
        self._rollup_subcodes_into_parent_codes()  # sub-codes nest under their parent code
        # Add the code count directly to each parent category, add parentname to each code
        for category in self.categories:
            for code_ in self.codes:
                if code_['catid'] == category['catid']:
                    category['count'] += code_['count']
                    code_['parentname'] = category['name']
        # Find leaf categories, add to parent categories, and gradually remove leaves
        # Until only top categories remain
        sub_categories = copy(self.categories)
        counter = 0
        while len(sub_categories) > 0 and counter < 5000:
            # Identify parent categories
            parent_list = []
            for super_cat in sub_categories:
                for child_cat in sub_categories:
                    if super_cat['catid'] == child_cat['supercatid']:
                        child_cat['parentname'] = super_cat['name']
                        parent_list.append(super_cat)
            # Identify leaf categories
            leaf_list = []
            for category in sub_categories:
                if category not in parent_list:
                    leaf_list.append(category)
            # Add counts for each leaf category to higher category
            for leaf_category in leaf_list:
                for cat in self.categories:
                    if cat['catid'] == leaf_category['supercatid']:
                        cat['count'] += leaf_category['count']
                sub_categories.remove(leaf_category)
            counter += 1
        combined = self.categories + self.codes

        if label_breaks:
            for item in combined:
                item['name'] = textwrap.fill(item['name'], 20).replace("\n", "<br>")
                item['parentname'] = textwrap.fill(item['parentname'], 20).replace("\n", "<br>")

        items = []
        values = []
        parents = []
        colors_map = {}  # sector colour: the code's own colour, neutral grey for categories
        for sb_combined in combined:
            item_name = sb_combined['name']
            items.append(sb_combined['name'])
            values.append(sb_combined['count'])
            parents.append(sb_combined['parentname'])
            colors_map[sb_combined['name']] = sb_combined.get('color') or '#BFBFBF'

        # Create pandas DataFrame and Figure
        data = {'item': items, 'value': values, 'parent': parents}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        mask = df['value'] != 0
        if cutoff != "":
            mask = df['value'] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if chart == "sunburst":
            fig = px.sunburst(df[mask], names='item', parents='parent', values='value', branchvalues='total',
                              color='item', color_discrete_map=colors_map,
                              title=title + subtitle)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable        
            fig.show()
            self.helper_export(fig, f"{chart.capitalize()}_chart_code_count")
        if chart == "treemap":
            fig = px.treemap(df[mask], names='item', parents='parent', values='value', branchvalues='total',
                             color='item', color_discrete_map=colors_map,
                             title=title + subtitle)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable
            fig.show()
            self.helper_export(fig, f"{chart.capitalize()}_chart_code_count")

    def hierarchy_code_volume_by_characters(self, chart="sunburst"):
        """ Count of code characters across text files.
            Calculates code count and category count and displays in sunburst or treemap chart.
        """

        label_breaks = False
        if self.ui.checkBox_wrap.isChecked():
            label_breaks = True
        title = chart + _(' chart of counts of coded text - total characters')
        owner, subtitle = self.owner_and_subtitle_helper()
        # Get all the coded data
        case_file_name, file_ids = self.get_file_ids()
        coded_data = []
        cur = self.app.conn.cursor()
        if file_ids == "":
            sql = "select cid, pos1-pos0 from code_text where owner like ?"
            cur.execute(sql, [owner])
            result = cur.fetchall()
        if file_ids != "":
            sql = "select cid, pos1-pos0 from code_text where owner like ? and fid" + file_ids
            cur.execute(sql, [owner])
            result = cur.fetchall()
        # This is for a case selection. Particularly if a portion (or all) of text file(s) are assigned to a case. 
        if file_ids != "" and self.case_id > 0:
            sql = "select code_text.cid, ifnull(code_text.pos1 - code_text.pos0, 0) from code_text "
            sql += "join case_text on case_text.fid=code_text.fid "
            sql += "where code_text.owner like ? and case_text.caseid=? and case_text.fid " + file_ids + " "
            sql += "and code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1 "
            cur.execute(sql, [owner, self.case_id])
            result = cur.fetchall()  

        for row in result:
            coded_data.append(row)
        # Calculate the frequency of each code
        for code_ in self.codes:
            for coded_item in coded_data:
                if coded_item[0] == code_['cid']:
                    code_['count'] += coded_item[1]
        self._rollup_subcodes_into_parent_codes()  # sub-codes nest under their parent code
        # Add the code count directly to each parent category, add parentname to each code
        for category in self.categories:
            for code_ in self.codes:
                if code_['catid'] == category['catid']:
                    category['count'] += code_['count']
                    code_['parentname'] = category['name']
        # Find leaf categories, add to parent categories, and gradually remove leaves
        # Until only top categories remain
        sub_categories = copy(self.categories)
        counter = 0
        while len(sub_categories) > 0 and counter < 5000:
            # Identify parent categories
            parent_list = []
            for super_cat in sub_categories:
                for child_cat in sub_categories:
                    if super_cat['catid'] == child_cat['supercatid']:
                        child_cat['parentname'] = super_cat['name']
                        parent_list.append(super_cat)
            # Identify leaf categories
            leaf_list = []
            for category in sub_categories:
                if category not in parent_list:
                    leaf_list.append(category)
            # Add counts for each leaf category to higher category
            for leaf_category in leaf_list:
                for cat in self.categories:
                    if cat['catid'] == leaf_category['supercatid']:
                        cat['count'] += leaf_category['count']
                sub_categories.remove(leaf_category)
            counter += 1
        combined = self.categories + self.codes
        if label_breaks:
            for item in combined:
                item['name'] = textwrap.fill(item['name'], 20).replace("\n", "<br>")
                item['parentname'] = textwrap.fill(item['parentname'], 20).replace("\n", "<br>")
        items = []
        values = []
        parents = []
        colors_map = {}  # sector colour: the code's own colour, neutral grey for categories <- L
        for sb_combined in combined:
            items.append(sb_combined['name'])
            values.append(sb_combined['count'])
            parents.append(sb_combined['parentname'])
            colors_map[sb_combined['name']] = sb_combined.get('color') or '#BFBFBF'
        # Create pandas DataFrame and Figure
        data = {'item': items, 'value': values, 'parent': parents}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        mask = df['value'] != 0
        if cutoff != "":
            mask = df['value'] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if chart == "sunburst":
            fig = px.sunburst(df[mask], names='item', parents='parent', values='value', branchvalues='total',
                              color='item', color_discrete_map=colors_map,
                              title=title + subtitle)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable <- L
            fig.show()
            self.helper_export(fig, f"{chart.capitalize()}_chart_code_text_characters")
        if chart == "treemap":
            fig = px.treemap(df[mask], names='item', parents='parent', values='value', branchvalues='total',
                             color='item', color_discrete_map=colors_map,
                             title=title + subtitle)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable <- L
            fig.show()
            self.helper_export(fig, f"{chart.capitalize()}_chart_code_text_characters")

    def hierarchy_code_volume_by_area(self, chart="sunburst"):
        """ Count of coded image areas across image files.
            Displays in sunburst or treemap chart.
        """

        label_breaks = False
        if self.ui.checkBox_wrap.isChecked():
            label_breaks = True
        title = chart + _(' chart of coded image areas - pixels')
        owner, subtitle = self.owner_and_subtitle_helper()
        # Get all the coded data
        case_file_name, file_ids = self.get_file_ids()
        coded_data = []
        cur = self.app.conn.cursor()
        sql = "select cid, cast(width as int) * cast(height as int) from code_image where owner like ?"
        if file_ids != "":
            sql = "select cid, cast(width as int) * cast(height as int) from code_image where owner like ? and id" + file_ids
        cur.execute(sql, [owner])
        result = cur.fetchall()
        for row in result:
            coded_data.append(row)
        # Calculate the frequency of each code
        for code_ in self.codes:
            for coded_item in coded_data:
                if coded_item[0] == code_['cid']:
                    code_['count'] += coded_item[1]
        self._rollup_subcodes_into_parent_codes()  # sub-codes nest under their parent code <- L
        # Add the code count directly to each parent category, add parentname to each code
        for category in self.categories:
            for code_ in self.codes:
                if code_['catid'] == category['catid']:
                    category['count'] += code_['count']
                    code_['parentname'] = category['name']
        # Find leaf categories, add to parent categories, and gradually remove leaves
        # Until only top categories remain
        sub_categories = copy(self.categories)
        counter = 0
        while len(sub_categories) > 0 and counter < 5000:
            # Identify parent categories
            parent_list = []
            for super_cat in sub_categories:
                for child_cat in sub_categories:
                    if super_cat['catid'] == child_cat['supercatid']:
                        child_cat['parentname'] = super_cat['name']
                        parent_list.append(super_cat)
            # Identify leaf categories
            leaf_list = []
            for category in sub_categories:
                if category not in parent_list:
                    leaf_list.append(category)
            # Add counts for each leaf category to higher category
            for leaf_category in leaf_list:
                for cat in self.categories:
                    if cat['catid'] == leaf_category['supercatid']:
                        cat['count'] += leaf_category['count']
                sub_categories.remove(leaf_category)
            counter += 1
        combined = self.categories + self.codes
        if label_breaks:
            for item in combined:
                item['name'] = textwrap.fill(item['name'], 20).replace("\n", "<br>")
                item['parentname'] = textwrap.fill(item['parentname'], 20).replace("\n", "<br>")
        items = []
        values = []
        parents = []
        colors_map = {}  # sector colour: the code's own colour, neutral grey for categories <- L
        for sb_combined in combined:
            items.append(sb_combined['name'])
            values.append(sb_combined['count'])
            parents.append(sb_combined['parentname'])
            colors_map[sb_combined['name']] = sb_combined.get('color') or '#BFBFBF'
        # Create pandas DataFrame and Figure
        data = {'item': items, 'value': values, 'parent': parents}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        mask = df['value'] != 0
        if cutoff != "":
            mask = df['value'] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if chart == "sunburst":
            fig = px.sunburst(df[mask], names='item', parents='parent', values='value', branchvalues='total',
                              color='item', color_discrete_map=colors_map,
                              title=title + subtitle)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable <- L
            fig.show()
            self.helper_export(fig, f"{chart.capitalize()}_chart_code_image_area")
        if chart == "treemap":
            fig = px.treemap(df[mask], names='item', parents='parent', values='value', branchvalues='total',
                             color='item', color_discrete_map=colors_map,
                             title=title + subtitle)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable <- L
            fig.show()
            self.helper_export(fig, f"{chart.capitalize()}_chart_code_image_area")

    def hierarchy_code_volume_by_segments(self, chart="sunburst"):
        """ Count of codes segment durations across audio/video files.
            Displays in sunburst or treemap chart.
        """

        label_breaks = False
        if self.ui.checkBox_wrap.isChecked():
            label_breaks = True
        title = chart + _(' chart of coded audio/video segments - milliseconds')
        owner, subtitle = self.owner_and_subtitle_helper()
        # Get all the coded data
        case_file_name, file_ids = self.get_file_ids()
        coded_data = []
        cur = self.app.conn.cursor()
        sql = "select cid, pos1-pos0 from code_av where owner like ?"
        if file_ids != "":
            sql = "select cid, pos1-pos0 from code_av where owner like ? and id" + file_ids
        cur.execute(sql, [owner])
        result = cur.fetchall()
        for row in result:
            coded_data.append(row)
        # Calculate the frequency of each code
        for code_ in self.codes:
            for coded_item in coded_data:
                if coded_item[0] == code_['cid']:
                    code_['count'] += coded_item[1]
        self._rollup_subcodes_into_parent_codes()  # sub-codes nest under their parent code <- L
        # Add the code count directly to each parent category, add parentname to each code
        for category in self.categories:
            for code_ in self.codes:
                if code_['catid'] == category['catid']:
                    category['count'] += code_['count']
                    code_['parentname'] = category['name']
        # Find leaf categories, add to parent categories, and gradually remove leaves
        # Until only top categories remain
        sub_categories = copy(self.categories)
        counter = 0
        while len(sub_categories) > 0 and counter < 5000:
            # Identify parent categories
            parent_list = []
            for super_cat in sub_categories:
                for child_cat in sub_categories:
                    if super_cat['catid'] == child_cat['supercatid']:
                        child_cat['parentname'] = super_cat['name']
                        parent_list.append(super_cat)
            # Identify leaf categories
            leaf_list = []
            for category in sub_categories:
                if category not in parent_list:
                    leaf_list.append(category)
            # Add counts for each leaf category to higher category
            for leaf_category in leaf_list:
                for cat in self.categories:
                    if cat['catid'] == leaf_category['supercatid']:
                        cat['count'] += leaf_category['count']
                sub_categories.remove(leaf_category)
            counter += 1
        combined = self.categories + self.codes
        if label_breaks:
            for item in combined:
                item['name'] = textwrap.fill(item['name'], 20).replace("\n", "<br>")
                item['parentname'] = textwrap.fill(item['parentname'], 20).replace("\n", "<br>")
        items = []
        values = []
        parents = []
        colors_map = {}  # sector colour: the code's own colour, neutral grey for categories <- L
        for sb_combined in combined:
            items.append(sb_combined['name'])
            values.append(sb_combined['count'])
            parents.append(sb_combined['parentname'])
            colors_map[sb_combined['name']] = sb_combined.get('color') or '#BFBFBF'
        # Create pandas DataFrame and Figure
        data = {'item': items, 'value': values, 'parent': parents}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        mask = df['value'] != 0
        if cutoff != "":
            mask = df['value'] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if chart == "sunburst":
            fig = px.sunburst(df[mask], names='item', parents='parent', values='value', branchvalues='total',
                              color='item', color_discrete_map=colors_map,
                              title=title + subtitle)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable <- L
            fig.show()
            self.helper_export(fig, f"{chart.capitalize()}_chart_code_av_segments")
        if chart == "treemap":
            fig = px.treemap(df[mask], names='item', parents='parent', values='value', branchvalues='total',
                             color='item', color_discrete_map=colors_map,
                             title=title + subtitle)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable <- L
            fig.show()
            self.helper_export(fig, f"{chart.capitalize()}_chart_code_av_segments")

    # ATTRIBUTES CHARTS SECTION
    def fill_combobox_attributes(self):
        """ Fill attributes if case or file is selected.
            attribute keys = name, memo, caseOrFile, valuetype
        """

        list_char = [""]
        list_num = [""]
        if self.ui.radioButton_file.isChecked():
            for a in self.attributes:
                if a['caseOrFile'] == "file" and a['valuetype'] == "character":
                    list_char.append(a['name'])
                if a['caseOrFile'] == "file" and a['valuetype'] == "numeric":
                    list_num.append(a['name'])
        else:
            for a in self.attributes:
                if a['caseOrFile'] == "case" and a['valuetype'] == "character":
                    list_char.append(a['name'])
                if a['caseOrFile'] == "case" and a['valuetype'] == "numeric":
                    list_num.append(a['name'])
        self.ui.comboBox_num_attributes.blockSignals(True)
        self.ui.comboBox_char_attributes.blockSignals(True)
        self.ui.comboBox_num_attributes.clear()
        self.ui.comboBox_char_attributes.clear()
        self.ui.comboBox_char_attributes.addItems(list_char)
        self.ui.comboBox_num_attributes.addItems(list_num)
        self.ui.comboBox_num_attributes.blockSignals(False)
        self.ui.comboBox_char_attributes.blockSignals(False)

        if self.ui.comboBox_char_attributes.currentIndex() == -1 and len(list_char) > 0:
            self.ui.comboBox_char_attributes.setCurrentIndex(0)
        if self.ui.comboBox_num_attributes.currentIndex() == -1 and len(list_num) > 0:
            self.ui.comboBox_num_attributes.setCurrentIndex(0)

    def character_attribute_charts(self):
        """ Character attributes are displayed as counts via bar charts. """

        file_or_case = "case"
        if self.ui.radioButton_file.isChecked():
            file_or_case = "file"
        attribute = self.ui.comboBox_char_attributes.currentText()
        title = _("Attribute bar chart")
        subtitle = "<br><sup>" + _(file_or_case) + _(" attribute: ") + attribute
        self.ui.comboBox_char_attributes.blockSignals(True)
        self.ui.comboBox_char_attributes.setCurrentIndex(0)
        self.ui.comboBox_char_attributes.blockSignals(False)

        cur = self.app.conn.cursor()
        cur.execute(
            "select value, count(value) from attribute where attr_type=? and name=? group by value order by upper(value)",
            [file_or_case, attribute])
        res = cur.fetchall()
        labels = []
        values = []
        for r in res:
            labels.append(r[0])
            values.append(r[1])
        # Create pandas DataFrame
        data = {'Value': labels, 'Count': values}
        df = pd.DataFrame(data)
        fig = px.bar(df, x='Count', y='Value', orientation='h', title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Bar_chart_attribute")

    def numeric_attribute_charts(self):
        """ Character attributes are displayed as boxplot charts. """

        file_or_case = "case"
        if self.ui.radioButton_file.isChecked():
            file_or_case = "file"
        attribute = self.ui.comboBox_num_attributes.currentText()
        title = _("Attribute histogram")
        subtitle = "<br><sup>" + _(file_or_case) + _(" attribute: ") + attribute
        self.ui.comboBox_num_attributes.blockSignals(True)
        self.ui.comboBox_num_attributes.setCurrentIndex(0)
        self.ui.comboBox_num_attributes.blockSignals(False)

        cur = self.app.conn.cursor()
        # Keep decimals, skip empty values
        cur.execute("select cast(value as real) from attribute where attr_type=? and name=? "
                    "and trim(ifnull(value,'')) != ''", [file_or_case, attribute])
        res = cur.fetchall()
        values = []
        for r in res:
            values.append(r[0])
        # Create pandas DataFrame
        data = {attribute: values}
        df = pd.DataFrame(data)
        fig = px.histogram(df, x=attribute, title=title + subtitle)
        fig.show()
        self.helper_export(fig, "Histogram_attribute")

    # HEATMAP CHARTS SECTION
    def heatmap_counter_by_file_and_code(self, owner, fid, cid, caseid=None):
        """ Get count of codings for this code and this file.
         Use spinbox_count_max to limit maximum counts for codes.
         This is to allow a wider spread of head map colours when there are extreme count differences.
         With caseid, text codings are limited to the text portion assigned to the case.
         """

        try:
            max_count = int(self.ui.lineEdit_count_limiter.text())
        except ValueError:
            max_count = 0  # No limit
        count = 0
        cur = self.app.conn.cursor()
        sql_t = "select count(cid) from code_text where owner like ? and cid=? and fid=?"
        params_t = [owner, cid, fid]
        if caseid is not None:
            sql_t = "select count(distinct code_text.ctid) from code_text join case_text on " \
                    "case_text.fid=code_text.fid and code_text.pos0 >= case_text.pos0 and " \
                    "code_text.pos1 <= case_text.pos1 where code_text.owner like ? and code_text.cid=? " \
                    "and code_text.fid=? and case_text.caseid=?"
            params_t.append(caseid)
        cur.execute(sql_t, params_t)
        result_t = cur.fetchone()
        if result_t is not None:
            count += result_t[0]
        sql_i = "select count(cid) from code_image where owner like ? and cid=? and id=?"
        cur.execute(sql_i, [owner, cid, fid])
        result_i = cur.fetchone()
        if result_i is not None:
            count += result_i[0]
        sql_av = "select count(cid) from code_av where owner like ? and cid=? and id=?"
        cur.execute(sql_av, [owner, cid, fid])
        result_av = cur.fetchone()
        if result_av is not None:
            count += result_av[0]
        if 0 < max_count < count:
            count = max_count
        return count

    def make_heatmap(self):
        """ Make a heat map based on cases or files.
        Use code count as the basic unit of measurement.
        Filters: Coder, selected category.
        Exclude from filters: Count; selected file; selected case
        TODO include in filters: Selected Attributes for Cases - uses attribute_file_ids and attributes_msg
        """

        self.get_selected_categories_and_codes()
        codes = deepcopy(self.codes)
        if len(codes) > 40:
            codes = codes[:40]
            Message(self.app, _("Too many codes"), _("Too many codes for display. Restricted to 40")).exec()
        # Filters
        heatmap_type = self.ui.comboBox_heatmap.currentData()  # canonical key, translation-safe
        if heatmap_type in (None, ""):
            return
        title = self.ui.comboBox_heatmap.currentText() + " " + _("Heatmap")
        self.get_selected_categories_and_codes()
        y_labels = []
        for c in codes:
            # Tried textwrap but with lots of labels this overlaps into a mess
            trimmed_name = c['name']
            if len(c['name']) > 100:
                trimmed_name = f"{c['name'][:100]}…"
            y_labels.append(trimmed_name)
            #y_labels.append(c['name'])
        category = self.ui.comboBox_category.currentText()
        self.ui.lineEdit_filter.setText("")
        self.ui.comboBox_case.setCurrentIndex(0)
        self.ui.comboBox_file.setCurrentIndex(0)
        owner, subtitle = self.owner_and_subtitle_helper()

        # Get all the coded data
        data = []
        x_labels = []
        cur = self.app.conn.cursor()
        if heatmap_type == "File":
            if not self.attribute_file_ids:
                sql = "select id, name from source order by name"
                cur.execute(sql)
                files = cur.fetchall()
            else:
                attr_msg, file_ids_txt = self.get_file_ids()
                sql = "select id, name from source where id " + file_ids_txt + " order by name"
                cur.execute(sql)
                files = cur.fetchall()
            if len(files) > 40:
                files = files[:40]
                Message(self.app, _("Too many files"), _("Too many files for display. Restricted to 40")).exec()
            for file_ in files:
                x_labels.append(file_[1])
            # Calculate the frequency of each code in each file
            # Each row is a code, each column is a file
            for code_ in codes:
                code_counts = []
                for file_ in files:
                    code_counts.append(self.heatmap_counter_by_file_and_code(owner, file_[0], code_['cid']))
                data.append(code_counts)
        if heatmap_type == "Case":
            if not self.attribute_file_ids:
                sql = "select caseid, name from cases order by name"
                cur.execute(sql)
                cases = cur.fetchall()
                if len(cases) > 40:
                    cases = cases[:40]
                    Message(self.app, _("Too many cases"), _("Too many cases for display. Restricted to 40")).exec()
                for c in cases:
                    x_labels.append(c[1])
                # Calculate the frequency of each code in each file
                # Each row is a code, each column is a file
                for code_ in codes:
                    code_counts = []
                    for c in cases:
                        cur.execute("SELECT distinct fid FROM case_text where caseid=?", [c[0]])
                        fids = cur.fetchall()
                        case_counts = 0
                        for fid in fids:
                            case_counts += self.heatmap_counter_by_file_and_code(owner, fid[0], code_['cid'], c[0])
                        code_counts.append(case_counts)
                    data.append(code_counts)
            else:
                attr_msg, file_ids_txt = self.get_file_ids()
                # print(self.attribute_case_ids_and_names)
                for c in self.attribute_case_ids_and_names:
                    x_labels.append(c[1])
                # Calculate the frequency of each code in each file
                # Each row is a code, each column is a file
                for code_ in codes:
                    code_counts = []
                    for c in self.attribute_case_ids_and_names:
                        cur.execute("SELECT distinct fid FROM case_text where caseid=?", [c[0]])
                        fids = cur.fetchall()
                        case_counts = 0
                        for fid in fids:
                            case_counts += self.heatmap_counter_by_file_and_code(owner, fid[0], code_['cid'], c[0])
                        code_counts.append(case_counts)
                    data.append(code_counts)
        if not data or not x_labels:
            Message(self.app, _("No data"), _("No data")).exec()
            self.ui.comboBox_heatmap.blockSignals(True)
            self.ui.comboBox_heatmap.setCurrentIndex(0)
            self.ui.comboBox_heatmap.blockSignals(False)
            return
        # Create the plot
        fig = px.imshow(data,
                        labels=dict(x=heatmap_type, y="Codes", color="Count"),
                        x=x_labels,
                        y=y_labels,
                        title=title + subtitle
                        )
        fig.update_xaxes(side="top")
        fig.show()
        self.helper_export(fig, f"Heatmap_codes_by_{heatmap_type.lower()}")
        self.ui.comboBox_heatmap.blockSignals(True)
        self.ui.comboBox_heatmap.setCurrentIndex(0)
        self.ui.comboBox_heatmap.blockSignals(False)
