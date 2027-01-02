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
from copy import copy
import csv
import datetime
import html as html_module
import io
import json
import logging
import math
from pathlib import Path
import random
import re
import tempfile  # Create a temporary file
import textwrap
import webbrowser
from matplotlib.backend_bases import MouseEvent
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtWidgets import QDialog
import shutil

from .chart_preview import figure_tables, image_figure, matplotlib_figure, preferred_size
from .chart_segments import AttributeSource, ChartSegmentsPanel, ChartSegmentSource, HistorySource, ids_sql, \
    SegmentPairSource, WordSource
from .exclude_list import EXCLUDED, ExcludeList, HIDDEN, read_words_file, single_word
from .GUI.ui_dialog_charts import Ui_DialogCharts
from .helpers import hide_collapsed_last_pane, Message, project_name_for_filenames, select_file_to_open, \
    select_file_to_save, set_splitter_sizes
from .report_attributes import DialogSelectAttributeParameters
from .report_relations import code_relation_type
from .ribbon_bar import card_rules, RibbonBar
from .simple_wordcloud import Wordcloud
from . import stopwords

logger = logging.getLogger(__name__)

MAX_IMAGE_PIXELS = 60_000_000  # Of a chart exported or copied as an image
MAX_IMAGE_SIDE = 30_000
MAX_BROWSER_NAME = 100  # Characters of a name in the web browser, where plotly does not cut long names
HIERARCHY_LINE = 20  # Characters of a line of a sunburst, treemap or icicle name in the web browser
BROWSER_IMAGE = {'format': 'png', 'width': 1800, 'height': 1200, 'scale': 2}  # Saved by its camera button


def save_tables_as_workbook(app, file_path, tables):
    """ Save tables as the sheets of an Excel file.
    Args:
        app : App class
        file_path : String
        tables : list of (sheet name, headers, rows)
    Returns: True when saved, the user has been told otherwise """

    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for sheet_name, headers, rows in tables:
        sheet = workbook.create_sheet(sheet_name)
        if headers:
            sheet.append([ViewCharts._spreadsheet_value(header) for header in headers])
            for cell in sheet[1]:
                cell.font = Font(bold=True)
            sheet.freeze_panes = "A2"
        for row in rows:
            sheet.append([ViewCharts._spreadsheet_value(value) for value in row])
        for index, column in enumerate(sheet.columns, 1):
            for cell in column:
                if cell.data_type == "f":  # A text that starts with = is not a formula
                    cell.data_type = "s"
            longest = max((len(str(cell.value)) for cell in column[:200] if cell.value is not None), default=0)
            sheet.column_dimensions[get_column_letter(index)].width = min(max(longest + 2, 8), 60)
    try:
        workbook.save(file_path)
    except OSError as err:
        logger.error(err)
        Message(app, _("Error"), str(err), "warning").exec()
        return False
    return True


class ViewCharts(QDialog):
    """ Dialog to view various charts of codes and categories. """

    def __init__(self, app):
        """ Set up the dialog. """

        QDialog.__init__(self)
        self.app = app
        self.settings = app.settings
        self.conn = app.conn
        self.attribute_parameters = []  # Parameters of the attribute selection
        self.attribute_file_ids = []  # For filtering based on attribute selection
        self.attribute_case_ids = []  # Cases that meet the case attributes, the charts keep to their text
        self.attribute_or_file_ids = []  # With 'or', files that meet a file attribute by themselves
        self.case_id = -1
        self.attributes_msg = ""  # Tooltip msg for filtering based on attribute selection
        self.code_names = _("Code names")  # Used for translations in data frame and plot display
        self.code_count = _("Code count")  # Used for translations in data frame and plot display
        self.total_characters = _("Total characters")  # Used for translations in data frame and plot display
        self.total_pixels = _("Total pixels")  # Used for translations in data frame and plot display
        self.total_millisecs = _("Total millisecs")  # Used for translations in data frame and plot display

        self.current_fig = None  # Plotly figure shown in the preview, used by the export buttons
        self.current_wordcloud_png = None  # Word cloud image shown in the preview
        self.current_wordcloud_words = []  # (word, count) of the word cloud shown in the preview
        self.current_chart_info = []  # (label, text) rows that describe the chart shown, for the data export
        self.current_chart_name = "Chart"  # Suggested file name for the exports
        self.current_data_csv = None  # Dataset of the coding history, offered in the browser view
        self.current_data_kpis = []  # (label, value) summary cards for the browser view
        self.preview_canvas = None
        self.current_word_boxes = []  # (word, x0, y0, x1, y1) of the word cloud shown in the preview
        self.wordcloud_arrangement = 0  # Seed of the places of the words, renewed by the Preview button
        self.exclude_list = ExcludeList(self.app.project_path)
        self.segment_source = None  # What the marks of the chart shown stand for
        self.chart_type_previewed = False  # The Preview button was used with the chart type selected
        self._preview_counter = 0
        self._refreshing = False
        # Word cloud image and browser page, removed with the dialog or when QualCoder closes
        self.temp_folder = tempfile.TemporaryDirectory(prefix="qualcoder_charts_", ignore_cleanup_errors=True)
        self.destroyed.connect(self.temp_folder.cleanup)
        # Set up the user interface from Designer.
        self.ui = Ui_DialogCharts()
        self.ui.setupUi(self)
        integers = QtGui.QIntValidator()
        self.ui.lineEdit_filter.setValidator(integers)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        # A text too long for its list shows in full as the tooltip
        self.combobox_hints = {}
        self.list_text_filters = {}  # Text typed to show only some items of a list, by the name of the list
        for combo in (self.ui.comboBox_chart_type, self.ui.comboBox_chart_data, self.ui.comboBox_relation,
                      self.ui.comboBox_file, self.ui.comboBox_case, self.ui.comboBox_category,
                      self.ui.comboBox_parent_code):
            self.combobox_hints[combo.objectName()] = combo.toolTip()
            combo.currentTextChanged.connect(lambda _text, c=combo: self._show_selection_as_tooltip(c))
        self.attributes_hint = self.ui.pushButton_attributes.toolTip()
        self.ui.pushButton_attributes.pressed.connect(self.select_attributes)
        self.ui.pushButton_attributes.setIcon(qta.icon('mdi6.variable'))
        self.ui.label_coder.setPixmap(qta.icon('mdi6.account').pixmap(22, 22))
        self.ui.label_select_file.setPixmap(qta.icon('mdi6.file-outline').pixmap(22, 22))
        self.ui.label_select_case.setPixmap(qta.icon('mdi6.briefcase-outline').pixmap(22, 22))
        self.ui.label_category.setPixmap(qta.icon('mdi6.file-tree').pixmap(22, 22))
        self.ui.label_parent_code.setPixmap(qta.icon('mdi6.subdirectory-arrow-right').pixmap(22, 22))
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
        # Filter by a code that has sub-codes; category and parent code exclude each other
        self.fill_parent_codes_combobox()
        self.ui.comboBox_parent_code.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.comboBox_parent_code.customContextMenuRequested.connect(self.combobox_parent_code_menu)
        self.ui.comboBox_category.currentIndexChanged.connect(self.clear_combobox_parent_code)
        self.ui.comboBox_parent_code.currentIndexChanged.connect(self.clear_combobox_category)

        # Chart type and data. Canonical keys in userData, labels translatable
        chart_types = [
            ('', ''),
            (_('Bar'), 'bar'),
            (_('Pie'), 'pie'),
            (_('Radar'), 'radar'),
            (_('Sunburst'), 'sunburst'),
            (_('Treemap'), 'treemap'),
            (_('Icicle'), 'icicle'),
            (_('Sankey'), 'sankey'),
            (_('Stacked bar'), 'stacked'),
            (_('Heatmap'), 'heatmap'),
            (_('Matrix'), 'matrix'),
            (_('Coding history'), 'timeline'),
            (_('Word cloud'), 'wordcloud'),
            (_('Attributes - bar (character)'), 'attr_char'),
            (_('Attributes - histogram (numeric)'), 'attr_num'),
        ]
        for label, key in chart_types:
            self.ui.comboBox_chart_type.addItem(label, key)
        self.ui.comboBox_chart_type.currentIndexChanged.connect(self.chart_type_changed)
        self.ui.comboBox_chart_data.currentIndexChanged.connect(self.chart_data_selected)
        self.ui.comboBox_orientation.addItem(_('Horizontal'), 'h')
        self.ui.comboBox_orientation.addItem(_('Vertical'), 'v')
        self.ui.comboBox_orientation.currentIndexChanged.connect(self.mark_preview_stale)
        # Same relation options, in the same order, as the Code relations report
        for label, key in [(_('All'), 'EIOP'), (_('Overlap'), 'O'), (_('Inclusion'), 'I'),
                           (_('Exact'), 'E'), (_('Proximity'), 'P'),
                           (_('Overlap and Inclusion'), 'OI'),
                           (_('Overlap, Inclusion and Exact'), 'OIE')]:
            self.ui.comboBox_relation.addItem(label, key)
        self.ui.comboBox_relation.currentIndexChanged.connect(self.chart_data_changed)
        self.ui.lineEdit_proximity.setValidator(QtGui.QIntValidator(0, 100000))
        self.ui.lineEdit_proximity.setText("200")
        self.ui.lineEdit_proximity.textChanged.connect(self.mark_preview_stale)
        self.ui.comboBox_font_size.currentIndexChanged.connect(self.redraw_preview_with_font_size)
        self.ui.checkBox_grayscale.stateChanged.connect(self.mark_preview_stale)
        self.ui.checkBox_hide_title.stateChanged.connect(self.mark_preview_stale)
        self.ui.radioButton_file.clicked.connect(self.attributes_of_files_or_cases_selected)
        self.ui.radioButton_case.clicked.connect(self.attributes_of_files_or_cases_selected)

        # QIntValidator does not use upper limits, it is based on number of digits entered. eg 99 possible
        self.ui.lineEdit_count_limiter.setValidator(QtGui.QIntValidator(0, 50))
        self.ui.lineEdit_count_limiter.setText("0")

        self.ui.label_section_wordcloud.setToolTip(_("Word cloud from coded text, memos, annotations, or a code cloud"))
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
        languages = ["  ", "Deutsch de", "English en", "Español es", "Français fr", "Italiano it", "Português pt",
                     "中文 zh"]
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
        self.ui.comboBox_wordcloud_shape.addItem(_('Rectangular'), 'rect')
        self.ui.comboBox_wordcloud_shape.addItem(_('Circular'), 'circle')
        self.ui.comboBox_wordcloud_shape.addItem(_('Triangular'), 'triangle')
        self.ui.comboBox_ngrams.currentIndexChanged.connect(self.update_exclude_list_table_state)
        for button, icon, action in ((self.ui.pushButton_add_word, 'mdi6.plus', self.add_excluded_word),
                                     (self.ui.pushButton_stopwords, 'mdi6.import', self.import_stopwords),
                                     (self.ui.pushButton_export_exclude_list, 'mdi6.export', self.export_exclude_list)):
            button.setIcon(qta.icon(icon, options=[{'scale_factor': 1.3}]))
            button.clicked.connect(action)
        header = self.ui.tableWidget_exclude_list.horizontalHeader()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.ui.tableWidget_exclude_list.sortByColumn(0, QtCore.Qt.SortOrder.AscendingOrder)
        self.ui.tableWidget_exclude_list.customContextMenuRequested.connect(self.exclude_list_table_menu)
        self.fill_exclude_list_table()
        # Word cloud default stopwords based on default language
        index = self.ui.comboBox_stopwords.findText(self.app.settings['language'],
                                                   QtCore.Qt.MatchFlag.MatchEndsWith)
        if index == -1:
            index = 0
        self.ui.comboBox_stopwords.setCurrentIndex(index)

        self.ui.pushButton_preview.setIcon(qta.icon('mdi6.play'))
        self.ui.pushButton_preview.pressed.connect(self.renew_wordcloud_arrangement)
        self.ui.pushButton_preview.pressed.connect(self.refresh_preview)
        self.ui.pushButton_export_png.setIcon(qta.icon('mdi6.image-outline'))
        self.ui.pushButton_export_png.pressed.connect(self.export_png)
        self.ui.pushButton_export_html.setIcon(qta.icon('mdi6.export'))
        self.ui.pushButton_export_html.pressed.connect(self.export_html_file)
        self.ui.pushButton_export_excel.setIcon(qta.icon('mdi6.file-excel-outline'))
        self.ui.pushButton_export_excel.pressed.connect(self.export_excel)
        self.ui.pushButton_open_browser.setIcon(qta.icon('mdi6.open-in-new'))
        self.ui.pushButton_open_browser.pressed.connect(self.open_in_browser)
        self.ui.pushButton_copy_image.setIcon(qta.icon('mdi6.content-copy'))
        self.ui.pushButton_copy_image.clicked.connect(self.copy_image_to_clipboard)
        self.set_export_buttons_enabled(False)
        self.ui.pushButton_segments_odt.setIcon(qta.icon('mdi6.file-document-outline'))
        self.ui.pushButton_segments_excel.setIcon(qta.icon('mdi6.file-excel-outline'))
        self.ui.pushButton_segments_excel.clicked.connect(self.export_segments_excel)
        self.segments_panel = ChartSegmentsPanel(self.app, self.ui.textEdit_chart_segments,
                                                 self.ui.label_chart_segments, self)
        self.ui.pushButton_segments_odt.clicked.connect(self.segments_panel.export_odt)
        self.side_pane_size = 0  # Last width of the side pane, 0 until it is shown
        self.ui.splitter_preview.setCollapsible(0, False)
        self.ui.splitter_preview.splitterMoved.connect(self.side_pane_resized)
        self.ui.pushButton_side_pane.clicked.connect(self.show_or_hide_side_pane)
        self.clear_side_pane()
        self.set_side_pane_visible(False)
        # A change of options does not redraw the chart, the Preview button does
        for combo in (self.ui.comboBox_coders, self.ui.comboBox_file, self.ui.comboBox_case,
                      self.ui.comboBox_category, self.ui.comboBox_parent_code,
                      self.ui.comboBox_wordcloud_background, self.ui.comboBox_wordcloud_foreground,
                      self.ui.comboBox_wordcloud_shape, self.ui.comboBox_ngrams, self.ui.comboBox_stopwords):
            combo.currentIndexChanged.connect(self.mark_preview_stale)
        for line_edit in (self.ui.lineEdit_filter, self.ui.lineEdit_count_limiter, self.ui.lineEdit_max_words,
                          self.ui.lineEdit_width, self.ui.lineEdit_height):
            line_edit.textChanged.connect(self.mark_preview_stale)
        self.ui.checkBox_reverse_range.stateChanged.connect(self.mark_preview_stale)
        self.ribbon = RibbonBar(self.ui.groupBox_ribbon, icon_bars=(self.ui.widget_segments_bar,))
        self.ui.widget_wordcloud.setStyleSheet(card_rules(int(self.app.settings['fontsize'])))
        self.chart_type_changed()
        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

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
        """Refresh cached attribute definitions, and the Data list when it shows attributes."""

        self._load_attributes()
        if self.current_chart_type_key() in ("attr_char", "attr_num"):
            self.fill_chart_data_combobox()

    def _on_project_data_changed(self, tables, source):
        """Refresh chart attribute options when attribute metadata changes elsewhere."""

        if source is self or not isinstance(tables, list):
            return
        changed_tables = set(tables)
        self._refresh_filter_comboboxes(changed_tables)
        if self.attribute_parameters and changed_tables.intersection(
                {"attribute", "attribute_type", "cases", "case_text"}):
            self._update_files_from_attributes()
            self.mark_preview_stale()
        if changed_tables.intersection(
                {"code_text", "code_image", "code_av", "code_name", "code_cat", "cases", "case_text", "source",
                 "attribute", "attribute_type", "annotation", "journal"}):
            if self.segments_panel.names is None:
                self.mark_preview_stale()
            elif source is self.segments_panel:
                self._redraw_chart_keeping_side_pane()
            else:
                self.segments_panel.get_coded_segments_all_files()
                self.mark_preview_stale()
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
        if "code_name" in changed_tables:
            self._refill_combobox_keeping_selection(self.ui.comboBox_parent_code, self._codes_with_subcodes())
        if "code_cat" in changed_tables:
            categories = self.app.get_codes_categories()[1]
            self._refill_combobox_keeping_selection(self.ui.comboBox_category, categories)

    def _refill_combobox_keeping_selection(self, combobox, named_items):
        """Refill a filter combobox, a selection that no longer exists goes back to blank. Its text filter stays."""

        selected = combobox.currentText()
        combobox.blockSignals(True)
        combobox.clear()
        combobox.addItems([""] + [item['name'] for item in named_items])
        combobox.setCurrentIndex(max(combobox.findText(selected), 0))
        combobox.blockSignals(False)
        self._show_items_with_text(combobox, self.list_text_filters.get(combobox.objectName(), ""))

    def _show_selection_as_tooltip(self, combobox):
        """ The tooltip of a list is its selected text, or its hint when nothing is selected.
        It also tells the text filter of the list. """

        text = combobox.currentText()
        tooltip = text if text != "" else self.combobox_hints[combobox.objectName()]
        text_filter = self.list_text_filters.get(combobox.objectName(), "")
        if text_filter != "":
            tooltip += "\n" + _("Text filter") + ": " + text_filter
        combobox.setToolTip(tooltip)

    def current_chart_type_key(self):
        """ Stable key of the selected chart type, '' when none is selected. """

        key = self.ui.comboBox_chart_type.currentData()
        return key if key is not None else ""

    def current_chart_data_key(self):
        """ Stable key of the selected data option, '' when none is selected. """

        key = self.ui.comboBox_chart_data.currentData()
        return key if key is not None else ""

    def chart_type_changed(self):
        """ Fill the Data list for the selected chart type and show only the options that apply to it. """

        chart = self.current_chart_type_key()
        self.fill_chart_data_combobox()
        self.ui.widget_wordcloud.setVisible(chart == "wordcloud")
        for widget in (self.ui.label_chart_attributes, self.ui.radioButton_file, self.ui.radioButton_case):
            widget.setVisible(chart in ("attr_char", "attr_num"))
        cutoff_visible = chart in ("", "bar", "pie", "radar", "sunburst", "treemap", "icicle", "sankey", "matrix")
        self.ui.label_filter.setVisible(cutoff_visible)
        self.ui.lineEdit_filter.setVisible(cutoff_visible)
        limiter_visible = chart in ("", "heatmap")
        self.ui.label_upper_count.setVisible(limiter_visible)
        self.ui.lineEdit_count_limiter.setVisible(limiter_visible)
        for widget in (self.ui.label_font_size, self.ui.comboBox_font_size):
            widget.setVisible(chart != "wordcloud")
        orientation_visible = chart in ("bar", "stacked")
        self.ui.label_orientation.setVisible(orientation_visible)
        self.ui.comboBox_orientation.setVisible(orientation_visible)
        self.update_relation_rows()
        self.update_exclude_list_table_state()
        self.clear_preview()

    def clear_preview(self):
        """ Another chart type was selected: the chart shown and its segments belong to the previous one. """

        self.chart_type_previewed = False
        self.segment_source = None
        self.clear_side_pane()
        self.show_preview_message(_("Select a chart type and data to preview."))
        self.ui.pushButton_preview.setIcon(qta.icon('mdi6.play'))

    def chart_data_selected(self):
        """ Another Data option was selected: draw it, once this chart type has a preview to update. """

        self.chart_data_changed()
        if self.chart_type_previewed:
            self.refresh_preview()

    def attributes_of_files_or_cases_selected(self):
        """ The attribute charts change between files and cases, the Data list has other attributes. """

        self.fill_chart_data_combobox()
        if self.current_chart_data_key() == "":
            self.clear_preview()
            return
        self.chart_data_selected()

    def chart_data_changed(self):
        """ The Data or Relation selection changed: refresh the rows that only apply to
        some combinations, and mark the preview as stale. """

        self.update_relation_rows()
        self.update_exclude_list_table_state()
        self.mark_preview_stale()

    def update_relation_rows(self):
        """ The Relation row only applies to the code relations matrix, and the proximity
        gap only when the selected relation set includes Proximity. """

        is_relations = (self.current_chart_type_key() == 'matrix'
                        and self.current_chart_data_key() == 'mx_relations')
        self.ui.label_relation.setVisible(is_relations)
        self.ui.comboBox_relation.setVisible(is_relations)
        proximity = is_relations and 'P' in self.selected_relation_types()
        self.ui.label_proximity.setVisible(proximity)
        self.ui.lineEdit_proximity.setVisible(proximity)

    def selected_relation_types(self):
        """ Set of relation characters selected in the Relation combobox. """

        key = self.ui.comboBox_relation.currentData()
        return set(key) if key else {'E', 'I', 'O', 'P'}

    def fill_chart_data_combobox(self):
        """ Fill the Data combobox with the options valid for the selected chart type.
        Item userData holds a stable untranslated key, so dispatch is translation safe. """

        chart = self.current_chart_type_key()
        measures = [(_('Code frequency'), 'freq'),
                    (_('Code by characters'), 'chars'),
                    (_('Code by image area'), 'area'),
                    (_('Code by audio/video segments'), 'av')]
        options = []
        if chart in ('bar', 'pie', 'sunburst', 'treemap', 'icicle'):
            options = measures
        elif chart == 'radar':
            options = [(_('Code frequency'), 'freq')]
        elif chart == 'sankey':
            options = measures + [(_('Co-occurrence (text)'), 'cooccur'),
                                  (_('Codes by case'), 'code_case'),
                                  (_('Codes by document'), 'code_file')]
        elif chart == 'matrix':
            options = [(_('Codes by file'), 'mx_file'),
                       (_('Codes by file (% of file)'), 'mx_file_pct'),
                       (_('Codes by case'), 'mx_case'),
                       (_('Codes by case (% of case)'), 'mx_case_pct'),
                       (_('Code relations'), 'mx_relations')]
        elif chart == 'timeline':
            options = [(_('Codes created and applied'), 'events'),
                       (_('Applications only'), 'applications'),
                       (_('Creations only'), 'creations')]
        elif chart == 'stacked':
            options = [(_('Files by codes'), 'files_by_codes'),
                       (_('Codes by files'), 'codes_by_files'),
                       (_('Cases by codes'), 'cases_by_codes'),
                       (_('Codes by cases'), 'codes_by_cases')]
        elif chart == 'heatmap':
            options = [(_('File'), 'File'), (_('Case'), 'Case'),
                       (_('Code co-occurrence'), 'Cooccurrence')]
        elif chart == 'wordcloud':
            options = [(_('Coded text segments'), 'coded_text'),
                       (_('Code memos'), 'code_memos'),
                       (_('Coded segment memos'), 'coded_memos'),
                       (_('All memos and annotations'), 'all_memos'),
                       (_('Code cloud - codes sized by frequency'), 'code_cloud')]
        elif chart in ('attr_char', 'attr_num'):
            file_or_case = 'file' if self.ui.radioButton_file.isChecked() else 'case'
            valuetype = 'character' if chart == 'attr_char' else 'numeric'
            options = [(a['name'], a['name']) for a in self.attributes
                       if a['caseOrFile'] == file_or_case and a['valuetype'] == valuetype]
        previous_key = self.current_chart_data_key()
        self.ui.comboBox_chart_data.blockSignals(True)
        self.ui.comboBox_chart_data.clear()
        for label, key in options:
            self.ui.comboBox_chart_data.addItem(label, key)
        index = self.ui.comboBox_chart_data.findData(previous_key)
        if index >= 0:
            self.ui.comboBox_chart_data.setCurrentIndex(index)
        self.ui.comboBox_chart_data.blockSignals(False)
        self._show_selection_as_tooltip(self.ui.comboBox_chart_data)

    def bar_orientation(self):
        """ 'h' or 'v' from the orientation combobox, defaults to horizontal. """

        key = self.ui.comboBox_orientation.currentData()
        return key if key in ('h', 'v') else 'h'

    def mark_preview_stale(self):
        """ An option changed since the chart was drawn: the Preview button shows it needs a refresh. """

        if self.current_fig is not None or self.current_wordcloud_png is not None:
            self.ui.pushButton_preview.setIcon(qta.icon('mdi6.refresh'))

    def refresh_preview(self):
        """ Build the selected chart with the current filters and draw it in the preview. """

        if self._refreshing:
            return
        chart = self.current_chart_type_key()
        data = self.current_chart_data_key()
        if chart == "" or data == "":
            self.show_preview_message(_("Select a chart type and data to preview."))
            return
        self._refreshing = True
        self.chart_type_previewed = True
        self.segment_source = None
        self.clear_side_pane()
        self.setCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            self.current_data_csv = None
            self.current_data_kpis = []
            if chart == "wordcloud":
                png_path = self.make_word_cloud_png()
                if png_path is None:
                    self.show_preview_message(_("No coded text found for the current selection."))
                else:
                    self.current_chart_info = (self._describe_chart(self.owner_and_subtitle_helper()[1])
                                               + self._describe_exclude_list())
                    self.segment_source = self._segment_source_of_chart(chart, data)
                    self.display_wordcloud(png_path)
            else:
                fig = self.build_current_figure(chart, data)
                if fig is None or self._has_only_zeros(fig):
                    self.show_preview_message(_("No data to display for the current selection."))
                else:
                    self.current_chart_info = self._describe_chart(fig.layout.title.text)
                    self.segment_source = self._segment_source_of_chart(chart, data, fig)
                    if self.ui.checkBox_grayscale.isChecked():
                        fig = self._grayscale_figure(fig)
                    self.display_figure(self._apply_title_style(fig))
        except Exception as err:
            logger.exception("Chart preview error")
            self.show_preview_message(_("Could not build the chart: ") + str(err))
        finally:
            self.unsetCursor()
            self._refreshing = False
            self.ui.pushButton_preview.setIcon(qta.icon('mdi6.play'))

    def _redraw_chart_keeping_side_pane(self):
        """ A coding was changed in the side pane: draw the chart again and show the segments of the same mark. """

        names = self.segments_panel.names
        scroll_position = self.ui.textEdit_chart_segments.verticalScrollBar().value()
        self.refresh_preview()
        if self.segment_source is None:
            return
        self.segments_panel.show_segments_of_mark(self.segment_source, names)
        self.ui.textEdit_chart_segments.verticalScrollBar().setValue(scroll_position)
        self._set_segment_export_buttons_enabled(True)

    def build_current_figure(self, chart, data):
        """ Plotly figure for a chart type key and a data key. Word clouds are images, built apart.
        Args:
            chart : String chart type key
            data : String data key, or attribute name for the attribute charts
        Returns:
            plotly Figure, None when there is no data """

        self.get_selected_categories_and_codes()
        self.current_chart_name = self._chart_export_name(chart, data)
        if chart == "bar":
            builders = {'freq': self.barchart_code_frequency,
                        'chars': self.barchart_code_volume_by_characters,
                        'area': self.barchart_code_volume_by_area,
                        'av': self.barchart_code_volume_by_segments}
            return builders[data]()
        if chart == "pie":
            builders = {'freq': self.piechart_code_frequency,
                        'chars': self.piechart_code_volume_by_characters,
                        'area': self.piechart_code_volume_by_area,
                        'av': self.piechart_code_volume_by_segments}
            return builders[data]()
        if chart == "radar":
            return self.radar_code_frequency()
        if chart in ("sunburst", "treemap", "icicle", "sankey"):
            if chart == "sankey" and data == "cooccur":
                return self.sankey_cooccurrence()
            if chart == "sankey" and data == "code_case":
                return self.sankey_codes_by_cases()
            if chart == "sankey" and data == "code_file":
                return self.sankey_codes_by_files()
            self.helper_for_matching_category_and_code_name()
            builders = {'freq': self.hierarchy_code_frequency,
                        'chars': self.hierarchy_code_volume_by_characters,
                        'area': self.hierarchy_code_volume_by_area,
                        'av': self.hierarchy_code_volume_by_segments}
            return builders[data](chart)
        if chart == "matrix":
            if data == "mx_relations":
                return self.matrix_code_relations()
            grouper = "case" if data.startswith("mx_case") else "file"
            return self.matrix_codes_by_grouper(grouper, percent=data.endswith("_pct"))
        if chart == "timeline":
            return self.timeline_coding_history(data)
        if chart == "stacked":
            builders = {'files_by_codes': self.stacked_barchart_files_by_codes,
                        'codes_by_files': self.stacked_barchart_codes_by_files,
                        'cases_by_codes': self.stacked_barchart_cases_by_codes,
                        'codes_by_cases': self.stacked_barchart_codes_by_cases}
            return builders[data]()
        if chart == "heatmap":
            return self.make_heatmap(data)
        if chart == "attr_char":
            return self.character_attribute_charts(data)
        if chart == "attr_num":
            return self.numeric_attribute_charts(data)
        return None

    @staticmethod
    def _has_only_zeros(fig):
        """ A pie or a sankey without any value, e.g. with a count cut off of 0, has nothing to draw. """

        trace = fig.data[0]
        if trace.type not in ("pie", "sankey"):
            return False
        return not any(trace.values if trace.type == "pie" else trace.link.value)

    @staticmethod
    def _chart_export_name(chart, data):
        """ Suggested file name of an exported chart, without extension, e.g. Pie_chart_code_count. """

        measures = {'freq': "code_count", 'chars': "code_text_characters", 'area': "code_image_area",
                    'av': "code_av_segments", 'cooccur': "code_cooccurrence", 'code_case': "codes_by_case",
                    'code_file': "codes_by_file"}
        if chart in ("bar", "pie", "radar", "sunburst", "treemap", "icicle", "sankey"):
            return f"{chart.capitalize()}_chart_{measures[data]}"
        if chart == "stacked":
            return f"Stacked_bar_chart_{data}"
        if chart == "heatmap":
            return "Heatmap_code_cooccurrence" if data == "Cooccurrence" else f"Heatmap_codes_by_{data.lower()}"
        if chart == "matrix":
            names = {'mx_file': "codes_by_file", 'mx_file_pct': "codes_by_file_percent", 'mx_case': "codes_by_case",
                     'mx_case_pct': "codes_by_case_percent", 'mx_relations': "code_relations"}
            return f"Matrix_{names[data]}"
        if chart == "timeline":
            return f"Coding_history_{data}"
        if chart == "attr_char":
            return "Bar_chart_attribute"
        if chart == "attr_num":
            return "Histogram_attribute"
        return "Chart"

    def _apply_title_style(self, fig):
        """ Smaller title above the chart, or no title when Hide title is ticked. """

        if self.ui.checkBox_hide_title.isChecked():
            fig.update_layout(title_text=None, margin=dict(t=20))
            return fig
        fig.update_layout(title=dict(font=dict(size=13), x=0.01, xanchor='left'), margin=dict(t=80))
        return fig

    # Room a category label needs so that labels do not collide
    GRID_ROW_PX = 26
    GRID_COL_PX = 42

    def _size_grid_figure(self, fig, rows, cols):
        """ A heatmap or matrix too large for the preview area takes the size it needs in the browser. """

        needed_h = self.GRID_ROW_PX * rows + 260
        needed_w = self.GRID_COL_PX * cols + 360
        panel_w = max(self.ui.stackedWidget_preview.width(), 400)
        panel_h = max(self.ui.stackedWidget_preview.height(), 300)
        if needed_w > panel_w or needed_h > panel_h:
            fig.update_layout(width=max(needed_w, panel_w), height=max(needed_h, panel_h))
        fig.update_xaxes(automargin=True)
        fig.update_yaxes(automargin=True)
        return fig

    def preview_font_size(self):
        """ Points of the labels of the chart, as listed in the .ui. """

        return int(self.ui.comboBox_font_size.currentText())

    def redraw_preview_with_font_size(self):
        """ Draw the chart shown again with the font size selected, without reading its data again. """

        if self.current_fig is not None:
            self.display_figure(self.current_fig)

    def display_figure(self, fig):
        """ Draw a plotly figure in the preview, as a static picture. """

        font_size = self.preview_font_size()
        needed_w, needed_h = preferred_size(fig, font_size)
        width = max(self.ui.stackedWidget_preview.width() - 4, needed_w, 400)
        height = max(self.ui.stackedWidget_preview.height() - 4, needed_h, 300)
        figure = matplotlib_figure(fig, width / 100, height / 100, font_size)
        self.current_fig = fig
        self.current_wordcloud_png = None
        self._show_preview_canvas(figure, needed_w, needed_h)

    def display_wordcloud(self, png_path):
        """ Show the word cloud image in the preview. """

        figure = image_figure(png_path, word_boxes=self.current_word_boxes)
        self.current_fig = None
        self.current_wordcloud_png = png_path
        self._show_preview_canvas(figure, 0, 0)
        if self.exclude_list_applies():
            self.preview_canvas.setToolTip(
                _("Click on a word to see its segments, right click to exclude or hide it"))
            self.preview_canvas.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
            self.preview_canvas.customContextMenuRequested.connect(self.wordcloud_menu)

    def _show_preview_canvas(self, figure, minimum_width, minimum_height):
        """ Put a matplotlib figure in the preview area, in place of the previous one.
        A minimum size larger than the area makes the area scroll. """

        if self.preview_canvas is not None:
            self.ui.verticalLayout_preview.removeWidget(self.preview_canvas)
            self.preview_canvas.deleteLater()
        self.preview_canvas = FigureCanvas(figure)
        self.preview_canvas.setMinimumSize(minimum_width, minimum_height)
        if self.segment_source is not None:
            self.preview_canvas.setToolTip(_("Click to see the coded segments"))
            self.preview_canvas.mpl_connect("button_press_event", self.chart_clicked)
            self.preview_canvas.mpl_connect("motion_notify_event", self.show_hand_over_chart_marks)
        self.ui.verticalLayout_preview.addWidget(self.preview_canvas)
        self.ui.stackedWidget_preview.setCurrentWidget(self.ui.page_preview_chart)
        self.set_export_buttons_enabled(True)

    # --- coded segments of the chart ---

    def _segment_source_of_chart(self, chart, data, fig=None):
        """ What the marks of the chart just built stand for, with the filters in use.
        Args:
            chart : String chart type key
            data : String data key, or attribute name for the attribute charts
            fig : plotly Figure, None for a word cloud
        Returns: ChartSegmentSource """

        if chart in ("attr_char", "attr_num"):
            grouper = "file" if self.ui.radioButton_file.isChecked() else "case"
            return AttributeSource({}, grouper=grouper, group_ids=self._ids_of_group_names(grouper), attribute=data)
        file_filter = self.get_file_ids()[1]
        options = {'cids_of_name': {c['name']: {c['cid']} for c in self.codes},
                   'owner': self.owner_and_subtitle_helper()[0], 'file_filter': file_filter,
                   'text_filter': self._inside_case_text_sql(), 'case_filter': self._only_selected_cases_sql()}
        if chart == "wordcloud" and data != "code_cloud":
            return self._word_source(data, options)
        if chart == "timeline":
            return HistorySource(**options)
        if chart == "sankey":
            labels = fig.data[0].node.label
            options['links'] = tuple((labels[source], labels[target]) for source, target
                                     in zip(fig.data[0].link.source, fig.data[0].link.target))
        if data in ("cooccur", "Cooccurrence"):
            return SegmentPairSource(**options)
        if data == "mx_relations":
            gap = self.ui.lineEdit_proximity.text()
            return SegmentPairSource(**options, relations=frozenset(self.selected_relation_types()),
                                     largest_gap=int(gap) if gap.isdigit() else 0)
        volumes = {'chars': ("ctid",), 'area': ("imid",), 'av': ("avid",)}
        groupers = {'files_by_codes': "file", 'codes_by_files': "file", 'cases_by_codes': "case",
                    'codes_by_cases': "case", 'mx_file': "file", 'mx_file_pct': "file", 'mx_case': "case",
                    'mx_case_pct': "case", 'File': "file", 'Case': "case", 'code_file': "file", 'code_case': "case"}
        if data in volumes:
            options['segment_types'] = volumes[data]
        if data in groupers:
            options['grouper'] = groupers[data]
            options['group_ids'] = self._ids_of_group_names(groupers[data])
            options['code_is_first'] = data not in ("codes_by_files", "codes_by_cases")
        elif chart in ("sunburst", "treemap", "icicle", "sankey"):
            options['cids_of_name'] = self._cids_of_hierarchy_names()
            options['code_is_first'] = False  # The target of a sankey link is what its width counts
            options['links'] = ()
        return ChartSegmentSource(**options)

    def _ids_of_group_names(self, grouper):
        """ {file or case name: id}. """

        groups = self.app.get_filenames() if grouper == "file" else self.app.get_casenames()
        return {group['name']: group['id'] for group in groups}

    @staticmethod
    def _own_codings_name(code_name):
        """ Name of the sankey node of the codings of a code itself, apart from those of its sub-codes.
        The name of the code and a space, as both nodes read the same. """

        return code_name + " "

    def _cids_of_hierarchy_names(self):
        """ {code or category name: cids whose codings it adds up, with those of its sub-codes and sub-categories}. """

        sub_codes, codes_of_category, sub_categories = {}, {}, {}
        for code_ in self.codes:
            sub_codes.setdefault(code_.get('supercid'), []).append(code_['cid'])
            codes_of_category.setdefault(code_['catid'], []).append(code_['cid'])
        for category in self.categories:
            sub_categories.setdefault(category['supercatid'], []).append(category['catid'])

        def with_descendants(ids, children):
            found, pending = set(), list(ids)
            while pending:
                id_ = pending.pop()
                if id_ not in found:
                    found.add(id_)
                    pending += children.get(id_, [])
            return found

        cids_of_name = {c['name']: with_descendants([c['cid']], sub_codes) for c in self.codes}
        for category in self.categories:
            catids = with_descendants([category['catid']], sub_categories)
            cids = [cid for catid in catids for cid in codes_of_category.get(catid, [])]
            cids_of_name[category['name']] = with_descendants(cids, sub_codes)
        for code_ in self.codes:
            cids_of_name.setdefault(self._own_codings_name(code_['name']), {code_['cid']})
        return cids_of_name

    def _word_source(self, data, options):
        """ Where the words of a word cloud come from, the same texts as _gather_wordcloud_texts.
        Args:
            data : String data key
            options : dictionary of ChartSegmentSource fields """

        notes = []
        if data in ("code_memos", "all_memos"):
            notes = [(_("Code"), [(c['name'], c['memo']) for c in self.codes]),
                     (_("Category"), [(c['name'], c['memo']) for c in self.categories])]
        if data == "all_memos":
            file_filter = options['file_filter']
            in_files = in_cases = ""
            if file_filter != "":
                in_files = f" and source.id{file_filter}"
                in_cases = " and caseid in " + ids_sql(caseid for caseid, _name in self._cases_of_selection())
            in_case_text = self._inside_case_text_sql("annotation")
            notes += [(_("File"), "select name, memo from source where memo is not null" + in_files),
                      (_("Case"), "select name, memo from cases where memo is not null" + in_cases),
                      (_("Annotation"), "select source.name, annotation.memo from annotation join source on "
                                        "source.id=annotation.fid where annotation.owner glob ?" + in_files
                                        + in_case_text),
                      (_("Journal"), "select name, jentry from journal where owner glob ?")]
        if data == "coded_text":
            options['segment_types'] = ("ctid",)
        return WordSource(**options, texts=data, notes=tuple(notes))

    def show_hand_over_chart_marks(self, event):
        """ The pointer turns into a hand over a bar, slice or cell that can be clicked. """

        if self.preview_canvas.figure.names_at(event) is None:
            self.preview_canvas.unsetCursor()
        else:
            self.preview_canvas.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

    def chart_clicked(self, event):
        """ Show the coded segments of the bar, slice or cell clicked, at the right of the chart. """

        if event.button != 1 or event.dblclick:
            return
        names = self.preview_canvas.figure.names_at(event)
        if names is None:
            return
        self.setCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            self.segments_panel.show_segments_of_mark(self.segment_source, names)
        finally:
            self.unsetCursor()
        self._set_segment_export_buttons_enabled(True)
        if self.ui.widget_chart_segments.isHidden():
            self.set_side_pane_visible(True)

    def show_or_hide_side_pane(self):
        """ The Side pane button. The coded segments stay in the pane while it is hidden. """

        self.set_side_pane_visible(self.ui.widget_chart_segments.isHidden())

    def set_side_pane_visible(self, visible):
        """ Show the side pane with its last width, or hide it. """

        width = self.ui.splitter_preview.width()
        if visible:
            pane_width = self.side_pane_size if 0 < self.side_pane_size < width else width * 2 // 5
            chart_width = width - pane_width - self.ui.splitter_preview.handleWidth()
            set_splitter_sizes(self.ui.splitter_preview, [chart_width, pane_width])
        else:
            set_splitter_sizes(self.ui.splitter_preview, [width, 0])
        self._update_side_pane_icon()

    def side_pane_resized(self):
        """ The divider was dragged: remember the width, or hide the pane when it has none left. """

        hide_collapsed_last_pane(self.ui.splitter_preview)
        if not self.ui.widget_chart_segments.isHidden():
            self.side_pane_size = self.ui.splitter_preview.sizes()[1]
        self._update_side_pane_icon()

    def _update_side_pane_icon(self):
        """ Same icons as the side pane of Code text. """

        icon = 'mdi6.arrow-expand-left' if self.ui.widget_chart_segments.isHidden() else 'mdi6.arrow-collapse-right'
        self.ui.pushButton_side_pane.setIcon(qta.icon(icon, options=[{'scale_factor': 1.3}]))

    def clear_side_pane(self):
        """ Empty the side pane, its segments belong to the previous chart. """

        self.segments_panel.clear_segments()
        self._set_segment_export_buttons_enabled(False)

    def _set_segment_export_buttons_enabled(self, enabled):
        self.ui.pushButton_segments_odt.setEnabled(enabled)
        self.ui.pushButton_segments_excel.setEnabled(enabled)

    def show_preview_message(self, message):
        """ Show a short message in place of the chart. """

        self.current_fig = None
        self.current_wordcloud_png = None
        self.ui.label_preview_message.setText(message)
        self.ui.stackedWidget_preview.setCurrentWidget(self.ui.page_preview_message)
        self.set_export_buttons_enabled(False)

    def set_export_buttons_enabled(self, enabled):
        """ Export and browser buttons only work with a chart in the preview. A word cloud is an image,
        so it has no interactive html file. """

        self.ui.pushButton_export_png.setEnabled(enabled)
        self.ui.pushButton_export_html.setEnabled(enabled and self.current_fig is not None)
        self.ui.pushButton_export_excel.setEnabled(enabled)
        self.ui.pushButton_open_browser.setEnabled(enabled)
        self.ui.pushButton_copy_image.setEnabled(enabled)

    def _figure_for_image(self):
        """ The chart drawn again at a fixed size, so its image does not depend on the size of the window.
        Returns: matplotlib Figure, and its dots per inch, fewer for a very large chart """

        font_size = self.preview_font_size()
        needed_w, needed_h = preferred_size(self.current_fig, font_size)
        width, height = max(12.0, needed_w / 100), max(8.0, needed_h / 100)
        dpi = min(200.0, math.sqrt(MAX_IMAGE_PIXELS / (width * height)), MAX_IMAGE_SIDE / max(width, height))
        return matplotlib_figure(self.current_fig, width, height, font_size), dpi

    def copy_image_to_clipboard(self):
        """ Copy the chart of the preview to the clipboard, the same image as the png export. """

        if self.current_wordcloud_png is not None:
            image = QtGui.QImage(self.current_wordcloud_png)
        elif self.current_fig is not None:
            figure, dpi = self._figure_for_image()
            figure.set_dpi(dpi)
            canvas = FigureCanvasAgg(figure)
            canvas.draw()
            width, height = canvas.get_width_height()
            image = QtGui.QImage(canvas.buffer_rgba(), width, height, 4 * width,
                                 QtGui.QImage.Format.Format_RGBA8888).convertToFormat(QtGui.QImage.Format.Format_RGB32)
        else:
            return
        QtWidgets.QApplication.clipboard().setImage(image)
        button = self.ui.pushButton_copy_image
        QtWidgets.QToolTip.showText(button.mapToGlobal(QtCore.QPoint(0, button.height())), _("Copied to clipboard"), button)

    def export_png(self):
        """ Export the chart of the preview as a png image. """

        if self.current_fig is None and self.current_wordcloud_png is None:
            return
        file_path = select_file_to_save(self.app, f"{self.current_chart_name}.png")
        if not file_path:
            return
        try:
            if self.current_wordcloud_png is not None:
                shutil.copyfile(self.current_wordcloud_png, file_path)
            else:
                figure, dpi = self._figure_for_image()
                figure.savefig(file_path, dpi=dpi)
        except OSError as err:
            logger.error(err)
            Message(self.app, _("Error"), str(err), "warning").exec()
            return
        Message(self.app, _("Chart exported"), file_path).exec()

    def export_html_file(self):
        """ Export the chart of the preview as an interactive html file. Not for word clouds, which are images. """

        if self.current_fig is None:
            return
        file_path = select_file_to_save(self.app, f"{self.current_chart_name}.html")
        if not file_path:
            return
        try:
            self._browser_figure().write_html(file_path, config=self._browser_config())
        except OSError as err:
            logger.error(err)
            Message(self.app, _("Error"), str(err), "warning").exec()
            return
        Message(self.app, _("Chart exported"), file_path).exec()

    def export_excel(self):
        """ Export the data of the chart of the preview as a spreadsheet, to build other charts from it. """

        tables = self._chart_data_tables()
        if not tables:
            return
        file_path = select_file_to_save(self.app, f"{self.current_chart_name}.xlsx")
        if not file_path:
            return
        exported = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
        info = self.current_chart_info + [[_("Project"), self.app.project_name], [_("Exported"), exported]]
        if save_tables_as_workbook(self.app, file_path, tables + [("Info", [], info)]):
            Message(self.app, _("Chart data exported"), file_path).exec()

    def export_segments_excel(self):
        """ Export the coded segments of the panel as a spreadsheet. """

        table = self.segments_panel.spreadsheet_table()
        file_path = select_file_to_save(self.app, f"{self.current_chart_name}_segments.xlsx")
        if not file_path:
            return
        exported = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
        info = self.current_chart_info + [[_("Content"), self.ui.label_chart_segments.text()],
                                          [_("Project"), self.app.project_name], [_("Exported"), exported]]
        if save_tables_as_workbook(self.app, file_path, [table, ("Info", [], info)]):
            Message(self.app, _("Coded segments exported"), file_path).exec()

    @staticmethod
    def _spreadsheet_value(value):
        """ Text without the control characters that a spreadsheet cell refuses. Other values as they are. """

        return ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value

    def _chart_data_tables(self):
        """ Data of the chart of the preview as (sheet name, headers, rows) tables. Empty when nothing is shown. """

        if self.current_wordcloud_png is not None:
            return [("Data", [_("Word"), _("Count")], [list(pair) for pair in self.current_wordcloud_words])]
        if self.current_fig is None:
            return []
        if self.current_data_csv is None:
            return figure_tables(self.current_fig)
        # Coding history: the table offered in the browser view, with dates as dates
        rows = list(csv.reader(io.StringIO(self.current_data_csv)))
        for row in rows[1:]:
            try:
                row[0] = datetime.datetime.fromisoformat(row[0])
            except ValueError:
                pass
        return [("Data", rows[0], rows[1:])]

    def _describe_chart(self, title):
        """ Rows that tell which chart and selection the exported data belongs to.
        Args:
            title : String chart title as built for plotly, the selection follows its first line break """

        plain = html_module.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", title or "")))
        title_line, _separator, selection = plain.partition("\n")
        chart = f"{self.ui.comboBox_chart_type.currentText()} - {self.ui.comboBox_chart_data.currentText()}"
        return [[_("Chart"), chart], [_("Title"), title_line.strip()], [_("Selection"), " ".join(selection.split())]]

    def open_in_browser(self):
        """ Open the chart of the preview in the default web browser, interactive for plotly charts. """

        if self.current_wordcloud_png is not None:
            webbrowser.open(Path(self.current_wordcloud_png).as_uri())
            return
        if self.current_fig is None:
            return
        if self.current_data_csv is None:
            self._browser_figure().show(config=self._browser_config())
            return
        # Coding history: page with summary cards and a CSV download of the data
        self._preview_counter += 1
        browser_path = Path(self.temp_folder.name) / f"chart_browser_{self._preview_counter}.html"
        browser_path.write_text(self._browser_html_with_data(self._browser_figure(), self.current_data_csv,
                                                             self.current_data_kpis), encoding='utf-8')
        webbrowser.open(browser_path.as_uri())

    def _browser_config(self):
        """ Camera button of the web page: a large image, named as the other exports of the chart. """

        name = f"{project_name_for_filenames(self.app)}_{self.current_chart_name}".lstrip("_")
        return {'toImageButtonOptions': dict(BROWSER_IMAGE, filename=name)}

    def _browser_figure(self):
        """ Copy of the chart of the preview for the web browser and the html file, where plotly neither cuts
        nor wraps long names: the names of a hierarchy go in short lines and the other long names are cut. """

        fig = go.Figure(self.current_fig)
        for trace in fig.data:
            if trace.type in ("sunburst", "icicle", "treemap"):
                if trace.ids is None:
                    trace.ids = trace.labels  # With ids, a name stays under its parent whatever its label shows
                # A treemap shows a name with children in a thin header, where more lines would shrink it
                in_header = set(trace.parents) if trace.type == "treemap" else set()
                trace.labels = [str(name) if key in in_header
                                else textwrap.fill(str(name), HIERARCHY_LINE).replace("\n", "<br>")
                                for name, key in zip(trace.labels, trace.ids)]
            if trace.type == "pie":
                labels = [self._cut_for_browser(name) for name in trace.labels]
                if len(set(labels)) == len(labels):  # Slices with the same label would be added up
                    trace.labels = labels
            if trace.name:
                trace.name = self._cut_for_browser(trace.name)
        for letter in "xy":
            axis = fig.layout[letter + "axis"]
            names = list(axis.categoryarray or ())
            for trace in fig.data:
                if trace.type in ("bar", "heatmap", "scatter") and trace[letter] is not None:
                    names += list(trace[letter])
            names = [name for name in dict.fromkeys(names) if isinstance(name, str)]
            if not any(len(name) > MAX_BROWSER_NAME for name in names):
                continue
            # Tick texts are cut, the names on the axis stay whole. Code names may come with their colour square.
            texts = dict(zip(axis.tickvals, axis.ticktext)) if axis.tickvals and axis.ticktext else {}
            shown = []
            for name in names:
                text, escaped = texts.get(name), html_module.escape(name, quote=False)
                if text is None:
                    text = self._cut_for_browser(name)
                elif text.endswith(escaped):
                    text = text[:-len(escaped)] + html_module.escape(self._cut_for_browser(name), quote=False)
                shown.append(text)
            axis.update(tickmode='array', tickvals=names, ticktext=shown)
        return fig

    @staticmethod
    def _cut_for_browser(name):
        """ A name with the characters shown in the web browser at most. """

        name = str(name)
        return name if len(name) <= MAX_BROWSER_NAME else name[:MAX_BROWSER_NAME] + "…"

    def _browser_html_with_data(self, fig, csv_text, kpis):
        """ Full html page for the external browser: KPI cards, the interactive chart
        and a button that downloads the underlying dataset as CSV, generated
        client-side with a Blob. """

        fig_html = fig.to_html(full_html=False, include_plotlyjs=True, config=self._browser_config())
        kpi_html = ""
        for label, value in kpis:
            kpi_html += ("<div class=\"kpi\"><div class=\"kpi-value\">" + str(value)
                         + "</div><div class=\"kpi-label\">" + html_module.escape(str(label))
                         + "</div></div>")
        # \u003c escapes '<' so user data (e.g. '</script>' inside a memo) cannot
        # break out of the script block
        csv_js = json.dumps(csv_text).replace('<', '\\u003c')
        button_label = html_module.escape(_('Download data (CSV)'))
        page_title = html_module.escape(_('Coding history'))
        html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{page_title} - QualCoder</title>
<style>
body {{ font-family: sans-serif; margin: 16px; }}
.kpi-row {{ display: flex; gap: 12px; margin-bottom: 12px; }}
.kpi {{ border: 1px solid #ccc; border-radius: 6px; padding: 10px 18px; text-align: center; }}
.kpi-value {{ font-size: 1.6em; font-weight: bold; }}
.kpi-label {{ color: #666; }}
.toolbar {{ margin-bottom: 12px; }}
button {{ padding: 6px 14px; }}
</style>
</head>
<body>
<div class="kpi-row">{kpi_html}</div>
<div class="toolbar"><button onclick="downloadCsv()">{button_label}</button></div>
{fig_html}
<script>
function downloadCsv() {{
  const blob = new Blob([{csv_js}], {{type: 'text/csv;charset=utf-8;'}});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = 'qualcoder_coding_history.csv';
  link.click();
  URL.revokeObjectURL(link.href);
}}
</script>
</body>
</html>"""
        return html

    def fill_files_combobox(self, text=""):
        files_combobox_list = [""]
        for f in self.files:
            files_combobox_list.append(f['name'])
        self.ui.comboBox_file.addItems(files_combobox_list)

    def combobox_file_menu(self, position):
        self._text_filter_menu(self.ui.comboBox_file, position, _('File filter'))

    def _text_filter_menu(self, combobox, position, title):
        """ Context menu of a list, to show only the items that contain a text.
        Args:
            combobox : QComboBox
            position : QPoint of the right click
            title : String title of the text input
        """

        menu = QtWidgets.QMenu(self)
        action_filter = menu.addAction(_("Text filter"))
        action = menu.exec(combobox.mapToGlobal(position))
        if action != action_filter:
            return
        text, ok = QtWidgets.QInputDialog.getText(self, title, _('Text:'))
        if not ok:
            return
        self._show_items_with_text(combobox, text)

    def _show_items_with_text(self, combobox, text):
        """ Show only the items of a list that contain the text, in upper or lower case.
        The blank item stays, it selects them all. An empty text shows every item. """

        self.list_text_filters[combobox.objectName()] = text
        view = combobox.view()
        for row in range(combobox.count()):
            item = combobox.itemText(row)
            view.setRowHidden(row, item != "" and text.casefold() not in item.casefold())
        self._show_selection_as_tooltip(combobox)

    def fill_cases_combobox(self):
        cases_combobox_list = [""]
        for f in self.cases:
            cases_combobox_list.append(f['name'])
        self.ui.comboBox_case.addItems(cases_combobox_list)

    def combobox_case_menu(self, position):
        self._text_filter_menu(self.ui.comboBox_case, position, _('Case filter'))

    def fill_categories_combobox(self):
        categories_combobox_list = [""]
        for c in self.categories:
            categories_combobox_list.append(c['name'])
        self.ui.comboBox_category.addItems(categories_combobox_list)

    def combobox_category_menu(self, position):
        self._text_filter_menu(self.ui.comboBox_category, position, _('Text filter'))

    def _codes_with_subcodes(self):
        """ Codes that are the parent of other codes, sorted by name. """

        codes = self.app.get_codes_categories()[0]
        parent_cids = {code['supercid'] for code in codes if code.get('supercid') is not None}
        return sorted((code for code in codes if code['cid'] in parent_cids), key=lambda code: code['name'].casefold())

    def fill_parent_codes_combobox(self):
        """ Fill the list of codes that have sub-codes. A selection restricts the chart to that code
        and its sub-codes. """

        self.ui.comboBox_parent_code.blockSignals(True)
        self.ui.comboBox_parent_code.clear()
        self.ui.comboBox_parent_code.addItems([""] + [code['name'] for code in self._codes_with_subcodes()])
        self.ui.comboBox_parent_code.blockSignals(False)

    def combobox_parent_code_menu(self, position):
        """ Text filter context menu for the parent code combobox. """

        self._text_filter_menu(self.ui.comboBox_parent_code, position, _('Text filter'))

    def clear_combobox_parent_code(self):
        """ Clear the parent code selection when a category is selected.
        The two filters are mutually exclusive. """

        self.ui.comboBox_parent_code.blockSignals(True)
        self.ui.comboBox_parent_code.setCurrentIndex(0)
        self.ui.comboBox_parent_code.blockSignals(False)
        self._show_selection_as_tooltip(self.ui.comboBox_parent_code)

    def clear_combobox_category(self):
        """ Clear the category selection when a parent code is selected.
        The two filters are mutually exclusive. """

        self.ui.comboBox_category.blockSignals(True)
        self.ui.comboBox_category.setCurrentIndex(0)
        self.ui.comboBox_category.blockSignals(False)
        self._show_selection_as_tooltip(self.ui.comboBox_category)

    def get_selected_stopwords_path(self):
        """ Determina de forma segura qué archivo de exclusión enviar a la Nube de Palabras.
        Determine which stopwords file to send to the Word Cloud. """

        # 1. Get language code or "" from combobox. Obtener el código de idioma (ej. "es") del combo box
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

        # 2. FALLBACK: Prevenir crashes creando un archivo temporal vacío si no hay nada seleccionado
        fallback_file = Path(tempfile.gettempdir()) / "qc_vacio_seguridad.txt"  # 
        if not Path(fallback_file).exists():
            try:
                with open(fallback_file, 'w', encoding='utf-8') as f:
                    f.write("") 
            except Exception as e:
                logger.error("Unable to create backup file: " + str(e))
        return fallback_file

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
        self._set_files_from_attributes(ui)
        if not self.attribute_file_ids:
            if len(ui.parameters) > 1:
                Message(self.app, _("Nothing found") + " " * 20, _("No matching files found")).exec()
            self._clear_attribute_selection()
            self.mark_preview_stale()
            return
        # Attributes replace any file or case selection
        for combobox in (self.ui.comboBox_file, self.ui.comboBox_case):
            combobox.blockSignals(True)
            combobox.setCurrentIndex(0)
            combobox.blockSignals(False)
            self._show_selection_as_tooltip(combobox)
        self.mark_preview_stale()

    def _set_files_from_attributes(self, ui):
        """ Limit the charts to the files and cases that match the attributes.
        A case attribute keeps the charts to the text of the cases that meet it, as the Code retrieval report.
        Args:
            ui : DialogSelectAttributeParameters with its results
        """

        self.attribute_parameters = ui.parameters
        file_ids = set(ui.result_file_ids)
        self.attribute_case_ids = sorted(set(ui.result_case_ids))
        self.attribute_or_file_ids = []
        if ui.parameters[0][0] == "BOOLEAN_OR":
            self.attribute_or_file_ids = sorted(set(ui.select_attributes_file_ids()))
        elif any(len(a) > 1 and a[1] == 'case' for a in ui.parameters):
            # A file shared by cases can match each case attribute through a different case
            file_ids &= self._file_ids_of_cases(self.attribute_case_ids)
        self.attribute_file_ids = sorted(file_ids)
        self.attributes_msg = ui.tooltip_msg.replace(_("Show files:"), "")
        self._show_attributes_filter()

    def _file_ids_of_cases(self, case_ids):
        """ Set of ids of the files assigned to the cases, whole or in part. """

        if not case_ids:
            return set()
        cur = self.app.conn.cursor()
        cur.execute(f"select distinct fid from case_text where caseid in {ids_sql(case_ids)}")
        return {row[0] for row in cur.fetchall()}

    def _update_files_from_attributes(self):
        """ Match the attributes again, as their values changed.
        Called by: _on_project_data_changed """

        ui = DialogSelectAttributeParameters(self.app)
        ui.match_parameters(self.attribute_parameters)
        if len(ui.parameters) == 1:  # Boolean parameter, the attributes no longer exist
            self._clear_attribute_selection()
            return
        self._set_files_from_attributes(ui)
        if not self.attribute_file_ids:
            self.attribute_file_ids = [-1]  # An empty list is all files, no file has id -1

    def _clear_attribute_selection(self):
        """ Remove the attribute selection, the charts are no longer limited by attributes. """

        self.attribute_parameters = []
        self.attribute_file_ids = []
        self.attribute_case_ids = []
        self.attribute_or_file_ids = []
        self.attributes_msg = ""
        self._show_attributes_filter()

    def _show_attributes_filter(self):
        """ The Attributes button shows whether an attribute selection is in use, and which. """

        active = self.attributes_msg != ""
        self.ui.pushButton_attributes.setIcon(qta.icon('mdi6.variable-box' if active else 'mdi6.variable'))
        self.ui.pushButton_attributes.setToolTip(self.attributes_msg if active else self.attributes_hint)

    def clear_combobox_files(self):
        """ Clear file selection if a case is selected.
        Clear any attributes selected.
        Called on combobox_case index change. """
        self.ui.comboBox_file.blockSignals(True)
        self.ui.comboBox_file.setCurrentIndex(0)
        self.ui.comboBox_file.blockSignals(False)
        self._show_selection_as_tooltip(self.ui.comboBox_file)
        self._clear_attribute_selection()

    def clear_combobox_cases(self):
        """ Clear case selection if a file is selected.
        Clear any attributes selected.
        Called on combobox_file index change. """

        self.ui.comboBox_case.blockSignals(True)
        self.ui.comboBox_case.setCurrentIndex(0)
        self.ui.comboBox_case.blockSignals(False)
        self._show_selection_as_tooltip(self.ui.comboBox_case)
        self._clear_attribute_selection()
        self.case_id = -1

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

    def _selected_case_ids(self):
        """ Ids of the cases the charts keep to: the selected case, or the cases that meet the case attributes.
        Empty when the selection is not by cases. Call after get_file_ids. """

        if self.attribute_file_ids:
            return self.attribute_case_ids
        return [self.case_id] if self.case_id > 0 else []

    def _inside_case_text_sql(self, alias="code_text"):
        """ Sql condition that keeps the text codings inside the text assigned to the selected cases.
        With attributes joined by 'or', the files that meet a file attribute count whole.
        Empty when the selection is not by cases. Call after get_file_ids.
        Args:
            alias : String name or alias of the code_text table in the query """

        case_ids = self._selected_case_ids()
        if not case_ids:
            return ""
        inside = (f"exists (select 1 from case_text where case_text.caseid in {ids_sql(case_ids)} "
                  f"and case_text.fid={alias}.fid and {alias}.pos0 >= case_text.pos0 "
                  f"and {alias}.pos1 <= case_text.pos1)")
        if self.attribute_or_file_ids:
            return f" and ({inside} or {alias}.fid in {ids_sql(self.attribute_or_file_ids)})"
        return " and " + inside

    def _only_selected_cases_sql(self):
        """ Sql condition on case_text that leaves out the other cases that share text or files with the
        selected cases. Empty when the selection is not by cases. Call after get_file_ids. """

        case_ids = self._selected_case_ids()
        if not case_ids:
            return ""
        only = f"case_text.caseid in {ids_sql(case_ids)}"
        if self.attribute_or_file_ids:
            only = f"({only} or case_text.fid in {ids_sql(self.attribute_or_file_ids)})"
        return " and " + only

    def _cases_of_selection(self):
        """ (caseid, name) of the cases of the file, case or attribute selection, sorted by name.
        Every case when nothing is selected. """

        _case_file_name, file_ids = self.get_file_ids()
        sql = "select distinct cases.caseid, cases.name from cases"
        if self.case_id > 0:
            sql += f" where cases.caseid={int(self.case_id)}"
        elif file_ids != "":
            sql += " join case_text on case_text.caseid=cases.caseid where case_text.fid" + file_ids \
                   + self._only_selected_cases_sql()
        cur = self.app.conn.cursor()
        cur.execute(sql + " order by cases.name")
        return cur.fetchall()

    def get_selected_categories_and_codes(self):
        """ The base state contains all categories and codes.
        A selected category, via combo box selection, restricts the categories and codes.
        """

        self.codes, self.categories = self.app.get_codes_categories()
        # Extra keys for hierarchy charts
        for code in self.codes:
            code['count'] = 0
            code['parentname'] = ""
            code['color'] = self._readable_code_colour(code['color'])
        for cat in self.categories:
            cat['count'] = 0
            cat['parentname'] = ""

        node = self.ui.comboBox_category.currentText()
        if node == "":
            self.apply_parent_code_filter()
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

    def apply_parent_code_filter(self):
        """ Restrict codes to the selected parent code and its descendant sub-codes.
        Categories are emptied so the parent code becomes the root of hierarchy charts. """

        parent_code_name = self.ui.comboBox_parent_code.currentText()
        if parent_code_name == "":
            return
        root = None
        for code in self.codes:
            if code['name'] == parent_code_name:
                root = code
                break
        if root is None:
            return
        subtree = [root]
        selected_cids = {root['cid']}
        changed = True
        while changed:
            changed = False
            for code in self.codes:
                if code['cid'] not in selected_cids and code.get('supercid') in selected_cids:
                    subtree.append(code)
                    selected_cids.add(code['cid'])
                    changed = True
        self.codes = subtree
        self.categories = []

    def owner_and_subtitle_helper(self):
        """ Create subtitle with owner, selected files, cases, attributes
        Names are escaped, a title takes text between < and > as html.
         return:
            String owner as an sql glob pattern, * for all the coders
            String subtitle of owner, category, case selected
         """

        def escaped(text):
            return html_module.escape(text, quote=False)

        subtitle = "<br><sup>"
        owner = self.ui.comboBox_coders.currentText()
        if owner == "":
            owner = '*'
            subtitle += _("Coders: all") + " "
        else:
            subtitle += _("Coder: ") + escaped(owner) + " "
            owner = re.sub(r"([*?\[])", r"[\1]", owner)  # Characters with a meaning for glob, taken as they are
        if self.ui.comboBox_category.currentText() != "":
            subtitle += _("Category: ") + escaped(self.ui.comboBox_category.currentText()) + " "
        if self.ui.comboBox_parent_code.currentText() != "":
            subtitle += _("Code: ") + escaped(self.ui.comboBox_parent_code.currentText()) + " "
        if self.ui.comboBox_file.currentText() != "":
            subtitle += _("File: ") + escaped(self.ui.comboBox_file.currentText()) + " "
        if self.ui.comboBox_case.currentText() != "":
            subtitle += _("Case: ") + escaped(self.ui.comboBox_case.currentText()) + " "
        if self.attributes_msg != "":
            subtitle += _("Attributes: ") + escaped(self.attributes_msg) + " "
        return owner, subtitle

    def _get_filter_cutoff_text(self):
        """ Cut off value from the filter box, empty if it is not a whole number. """

        cutoff_text = self.ui.lineEdit_filter.text()
        try:
            int(cutoff_text)
        except ValueError:
            return ""
        return cutoff_text

    def _count_cutoff(self):
        """ Whole number in the count cut off box, 0 when it is empty. """

        cutoff = self._get_filter_cutoff_text()
        return int(cutoff) if cutoff != "" else 0

    def make_word_cloud_png(self):
        """ Word cloud image for the preview, from the source chosen in the Data list: coded text segments,
        code memos, coded segment memos, all memos and annotations, or the code names sized by frequency.
        Returns:
            String filepath of a temporary png, None when there is no text """

        data_key = self.current_chart_data_key()
        self.get_selected_categories_and_codes()
        frequencies = None
        color_map = None
        texts = []
        if data_key == "code_cloud":
            frequencies, color_map = self._code_frequencies_for_cloud()
            if not frequencies:
                return None
        else:
            texts = self._gather_wordcloud_texts(data_key)
            if not any(text.strip() for text in texts):
                return None

        # Create image
        background = self.ui.comboBox_wordcloud_background.currentData()
        foreground = self.ui.comboBox_wordcloud_foreground.currentData()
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
            max_words = max(1, int(self.ui.lineEdit_max_words.text()))
        except ValueError:
            max_words = 200
            self.ui.lineEdit_max_words.setText("200")
        reverse_colors = self.ui.checkBox_reverse_range.isChecked()
        ngrams = int(self.ui.comboBox_ngrams.currentText())
        stopwords_path = str(self.get_selected_stopwords_path())  # Must be string object for wordcloud
        mask = self._wordcloud_mask(self.ui.comboBox_wordcloud_shape.currentData(), width, height)
        excluded_words, hidden_words = [], []
        if self.exclude_list_applies():
            excluded_words = self.exclude_list.excluded
            hidden_words = self.exclude_list.hidden
        self._preview_counter += 1
        filepath = str(Path(self.temp_folder.name) / f"wordcloud_{self._preview_counter}.png")
        cloud = Wordcloud(self.app, texts, width=width, height=height, max_words=max_words,
                          background_color=background, text_color=foreground, reverse_colors=reverse_colors,
                          ngrams=ngrams, stopwords_filepath2=stopwords_path, save_filepath=filepath,
                          open_in_browser=False, mask=mask, frequencies=frequencies, color_map=color_map,
                          excluded_words=excluded_words, hidden_words=hidden_words,
                          random_state=self.wordcloud_arrangement)
        self.current_wordcloud_words = cloud.shown_words
        self.current_word_boxes = cloud.word_boxes
        if not Path(filepath).exists():
            return None
        if self.ui.checkBox_grayscale.isChecked():
            from PIL import Image
            Image.open(filepath).convert('L').save(filepath)
        self.current_chart_name = "QualCoder_Wordcloud"
        return filepath

    # --- excluded and hidden words ---

    def exclude_list_applies(self):
        """ The list works with single words, not with n-grams nor with the names of a code cloud. """

        return (self.current_chart_type_key() == "wordcloud" and self.current_chart_data_key() != "code_cloud"
                and self.ui.comboBox_ngrams.currentText() == "1")

    def update_exclude_list_table_state(self):
        """ The table and its buttons are disabled when the list is not used. """

        for widget in (self.ui.tableWidget_exclude_list, self.ui.pushButton_add_word, self.ui.pushButton_stopwords,
                       self.ui.pushButton_export_exclude_list):
            widget.setEnabled(self.exclude_list_applies())

    def renew_wordcloud_arrangement(self):
        """ The words take other places in the next cloud. """

        self.wordcloud_arrangement = random.randrange(2 ** 32)

    def fill_exclude_list_table(self):
        table = self.ui.tableWidget_exclude_list
        labels = {EXCLUDED: _("Excluded"), HIDDEN: _("Hidden")}
        table.setSortingEnabled(False)  # Sorting would move the rows while they are filled
        words = self.exclude_list.words()
        table.setRowCount(len(words))
        for row, (word, status) in enumerate(words.items()):
            table.setItem(row, 0, QtWidgets.QTableWidgetItem(word))
            table.setItem(row, 1, QtWidgets.QTableWidgetItem(labels[status]))
        table.setSortingEnabled(True)

    def wordcloud_menu(self, position):
        """ Context menu of a word of the cloud, to exclude or hide it. """

        canvas = self.preview_canvas
        event = MouseEvent("button_press_event", canvas, *canvas.mouseEventCoords(QtCore.QPointF(position)))
        names = canvas.figure.names_at(event)
        if names is None or not self.exclude_list_applies():
            return
        word = names[0]
        menu = QtWidgets.QMenu(self)
        menu.setToolTipsVisible(True)
        action_exclude = menu.addAction(_("Exclude: ") + word)
        action_exclude.setToolTip(_("Not counted, as a stop word. Another word can take its place."))
        action_hide = menu.addAction(_("Hide: ") + word)
        action_hide.setToolTip(_("Not drawn until Charts is opened again. No other word takes its place."))
        action = menu.exec(canvas.mapToGlobal(position))
        if action is None:
            return
        if action == action_exclude:
            self._change_exclude_list(self.exclude_list.exclude, [word])
        else:
            self._change_exclude_list(self.exclude_list.hide, word)

    def exclude_list_table_menu(self, position):
        """ Context menu of the table of excluded and hidden words. """

        table = self.ui.tableWidget_exclude_list
        if table.itemAt(position) is None:
            return
        menu = QtWidgets.QMenu(self)
        action_remove = menu.addAction(_("Remove from list"))
        if menu.exec(table.viewport().mapToGlobal(position)) != action_remove:
            return
        words = {table.item(index.row(), 0).text() for index in table.selectionModel().selectedRows()}
        self._change_exclude_list(self.exclude_list.remove, words)

    def add_excluded_word(self):
        """ Type a word to exclude. """

        text, ok = QtWidgets.QInputDialog.getText(self, _("Add word"), _("Word to exclude:"))
        if not ok or text.strip() == "":
            return
        word = single_word(text)
        if word == "":
            Message(self.app, _("Add word"), _("Type a single word.")).exec()
            return
        self._change_exclude_list(self.exclude_list.exclude, [word])

    def import_stopwords(self):
        """ Add the stop words of a text file to the list of the project. """

        file_path = select_file_to_open(self.app, _("Select stopwords file"), "Text Files (*.txt)")
        if file_path == "":
            return
        try:
            words, skipped = read_words_file(file_path)
        except OSError as err:
            logger.error(err)
            Message(self.app, _("Error"), str(err), "warning").exec()
            return
        before = len(self.exclude_list.excluded)
        if words and not self._change_exclude_list(self.exclude_list.exclude, words):
            return
        msg = _("Words added: ") + str(len(self.exclude_list.excluded) - before)
        if skipped:
            msg += "\n" + _("Lines skipped, not a single word: ") + str(skipped)
        Message(self.app, _("Import stop words"), msg).exec()

    def export_exclude_list(self):
        """ Export the excluded words as a text file that can be imported in another project. """

        if not self.exclude_list.excluded:
            Message(self.app, _("Export"), _("There are no excluded words.")).exec()
            return
        file_path = select_file_to_save(self.app, "exclude_list.txt")
        if not file_path:
            return
        try:
            self.exclude_list.export_words(file_path)
        except OSError as err:
            logger.error(err)
            Message(self.app, _("Error"), str(err), "warning").exec()
            return
        Message(self.app, _("List exported"), file_path).exec()

    def _change_exclude_list(self, change, *args):
        """ Save a change of the list and draw again the cloud shown.
        Returns: True when saved, the user has been told otherwise """

        try:
            change(*args)
        except OSError as err:
            logger.error(err)
            Message(self.app, _("Error"), str(err), "warning").exec()
            return False
        self.fill_exclude_list_table()
        if self.current_wordcloud_png is not None and self.exclude_list_applies():
            self.refresh_preview()
        return True

    def _describe_exclude_list(self):
        """ Rows with the words left out of the cloud, for the exported data. """

        if not self.exclude_list_applies():
            return []
        rows = [[_("Excluded words"), ", ".join(sorted(self.exclude_list.excluded))],
                [_("Hidden words"), ", ".join(sorted(self.exclude_list.hidden))]]
        return [row for row in rows if row[1] != ""]

    def _gather_wordcloud_texts(self, data_key):
        """ List of texts for the word cloud, by data source. Apart, as no n-gram goes from one to the next.
        Args:
            data_key : String
                'coded_text' - coded text segments (all segments per code, filtered)
                'code_memos' - memos of the selected codes and their categories
                'coded_memos' - memos attached to coded segments (text, image, A/V)
                'all_memos' - code, category, file, case and coded segment memos,
                              plus annotations and journal entries
        """

        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()
        cur = self.app.conn.cursor()
        allowed_cids = {c['cid'] for c in self.codes}
        values = []
        if data_key in ("coded_text",):
            for c in self.codes:
                sql = "select seltext from code_text where cid=? and owner glob ?"
                if file_ids != "":
                    sql += " and fid" + file_ids + self._inside_case_text_sql()
                cur.execute(sql, [c['cid'], owner])
                for row in cur.fetchall():  # all segments; fetchone only took the first one
                    if row[0]:
                        values.append(row[0])
        if data_key in ("code_memos", "all_memos"):
            for c in self.codes:
                if c.get('memo'):
                    values.append(c['memo'])
            for category in self.categories:
                if category.get('memo'):
                    values.append(category['memo'])
        if data_key in ("coded_memos", "all_memos"):
            for table, fid_col in (("code_text", "fid"), ("code_image", "id"), ("code_av", "id")):
                sql = f"select cid, memo from {table} where memo is not null and memo != '' and owner glob ?"
                if file_ids != "":
                    sql += f" and {fid_col}" + file_ids
                if table == "code_text":
                    sql += self._inside_case_text_sql()
                cur.execute(sql, [owner])
                for cid, memo in cur.fetchall():
                    if cid in allowed_cids:
                        values.append(memo)
        if data_key == "all_memos":
            sql = "select memo from source where memo is not null and memo != ''"
            if file_ids != "":
                sql += " and id" + file_ids
            cur.execute(sql)
            values += [row[0] for row in cur.fetchall()]
            sql = "select memo from cases where memo is not null and memo != ''"
            if file_ids != "":
                sql += " and caseid in " + ids_sql(caseid for caseid, _name in self._cases_of_selection())
            cur.execute(sql)
            values += [row[0] for row in cur.fetchall()]
            sql = "select memo from annotation where memo is not null and memo != '' and owner glob ?"
            if file_ids != "":
                sql += " and fid" + file_ids + self._inside_case_text_sql("annotation")
            cur.execute(sql, [owner])
            values += [row[0] for row in cur.fetchall()]
            cur.execute("select jentry from journal where jentry is not null and jentry != '' and owner glob ?",
                        [owner])
            values += [row[0] for row in cur.fetchall()]
        return values

    def _code_frequencies_for_cloud(self):
        """ Code cloud: {code name: coding count} across the three coding tables, and
        {code name: code colour} so each code keeps its own colour. """

        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()
        cur = self.app.conn.cursor()
        counts = {}
        for table, fid_col in (("code_text", "fid"), ("code_image", "id"), ("code_av", "id")):
            sql = f"select cid, count(*) from {table} where owner glob ?"
            if file_ids != "":
                sql += f" and {fid_col}" + file_ids
            if table == "code_text":
                sql += self._inside_case_text_sql()
            sql += " group by cid"
            cur.execute(sql, [owner])
            for cid, count in cur.fetchall():
                counts[cid] = counts.get(cid, 0) + count
        frequencies = {}
        color_map = {}
        for c in self.codes:
            count = counts.get(c['cid'], 0)
            if count > 0:
                frequencies[c['name']] = count
                color_map[c['name']] = c.get('color') or '#888888'
        return frequencies, color_map

    @staticmethod
    def _wordcloud_mask(shape_key, width, height):
        """ Cloud shape mask for the wordcloud library: a 2D uint8 array where 255 is
        masked out and 0 is free to draw on. None keeps the rectangular default.
        Args:
            shape_key : String 'rect', 'circle' or 'triangle'
        """

        if shape_key in (None, "", "rect"):
            return None
        import numpy as np  # wordcloud already depends on numpy and PIL
        from PIL import Image, ImageDraw
        img = Image.new('L', (width, height), 255)
        draw = ImageDraw.Draw(img)
        if shape_key == "circle":
            diameter = min(width, height)
            x0 = (width - diameter) // 2
            y0 = (height - diameter) // 2
            draw.ellipse([x0, y0, x0 + diameter - 1, y0 + diameter - 1], fill=0)
        elif shape_key == "triangle":
            draw.polygon([(width // 2, 0), (0, height - 1), (width - 1, height - 1)], fill=0)
        return np.array(img)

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
                  "and code_text.pos1 <= case_text.pos1 where code_text.cid=? and code_text.owner glob ?"
            if file_ids != "":
                sql += " and code_text.fid" + file_ids + self._inside_case_text_sql() + self._only_selected_cases_sql()
            sql += ") coded on coded.caseid=cases.caseid order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_text = cur.fetchall()
            sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                  " join code_image on code_image.id=case_text.fid where \
             cid=? and code_image.owner glob ? order by cases.name asc"
            if file_ids != "":
                sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                      "join code_image on code_image.id=case_text.fid where " \
                      "cid=? and code_image.owner glob ? and code_image.id" + file_ids + \
                      self._only_selected_cases_sql() + " order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchall()
            sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
            " join code_av on case_text.fid=code_av.id where \
            cid=? and code_av.owner glob ? order by cases.name asc"
            if file_ids != "":
                sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                "join code_av on code_av.id=case_text.fid where " \
                "cid=? and code_av.owner glob ? and code_av.id" + file_ids + self._only_selected_cases_sql() + \
                      " order by cases.name asc"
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
                codes.append(c['name'])
                cases.append(item[0])
                counts.append(item[1])

        # Create stacked bar chart
        data = {
            _('Cases'): cases,
            _('Codes'): codes,
            _('Counts'): counts
        }
        df = pd.DataFrame(data)
        if df.empty:
            return None
        x_col, y_col = _("Counts"), _("Cases")
        if self.bar_orientation() == 'v':  # orientation from the combobox
            x_col, y_col = y_col, x_col
        fig = px.bar(df,
                     x=x_col,
                     y=y_col,
                     color=_("Codes"),
                     color_discrete_map=self._code_colours(),  # code colours
                     orientation=self.bar_orientation(),
                     title=title
                     )
        return fig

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
                  "and code_text.pos1 <= case_text.pos1 where code_text.cid=? and code_text.owner glob ?"
            if file_ids != "":
                sql += " and code_text.fid" + file_ids + self._inside_case_text_sql() + self._only_selected_cases_sql()
            sql += ") coded on coded.caseid=cases.caseid order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_text = cur.fetchall()
            sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                  " join code_image on code_image.id=case_text.fid where \
             cid=? and code_image.owner glob ? order by cases.name asc"
            if file_ids != "":
                sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                      "join code_image on code_image.id=case_text.fid where " \
                      "cid=? and code_image.owner glob ? and code_image.id" + file_ids + \
                      self._only_selected_cases_sql() + " order by cases.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchall()
            sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
            " join code_av on case_text.fid=code_av.id where \
            cid=? and code_av.owner glob ? order by cases.name asc"
            if file_ids != "":
                sql = "select cases.name from cases join (select distinct caseid, fid from case_text) case_text on cases.caseid = case_text.caseid " \
                "join code_av on code_av.id=case_text.fid where " \
                "cid=? and code_av.owner glob ? and code_av.id" + file_ids + self._only_selected_cases_sql() + \
                      " order by cases.name asc"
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
                codes.append(c['name'])
                cases.append(item[0])
                counts.append(item[1])

        # Create stacked bar chart
        data = {
            _('Codes'): codes,
            _('Cases'): cases,
            _('Counts'): counts
        }
        df = pd.DataFrame(data)
        if df.empty:
            return None
        x_col, y_col = _("Counts"), _("Codes")
        if self.bar_orientation() == 'v':  # orientation from the combobox
            x_col, y_col = y_col, x_col
        fig = px.bar(df,
                     x=x_col,
                     y=y_col,
                     color=_("Cases"),
                     orientation=self.bar_orientation(),
                     title=title
                     )
        # Codes are on the axis here, the segments carry files or cases: the code
        # colour goes on the tick labels as a swatch
        axis = 'x' if self.bar_orientation() == 'v' else 'y'
        self._code_colours_on_axis(fig, list(dict.fromkeys(df[_("Codes")])), axis)
        return fig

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
                  " cid=? and code_text.owner glob ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_text join source on id=code_text.fid where" \
                      " cid=? and code_text.owner glob ? and fid" + file_ids + self._inside_case_text_sql() + \
                      " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_text = cur.fetchall()
            sql = "select source.name from code_image join source on source.id=code_image.id where \
             cid=? and code_image.owner glob ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_image join source on source.id=code_image.id where \
                 cid=? and code_image.owner glob ? and source.id" + file_ids + " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchall()
            sql = "select source.name from code_av join source on source.id=code_av.id where \
            cid=? and code_av.owner glob ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_av join source on source.id=code_av.id where \
                cid=? and code_av.owner glob ? and source.id" + file_ids + " order by source.name asc"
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
                codes.append(c['name'])
                files.append(item[0])
                counts.append(item[1])
        # Create stacked bar chart
        data = {
            _('Codes'): codes,
            _('Files'): files,
            _('Counts'): counts
        }
        df = pd.DataFrame(data)
        if df.empty:
            return None
        x_col, y_col = _("Counts"), _("Codes")
        if self.bar_orientation() == 'v':  # orientation from the combobox
            x_col, y_col = y_col, x_col
        fig = px.bar(df,
                     x=x_col,
                     y=y_col,
                     color=_("Files"),
                     orientation=self.bar_orientation(),
                     title=title
                     )
        # Codes are on the axis here, the segments carry files or cases: the code
        # colour goes on the tick labels as a swatch
        axis = 'x' if self.bar_orientation() == 'v' else 'y'
        self._code_colours_on_axis(fig, list(dict.fromkeys(df[_("Codes")])), axis)
        return fig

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
                  " cid=? and code_text.owner glob ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_text join source on id=code_text.fid where" \
                      " cid=? and code_text.owner glob ? and fid" + file_ids + self._inside_case_text_sql() + \
                      " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_text = cur.fetchall()
            sql = "select source.name from code_image join source on source.id=code_image.id where \
             cid=? and code_image.owner glob ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_image join source on source.id=code_image.id where \
                 cid=? and code_image.owner glob ? and source.id" + file_ids + " order by source.name asc"
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchall()
            sql = "select source.name from code_av join source on source.id=code_av.id where \
            cid=? and code_av.owner glob ? order by source.name asc"
            if file_ids != "":
                sql = "select source.name from code_av join source on source.id=code_av.id where \
                cid=? and code_av.owner glob ? and source.id" + file_ids + " order by source.name asc"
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
                codes.append(c['name'])
                files.append(item[0])
                counts.append(item[1])
        # Create stacked bar chart
        data = {
            _('Files'): files,
            _('Codes'): codes,
            _('Counts'): counts
        }
        df = pd.DataFrame(data)
        if df.empty:
            return None
        x_col, y_col = _("Counts"), _("Files")
        if self.bar_orientation() == 'v':  # orientation from the combobox
            x_col, y_col = y_col, x_col
        fig = px.bar(df,
                     x=x_col,
                     y=y_col,
                     color=_("Codes"),
                     color_discrete_map=self._code_colours(),  # code colours
                     orientation=self.bar_orientation(),
                     title=title
                     )
        return fig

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
                sql = "select count(cid) from code_text where cid=? and owner glob ?"
                cur.execute(sql, [c['cid'], owner])
                res_text = cur.fetchone()
            if file_ids != "":
                # With a selection by cases, only the text assigned to them
                sql = "select count(cid) from code_text where cid=? and owner glob ? and fid" + file_ids \
                      + self._inside_case_text_sql()
                cur.execute(sql, [c['cid'], owner])
                res_text = cur.fetchone()

            sql = "select count(cid) from code_image where cid=? and owner glob ?"
            if file_ids != "":
                sql = "select count(cid) from code_image where cid=? and owner glob ? and id " + file_ids

            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchone()
            sql = "select count(cid) from code_av where cid=? and owner glob ?"
            if file_ids != "":
                sql = "select count(cid) from code_av where cid=? and owner glob ? and id " + file_ids
            cur.execute(sql, [c['cid'], owner])
            res_av = cur.fetchone()
            labels.append(c['name'])
            values.append(res_text[0] + res_image[0] + res_av[0])
        # Create pandas DataFrame
        data = {self.code_names: labels, self.code_count: values}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        mask = df[self.code_count] != 0
        if cutoff != "":
            mask = df[self.code_count] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if df[mask].empty:
            return None
        if self.bar_orientation() == 'v':  # orientation from the combobox
            fig = px.bar(df[mask], x=self.code_names, y=self.code_count, title=title + subtitle)
        else:
            fig = px.bar(df[mask], y=self.code_names, x=self.code_count, orientation='h', title=title + subtitle)
        self._colour_bar_traces(fig, list(df[mask][self.code_names]))  # code colours
        return fig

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
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_text where cid=? and owner glob ?"
                cur.execute(sql, [c['cid'], owner])
                res = cur.fetchone()
            if file_ids != "":
                # With a selection by cases, only the text assigned to them
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_text where cid=? and owner glob ? and fid" \
                      + file_ids + self._inside_case_text_sql()
                cur.execute(sql, [c['cid'], owner])
                res = cur.fetchone()

            labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        data = {self.code_names: labels, self.total_characters: values}
        df = pd.DataFrame(data)
        mask = df[self.total_characters] != 0
        cutoff = self._get_filter_cutoff_text()
        if cutoff != "":
            mask = df[self.total_characters] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if df[mask].empty:
            return None
        if self.bar_orientation() == 'v':  # orientation from the combobox
            fig = px.bar(df[mask], x=self.code_names, y=self.total_characters, title=title + subtitle)
        else:
            fig = px.bar(df[mask], y=self.code_names, x=self.total_characters, orientation='h', title=title + subtitle)
        self._colour_bar_traces(fig, list(df[mask][self.code_names]))  # code colours
        return fig

    def barchart_code_volume_by_area(self):
        """ Codes by image area volume. """

        title = _('Code volume by image area (pixels)')
        owner, subtitle = self.owner_and_subtitle_helper()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        case_file_name, file_ids = self.get_file_ids()
        for c in self.codes:
            sql = "select ifnull(sum(cast(width as int) * cast(height as int)), 0) from code_image where cid=? and owner glob ?"
            if file_ids != "":
                sql = "select ifnull(sum(cast(width as int) * cast(height as int)), 0) from code_image where cid=? and owner glob ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res = cur.fetchone()
            labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        data = {self.code_names: labels, self.total_pixels: values}
        df = pd.DataFrame(data)
        mask = df[self.total_pixels] != 0
        cutoff = self._get_filter_cutoff_text()
        if cutoff != "":
            mask = df[self.total_pixels] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if df[mask].empty:
            return None
        if self.bar_orientation() == 'v':  # orientation from the combobox
            fig = px.bar(df[mask], x=self.code_names, y=self.total_pixels, title=title + subtitle)
        else:
            fig = px.bar(df[mask], y=self.code_names, x=self.total_pixels, orientation='h', title=title + subtitle)
        self._colour_bar_traces(fig, list(df[mask][self.code_names]))  # code colours
        return fig

    def barchart_code_volume_by_segments(self):
        """ Codes by audio/video segment volume. """

        title = _('Code volume by audio/video segments (milliseconds)')
        owner, subtitle = self.owner_and_subtitle_helper()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        case_file_name, file_ids = self.get_file_ids()
        for c in self.codes:
            sql = "select ifnull(sum(pos1 - pos0), 0) from code_av where cid=? and owner glob ?"
            if file_ids != "":
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_av where cid=? and owner glob ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res = cur.fetchone()
            labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        data = {self.code_names: labels, self.total_millisecs: values}
        df = pd.DataFrame(data)
        mask = df[self.total_millisecs] != 0
        cutoff = self._get_filter_cutoff_text()
        if cutoff != "":
            mask = df[self.total_millisecs] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if df[mask].empty:
            return None
        if self.bar_orientation() == 'v':  # orientation from the combobox
            fig = px.bar(df[mask], x=self.code_names, y=self.total_millisecs, title=title + subtitle)
        else:
            fig = px.bar(df[mask], y=self.code_names, x=self.total_millisecs, orientation='h', title=title + subtitle)
        self._colour_bar_traces(fig, list(df[mask][self.code_names]))  # code colours
        return fig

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
                sql = "select count(cid) from code_text where cid=? and owner glob ?"
                cur.execute(sql, [c['cid'], owner])
                res_text = cur.fetchone()
            if file_ids != "":
                # With a selection by cases, only the text assigned to them
                sql = "select count(cid) from code_text where cid=? and owner glob ? and fid" + file_ids \
                      + self._inside_case_text_sql()
                cur.execute(sql, [c['cid'], owner])
                res_text = cur.fetchone()
            sql = "select count(cid) from code_image where cid=? and owner glob ?"
            if file_ids != "":
                sql = "select count(cid) from code_image where cid=? and owner glob ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res_image = cur.fetchone()
            sql = "select count(cid) from code_av where cid=? and owner glob ?"
            if file_ids != "":
                sql = "select count(cid) from code_av where cid=? and owner glob ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res_av = cur.fetchone()
            labels.append(c['name'])
            values.append(res_text[0] + res_image[0] + res_av[0])
        # Create pandas DataFrame
        data = {self.code_names: labels, self.code_count: values}
        df = pd.DataFrame(data)
        mask = df[self.code_count] != 0
        cutoff = self._get_filter_cutoff_text()
        if cutoff != "":
            mask = df[self.code_count] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if df[mask].empty:
            return None
        fig = px.pie(df[mask], values=self.code_count, names=self.code_names, title=title + subtitle)
        self._colour_pie_traces(fig, list(df[mask][self.code_names]))  # code colours
        return fig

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
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_text where cid=? and owner glob ?"
                cur.execute(sql, [c['cid'], owner])
                res = cur.fetchone()
            if file_ids != "":
                # With a selection by cases, only the text assigned to them
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_text where cid=? and owner glob ? and fid" \
                      + file_ids + self._inside_case_text_sql()
                cur.execute(sql, [c['cid'], owner])
                res = cur.fetchone()
            
            labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        data = {self.code_names: labels, self.total_characters: values}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        mask = df[self.total_characters] != 0
        if cutoff != "":
            mask = df[self.total_characters] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if df[mask].empty:
            return None
        fig = px.pie(df[mask], values=self.total_characters, names=self.code_names, title=title + subtitle)
        self._colour_pie_traces(fig, list(df[mask][self.code_names]))  # code colours
        return fig

    def piechart_code_volume_by_area(self):
        """ Codes by image area volume. """

        title = _('Code volume by image area (pixels)')
        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()
        cur = self.app.conn.cursor()
        values = []
        labels = []
        for c in self.codes:
            sql = "select ifnull(sum(cast(width as int) * cast(height as int)), 0) from code_image where cid=? and owner glob ?"
            if file_ids != "":
                sql = "select ifnull(sum(cast(width as int) * cast(height as int)), 0) from code_image where cid=? and owner glob ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res = cur.fetchone()
            labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        data = {self.code_names: labels, self.total_pixels: values}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        mask = df[self.total_pixels] != 0
        if cutoff != "":
            mask = df[self.total_pixels] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if df[mask].empty:
            return None
        fig = px.pie(df[mask], values=self.total_pixels, names=self.code_names, title=title + subtitle)
        self._colour_pie_traces(fig, list(df[mask][self.code_names]))  # code colours
        return fig

    def piechart_code_volume_by_segments(self):
        """ Codes by audio/video segment volume. """

        title = _('Code volume by audio/video segments (milliseconds)')
        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()
        values = []
        labels = []
        cur = self.app.conn.cursor()
        for c in self.codes:
            sql = "select ifnull(sum(pos1 - pos0), 0) from code_av where cid=? and owner glob ?"
            if file_ids != "":
                sql = "select ifnull(sum(pos1 - pos0), 0) from code_av where cid=? and owner glob ? and id" + file_ids
            cur.execute(sql, [c['cid'], owner])
            res = cur.fetchone()
            labels.append(c['name'])
            values.append(res[0])
        # Create pandas DataFrame
        data = {self.code_names: labels, self.total_millisecs: values}
        df = pd.DataFrame(data)
        cutoff = self._get_filter_cutoff_text()
        mask = df[self.total_millisecs] != 0
        if cutoff != "":
            mask = df[self.total_millisecs] >= int(cutoff)
            subtitle += _("Values") + " >= " + cutoff
        if df[mask].empty:
            return None
        fig = px.pie(df[mask], values=self.total_millisecs, names=self.code_names, title=title + subtitle)
        self._colour_pie_traces(fig, list(df[mask][self.code_names]))  # code colours
        return fig

    def radar_code_frequency(self):
        """ Radar (polar) chart of code frequencies, respecting all filters and the
        count cut off. The polygon is closed by repeating the first code. """

        owner, subtitle = self.owner_and_subtitle_helper()
        frequencies, color_map = self._code_frequencies_for_cloud()
        cutoff = max(self._count_cutoff(), 1)
        names = [name for name, value in frequencies.items() if value >= cutoff]
        if not names:
            return None
        values = [frequencies[name] for name in names]
        title = _('Radar - code frequency') + subtitle
        fig = go.Figure(go.Scatterpolar(
            r=values + values[:1], theta=names + names[:1], fill='toself', name=_('Count'),
            mode='lines+markers', line=dict(color='#7f8fa6'), fillcolor='rgba(127,143,166,0.25)',
            marker=dict(size=10, color=self._colours_for(names + names[:1]),  # code colours
                        line=dict(width=1, color='#5a5a5a'))))
        fig.update_layout(title=title,
                          polar=dict(radialaxis=dict(visible=True, rangemode='tozero')))
        return fig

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

    @staticmethod
    def _readable_code_colour(stored):
        """ Colour of a code as the rest of the program reads it. Empty when the stored text is not a colour,
        so the code is drawn grey like one without colour. """

        text = str(stored or "")
        colour = QtGui.QColor(text)
        if not colour.isValid():
            return ""
        # A name or a short form is written as #rrggbb, which every library that draws the charts reads
        return text if re.fullmatch("#[0-9a-fA-F]{6}", text) else colour.name()

    def _code_colours(self):
        """ {code name: colour}. Grey when a code has no colour assigned. """

        return {c['name']: (c.get('color') or '#BFBFBF') for c in self.codes}

    def _colours_for(self, names):
        """ Code colours in the order of the given names. """

        colours = self._code_colours()
        return [colours.get(name, '#BFBFBF') for name in names]

    def _colour_bar_traces(self, fig, names):
        """ Each bar in its own code colour, with a thin outline: QualCoder code colours
        are pale by design (they sit behind black text when coding) and would otherwise
        wash out against a white background. """

        fig.update_traces(marker=dict(color=self._colours_for(names),
                                      line=dict(width=0.7, color='#5a5a5a')))
        fig.update_layout(showlegend=False)
        return fig

    def _colour_pie_traces(self, fig, names):
        """ Each slice in its own code colour, outlined for the same reason. """

        fig.update_traces(marker=dict(colors=self._colours_for(names),
                                      line=dict(width=0.7, color='#6a6a6a')))
        return fig

    def _code_colours_on_axis(self, fig, names, axis='y'):
        """ Charts where the codes sit on an axis and the marks cannot carry the code
        colour (heatmap cells hold a count scale, stacked segments hold files or cases).
        Each tick gets a swatch in the code colour and the name stays in the theme colour:
        a pale colour is unreadable as text, but perfectly readable as a square. """

        ticktext = []
        for name, colour in zip(names, self._colours_for(names)):
            # The name is escaped: plotly renders a small html subset in tick labels and
            # code names are user data, e.g. from an imported project.
            ticktext.append("<span style='color:" + colour + "'>\u25a0</span> "
                            + html_module.escape(str(name), quote=False))
        ticks = dict(tickmode='array', tickvals=list(names), ticktext=ticktext)
        if axis == 'y':
            fig.update_yaxes(**ticks)
        else:
            fig.update_xaxes(**ticks)
        return fig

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

        for code_ in self.codes:
            code_['own'] = code_['count']  # Without the codings of its sub-codes
        for code_ in sorted(self.codes, key=_depth, reverse=True):
            sup = code_.get('supercid')
            if sup is not None and sup in code_by_cid:
                parent_code = code_by_cid[sup]
                parent_code['count'] += code_['count']
                code_['parentname'] = parent_code['name']

    def _render_hierarchy_figure(self, df, colors_map, chart, title):
        """ Render the hierarchy dataframe (item, value, parent) as a sunburst,
        treemap or sankey figure. Codes keep their own colours, categories are
        neutral grey. """

        if df.empty:
            return None  # the preview shows a 'no data' message
        if chart == "sunburst":
            fig = px.sunburst(df, names='item', parents='parent', values='value', branchvalues='total',
                              color='item', color_discrete_map=colors_map, title=title)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable
            return fig
        if chart == "treemap":
            fig = px.treemap(df, names='item', parents='parent', values='value', branchvalues='total',
                             color='item', color_discrete_map=colors_map, title=title)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable
            return fig
        if chart == "icicle":  # same hierarchy dataframe, sub-code rollup included
            fig = px.icicle(df, names='item', parents='parent', values='value', branchvalues='total',
                            color='item', color_discrete_map=colors_map, title=title)
            self._apply_code_colours(fig, colors_map)  # sectors match code colours, labels stay readable
            return fig
        # Sankey: nodes are categories and codes, links flow parent to child with the child total
        labels = []
        index_by_name = {}
        for name in list(df['parent']) + list(df['item']):
            if name != "" and name not in index_by_name:
                index_by_name[name] = len(labels)
                labels.append(name)
        sources = []
        targets = []
        values = []
        for _index, row in df.iterrows():
            if row['parent'] == "" or row['item'] not in index_by_name or row['parent'] not in index_by_name:
                continue
            sources.append(index_by_name[row['parent']])
            targets.append(index_by_name[row['item']])
            values.append(row['value'])
        if not sources:
            return None  # no parent-child links to draw
        # No link carries the own codings of a code at the start of the diagram, they get a node of their own
        first_parents = set(df['item'][df['parent'] == ""]).intersection(df['parent'])
        for code_ in self.codes:
            own = code_.get('own', 0)
            if code_['name'] in first_parents and own > 0 and own >= self._count_cutoff():
                own_name = self._own_codings_name(code_['name'])
                colors_map[own_name] = colors_map.get(code_['name'], '#BFBFBF')
                sources.append(index_by_name[code_['name']])
                targets.append(len(labels))
                labels.append(own_name)
                values.append(own)
        node_colors = [colors_map.get(lbl, '#BFBFBF') for lbl in labels]
        fig = go.Figure(go.Sankey(
            node=dict(label=labels, color=node_colors, pad=15, thickness=18),
            link=dict(source=sources, target=targets, value=values)))
        fig.update_layout(title=title, font_size=10)
        return fig

    def hierarchy_code_frequency(self, chart="sunburst"):
        """ Count of codes across text, images and A/V.
        Calculates code count and category count and displays in sunburst or treemap chart.
        """

        title = chart + _(' chart of counts of codes and categories')
        owner, subtitle = self.owner_and_subtitle_helper()
        # Get all the coded data
        case_file_name, file_ids = self.get_file_ids()
        coded_data = []
        cur = self.app.conn.cursor()
        if file_ids == "":
            sql_t = "select cid from code_text where owner glob ?"
            cur.execute(sql_t, [owner])
            result = cur.fetchall()
        if file_ids != "":
            # With a selection by cases, only the text assigned to them
            sql_t = "select cid from code_text where owner glob ? and fid" + file_ids + self._inside_case_text_sql()
            cur.execute(sql_t, [owner])
            result = cur.fetchall()
        
        for row in result:
            coded_data.append(row)
        sql_i = "select cid from code_image where owner glob ?"
        if file_ids != "":
            sql_i = "select cid from code_image where owner glob ? and id" + file_ids
        cur.execute(sql_i, [owner])
        result = cur.fetchall()
        for row in result:
            coded_data.append(row)
        sql_av = "select cid from code_av where owner glob ?"
        if file_ids != "":
            sql_av = "select cid from code_av where owner glob ? and id" + file_ids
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
        items = []
        values = []
        parents = []
        colors_map = {}  # sector colour: the code's own colour, neutral grey for categories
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
        return self._render_hierarchy_figure(df[mask], colors_map, chart, title + subtitle)

    def hierarchy_code_volume_by_characters(self, chart="sunburst"):
        """ Count of code characters across text files.
            Calculates code count and category count and displays in sunburst or treemap chart.
        """

        title = chart + _(' chart of counts of coded text - total characters')
        owner, subtitle = self.owner_and_subtitle_helper()
        # Get all the coded data
        case_file_name, file_ids = self.get_file_ids()
        coded_data = []
        cur = self.app.conn.cursor()
        if file_ids == "":
            sql = "select cid, pos1-pos0 from code_text where owner glob ?"
            cur.execute(sql, [owner])
            result = cur.fetchall()
        if file_ids != "":
            # With a selection by cases, only the text assigned to them
            sql = "select cid, pos1-pos0 from code_text where owner glob ? and fid" + file_ids \
                  + self._inside_case_text_sql()
            cur.execute(sql, [owner])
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
        return self._render_hierarchy_figure(df[mask], colors_map, chart, title + subtitle)

    def hierarchy_code_volume_by_area(self, chart="sunburst"):
        """ Count of coded image areas across image files.
            Displays in sunburst or treemap chart.
        """

        title = chart + _(' chart of coded image areas - pixels')
        owner, subtitle = self.owner_and_subtitle_helper()
        # Get all the coded data
        case_file_name, file_ids = self.get_file_ids()
        coded_data = []
        cur = self.app.conn.cursor()
        sql = "select cid, cast(width as int) * cast(height as int) from code_image where owner glob ?"
        if file_ids != "":
            sql = "select cid, cast(width as int) * cast(height as int) from code_image where owner glob ? and id" + file_ids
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
        return self._render_hierarchy_figure(df[mask], colors_map, chart, title + subtitle)

    def hierarchy_code_volume_by_segments(self, chart="sunburst"):
        """ Count of codes segment durations across audio/video files.
            Displays in sunburst or treemap chart.
        """

        title = chart + _(' chart of coded audio/video segments - milliseconds')
        owner, subtitle = self.owner_and_subtitle_helper()
        # Get all the coded data
        case_file_name, file_ids = self.get_file_ids()
        coded_data = []
        cur = self.app.conn.cursor()
        sql = "select cid, pos1-pos0 from code_av where owner glob ?"
        if file_ids != "":
            sql = "select cid, pos1-pos0 from code_av where owner glob ? and id" + file_ids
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
        return self._render_hierarchy_figure(df[mask], colors_map, chart, title + subtitle)

    @staticmethod
    def _to_gray_hex(color):
        """ Colour to its grayscale equivalent via luminance (ITU-R 601).
        Accepts hex, CSS named colours and rgba; anything unparseable is returned as is.
        """

        from PIL import ImageColor
        with_opacity = re.fullmatch(r"rgba\((.+),([^,]+)\)", str(color))
        try:
            r, g, b = ImageColor.getrgb(f"rgb({with_opacity[1]})" if with_opacity else str(color))[:3]
        except ValueError:
            return color
        luminance = int(round(0.299 * r + 0.587 * g + 0.114 * b))
        if with_opacity:
            return f"rgba({luminance},{luminance},{luminance},{with_opacity[2]})"
        return f"#{luminance:02x}{luminance:02x}{luminance:02x}"

    def _grayscale_figure(self, fig):
        """ Convert every trace colour to grayscale for print publications.
        Codes with similar luminance become similar grays, a known limitation of
        black and white figures.
        """

        convert = self._to_gray_hex

        def convert_value(value):
            if value is None:
                return None
            if isinstance(value, (list, tuple)):
                return [convert(v) if v is not None else None for v in value]
            return convert(value)

        for trace in fig.data:
            try:
                if trace.type in ('sunburst', 'treemap', 'icicle', 'pie'):
                    if trace.marker is not None and trace.marker.colors is not None:
                        trace.marker.colors = convert_value(list(trace.marker.colors))
                elif trace.type == 'sankey':
                    if trace.node.color is not None:
                        trace.node.color = convert_value(list(trace.node.color))
                    if trace.link.color is not None:
                        trace.link.color = convert_value(list(trace.link.color))
                elif trace.type == 'heatmap':
                    trace.colorscale = 'Greys'
                    fig.update_layout(coloraxis_colorscale='Greys')
                else:  # bar, scatter, scatterpolar, histogram
                    if trace.marker is not None and trace.marker.color is not None:
                        trace.marker.color = convert_value(trace.marker.color)
                    line = getattr(trace, 'line', None)
                    if line is not None and line.color is not None:
                        trace.line.color = convert_value(line.color)
                    if getattr(trace, 'fillcolor', None) is not None:
                        trace.fillcolor = convert_value(trace.fillcolor)
            except Exception as err:
                logger.debug(f"grayscale trace skip: {err}")
        # Tick label swatches carry their colour inside html, convert those too
        for axis_name in ('xaxis', 'yaxis'):
            axis = fig.layout[axis_name]
            if axis is not None and axis.ticktext:
                axis.ticktext = [re.sub(r"color:(#[0-9a-fA-F]{6})",
                                        lambda m: 'color:' + convert(m.group(1)), text)
                                 for text in axis.ticktext]
        grays = ['#111111', '#555555', '#888888', '#aaaaaa', '#333333',
                 '#777777', '#999999', '#cccccc']
        try:
            fig.update_layout(colorway=grays, piecolorway=grays, sunburstcolorway=grays,
                              treemapcolorway=grays, iciclecolorway=grays)
        except Exception as err:
            logger.debug(f"grayscale colorway skip: {err}")
        return fig

    def _sankey_two_column_figure(self, left_items, right_items, counts, title):
        """ Build a two column sankey figure.
        Args:
            left_items : list of (name, colour) for the left column, e.g. codes
            right_items : list of (name, colour) for the right column, e.g. cases
            counts : dict {(left_index, right_index): value}
            title : String chart title
        Return: plotly Figure, or None when there is nothing to draw.
        """

        cutoff = max(self._count_cutoff(), 1)
        links = [(li, ri, value) for (li, ri), value in counts.items() if value >= cutoff]
        if not links:
            return None
        # Keep only the nodes that take part in a link, remapping indexes
        used_left = sorted({li for li, _ri, _v in links})
        used_right = sorted({ri for _li, ri, _v in links})
        left_map = {old: new for new, old in enumerate(used_left)}
        right_map = {old: new + len(used_left) for new, old in enumerate(used_right)}
        labels = [left_items[i][0] for i in used_left] + [right_items[i][0] for i in used_right]
        colors = [left_items[i][1] for i in used_left] + [right_items[i][1] for i in used_right]
        fig = go.Figure(go.Sankey(
            node=dict(label=labels, color=colors, pad=15, thickness=18),
            link=dict(source=[left_map[li] for li, _ri, _v in links],
                      target=[right_map[ri] for _li, ri, _v in links],
                      value=[value for _li, _ri, value in links])))
        fig.update_layout(title=title, font_size=10)
        return fig

    def sankey_cooccurrence(self):
        """ Sankey of text co-occurrences: overlapping coded text segments in the same
        file, flowing from one code to the other. Pairs are deduplicated (a < b). """

        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()
        title = _('Sankey - code co-occurrence in text') + subtitle
        allowed_cids = {c['cid'] for c in self.codes}
        sql = ("select a.cid, b.cid, count(*) from code_text a join code_text b "
               "on a.fid = b.fid and a.cid < b.cid and a.pos0 < b.pos1 and b.pos0 < a.pos1 "
               "where a.owner glob ? and b.owner glob ?")
        if file_ids != "":
            sql += " and a.fid" + file_ids
        sql += self._inside_case_text_sql("a") + self._inside_case_text_sql("b")
        sql += " group by a.cid, b.cid"
        cur = self.app.conn.cursor()
        cur.execute(sql, [owner, owner])
        pair_counts = {}
        involved_cids = []
        for cid_a, cid_b, count in cur.fetchall():
            if cid_a not in allowed_cids or cid_b not in allowed_cids:
                continue
            for cid in (cid_a, cid_b):
                if cid not in involved_cids:
                    involved_cids.append(cid)
            pair_counts[(cid_a, cid_b)] = count
        if not pair_counts:
            return None
        codes_by_cid = {c['cid']: c for c in self.codes}
        index_by_cid = {cid: i for i, cid in enumerate(involved_cids)}
        nodes = [(codes_by_cid[cid]['name'], codes_by_cid[cid].get('color') or '#BFBFBF')
                 for cid in involved_cids]
        counts = {(index_by_cid[a], index_by_cid[b]): value for (a, b), value in pair_counts.items()}
        # The same codes appear on both sides, left as source and right as target
        return self._sankey_two_column_figure(nodes, nodes, counts, title)

    def _codings_by_code_and_group(self, grouper):
        """ Coding counts per (code, case) or per (code, file), across the three coding tables.
        Shared by the sankey and by the coding matrix. Text codings count for a case when they are
        inside the text assigned to the case, as in the stacked bar charts.
        Args:
            grouper : String "case" or "file"
        Returns:
            ({(cid, group name): count}, [group names]) """

        owner, _subtitle = self.owner_and_subtitle_helper()
        _case_file_name, file_ids = self.get_file_ids()
        cur = self.app.conn.cursor()
        allowed_cids = {c['cid'] for c in self.codes}
        counts_by_pair = {}
        group_names = []
        for table, fid_col, key in (("code_text", "fid", "ctid"), ("code_image", "id", "imid"),
                                    ("code_av", "id", "avid")):
            if grouper == "case" and table == "code_text":
                sql = ("select code_text.cid, cases.name, count(distinct code_text.ctid) from code_text "
                       "join case_text on case_text.fid = code_text.fid and code_text.pos0 >= case_text.pos0 "
                       "and code_text.pos1 <= case_text.pos1 "
                       "join cases on cases.caseid = case_text.caseid where code_text.owner glob ?")
            elif grouper == "case":
                sql = (f"select {table}.cid, cases.name, count(distinct {table}.{key}) from {table} "
                       f"join (select distinct caseid, fid from case_text) case_text "
                       f"on case_text.fid = {table}.{fid_col} "
                       f"join cases on cases.caseid = case_text.caseid where {table}.owner glob ?")
            else:
                sql = (f"select {table}.cid, source.name, count(*) from {table} "
                       f"join source on source.id = {table}.{fid_col} "
                       f"where {table}.owner glob ?")
            if file_ids != "":
                sql += f" and {table}.{fid_col}" + file_ids
            if table == "code_text":
                sql += self._inside_case_text_sql()
            if grouper == "case":
                sql += self._only_selected_cases_sql()
            sql += f" group by {table}.cid, 2"
            cur.execute(sql, [owner])
            for cid, group_name, count in cur.fetchall():
                if cid not in allowed_cids:
                    continue
                if group_name not in group_names:
                    group_names.append(group_name)
                key_ = (cid, group_name)
                counts_by_pair[key_] = counts_by_pair.get(key_, 0) + count
        group_names.sort(key=str.casefold)
        return counts_by_pair, group_names

    def _sankey_codes_by_grouper(self, grouper):
        """ Coding counts per (code, case) or per (code, file) as a codes -> cases/files
        sankey.
        Args:
            grouper : String "case" or "file"
        """

        owner, subtitle = self.owner_and_subtitle_helper()
        if grouper == "case":
            title = _('Sankey - codes by case') + subtitle
        else:
            title = _('Sankey - codes by document') + subtitle
        counts_by_pair, group_names = self._codings_by_code_and_group(grouper)
        if not counts_by_pair:
            return None
        codes_by_cid = {c['cid']: c for c in self.codes}
        involved_cids = sorted({cid for cid, _g in counts_by_pair}, key=lambda c: codes_by_cid[c]['name'])
        left = [(codes_by_cid[cid]['name'], codes_by_cid[cid].get('color') or '#BFBFBF')
                for cid in involved_cids]
        right = [(name, '#BFBFBF') for name in group_names]
        cid_index = {cid: i for i, cid in enumerate(involved_cids)}
        group_index = {name: i for i, name in enumerate(group_names)}
        counts = {(cid_index[cid], group_index[name]): value
                  for (cid, name), value in counts_by_pair.items()}
        return self._sankey_two_column_figure(left, right, counts, title)

    def sankey_codes_by_cases(self):
        """ Sankey of coding counts flowing from codes to cases. """

        return self._sankey_codes_by_grouper("case")

    def sankey_codes_by_files(self):
        """ Sankey of coding counts flowing from codes to documents. """

        return self._sankey_codes_by_grouper("file")

    def _bubble_matrix_figure(self, x_labels, y_labels, values, title, x_title, colour_by_row,
                              percent=False):
        """ Matrix display: rows are codes, columns are files, cases or codes. Every cell
        with a value is a bubble whose area is the value and whose colour is the code
        colour of its row. Empty cells stay empty, which keeps sparse matrices readable,
        and the size comparison is immediate across the whole grid.

        Args:
            values : list of rows, each a list of numbers aligned with x_labels
            colour_by_row : list of colours, one per row
            percent : values are percentages, shown with a % sign
        """

        xs, ys, sizes, colours, texts = [], [], [], [], []
        for row, y_label in enumerate(y_labels):
            for col, x_label in enumerate(x_labels):
                value = values[row][col]
                if not value:
                    continue
                xs.append(x_label)
                ys.append(y_label)
                sizes.append(value)
                colours.append(colour_by_row[row])
                texts.append(f"{value:.1f}%" if percent else str(int(value)))
        if not sizes:
            return None
        max_size = max(sizes)
        # Area proportional to the value, with a floor so small counts stay visible
        sizeref = 2.0 * max_size / (40.0 ** 2)
        show_text = len(sizes) <= 60
        fig = go.Figure(go.Scatter(
            x=xs, y=ys, mode='markers+text' if show_text else 'markers',
            text=texts if show_text else None,
            textposition='middle center', textfont=dict(size=9, color='#111111'),
            marker=dict(size=sizes, sizemode='area', sizeref=sizeref, sizemin=14 if show_text else 5,
                        color=colours, line=dict(width=0.8, color='#5a5a5a')),
            customdata=texts,
            hovertemplate='%{y}<br>%{x}<br>%{customdata}<extra></extra>'))
        fig.update_layout(title=title, xaxis_title=x_title, yaxis_title=_('Code'),
                          showlegend=False)
        fig.update_xaxes(type='category', categoryorder='array', categoryarray=list(x_labels),
                         side='top', tickangle=-40, showgrid=True, gridcolor='#e6e6e6')
        # First code at the top, as in a printed matrix
        fig.update_yaxes(type='category', categoryorder='array',
                         categoryarray=list(reversed(y_labels)),
                         showgrid=True, gridcolor='#e6e6e6')
        self._size_grid_figure(fig, len(y_labels), len(x_labels))  # readable labels
        return fig

    def matrix_codes_by_grouper(self, grouper, percent=False):
        """ Coding matrix: codes against files or cases. A matrix display in the sense of
        Miles, Huberman and Saldana, drawn as a bubble grid. Counts come from the three
        coding tables, as in every other chart here.

        Args:
            grouper : String "case" or "file"
            percent : normalise each column, i.e. the share of that file or case codings
                      that belongs to each code. Comparable across files of different sizes.
        """

        owner, subtitle = self.owner_and_subtitle_helper()
        counts_by_pair, group_names = self._codings_by_code_and_group(grouper)
        if not counts_by_pair:
            return None
        cutoff = self._count_cutoff()
        codes_by_cid = {c['cid']: c for c in self.codes}
        # Only codes and groups that hold codings: an all empty row or column is noise
        used_cids = [c['cid'] for c in self.codes if any(cid == c['cid'] for cid, _g in counts_by_pair)]
        used_groups = [g for g in group_names if any(gr == g for _c, gr in counts_by_pair)]
        column_totals = {g: sum(v for (_c, gr), v in counts_by_pair.items() if gr == g)
                         for g in used_groups}
        values = []
        for cid in used_cids:
            row = []
            for group in used_groups:
                value = counts_by_pair.get((cid, group), 0)
                if percent and column_totals[group]:
                    value = 100.0 * value / column_totals[group]
                if value < cutoff:
                    value = 0
                row.append(value)
            values.append(row)
        y_labels = [codes_by_cid[cid]['name'] for cid in used_cids]
        colour_by_row = [codes_by_cid[cid].get('color') or '#BFBFBF' for cid in used_cids]
        if grouper == "case":
            title = _('Coding matrix - codes by case')
            x_title = _('Case')
        else:
            title = _('Coding matrix - codes by file')
            x_title = _('File')
        if percent:
            title += " " + _('(% of column)')
        return self._bubble_matrix_figure(used_groups, y_labels, values, title + subtitle,
                                          x_title, colour_by_row, percent)

    def matrix_code_relations(self):
        """ Code relations matrix: codes against codes, each bubble the number of relations
        of the selected type between the two codes in the coded text. The relation types
        (Exact, Inclusion, Overlap, Proximity) and their rules are QualCoder's own, shared
        with the Code relations report through code_relation_type.
        Relations are computed within each file, between segments of different codes, for
        the selected coder, exactly as the report does.
        """

        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()
        selected = self.selected_relation_types()
        try:
            max_gap = int(self.ui.lineEdit_proximity.text())
        except ValueError:
            max_gap = 0
        allowed_cids = {c['cid'] for c in self.codes}
        if not allowed_cids:
            return None
        cur = self.app.conn.cursor()
        sql = "select fid, cid, pos0, pos1 from code_text where owner glob ?"
        if file_ids != "":
            sql += " and fid" + file_ids
        sql += self._inside_case_text_sql() + " order by fid, pos0"
        cur.execute(sql, [owner])
        by_file = {}
        for fid, cid, pos0, pos1 in cur.fetchall():
            if cid in allowed_cids:
                by_file.setdefault(fid, []).append((cid, pos0, pos1))
        # Segments are ordered by pos0, so once a segment starts beyond the window of
        # interest no later segment can relate to the current one: the scan stops there.
        # Same pairs as the report's full comparison, without its quadratic cost.
        window = max_gap if ('P' in selected and max_gap > 0) else 0
        unlimited_proximity = 'P' in selected and max_gap == 0
        pair_counts = {}
        for codings in by_file.values():
            for i, (cid_a, pos0_a, pos1_a) in enumerate(codings):
                for cid_b, pos0_b, pos1_b in codings[i + 1:]:
                    if not unlimited_proximity and pos0_b > pos1_a + window:
                        break
                    if cid_a == cid_b:
                        continue  # the report ignores relations of a code with itself
                    relation, distance = code_relation_type(pos0_a, pos1_a, pos0_b, pos1_b)
                    if relation not in selected:
                        continue
                    if relation == 'P' and 0 < max_gap < distance:
                        continue
                    key = (min(cid_a, cid_b), max(cid_a, cid_b))
                    pair_counts[key] = pair_counts.get(key, 0) + 1
        if not pair_counts:
            return None
        cutoff = self._count_cutoff()
        codes_by_cid = {c['cid']: c for c in self.codes}
        involved = [c['cid'] for c in self.codes
                    if any(c['cid'] in pair for pair in pair_counts)]
        index = {cid: i for i, cid in enumerate(involved)}
        values = [[0] * len(involved) for _ in involved]
        for (cid_a, cid_b), count in pair_counts.items():
            if count < cutoff:
                continue
            values[index[cid_a]][index[cid_b]] = count
            values[index[cid_b]][index[cid_a]] = count  # symmetric
        labels = [codes_by_cid[cid]['name'] for cid in involved]
        colour_by_row = [codes_by_cid[cid].get('color') or '#BFBFBF' for cid in involved]
        relation_label = self.ui.comboBox_relation.currentText()
        title = _('Code relations matrix') + " - " + relation_label
        fig = self._bubble_matrix_figure(labels, labels, values, title + subtitle,
                                         _('Code'), colour_by_row)
        if fig is not None:
            # The columns are codes too, so they carry the code colour on their labels
            self._code_colours_on_axis(fig, labels, 'x')
        return fig

    @staticmethod
    def _history_date(stored):
        """ Date of a code or coding in local time and without time zone, as QualCoder saves them. NaT if unreadable.
        An imported one can have a time zone, or an underscore before its time. """

        try:
            date_ = pd.Timestamp(str(stored).strip().replace("_", " "))
            if date_.tzinfo is not None:
                date_ = pd.Timestamp(date_.to_pydatetime(warn=False).astimezone().replace(tzinfo=None))
            return date_
        except (ValueError, OverflowError, OSError):
            return pd.NaT

    def timeline_coding_history(self, data_key):
        """ Timeline of when each code was created (code_name.date, diamond markers)
        and when and where it was applied (coding tables, circle markers).
        Markers keep each code colour. Modeled on the historical timeline export of
        the code frequencies report.
        Args:
            data_key : String 'events', 'creations' or 'applications'
        """

        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()
        codes_by_cid = {c['cid']: c for c in self.codes}
        events = []  # (date, code name, event, document, coder, key of the coded segment)
        if data_key in ("events", "creations"):
            coder = self.ui.comboBox_coders.currentText()
            for c in self.codes:
                if c.get('date') and coder in ("", c.get('owner')):
                    events.append((c['date'], c['name'], _('Creation'), '', c.get('owner', ''), ''))
        if data_key in ("events", "applications"):
            cur = self.app.conn.cursor()
            cur.execute("select id, name from source")
            file_names = dict(cur.fetchall())
            for table, fid_col, id_col in (("code_text", "fid", "ctid"), ("code_image", "id", "imid"),
                                           ("code_av", "id", "avid")):
                sql = f"select cid, date, {fid_col}, owner, {id_col} from {table} where owner glob ?"
                if file_ids != "":
                    sql += f" and {fid_col}" + file_ids
                if table == "code_text":
                    sql += self._inside_case_text_sql()
                cur.execute(sql, [owner])
                for cid, date_, fid, owner_, segment_id in cur.fetchall():
                    if cid in codes_by_cid and date_:
                        events.append((date_, codes_by_cid[cid]['name'], _('Application'),
                                       file_names.get(fid, ''), owner_, f"{id_col}:{segment_id}"))
        df = pd.DataFrame(events, columns=['Date', 'Code', 'Event', 'Document', 'Coder', 'Segment'])
        # Creation dates can be date-only while application dates carry a time part
        df['Date'] = pd.to_datetime([self._history_date(date_) for date_ in df['Date']], errors='coerce')
        df = df.dropna(subset=['Date'])
        if df.empty:
            return None
        # Dataset kept for the browser export, "download the database" as CSV
        export_df = df.sort_values('Date').drop(columns='Segment')
        self.current_data_csv = export_df.to_csv(index=False)
        creations = int((df['Event'] == _('Creation')).sum())
        applications = int((df['Event'] == _('Application')).sum())
        self.current_data_kpis = [(_('Codes created'), creations),
                                  (_('Coding applications'), applications)]
        colours_by_name = {c['name']: (c.get('color') or '#888888') for c in self.codes}
        title = _('Coding history') + subtitle
        fig = go.Figure()
        for event_name, symbol, size in ((_('Creation'), 'diamond', 12),
                                         (_('Application'), 'circle', 8)):
            sub = df[df['Event'] == event_name]
            if sub.empty:
                continue
            marker_colours = [colours_by_name.get(code, '#888888') for code in sub['Code']]
            fig.add_trace(go.Scatter(
                x=sub['Date'], y=sub['Code'], mode='markers', name=event_name,
                marker=dict(symbol=symbol, size=size, color=marker_colours,
                            line=dict(width=1, color='#444444')),
                customdata=list(zip(sub['Document'], sub['Coder'], sub['Segment'])),
                hovertemplate=('%{y}<br>%{x}<br>' + _('Document: ') + '%{customdata[0]}<br>'
                               + _('Coder: ') + '%{customdata[1]}<extra>' + event_name + '</extra>')))
        fig.update_layout(title=title, xaxis_title=_('Date'), yaxis_title=_('Code'),
                          legend_title=_('Event'))
        return fig

    def character_attribute_charts(self, attribute):
        """ Character attributes are displayed as counts via bar charts.
        Args:
            attribute : String attribute name """

        file_or_case = "case"
        if self.ui.radioButton_file.isChecked():
            file_or_case = "file"
        title = _("Attribute bar chart")
        subtitle = "<br><sup>" + _(file_or_case) + _(" attribute: ") + html_module.escape(attribute, quote=False)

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
        if df.empty:
            return None
        return px.bar(df, x='Count', y='Value', orientation='h', title=title + subtitle,
                      labels={'Count': _("Count"), 'Value': _("Value")})

    def numeric_attribute_charts(self, attribute):
        """ Numeric attributes are displayed as histogram charts.
        Args:
            attribute : String attribute name """

        file_or_case = "case"
        if self.ui.radioButton_file.isChecked():
            file_or_case = "file"
        title = _("Attribute histogram")
        subtitle = "<br><sup>" + _(file_or_case) + _(" attribute: ") + html_module.escape(attribute, quote=False)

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
        if df.empty:
            return None
        return px.histogram(df, x=attribute, title=title + subtitle,
                            labels={attribute: html_module.escape(attribute, quote=False)})

    def _limited_cell_count(self, count):
        """ Count of a heatmap cell, up to the count limiter.
        This is to allow a wider spread of heat map colours when there are extreme count differences. """

        try:
            max_count = int(self.ui.lineEdit_count_limiter.text())
        except ValueError:
            max_count = 0  # No limit
        return min(count, max_count) if max_count > 0 else count

    def _limit_heatmap_items(self, items, coded_items, title, message):
        """ Codes, files or cases of a heatmap, 40 at most. The ones without codings are the first to be left out.
        Args:
            items : List of all the codes, files or cases
            coded_items : List of those with codings
            title, message : String texts that tell the user when some with codings are left out
        return:
            List of the ones to show, in the order of items """

        if len(items) <= 40:
            return items
        if len(coded_items) > 40:
            Message(self.app, title, message).exec()
        shown_items = coded_items[:40]
        return [item for item in items if item in shown_items]

    def make_heatmap(self, heatmap_type):
        """ Make a heat map based on cases or files.
        Use code count as the basic unit of measurement.
        Filters: Coder, selected category, selected parent code, selected file, case or attributes.
        Exclude from filters: Count
        Args:
            heatmap_type : String "File", "Case" or "Cooccurrence"
        """

        # Filters
        titles = {"File": _("File") + " " + _("Heatmap"), "Case": _("Case") + " " + _("Heatmap"),
                  "Cooccurrence": _("Code co-occurrence heatmap")}
        if heatmap_type not in titles:
            return None
        title = titles[heatmap_type]
        owner, subtitle = self.owner_and_subtitle_helper()
        case_file_name, file_ids = self.get_file_ids()

        # Get all the coded data
        data = []
        x_labels = []
        pair_counts = []  # (cid, cid, count) of the overlapping coded text segments
        cur = self.app.conn.cursor()
        if heatmap_type == "Cooccurrence":
            sql = ("select a.cid, b.cid, count(*) from code_text a join code_text b "
                   "on a.fid = b.fid and a.cid < b.cid and a.pos0 < b.pos1 and b.pos0 < a.pos1 "
                   "where a.owner glob ? and b.owner glob ?")
            if file_ids != "":
                sql += " and a.fid" + file_ids
            sql += self._inside_case_text_sql("a") + self._inside_case_text_sql("b")
            sql += " group by a.cid, b.cid"
            cur.execute(sql, [owner, owner])
            position = {c['cid']: i for i, c in enumerate(self.codes)}
            pair_counts = [row for row in cur.fetchall() if row[0] in position and row[1] in position]
            # Each code next to the ones that it overlaps, so the limit does not leave codes without their pair
            pairs = sorted(sorted((position[cid_a], position[cid_b])) for cid_a, cid_b, _count in pair_counts)
            coded_codes = [self.codes[i] for i in dict.fromkeys(i for pair in pairs for i in pair)]
        else:
            counts, _group_names = self._codings_by_code_and_group(heatmap_type.lower())
            coded_cids = {cid for cid, _group_name in counts}
            coded_codes = [c for c in self.codes if c['cid'] in coded_cids]
        codes = self._limit_heatmap_items(self.codes, coded_codes, _("Too many codes"),
                                        _("Too many codes for display. Restricted to 40"))
        y_labels = [c['name'] for c in codes]
        if heatmap_type == "File":
            sql = "select name from source"
            if file_ids != "":
                sql += " where id" + file_ids
            cur.execute(sql + " order by name")
            x_labels = [row[0] for row in cur.fetchall()]
            limit_texts = _("Too many files"), _("Too many files for display. Restricted to 40")
        if heatmap_type == "Case":
            x_labels = [name for _caseid, name in self._cases_of_selection()]
            limit_texts = _("Too many cases"), _("Too many cases for display. Restricted to 40")
        if heatmap_type in ("File", "Case"):
            shown_cids = {c['cid'] for c in codes}
            coded_names = {name for cid, name in counts if cid in shown_cids}
            coded_labels = [name for name in x_labels if name in coded_names]
            x_labels = self._limit_heatmap_items(x_labels, coded_labels, *limit_texts)
            # Each row is a code, each column is a file or a case of the selection, with or without codings
            for code_ in codes:
                data.append([self._limited_cell_count(counts.get((code_['cid'], name), 0)) for name in x_labels])
        if heatmap_type == "Cooccurrence":
            # Symmetric codes x codes matrix of overlapping coded text segments
            x_labels = y_labels
            index_by_cid = {c['cid']: i for i, c in enumerate(codes)}
            data = [[0] * len(codes) for _ in codes]
            for cid_a, cid_b, count in pair_counts:
                if cid_a not in index_by_cid or cid_b not in index_by_cid:
                    continue
                count = self._limited_cell_count(count)
                data[index_by_cid[cid_a]][index_by_cid[cid_b]] = count
                data[index_by_cid[cid_b]][index_by_cid[cid_a]] = count
        if not data or not x_labels or not any(any(row) for row in data):
            return None
        # Create the plot
        x_axis_label = _("Codes") if heatmap_type == "Cooccurrence" else _(heatmap_type)
        fig = px.imshow(data,
                        labels=dict(x=x_axis_label, y=_("Codes"), color=_("Count")),
                        x=x_labels,
                        y=y_labels,
                        title=title + subtitle
                        )
        fig.update_xaxes(side="top", tickangle=-45)
        # Cells carry a count scale, so the code colour goes on the tick labels
        self._code_colours_on_axis(fig, y_labels, 'y')
        if heatmap_type == "Cooccurrence":
            self._code_colours_on_axis(fig, x_labels, 'x')
        self._size_grid_figure(fig, len(y_labels), len(x_labels))
        return fig
