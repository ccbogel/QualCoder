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

import csv
import importlib.util
import logging
import threading
import warnings

import networkx as nx
import qtawesome as qta
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from PyQt6 import QtCore, QtGui, QtWidgets

from .GUI.ui_dialog_text_stats import Ui_DialogTextStats
from .embedding_models import DialogEmbeddingModels
from .helpers import ExportDirectoryPathDialog, Message, select_file_to_save
from .information import DialogInformation, lexicometry_information
from .irastats import (
    AnalysisCancelled,
    build_corpus_segments,
    build_document_segments,
    build_lexical_table,
    build_uci_segments,
    concordance,
    concordance_rows,
    crosstab,
    crosstab_rows,
    descendant_statistics,
    export_iramuteq,
    frequency_rows,
    frequency_table,
    frequency_table_rows,
    hapax_rows,
    is_paired_2x2,
    keyness_rows,
    mcnemar_test,
    project_variables,
    reinert_keyness,
    specificities,
    specificity_rows,
    variable_rows,
)
from .irastats.similarity import (
    build_graph,
    cooccurrence,
    detect_communities,
    draw_similarity_graph,
    graph_positions,
    similarity_matrix,
)
from .irastats.ca import (
    ca_coordinate_rows,
    correspondence_analysis,
    lexical_table_by_variable,
    mca_modality_rows,
    multiple_correspondence_analysis,
    plot_ca,
    plot_mca,
)
from .irastats.lexicon import require_active_forms
from .irastats.reinert import draw_dendrogram, reinert_from_segments
from .irastats.report_html import specificites_html, statistics_html
from .irastats.report_odt import descstats_odt
from .irastats.specificites import format_p
from .irastats.text import stemming_available
from .select_items import DialogSelectItems
from .themes import palette_is_dark
from .topic_model import (
    AI_MODEL,
    DEFAULT_MODEL,
    ModelNotDownloaded,
    bertopic_analysis,
    embedding_models,
    local_model_path,
    plot_topic_distribution,
    plot_topic_sizes,
    topic_by_variable,
)

logger = logging.getLogger(__name__)

LANGUAGES = ["fr", "en", "de", "es", "it", "pt", "zh"]

# charts are redrawn while their view is resized; a momentarily tiny view is not worth a warning
warnings.filterwarnings("ignore", message="Tight layout not applied", category=UserWarning)

# key of each analysis tab in the names of its widgets (comboBox_<key>_export, pushButton_help_<key>)
ANALYSIS_TABS = ("stats", "conc", "ct", "sim", "ca", "mca", "reinert", "bertopic")
RUN_BUTTONS = ("pushButton_descstats_run", "pushButton_conc_run", "pushButton_ct_run", "pushButton_sim_run",
               "pushButton_ca_run", "pushButton_mca_run", "pushButton_reinert_run", "pushButton_bertopic_run")
VARIABLE_COMBOS = ("comboBox_stats_variable", "comboBox_ct_row", "comboBox_ct_col", "comboBox_ca_variable",
                   "comboBox_bertopic_variable")
# value of comboBox_ca_variable for the forms x segments table
SEGMENTS = "__segments__"
# limits of what is shown on the screen; the exported files have everything
MAX_REPORT_ROWS = 500
MAX_CONCORDANCE_ROWS = 1000
MAX_AXES = 10


class BackgroundCancelled(Exception):
    """The user cancelled a background calculation, or another one is still running. """


class _BackgroundRelay(QtCore.QObject):
    """Tells the GUI thread that a background calculation has ended. """

    done = QtCore.pyqtSignal()


def show_error(app, err: Exception):
    """ Tell that a calculation or an export has failed, and keep the details in the log. """

    logger.error(err, exc_info=err)
    Message(app, _("Error"), str(err) or type(err).__name__, "warning").exec()


class DialogTextStats(QtWidgets.QDialog):
    """ Text statistics in the style of the IRaMuTeQ software, computed on the
    coded segments, the case texts or the whole documents of the current project.

    Opened from the Reports menu. The analysable corpus is built with
    irastats.corpus from the project database (self.app.conn); every computation
    engine lives in the pure-Python irastats package and is unit-tested without
    a GUI. The UI is defined in src/GUI_UIs/ui_dialog_text_stats.ui (compiled to
    qualcoder/GUI/ui_dialog_text_stats.py with pyuic6, as the other dialogs); only the
    dynamic parts (icons, combo contents, export lists, signal connections) are set in code.

    Each result is stored with the settings it was computed with; exports, charts
    and pop-out windows recompute it when the settings have changed since.
    """

    def __init__(self, app, parent_textedit):
        QtWidgets.QDialog.__init__(self)
        self.app = app
        self.parent_textEdit = parent_textedit

        self.file_ids = []
        self.case_ids = []
        self.code_ids = []
        self.coder_names = []
        self.descstats = None
        self.specificites_results = None
        self.statistics_variable = None
        self.statistics_p_threshold = 0.05
        self.statistics_method = "hypergeometric"
        self.concordance_hits = None
        self.crosstab_result = None
        self.similarity_graph = None
        self.similarity_communities = []
        self.ca_result = None
        self.mca_result = None
        self.reinert_result = None
        self.bertopic_result = None
        self.bertopic_distribution = None
        self.bertopic_distribution_variable = None
        self._bertopic_segments = []  # codes, cases and variables of each analysed text
        # settings each stored result was computed with, keyed by result name
        self._result_settings = {}
        self._background_thread = None

        self.ui = Ui_DialogTextStats()
        self.ui.setupUi(self)
        # expose the widgets of the .ui as attributes (self.pushButton_...) so the
        # rest of this class keeps working unchanged
        for name, widget in vars(self.ui).items():
            if isinstance(widget, QtWidgets.QWidget):
                setattr(self, name, widget)

        self.setWindowTitle(_("Lexicometry (text statistics)"))
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)

        # embedded matplotlib canvases (replaced on each run)
        self._sim_canvas = None
        self._ca_canvas = None
        self._mca_canvas = None
        self._reinert_dendro_canvas = None
        self._reinert_ca_canvas = None
        self._topics_canvas = None
        self._topics_dist_canvas = None
        self._popout_dialogs = []
        self._setup_icons()
        self._init_combos()
        self._fill_export_lists()
        self._connect_signals()
        # parameters on the left, results on the right
        for key in ("corpus",) + ANALYSIS_TABS:
            splitter = getattr(self, f"splitter_{key}_main")
            splitter.setSizes([270, 1000])
            splitter.setStretchFactor(1, 1)
        self.splitter_reinert.setSizes([350, 550])
        self.splitter_bertopic_dist.setSizes([200, 400])
        self._show_distribution_hint()
        self._update_selection_label()
        # embedded in the Reports tab: do not force the main window minimum size
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,
                           QtWidgets.QSizePolicy.Policy.Ignored)
        self.resize(1100, 750)
        self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    # --- Changes made in other dialogs ---

    def _on_project_data_changed(self, tables, source):
        """ Files, cases, codes, coding or attributes changed elsewhere: forget the
        selected items that no longer exist, update the variables, and let the
        exports and charts recompute their result. """

        if source is self or not isinstance(tables, list) or self.app.conn is None:
            return
        changed = set(tables)
        document_tables = {"source", "attribute", "attribute_type"}
        if changed.isdisjoint(document_tables | {"cases", "case_text", "code_name", "code_text", "coder_names"}):
            return
        self._forget_deleted_items()
        if not changed.isdisjoint({"source", "cases", "attribute", "attribute_type"}):
            self._refresh_variable_combos()
        topics_on_documents = self.comboBox_bertopic_unit.currentData() == "documents" and not self.case_ids
        for name in list(self._result_settings):
            if name == "bertopic" and topics_on_documents and document_tables.isdisjoint(changed):
                continue  # whole documents do not depend on coding or cases
            del self._result_settings[name]

    def _forget_deleted_items(self):
        """ Files, cases, codes and coders that no longer exist leave the selection. """

        cur = self.app.conn.cursor()
        emptied = []
        for name, sql, label in (("file_ids", "select id from source", _("Files")),
                                 ("case_ids", "select caseid from cases", _("Cases")),
                                 ("code_ids", "select cid from code_name", _("Codes")),
                                 ("coder_names", "select distinct owner from code_text", _("Coders"))):
            selected = getattr(self, name)
            if not selected:
                continue
            cur.execute(sql)
            existing = {row[0] for row in cur.fetchall()}
            remaining = [item for item in selected if item in existing]
            if len(remaining) < len(selected):
                setattr(self, name, remaining)
                if not remaining:
                    emptied.append(label)
        if emptied:
            self.parent_textEdit.append(
                _("Text statistics") + ": " + _("the selected items no longer exist, so all are used again: ")
                + ", ".join(emptied))
        self._update_selection_label()

    # --- Window setup ---

    def _setup_icons(self):
        """qtawesome icons for the buttons. """

        icons = {
            "pushButton_select_files": "mdi6.file-outline",
            "pushButton_select_cases": "mdi6.account-multiple",
            "pushButton_select_codes": "mdi6.text",
            "pushButton_select_coders": "mdi6.account-edit-outline",
            "pushButton_clear_selection": "mdi6.reload",
            "pushButton_build_corpus": "mdi6.play",
            "pushButton_export_iramuteq": "mdi6.export",
            "pushButton_bertopic_models": "mdi6.tray-arrow-down",
            "pushButton_info": "mdi6.help",
        }
        for key in ANALYSIS_TABS:
            icons[f"pushButton_help_{key}"] = "mdi6.help"
            getattr(self, f"label_{key}_export").setPixmap(qta.icon("mdi6.export").pixmap(22, 22))
        for key in ("sim", "ca", "mca", "reinert", "bertopic"):
            icons[f"pushButton_{key}_window"] = "mdi6.open-in-new"
        for name in RUN_BUTTONS:
            icons[name] = "mdi6.play"
        for name, icon in icons.items():
            getattr(self, name).setIcon(qta.icon(icon, options=[{'scale_factor': 1.4}]))

    def _init_combos(self):
        """Static combo contents; the partition variable combos are filled from the
        project database by _refresh_variable_combos. """

        self.comboBox_language.addItems(LANGUAGES)
        language = self.app.settings.get("language", "en")[:2]
        self.comboBox_language.setCurrentText(language if language in LANGUAGES else "en")
        self._update_stemming_option()
        self.comboBox_spec_method.addItem(_("Hypergeometric (Lafon)"), "hypergeometric")
        self.comboBox_spec_method.addItem(_("Chi-square"), "chi2")
        self.comboBox_conc_sort.addItem(_("Corpus order"), "none")
        self.comboBox_conc_sort.addItem(_("Right context (KWIC)"), "right")
        self.comboBox_conc_sort.addItem(_("Left context"), "left")
        self.comboBox_conc_sort.addItem(_("Match"), "match")
        self.comboBox_ct_test.addItem(_("Chi-square"), "chi2")
        self.comboBox_ct_test.addItem(_("McNemar (2x2)"), "mcnemar")
        self.comboBox_sim_unit.addItem(_("Text segments (Reinert size)"), "uci")
        self.comboBox_sim_unit.addItem(_("Corpus segments"), "segments")
        self.comboBox_sim_method.addItem(_("Jaccard index"), "jaccard")
        self.comboBox_sim_method.addItem("chi2", "chi2")
        self.comboBox_sim_halo.addItem("")
        self.doubleSpinBox_sim_threshold.setEnabled(not self.checkBox_sim_tree.isChecked())
        self.comboBox_reinert_measure.addItem("chi2", "chi2")
        self.comboBox_reinert_measure.addItem(_("Log-likelihood ratio"), "lr")
        self.comboBox_reinert_measure.addItem(_("Frequency"), "frequency")
        self.comboBox_reinert_measure.addItem(_("Document proportion"), "docprop")
        self.comboBox_bertopic_unit.addItem(_("Text segments (Reinert size)"), "uci")
        self.comboBox_bertopic_unit.addItem(_("Corpus segments"), "segments")
        self.comboBox_bertopic_unit.addItem(_("Whole documents"), "documents")
        self.comboBox_bertopic_model.addItems([model["name"] for model in embedding_models()])
        self._show_model_download_status()
        # start with the model of the AI features when it is the one already downloaded
        if local_model_path(DEFAULT_MODEL) is None and local_model_path(AI_MODEL) is not None:
            self.comboBox_bertopic_model.setCurrentText(AI_MODEL)
        self._refresh_variable_combos()

    def _connect_signals(self):
        """Signal connections of the .ui widgets. """

        self.pushButton_select_files.clicked.connect(self.select_files)
        self.pushButton_select_cases.clicked.connect(self.select_cases)
        self.pushButton_select_codes.clicked.connect(self.select_codes)
        self.pushButton_select_coders.clicked.connect(self.select_coders)
        self.pushButton_clear_selection.clicked.connect(self.clear_selection)
        self.comboBox_language.currentIndexChanged.connect(self._update_stemming_option)
        self.pushButton_build_corpus.clicked.connect(self.build_corpus)
        self.pushButton_export_iramuteq.clicked.connect(self.export_iramuteq_dialog)
        self.pushButton_descstats_run.clicked.connect(self.run_statistics)
        self.pushButton_conc_run.clicked.connect(self.run_concordance)
        self.lineEdit_conc_query.returnPressed.connect(self.run_concordance)
        self.pushButton_ct_run.clicked.connect(self.run_crosstab)
        self.pushButton_sim_run.clicked.connect(self.run_similarity)
        self.checkBox_sim_tree.toggled.connect(self.doubleSpinBox_sim_threshold.setDisabled)
        self.comboBox_sim_halo.currentIndexChanged.connect(self._draw_similarity)
        self.pushButton_ca_run.clicked.connect(self.run_ca)
        self.pushButton_mca_run.clicked.connect(self.run_mca)
        self.pushButton_reinert_run.clicked.connect(self.run_reinert)
        self.pushButton_bertopic_run.clicked.connect(self.run_bertopic)
        self.pushButton_sim_window.clicked.connect(self.popout_similarity)
        self.pushButton_ca_window.clicked.connect(self.popout_ca)
        self.pushButton_mca_window.clicked.connect(self.popout_mca)
        self.pushButton_reinert_window.clicked.connect(self._popout_reinert_view)
        self.pushButton_bertopic_window.clicked.connect(self._popout_bertopic_view)
        self.treeWidget_reinert.currentItemChanged.connect(self.reinert_class_selected)
        self.tabWidget_reinert_views.currentChanged.connect(self._show_reinert_view)
        self.comboBox_reinert_measure.currentIndexChanged.connect(self._show_reinert_view)
        self.spinBox_reinert_nterms.valueChanged.connect(self._show_reinert_view)
        self.checkBox_reinert_negative.toggled.connect(self._show_reinert_view)
        self.tabWidget_bertopic_views.currentChanged.connect(self._show_bertopic_view)
        self.comboBox_bertopic_variable.currentIndexChanged.connect(self._bertopic_variable_changed)
        self.pushButton_bertopic_models.clicked.connect(self._open_model_manager)
        self.pushButton_info.clicked.connect(self.analysis_information)
        for key in ANALYSIS_TABS:
            getattr(self, f"pushButton_help_{key}").clicked.connect(self.analysis_information)
        # Enter searches in the concordance, it must not press the first button of the window
        for button in self.findChildren(QtWidgets.QPushButton):
            button.setAutoDefault(False)

    def _fill_export_lists(self):
        """ Export list of each tab, next to its export icon (as in Code Retrieval):
        choosing an option exports it, then the list goes back to blank. """

        options = {
            "stats": [
                ("html", _("Statistics report (HTML)"), self.export_descstats_html),
                ("odt", _("Statistics report (ODT)"), self.export_descstats_odt),
                ("csv", _("Frequencies (CSV)"), self.export_descstats_csv),
                ("spec_csv", _("Specificities (CSV)"), self.export_specificites_csv),
                ("spec_html", _("Specificities report (HTML)"), self.export_specificites_html)],
            "conc": [
                ("csv", _("Concordance (CSV)"), self.export_concordance_csv)],
            "ct": [
                ("csv", _("Crosstab (CSV)"), self.export_crosstab_csv)],
            "sim": [
                ("png", _("Similarity graph (PNG)"), self.export_similarity_png)],
            "ca": [
                ("png", _("Factor map (PNG)"), self.export_ca_png),
                ("csv", _("Coordinates (CSV)"), self.export_ca_csv)],
            "mca": [
                ("png", _("Factor map (PNG)"), self.export_mca_png),
                ("csv", _("Coordinates (CSV)"), self.export_mca_csv)],
            "reinert": [
                ("csv", _("Classification (CSV)"), self.export_reinert_csv),
                ("keyness_csv", _("Keyness of the classes (CSV)"), self.export_reinert_keyness_csv),
                ("dendrogram_png", _("Dendrogram (PNG)"), self.export_reinert_dendrogram_png),
                ("map_png", _("Factor map (PNG)"), self.export_reinert_ca_png)],
            "bertopic": [
                ("csv", _("Topics (CSV)"), self.export_bertopic_csv),
                ("sizes_png", _("Topic sizes chart (PNG)"), self.export_topics_chart_png),
                ("distribution_png", _("Distribution chart (PNG)"), self.export_topics_distribution_png)],
        }
        self._export_functions = {}
        for key, entries in options.items():
            combo = getattr(self, f"comboBox_{key}_export")
            combo.addItem("", "")
            for option, text, function in entries:
                combo.addItem(text, option)
                self._export_functions[(key, option)] = function
            combo.currentIndexChanged.connect(lambda _index, tab=key: self._export_option_selected(tab))

    def _export_option_selected(self, key: str):
        combo = getattr(self, f"comboBox_{key}_export")
        option = combo.currentData()
        if not option:
            return
        combo.blockSignals(True)
        combo.setCurrentIndex(0)
        combo.blockSignals(False)
        self._export_functions[(key, option)]()

    def _update_stemming_option(self):
        self.checkBox_stem.setEnabled(stemming_available(self.comboBox_language.currentText()))

    def _use_stemming(self) -> bool:
        return self.checkBox_stem.isChecked() and self.checkBox_stem.isEnabled()

    def analysis_information(self):
        ui = DialogInformation(self.app, _("Text analysis"), lexicometry_information)
        ui.exec()

    # --- Tables, charts and messages ---

    @staticmethod
    def _fill_table(table: QtWidgets.QTableWidget, rows: list):
        """ Show rows of values in a table, as read-only cells. """

        table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for col, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                table.setItem(row, col, item)

    @staticmethod
    def _color_sign(item: QtWidgets.QTableWidgetItem, sign: float):
        """ Green for over-represented forms, red for under-represented ones. """

        if sign:
            colors = ("#5fd35f", "#ff8a8a") if palette_is_dark(item.tableWidget().palette()) else ("#0a7d00", "#b00000")
            item.setForeground(QtGui.QBrush(QtGui.QColor(colors[0] if sign > 0 else colors[1])))

    def _fit_table(self, table, max_col_width: int = 500):
        """ Resize the columns to their contents but cap them at max_col_width,
        then wrap the rows so long cell texts stay readable and fit. """

        table.setWordWrap(True)
        table.resizeColumnsToContents()
        for col in range(table.columnCount()):
            if table.columnWidth(col) > max_col_width:
                table.setColumnWidth(col, max_col_width)
        table.resizeRowsToContents()

    def _embed_figure(self, placeholder_name: str, figure, canvas_attr: str):
        """Embed a matplotlib Figure in a placeholder widget of the .ui, replacing
        any previous canvas (the figures are recomputed on each run). """

        self._remove_embedded_figure(canvas_attr)
        # recompute the margins at each resize so titles and labels stay inside the view
        figure.set_layout_engine("tight")
        canvas = FigureCanvas(figure)
        getattr(self, placeholder_name).layout().addWidget(canvas)
        setattr(self, canvas_attr, canvas)

    def _remove_embedded_figure(self, canvas_attr: str):
        canvas = getattr(self, canvas_attr, None)
        if canvas is not None:
            canvas.parentWidget().layout().removeWidget(canvas)
            canvas.deleteLater()
            setattr(self, canvas_attr, None)

    def _popout(self, figure, title: str):
        """Open a figure in a separate non-blocking window (kept referenced). """

        dialog = DialogFigure(self.app, figure, title)
        dialog.finished.connect(lambda _result, closed=dialog: self._forget_popout(closed))
        dialog.show()
        self._popout_dialogs.append(dialog)

    def _forget_popout(self, dialog):
        if dialog in self._popout_dialogs:
            self._popout_dialogs.remove(dialog)

    # --- Exported files ---

    def _export_file(self, filename: str, write, title: str, message: str):
        """ Ask where to save a file, write it with write(filepath) and report it. """

        filepath = ExportDirectoryPathDialog(self.app, filename).filepath
        if filepath is None:
            return
        try:
            write(filepath)
        except BackgroundCancelled:
            return
        except Exception as err:
            show_error(self.app, err)
            return
        Message(self.app, title, message + filepath).exec()
        self.parent_textEdit.append(message + filepath)

    def _export_csv(self, filename: str, rows: list, message: str):
        def write(filepath):
            with open(filepath, "w", encoding="utf-8-sig", newline="") as file_:
                csv.writer(file_).writerows(rows)

        self._export_file(filename, write, _("CSV export"), message)

    def _export_html(self, filename: str, page: str, message: str):
        def write(filepath):
            with open(filepath, "w", encoding="utf-8") as file_:
                file_.write(page)

        self._export_file(filename, write, _("HTML export"), message)

    def _export_png(self, filename: str, figure, message: str):
        self._export_file(filename, lambda filepath: figure.savefig(filepath, dpi=150), _("PNG export"), message)

    # --- Selection (same helpers as the other Reports dialogs) ---

    def _select_ids(self, rows: list, title: str, current: list) -> list:
        """ Selection of ids in a list whose first row is blank (= all, no filter). """

        ui = DialogSelectItems(self.app, [{"id": -1, "name": ""}] + rows, title, "many", preselected=current)
        if not ui.exec():
            return current
        selected = [row["id"] for row in ui.get_selected()]
        return [] if -1 in selected else selected

    def select_files(self):
        """ Restrict the corpus to the selected text files. """

        filenames = self.app.get_text_filenames()
        if not filenames:
            return
        self.file_ids = self._select_ids(filenames, _("Select files"), self.file_ids)
        self._update_selection_label()

    def select_cases(self):
        """ Restrict the corpus to the texts or segments of the selected cases. """

        cases = self.app.get_casenames()
        if not cases:
            Message(self.app, _("No cases"), _("No cases")).exec()
            return
        self.case_ids = self._select_ids(cases, _("Select cases"), self.case_ids)
        self._update_selection_label()

    def select_codes(self):
        """ Restrict the corpus to the selected codes. """

        cur = self.app.conn.cursor()
        cur.execute("select cid, name from code_name order by lower(name)")
        codes = [{"id": row[0], "name": row[1]} for row in cur.fetchall()]
        if not codes:
            return
        self.code_ids = self._select_ids(codes, _("Select codes"), self.code_ids)
        self._update_selection_label()

    def select_coders(self):
        """ Restrict the coded texts to the selected coders (hidden coders are never used). """

        cur = self.app.conn.cursor()
        cur.execute("select distinct owner from code_text where owner is not null order by lower(owner)")
        visible = self.app.get_coder_names_in_project(only_visible=True)
        coders = [{"id": row[0], "name": row[0]} for row in cur.fetchall() if row[0] in visible]
        if not coders:
            return
        self.coder_names = self._select_ids(coders, _("Select coders"), self.coder_names)
        self._update_selection_label()

    def clear_selection(self):
        """ Back to the whole project: no file, case, code or coder filter.
        The corpus preview is emptied until the corpus is built again. """

        self.file_ids = []
        self.case_ids = []
        self.code_ids = []
        self.coder_names = []
        self.tableWidget_segments.setRowCount(0)
        self.label_corpus_info.setText("")
        self._update_selection_label()

    def _update_selection_label(self):
        if self.code_ids:
            codes_text = str(len(self.code_ids))
        elif self.case_ids:
            codes_text = _("all (case texts)")
        else:
            codes_text = _("all (whole documents)")
        parts = [
            _("Files: ") + (str(len(self.file_ids)) if self.file_ids else _("all")),
            _("Cases: ") + (str(len(self.case_ids)) if self.case_ids else _("all")),
            _("Codes: ") + codes_text,
            _("Coders: ") + (str(len(self.coder_names)) if self.coder_names else _("all")),
        ]
        self.label_selection.setText(" | ".join(parts))

    # --- Corpus ---

    def _coders(self) -> list:
        """ The selected coders, or every visible one. """

        visible = self.app.get_coder_names_in_project(only_visible=True)
        return [name for name in self.coder_names if name in visible] or visible

    def get_segments(self, variables: tuple = ()) -> list:
        """ Corpus segments of the current selection, read from the database every time.
        Specific codes: their coded texts. All codes with selected cases: the texts
        assigned to those cases. Otherwise: the whole documents. To compare codes or
        cases, each of them keeps its own text (see build_corpus_segments).
        Returns an empty list, with a message, when there is nothing to analyse or
        when one of the variables has no value. """

        try:
            segments = build_corpus_segments(
                self.app.conn, file_ids=self.file_ids or None, case_ids=self.case_ids or None,
                code_ids=self.code_ids or None, owners=self._coders() or None, variables=variables)
        except Exception as err:
            show_error(self.app, err)
            return []
        if not segments and not variables:
            Message(self.app, _("Nothing found"), _("No coded segments or documents found")).exec()
            return []
        for variable in variables:
            if not any(str(segment["variables"].get(variable, "")) for segment in segments):
                Message(self.app, _("Partition variable"),
                        _("The selected variable has no values in the corpus: ") + variable).exec()
                return []
        return segments

    def _lexical_options(self, min_freq: int) -> dict:
        """ Options of build_lexical_table: the function words and the forms below
        min_freq are counted, but left out of the analyses. """

        return {"language": self.comboBox_language.currentText(), "stem": self._use_stemming(),
                "min_freq": min_freq, "function_words": "supplementary"}

    def build_corpus(self):
        """ Build the corpus, show a preview and the corpus size. """

        segments = self.get_segments()
        self._fill_table(self.tableWidget_segments, [
            [segment["document"], segment["case"], segment["variables"].get("code", ""), segment["text"][:120]]
            for segment in segments[:200]])
        self.tableWidget_segments.resizeColumnsToContents()
        self.label_corpus_info.setText("")
        if not segments:
            return
        options = self._lexical_options(min_freq=1)
        table = self._calculate(_("Building the corpus..."),
                                lambda cancel_check: build_lexical_table(segments, **options))
        if table is None:
            return
        info = (_("Segments: ") + str(len(segments)) + " | " + _("Forms: ") + str(len(table.forms))
                + " | " + _("Active forms: ") + str(len(table.active_forms))
                + " | " + _("Occurrences: ") + str(int(table.matrix.sum())))
        self.label_corpus_info.setText(info)
        self.parent_textEdit.append(_("Corpus built: ") + info)

    def export_iramuteq_dialog(self):
        """ Export the current corpus (coded segments, case texts or whole documents,
        as for the analyses) in the IRaMuTeQ text format: each segment is preceded
        by a "****" line with the starred variables (*code_<modality>, *cas_<modality>,
        *doc_<modality>, and one *<attribute>_<modality> per file/case attribute). """

        segments = self.get_segments()
        if not segments:
            return
        filepath = select_file_to_save(self.app, "IRaMuTeQ_corpus.txt", _("Save IRaMuTeQ file"),
                                       "Text Files (*.txt)", self)
        if not filepath:
            return
        try:
            count = export_iramuteq(segments, filepath)
        except Exception as err:
            show_error(self.app, err)
            return
        msg = _("Corpus exported in IRaMuTeQ format: ") + f"{filepath} ({count} " + _("segments") + ")"
        Message(self.app, _("IRaMuTeQ export"), msg).exec()
        self.parent_textEdit.append(msg)

    # --- Partition variables ---

    def _refresh_variable_combos(self):
        """ Fill the partition variable combos with the variables of the project,
        keeping the current choices that still exist. """

        variables = project_variables(self.app.conn) if self.app.conn is not None else []
        for name in VARIABLE_COMBOS:
            combo = getattr(self, name)
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            if name == "comboBox_ca_variable":
                combo.addItem(_("Segments"), SEGMENTS)
            combo.addItem(_("None"), "")
            for variable in variables:
                combo.addItem(variable, variable)
            index = combo.findData(current or "")
            combo.setCurrentIndex(index if index >= 0 else combo.findData(""))
            combo.blockSignals(False)
            if current and combo.currentData() != current:
                self.parent_textEdit.append(
                    _("The selected partition variable no longer exists and was reset: ") + current)
                if name == "comboBox_bertopic_variable":
                    self._bertopic_variable_changed()
        self._refresh_mca_variables(variables)

    def _refresh_mca_variables(self, variables: list):
        """ Checkable list of the variables for the MCA tab. Starts with the attributes
        checked: "document", "case" and "code" have too many categories to be read. """

        first_time = self.listWidget_mca_vars.count() == 0
        checked = self._mca_variables()
        self.listWidget_mca_vars.clear()
        for variable in variables:
            item = QtWidgets.QListWidgetItem(variable)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, variable)
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            include = variable in checked or (first_time and ":" in variable)
            item.setCheckState(QtCore.Qt.CheckState.Checked if include else QtCore.Qt.CheckState.Unchecked)
            self.listWidget_mca_vars.addItem(item)

    def _mca_variables(self) -> list:
        """ Checked variables of the MCA variable list. """

        items = [self.listWidget_mca_vars.item(i) for i in range(self.listWidget_mca_vars.count())]
        return [item.data(QtCore.Qt.ItemDataRole.UserRole) for item in items
                if item.checkState() == QtCore.Qt.CheckState.Checked]

    @staticmethod
    def _class_label(class_id) -> str:
        return _("Class") + f" {class_id}"

    @staticmethod
    def _topic_label(topic_id) -> str:
        return _("Topic") + f" {topic_id}"

    # --- Background calculations ---

    def _run_in_background(self, message: str, function):
        """ Run function(cancel_check) in a worker thread; a cancellable busy dialog
        shows up when it is not immediate. Returns its result, re-raises its exception,
        or raises BackgroundCancelled. A cancelled calculation stops at its next
        cancel_check and its result is discarded. """

        if self._background_thread is not None and self._background_thread.is_alive():
            Message(self.app, _("Please wait"),
                    _("The previous calculation is still finishing in the background. Try again in a moment.")).exec()
            raise BackgroundCancelled()
        outcome = {}
        cancelled = threading.Event()
        loop = QtCore.QEventLoop()
        relay = _BackgroundRelay(self)  # owned by the dialog, never deleted from the worker thread
        relay.done.connect(loop.quit)

        def calculate():
            try:
                outcome["result"] = function(cancelled.is_set)
            except BaseException as err:
                outcome["error"] = err
            try:
                relay.done.emit()
            except RuntimeError:
                pass  # dialog closed after the calculation was cancelled

        # daemon thread: a cancelled calculation does not keep QualCoder alive on exit
        self._background_thread = threading.Thread(target=calculate, daemon=True)
        self._background_thread.start()
        self._background_thread.join(0.2)
        if self._background_thread.is_alive():
            progress = QtWidgets.QProgressDialog(message, _("Cancel"), 0, 0, self)
            progress.setWindowTitle(_("Lexicometry (text statistics)"))
            progress.setWindowModality(QtCore.Qt.WindowModality.ApplicationModal)
            progress.setMinimumDuration(0)
            for signal in (progress.canceled, progress.rejected):  # rejected: Escape key
                signal.connect(cancelled.set)
                signal.connect(loop.quit)
            progress.show()
            loop.exec()
            progress.blockSignals(True)  # closing it also emits canceled
            progress.close()
            progress.deleteLater()
        relay.deleteLater()
        if not outcome:  # cancelled, or QualCoder is closing
            cancelled.set()
        if cancelled.is_set():
            self.parent_textEdit.append(_("Calculation cancelled."))
            raise BackgroundCancelled()
        if "error" in outcome:
            raise outcome["error"]
        return outcome["result"]

    def _calculate(self, message: str, function, clear=None):
        """ Result of function(cancel_check), run in the background. None when it was
        cancelled (the previous result stays) or when it failed: the error is shown
        and clear() removes the previous result. """

        try:
            return self._run_in_background(message, function)
        except (BackgroundCancelled, AnalysisCancelled):
            return None
        except Exception as err:
            if clear is not None:
                clear()
            show_error(self.app, err)
            return None

    # --- Settings each result depends on ---

    def _selection_settings(self) -> tuple:
        return (tuple(self.file_ids), tuple(self.case_ids), tuple(self.code_ids), tuple(self._coders()))

    def _corpus_settings(self) -> tuple:
        return self._selection_settings() + (self.comboBox_language.currentText(), self._use_stemming())

    def _statistics_settings(self) -> tuple:
        return self._corpus_settings() + (self.spinBox_stats_min_freq.value(),
                                          self.comboBox_stats_variable.currentData() or None,
                                          self.doubleSpinBox_spec_p.value(),
                                          self.comboBox_spec_method.currentData())

    def _concordance_settings(self) -> tuple:
        return self._selection_settings() + (self.lineEdit_conc_query.text().strip(),
                                             self.spinBox_conc_context.value(),
                                             self.checkBox_conc_case.isChecked(),
                                             self.checkBox_conc_regex.isChecked(),
                                             self.comboBox_conc_sort.currentData())

    def _crosstab_settings(self) -> tuple:
        return self._selection_settings() + (self.comboBox_ct_row.currentData(),
                                             self.comboBox_ct_col.currentData(),
                                             self.comboBox_ct_test.currentData())

    def _similarity_settings(self) -> tuple:
        unit = self.comboBox_sim_unit.currentData()
        tree = self.checkBox_sim_tree.isChecked()
        return self._corpus_settings() + (unit, self.spinBox_reinert_size.value() if unit == "uci" else None,
                                          self.spinBox_graph_min_freq.value(),
                                          self.spinBox_sim_max_forms.value(),
                                          self.comboBox_sim_method.currentData(),
                                          tree, None if tree else self.doubleSpinBox_sim_threshold.value(),
                                          self.checkBox_sim_communities.isChecked())

    def _ca_settings(self) -> tuple:
        return self._corpus_settings() + (self.spinBox_ca_min_freq.value(),
                                          self.comboBox_ca_variable.currentData() or None)

    def _mca_settings(self) -> tuple:
        return self._selection_settings() + (tuple(self._mca_variables()), self.spinBox_mca_min_count.value())

    def _reinert_settings(self) -> tuple:
        return self._corpus_settings() + (self.spinBox_reinert_size.value(),
                                          self.spinBox_reinert_min_freq.value(),
                                          self.spinBox_reinert_max_classes.value(),
                                          self.spinBox_reinert_min_size.value())

    def _bertopic_settings(self) -> tuple:
        unit = self.comboBox_bertopic_unit.currentData()
        return self._corpus_settings() + (unit, self.spinBox_reinert_size.value() if unit == "uci" else None,
                                          self.comboBox_bertopic_model.currentText().strip(),
                                          self.spinBox_bertopic_min_size.value(),
                                          self.spinBox_bertopic_top_words.value())

    def _ensure_current(self, name: str, settings: tuple, run) -> bool:
        """ Run an analysis again when it has no result or its settings have changed
        since. Returns False when there is no result for the current settings. """

        return self._result_settings.get(name) == settings or run()

    def _ensure_statistics_current(self) -> bool:
        return self._ensure_current("statistics", self._statistics_settings(), self.run_statistics)

    def _ensure_similarity_current(self) -> bool:
        return self._ensure_current("similarity", self._similarity_settings(), self.run_similarity)

    def _ensure_ca_current(self) -> bool:
        return self._ensure_current("ca", self._ca_settings(), self.run_ca)

    def _ensure_mca_current(self) -> bool:
        return self._ensure_current("mca", self._mca_settings(), self.run_mca)

    def _ensure_reinert_current(self) -> bool:
        return self._ensure_current("reinert", self._reinert_settings(), self.run_reinert)

    def _ensure_bertopic_current(self) -> bool:
        return self._ensure_current("bertopic", self._bertopic_settings(), self.run_bertopic)

    # --- Statistics tab ---

    def run_statistics(self) -> bool:
        """ Calculate the descending statistics and, when a partition variable is
        selected, its specificities, and show them in a single report. The totals
        count each text once; the breakdown compares the texts of each category.
        Returns True on success. """

        settings = self._statistics_settings()
        variable = self.comboBox_stats_variable.currentData() or None
        segments = self.get_segments()
        variable_segments = self.get_segments((variable,)) if segments and variable else segments
        if not segments or not variable_segments:
            self._clear_statistics_result()
            return False
        options = self._lexical_options(self.spinBox_stats_min_freq.value())
        p_threshold = self.doubleSpinBox_spec_p.value()
        method = self.comboBox_spec_method.currentData()

        def calculate(cancel_check):
            stats = descendant_statistics(build_lexical_table(segments, **options))
            if not variable:
                return stats, None
            table = build_lexical_table(variable_segments, **options)
            stats["by_variable"] = descendant_statistics(table, variable=variable)["by_variable"]
            return stats, specificities(table, variable, p_threshold=p_threshold, method=method,
                                        cancel_check=cancel_check)

        result = self._calculate(_("Calculating the text statistics..."), calculate, self._clear_statistics_result)
        if result is None:
            return False
        self.descstats, self.specificites_results = result
        self.statistics_variable = variable
        self.statistics_p_threshold = p_threshold
        self.statistics_method = method
        self._result_settings["statistics"] = settings
        msg = (_("Text statistics: ") + _("Segments: ") + str(len(segments))
               + " | " + _("Occurrences: ") + str(self.descstats["total_occurrences"])
               + " | " + _("Forms: ") + str(self.descstats["distinct_forms"]))
        if variable:
            msg += "\n" + _("Specificities: ") + str(len(self.specificites_results)) + " " \
                + _("rows for variable ") + variable
        self.parent_textEdit.append(msg)
        self.textBrowser_stats.setHtml(self._statistics_report(
            max_rows=MAX_REPORT_ROWS, dark=palette_is_dark(self.textBrowser_stats.palette())))
        return True

    def _clear_statistics_result(self):
        self.descstats = None
        self.specificites_results = None
        self._result_settings.pop("statistics", None)
        self.textBrowser_stats.clear()

    def _statistics_report(self, **screen_options) -> str:
        return statistics_html(self.descstats, self.specificites_results, variable=self.statistics_variable,
                               p_threshold=self.statistics_p_threshold, method=self.statistics_method,
                               **screen_options)

    def _descstats_csv_rows(self):
        rows = [[_("Form"), _("Frequency"), _("%"), _("Type")]]
        rows += frequency_rows(self.descstats, with_type=True)
        rows.append([])
        rows.append([_("Hapax")])
        rows += hapax_rows(self.descstats)
        if self.descstats["by_variable"]:
            rows.append([])
            rows.append([_("Category"), _("Segments"), _("Occurrences"), _("Distinct forms")])
            rows += variable_rows(self.descstats)
        return rows

    def export_descstats_csv(self):
        if self._ensure_statistics_current():
            self._export_csv("Text_statistics.csv", self._descstats_csv_rows(),
                             _("Text statistics CSV exported to: "))

    def export_descstats_html(self):
        """ Export the whole report (with the specificities when a partition variable
        is selected). """

        if self._ensure_statistics_current():
            self._export_html("Text_statistics.html", self._statistics_report(),
                              _("Text statistics HTML exported to: "))

    def export_descstats_odt(self):
        """ Export the whole report (with the specificities when a partition variable
        is selected). """

        if not self._ensure_statistics_current():
            return

        def write(filepath):
            def build_and_save(cancel_check):
                report = descstats_odt(self.descstats, variable=self.statistics_variable,
                                       specificities=self.specificites_results,
                                       p_threshold=self.statistics_p_threshold, method=self.statistics_method)
                if not cancel_check():
                    report.save(filepath)

            self._run_in_background(_("Writing the report..."), build_and_save)

        self._export_file("Text_statistics.odt", write, _("ODT export"), _("Text statistics ODT exported to: "))

    def _ensure_specificities_current(self) -> bool:
        if not self.comboBox_stats_variable.currentData():
            Message(self.app, _("No variable"), _("Select a partition variable")).exec()
            return False
        return self._ensure_statistics_current()

    def export_specificites_csv(self):
        if self._ensure_specificities_current():
            self._export_csv("Specificities.csv",
                             [[_("Form"), _("Category"), _("Count"), _("Expected count"), "chi2",
                               _("Signed value"), "p"]] + specificity_rows(self.specificites_results),
                             _("Specificities CSV exported to: "))

    def export_specificites_html(self):
        if self._ensure_specificities_current():
            self._export_html("Specificities.html",
                              specificites_html(self.specificites_results, variable=self.statistics_variable,
                                                p_threshold=self.statistics_p_threshold,
                                                method=self.statistics_method),
                              _("Specificities HTML exported to: "))

    # --- Concordance tab (KWIC) ---

    def run_concordance(self) -> bool:
        """ KWIC concordance of the search string over the current corpus.
        Returns True on success. """

        settings = self._concordance_settings()
        query = self.lineEdit_conc_query.text().strip()
        if not query:
            Message(self.app, _("Empty search"), _("Enter a word or phrase to search")).exec()
            return False
        segments = self.get_segments()
        if not segments:
            self._clear_concordance_result()
            return False
        options = {"context": self.spinBox_conc_context.value(),
                   "ignore_case": not self.checkBox_conc_case.isChecked(),
                   "regex": self.checkBox_conc_regex.isChecked(),
                   "sort": self.comboBox_conc_sort.currentData()}
        hits = self._calculate(_("Searching the corpus..."),
                               lambda cancel_check: concordance(segments, query, cancel_check=cancel_check, **options),
                               self._clear_concordance_result)
        if hits is None:
            return False
        self.concordance_hits = hits
        self._result_settings["concordance"] = settings
        self._fill_table(self.tableWidget_conc, concordance_rows(hits[:MAX_CONCORDANCE_ROWS]))
        self._fit_table(self.tableWidget_conc, max_col_width=300)
        info = _("Hits: ") + str(len(hits))
        if len(hits) > MAX_CONCORDANCE_ROWS:
            info += f" ({MAX_CONCORDANCE_ROWS} " + _("shown") + ")"
        self.label_conc_info.setText(info)
        self.parent_textEdit.append(_("Concordance: ") + f"{len(hits)} " + _("hits for ") + f"'{query}'")
        return True

    def _clear_concordance_result(self):
        self.concordance_hits = None
        self._result_settings.pop("concordance", None)
        self.tableWidget_conc.setRowCount(0)
        self.label_conc_info.setText("")

    def export_concordance_csv(self):
        if self._ensure_current("concordance", self._concordance_settings(), self.run_concordance):
            self._export_csv("Concordance.csv",
                             [[_("Document"), _("Case"), _("Left context"), _("Match"), _("Right context")]]
                             + concordance_rows(self.concordance_hits),
                             _("Concordance CSV exported to: "))

    # --- Crosstabs tab (frequency tables, chi2, McNemar) ---

    def run_crosstab(self) -> bool:
        """ Crosstab of two partition variables (or frequency table of one when
        no column variable is selected), with the chi-square test of independence
        (McNemar for a paired 2x2 table). Returns True on success. """

        settings = self._crosstab_settings()
        row_variable = self.comboBox_ct_row.currentData()
        col_variable = self.comboBox_ct_col.currentData()
        if not row_variable:
            Message(self.app, _("No variable"), _("Select a row variable")).exec()
            return False
        variables = (row_variable, col_variable) if col_variable else (row_variable,)
        segments = self.get_segments(variables)
        if not segments:
            self._clear_crosstab_result()
            return False
        try:
            if col_variable:
                result = crosstab(segments, row_variable, col_variable)
                info = self._crosstab_test_info(result)
            else:
                result = {"frequencies": frequency_table(segments, row_variable)}
                info = _("Segments: ") + str(sum(row["effectif"] for row in result["frequencies"]))
        except Exception as err:
            self._clear_crosstab_result()
            show_error(self.app, err)
            return False
        self.crosstab_result = result
        self._result_settings["crosstab"] = settings
        if col_variable:
            columns = result["col_labels"] + [_("total")]
            row_names = result["row_labels"] + [_("total")]
            rows = [list(counts) + [total] for counts, total in zip(result["matrix"], result["row_totals"])]
            rows.append(list(result["col_totals"]) + [result["total"]])
        else:
            columns = [_("Count"), "%"]
            row_names = [row["modalite"] for row in result["frequencies"]]
            rows = [[row["effectif"], row["pourcentage"]] for row in result["frequencies"]]
        self.tableWidget_ct.setColumnCount(len(columns))
        self._fill_table(self.tableWidget_ct, rows)
        self.tableWidget_ct.setHorizontalHeaderLabels(columns)
        self.tableWidget_ct.setVerticalHeaderLabels(row_names)
        self.tableWidget_ct.resizeColumnsToContents()
        self.label_ct_info.setText(info)
        self.parent_textEdit.append(_("Crosstab: ") + " x ".join(variables) + " | " + info.replace("\n", " | "))
        return True

    def _crosstab_test_info(self, result: dict) -> str:
        """ Result of the chosen test. Adds the McNemar test to the crosstab when it
        was chosen and it applies. """

        def p_value(p):
            text = format_p(p)
            return "p " + (text if text.startswith("<") else "= " + text)

        chi2 = result["chi2"]
        info = (f"chi2 = {chi2['chi2']:.4f}, df = {chi2['df']}, {p_value(chi2['p'])}, n = {chi2['n']}, "
                + _("Cramer's V") + f" = {chi2['cramers_v']:.3f}")
        if self.comboBox_ct_test.currentData() != "mcnemar":
            return info
        if not is_paired_2x2(result):
            Message(self.app, _("McNemar test"),
                    _("The McNemar test compares the same question at two times, so both variables must have the same "
                      "two categories. The chi-square test is shown instead."), "warning").exec()
            return info
        result["mcnemar"] = mcnemar_test(result["matrix"])
        return info + f"\nMcNemar: chi2 = {result['mcnemar']['chi2']:.4f}, {p_value(result['mcnemar']['p'])}"

    def _clear_crosstab_result(self):
        self.crosstab_result = None
        self._result_settings.pop("crosstab", None)
        self.tableWidget_ct.setRowCount(0)
        self.tableWidget_ct.setColumnCount(0)
        self.label_ct_info.setText("")

    def export_crosstab_csv(self):
        if not self._ensure_current("crosstab", self._crosstab_settings(), self.run_crosstab):
            return
        result = self.crosstab_result
        if "frequencies" in result:
            rows = [[_("Category"), _("Count"), "%"]] + frequency_table_rows(result["frequencies"])
        else:
            rows = crosstab_rows(result)
            if "mcnemar" in result:
                rows += [["McNemar chi2", round(result["mcnemar"]["chi2"], 6)],
                         ["McNemar p", format_p(result["mcnemar"]["p"])]]
        self._export_csv("Crosstab.csv", rows, _("Crosstab CSV exported to: "))

    # --- Similarity tab ---

    def run_similarity(self) -> bool:
        """ Build the co-occurrence similarity graph and show it in the Similarity tab.
        Returns True on success. """

        settings = self._similarity_settings()
        segments = self.get_segments()
        if not segments:
            self._clear_similarity_result()
            return False
        options = self._lexical_options(self.spinBox_graph_min_freq.value())
        size = self.spinBox_reinert_size.value() if self.comboBox_sim_unit.currentData() == "uci" else None
        max_forms = self.spinBox_sim_max_forms.value()
        method = self.comboBox_sim_method.currentData()
        tree = self.checkBox_sim_tree.isChecked()
        threshold = 0 if tree else self.doubleSpinBox_sim_threshold.value()
        with_communities = self.checkBox_sim_communities.isChecked()

        def calculate(cancel_check):
            units = build_uci_segments(segments, size=size, language=options["language"]) if size else segments
            table = build_lexical_table(units, **options)
            require_active_forms(table)
            labels, cooc, doc_freq, freq = cooccurrence(table, max_forms=max_forms)
            sim = similarity_matrix(labels, cooc, doc_freq, len(units), method=method)
            graph = build_graph(labels, sim, freq, threshold=threshold, maximum_tree=tree, cancel_check=cancel_check)
            communities = detect_communities(graph, seed=42) if with_communities else []
            if cancel_check():
                raise AnalysisCancelled()
            graph.graph["positions"] = graph_positions(graph)
            return graph, communities

        result = self._calculate(_("Building the similarity graph..."), calculate, self._clear_similarity_result)
        if result is None:
            return False
        self._clear_similarity_result()
        graph, self.similarity_communities = result
        self.similarity_graph = graph
        self._result_settings["similarity"] = settings
        edges = sorted(graph.edges(data=True), key=lambda e: -e[2]["weight"])[:20]
        lines = [f"{u} - {v}: {data['weight']:.3f}" for u, v, data in edges]
        info = _("Nodes: ") + str(graph.number_of_nodes()) + " | " + _("Edges: ") + str(graph.number_of_edges())
        if self.similarity_communities:
            info += " | " + _("Communities: ") + str(len(self.similarity_communities))
            for i, community in enumerate(self.similarity_communities):
                lines.append(_("Community") + f" {i + 1}: " + ", ".join(sorted(community)))
        self.textBrowser_sim.setPlainText("\n".join(lines))
        self.label_sim_info.setText(info)
        # refill the halo combo with the graph forms, keeping the current selection if possible
        halo = self.comboBox_sim_halo.currentText()
        freqs = nx.get_node_attributes(graph, "freq")
        self.comboBox_sim_halo.blockSignals(True)
        self.comboBox_sim_halo.clear()
        self.comboBox_sim_halo.addItems([""] + sorted(graph.nodes, key=lambda n: -freqs.get(n, 0)))
        self.comboBox_sim_halo.setCurrentIndex(max(self.comboBox_sim_halo.findText(halo), 0))
        self.comboBox_sim_halo.blockSignals(False)
        self._draw_similarity()
        self.parent_textEdit.append(_("Similarity graph: ") + str(graph.number_of_nodes()) + " " + _("nodes") + ", "
                                    + str(graph.number_of_edges()) + " " + _("edges"))
        return True

    def _similarity_figure(self):
        return draw_similarity_graph(self.similarity_graph, halo=self.comboBox_sim_halo.currentText() or None)

    def _draw_similarity(self):
        """ Draw the last graph; the halo only changes the drawing. """

        if self.similarity_graph is not None:
            self._embed_figure("widget_sim_plot", self._similarity_figure(), "_sim_canvas")

    def _clear_similarity_result(self):
        self.similarity_graph = None
        self.similarity_communities = []
        self._result_settings.pop("similarity", None)
        self.textBrowser_sim.clear()
        self.label_sim_info.setText("")
        self._remove_embedded_figure("_sim_canvas")

    def popout_similarity(self):
        if self._ensure_similarity_current():
            self._popout(self._similarity_figure(), _("Similarity graph"))

    def export_similarity_png(self):
        if self._ensure_similarity_current():
            self._export_png("Similarity_graph.png", self._similarity_figure(), _("Similarity graph exported to: "))

    # --- Correspondence tab ---

    def run_ca(self) -> bool:
        """ Correspondence analysis of the lexical table (forms x variable
        modalities, or forms x segments) and display of the factor map.
        Returns True on success. """

        settings = self._ca_settings()
        variable = self.comboBox_ca_variable.currentData()
        if not variable:
            Message(self.app, _("No variable"), _("Select a partition variable")).exec()
            return False
        by_segments = variable == SEGMENTS
        segments = self.get_segments(() if by_segments else (variable,))
        if not segments:
            self._clear_ca_result()
            return False
        options = self._lexical_options(self.spinBox_ca_min_freq.value())

        def calculate(cancel_check):
            table = build_lexical_table(segments, **options)
            require_active_forms(table)
            if by_segments:
                matrix, row_labels = table.active_matrix, table.active_forms
                col_labels = [_("seg") + str(i + 1) for i in range(matrix.shape[1])]
            else:
                row_labels, col_labels, matrix = lexical_table_by_variable(table, variable)
            if len(col_labels) < 2:
                raise ValueError(_("A correspondence analysis needs at least two categories or segments to compare."))
            if cancel_check():
                raise AnalysisCancelled()
            return correspondence_analysis(matrix, row_labels=row_labels, col_labels=col_labels,
                                           n_axes=MAX_AXES if by_segments else None)

        result = self._calculate(_("Calculating the correspondence analysis..."), calculate, self._clear_ca_result)
        if result is None:
            return False
        self.ca_result = result
        self._result_settings["ca"] = settings
        self._show_eigenvalues(self.tableWidget_ca, result)
        self.label_ca_info.setText(
            _("Total inertia: ") + f"{result['inertia']:.6f} | " + _("Forms: ") + str(len(result["row_labels"]))
            + " | " + _("Columns: ") + str(len(result["col_labels"])))
        self._embed_figure("widget_ca_plot", plot_ca(result), "_ca_canvas")
        self.parent_textEdit.append(
            _("Correspondence analysis: ") + str(len(result["eigenvalues"])) + " " + _("axes"))
        return True

    def _show_eigenvalues(self, table, result: dict):
        self._fill_table(table, [
            [axis + 1, round(float(value), 6), round(float(percent), 2), round(float(cumulative), 2)]
            for axis, (value, percent, cumulative) in enumerate(
                zip(result["eigenvalues"], result["percent"], result["cumulative"]))])
        table.resizeColumnsToContents()

    def _clear_ca_result(self):
        self.ca_result = None
        self._result_settings.pop("ca", None)
        self.tableWidget_ca.setRowCount(0)
        self.label_ca_info.setText("")
        self._remove_embedded_figure("_ca_canvas")

    def popout_ca(self):
        if self._ensure_ca_current():
            self._popout(plot_ca(self.ca_result), _("Correspondence analysis"))

    def export_ca_png(self):
        if self._ensure_ca_current():
            self._export_png("correspondence_analysis_factor_map.png", plot_ca(self.ca_result),
                             _("Correspondence analysis factor map exported to: "))

    def export_ca_csv(self):
        if not self._ensure_ca_current():
            return
        result = self.ca_result
        axes = range(min(len(result["eigenvalues"]), MAX_AXES))
        rows = [[_("Form"), _("Frequency")] + [f"F{a + 1}" for a in axes]
                + [f"contrib{a + 1}" for a in axes] + [f"cos2_{a + 1}" for a in axes]]
        rows += ca_coordinate_rows(result, n_axes=len(axes))
        rows.append([])
        rows.append([_("Category"), _("Frequency")] + [f"G{a + 1}" for a in axes])
        rows += [[label, int(result["col_freq"][k])] + [round(float(result["col_coords"][k, a]), 6) for a in axes]
                 for k, label in enumerate(result["col_labels"])]
        self._export_csv("correspondence_analysis_coordinates.csv", rows,
                         _("Correspondence analysis coordinates exported to: "))

    # --- MCA tab (AFCM) ---

    def run_mca(self) -> bool:
        """ Multiple correspondence analysis (AFCM) of the checked partition
        variables: CA of the indicator matrix, with the factor map.
        Returns True on success. """

        settings = self._mca_settings()
        variables = self._mca_variables()
        if len(variables) < 2:
            Message(self.app, _("MCA"),
                    _("A single variable gives a plain correspondence analysis; "
                      "check at least two variables for a multiple correspondence analysis.")).exec()
            return False
        segments = self.get_segments(tuple(variables))
        if not segments:
            self._clear_mca_result()
            return False
        min_count = self.spinBox_mca_min_count.value()
        result = self._calculate(
            _("Computing the multiple correspondence analysis..."),
            lambda cancel_check: multiple_correspondence_analysis(segments, variables, min_count=min_count,
                                                                  cancel_check=cancel_check),
            self._clear_mca_result)
        if result is None:
            return False
        self.mca_result = result
        self._result_settings["mca"] = settings
        self._show_eigenvalues(self.tableWidget_mca, result)
        self.label_mca_info.setText(
            _("Total inertia: ") + f"{result['inertia']:.6f} | " + _("Variables: ") + str(result["n_variables"])
            + " | " + _("Modalities: ") + str(len(result["col_labels"]))
            + " | " + _("Individuals: ") + str(len(result["individual_labels"])))
        self._embed_figure("widget_mca_plot", plot_mca(result), "_mca_canvas")
        self.parent_textEdit.append(_("MCA: ") + str(len(result["eigenvalues"])) + " " + _("axes, ")
                                    + str(len(result["col_labels"])) + " " + _("modalities"))
        return True

    def _clear_mca_result(self):
        self.mca_result = None
        self._result_settings.pop("mca", None)
        self.tableWidget_mca.setRowCount(0)
        self.label_mca_info.setText("")
        self._remove_embedded_figure("_mca_canvas")

    def popout_mca(self):
        if self._ensure_mca_current():
            self._popout(plot_mca(self.mca_result), _("Multiple correspondence analysis"))

    def export_mca_png(self):
        if self._ensure_mca_current():
            self._export_png("mca_factor_map.png", plot_mca(self.mca_result), _("MCA factor map exported to: "))

    def export_mca_csv(self):
        if not self._ensure_mca_current():
            return
        axes = range(min(len(self.mca_result["eigenvalues"]), MAX_AXES))
        rows = [[_("Modality"), _("Variable"), _("Frequency")] + [f"G{a + 1}" for a in axes]
                + [f"contrib{a + 1}" for a in axes] + [f"cos2_{a + 1}" for a in axes]]
        rows += mca_modality_rows(self.mca_result, n_axes=len(axes))
        self._export_csv("mca_modality_coordinates.csv", rows, _("MCA modality coordinates exported to: "))

    # --- Reinert classification tab ---

    def run_reinert(self) -> bool:
        """ Reinert CHD on the corpus: text segmentation, forms x text segments
        matrix of the active forms, then top-down dichotomic classification
        maximizing the chi-square between classes. Returns True on success. """

        settings = self._reinert_settings()
        segments = self.get_segments()
        if not segments:
            self._clear_reinert_result()
            return False
        options = dict(self._lexical_options(self.spinBox_reinert_min_freq.value()),
                       size=self.spinBox_reinert_size.value(),
                       max_classes=self.spinBox_reinert_max_classes.value(),
                       min_class_size=self.spinBox_reinert_min_size.value())
        result = self._calculate(
            _("Computing the Reinert classification (CHD)..."),
            lambda cancel_check: reinert_from_segments(segments, cancel_check=cancel_check, **options),
            self._clear_reinert_result)
        if result is None:
            return False
        self._clear_reinert_result()
        self.reinert_result = result
        self._result_settings["reinert"] = settings
        self.treeWidget_reinert.blockSignals(True)
        for cls in result["classes"]:
            top_forms = ", ".join(p["forme"] for p in cls["profile"][:5])
            item = QtWidgets.QTreeWidgetItem([self._class_label(cls['id']), str(cls["size"]),
                                              f"{cls['chi2']:.2f}", top_forms])
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, cls["id"])
            self.treeWidget_reinert.addTopLevelItem(item)
        self.treeWidget_reinert.blockSignals(False)
        for column in range(3):
            self.treeWidget_reinert.resizeColumnToContents(column)
        self.treeWidget_reinert.setCurrentItem(self.treeWidget_reinert.topLevelItem(0))
        self._show_reinert_view()
        self.label_reinert_info.setText(
            _("Classes: ") + str(result["n_classes"])
            + " | " + _("Text segments: ") + str(len(result["uci_texts"]))
            + " | " + _("Classified: ") + f"{result['n_classified']}/{len(result['uci_texts'])} "
            + f"({result['classified_percent']:.1f}%)"
            + " | " + _("Minimum size of a class: ") + str(result["params"]["min_class_size"])
            + " | chi2 = " + f"{result['chi2']:.2f}" + " (df = " + str(result["df"])
            + ", " + _("chi2/df ratio: ") + f"{result['chi2_ratio']:.3f}" + ")")
        self.parent_textEdit.append(_("Reinert classification: ") + str(result["n_classes"]) + " " + _("classes")
                                    + ", " + f"{result['classified_percent']:.1f}% " + _("classified"))
        return True

    def _clear_reinert_result(self):
        self.reinert_result = None
        self._result_settings.pop("reinert", None)
        self.treeWidget_reinert.clear()
        self.tableWidget_reinert_profile.setRowCount(0)
        self.tableWidget_reinert_keyness.setRowCount(0)
        self.textBrowser_reinert_uci.clear()
        self.label_reinert_info.setText("")
        self._remove_embedded_figure("_reinert_dendro_canvas")
        self._remove_embedded_figure("_reinert_ca_canvas")

    def reinert_class_selected(self, item, _previous=None):
        """ Profile and representative text segments of the class. """

        if self.reinert_result is None or item is None:
            return
        class_id = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        cls = next((c for c in self.reinert_result["classes"] if c["id"] == class_id), None)
        if cls is None:
            return
        self._fill_table(self.tableWidget_reinert_profile, [
            [p["forme"], p["frequence"], round(p["chi2"], 4), round(p["valeur"], 4)] for p in cls["profile"]])
        for row, p in enumerate(cls["profile"]):
            self._color_sign(self.tableWidget_reinert_profile.item(row, 3), p["valeur"])
        self.tableWidget_reinert_profile.resizeColumnsToContents()
        self.tableWidget_reinert_profile.scrollToTop()
        self.textBrowser_reinert_uci.setPlainText(
            "\n\n".join(f"[{rep['document']}] {rep['text']}" for rep in cls["representative_ucis"]))

    def _show_reinert_view(self, _value=None):
        """ Fills the selected view: the charts the first time they are shown, the
        keyness with its current options. """

        if self.reinert_result is None:
            return
        page = self.tabWidget_reinert_views.currentWidget()
        if page is self.page_reinert_keyness:
            self._show_reinert_keyness()
        elif page is self.page_reinert_dendrogram and self._reinert_dendro_canvas is None:
            self._embed_figure("widget_reinert_dendro_plot", draw_dendrogram(self.reinert_result),
                               "_reinert_dendro_canvas")
        elif page is self.page_reinert_map and self._reinert_ca_canvas is None:
            self._embed_figure("widget_reinert_ca_plot", plot_ca(self.reinert_result["ca"]), "_reinert_ca_canvas")

    def _reinert_keyness_rows(self) -> list:
        """ Keyness (characteristic forms) of each Reinert class, as in rainette_stats:
        chi2, log-likelihood ratio, frequency or docprop measure per class. """

        return keyness_rows(reinert_keyness(
            self.reinert_result["table"], self.reinert_result,
            measure=self.comboBox_reinert_measure.currentData(),
            n_terms=self.spinBox_reinert_nterms.value(),
            show_negative=self.checkBox_reinert_negative.isChecked()))

    def _show_reinert_keyness(self):
        rows = self._reinert_keyness_rows()
        table = self.tableWidget_reinert_keyness
        self._fill_table(table, rows)
        for row, values in enumerate(rows):
            self._color_sign(table.item(row, 4), values[4])
        table.resizeColumnsToContents()

    def _popout_reinert_view(self):
        if not self._ensure_reinert_current():
            return
        if self.tabWidget_reinert_views.currentWidget() is self.page_reinert_map:
            self._popout(plot_ca(self.reinert_result["ca"]),
                         _("Reinert classification: correspondence analysis (forms x classes)"))
        else:
            self._popout(draw_dendrogram(self.reinert_result), _("Reinert classification dendrogram"))

    def export_reinert_csv(self):
        if not self._ensure_reinert_current():
            return
        result = self.reinert_result
        rows = [[_("Classes"), result["n_classes"]],
                ["chi2", round(result["chi2"], 6), "df", result["df"],
                 _("chi2/df ratio"), round(result["chi2_ratio"], 6)],
                [_("Classified text segments"), result["n_classified"],
                 _("Text segments"), len(result["uci_texts"]), "%", round(result["classified_percent"], 2)],
                [],
                [_("Class"), _("Text segments"), "chi2", _("Characteristic forms")]]
        rows += [[self._class_label(cls['id']), cls["size"], round(cls["chi2"], 6),
                  " | ".join(f"{p['forme']} ({p['valeur']:.2f})" for p in cls["profile"][:20])]
                 for cls in result["classes"]]
        rows += [[], [_("Class"), _("Form"), _("Frequency"), "chi2", _("Signed value")]]
        rows += [[self._class_label(cls['id']), p["forme"], p["frequence"], round(p["chi2"], 6), round(p["valeur"], 6)]
                 for cls in result["classes"] for p in cls["profile"]]
        rows += [[], [_("Class"), _("Document"), _("Representative text segments")]]
        rows += [[self._class_label(cls['id']), rep["document"], rep["text"]]
                 for cls in result["classes"] for rep in cls["representative_ucis"]]
        self._export_csv("Reinert_classification.csv", rows, _("Reinert classification exported to: "))

    def export_reinert_keyness_csv(self):
        if self._ensure_reinert_current():
            self._export_csv("Reinert_class_keyness.csv",
                             [[_("Class"), _("Form"), _("Frequency"), _("Value"), _("Sign"), "p"]]
                             + self._reinert_keyness_rows(),
                             _("Class keyness CSV exported to: "))

    def export_reinert_dendrogram_png(self):
        if self._ensure_reinert_current():
            self._export_png("Reinert_dendrogram.png", draw_dendrogram(self.reinert_result),
                             _("Reinert dendrogram exported to: "))

    def export_reinert_ca_png(self):
        if self._ensure_reinert_current():
            self._export_png("Reinert_factor_map.png", plot_ca(self.reinert_result["ca"]),
                             _("Reinert factor map exported to: "))

    # --- Topics tab ---

    def _topic_segments(self) -> list:
        """ Texts of the chosen unit of analysis. """

        unit = self.comboBox_bertopic_unit.currentData()
        try:
            if unit == "documents":
                segments = build_document_segments(self.app.conn, file_ids=self.file_ids or None,
                                                   case_ids=self.case_ids or None)
                if not segments:
                    Message(self.app, _("Nothing found"), _("No coded segments or documents found")).exec()
                return segments
            segments = self.get_segments()
            if unit == "uci":
                segments = build_uci_segments(segments, size=self.spinBox_reinert_size.value(),
                                              language=self.comboBox_language.currentText())
            return segments
        except Exception as err:
            show_error(self.app, err)
            return []

    def run_bertopic(self) -> bool:
        """ BERTopic-style analysis of the corpus: BERT embeddings
        (sentence-transformers), clustering, c-TF-IDF topic words.
        Returns True on success. """

        settings = self._bertopic_settings()
        model_name = self.comboBox_bertopic_model.currentText().strip() or DEFAULT_MODEL
        if not self._check_embedding_model(model_name):
            return False
        segments = self._topic_segments()
        if not segments:
            self._clear_bertopic_result()
            return False
        options = {"model_name": model_name, "min_cluster_size": self.spinBox_bertopic_min_size.value(),
                   "top_n": self.spinBox_bertopic_top_words.value(),
                   "language": self.comboBox_language.currentText(), "stem": self._use_stemming()}
        try:
            result = self._run_in_background(
                _("Loading the BERT model and computing the topics - please wait..."),
                lambda cancel_check: bertopic_analysis(segments, cancel_check=cancel_check, **options))
        except BackgroundCancelled:
            return False
        except ModelNotDownloaded:
            self._clear_bertopic_result()
            self._offer_model_manager(model_name)
            return False
        except ImportError as err:
            self._clear_bertopic_result()
            logger.error(err)
            text = str(err)  # e.g. no word segmenter for Chinese
            if "jieba" not in text:
                text = _("BERTopic needs the sentence-transformers and torch packages "
                         "(pip install sentence-transformers torch).") + "\n" + text
            Message(self.app, _("BERT embeddings unavailable"), text, "warning").exec()
            return False
        except Exception as err:
            self._clear_bertopic_result()
            show_error(self.app, err)
            return False
        self._clear_bertopic_result()
        self.bertopic_result = result
        self._bertopic_segments = [{key: segment[key] for key in ("codes", "cases", "variables")}
                                   for segment in segments]
        self._result_settings["bertopic"] = settings
        self._fill_table(self.tableWidget_bertopic, [
            [self._topic_label(topic['topic']), topic["size"],
             ", ".join(f"{word} ({score:.3f})" for word, score in topic["top_words"]),
             topic["representative_texts"][0][:200] if topic["representative_texts"] else ""]
            for topic in result["topics"]])
        self._fit_table(self.tableWidget_bertopic)
        info = (_("Documents: ") + str(result["n_docs"]) + " | " + _("Topics: ") + str(result["n_topics"])
                + " | " + _("Noise documents: ") + str(result["n_noise"]) + " | " + _("Unit: ")
                + self.comboBox_bertopic_unit.currentText() + " | " + _("Model: ") + result["model"])
        if result["n_long"]:
            info += "\n" + _("Texts of which only the beginning was read, as they are too long for the model: ") \
                + str(result["n_long"])
        if not result["topics"]:
            info += "\n" + _("No topic reaches the minimum number of documents.")
        self.label_bertopic_info.setText(info)
        self._update_bertopic_distribution()
        self._show_bertopic_view()
        self.parent_textEdit.append(
            "BERTopic: " + str(result["n_topics"]) + " " + _("topics") + " (" + model_name + ")")
        return True

    def _clear_bertopic_result(self):
        self.bertopic_result = None
        self._bertopic_segments = []
        self._result_settings.pop("bertopic", None)
        self.tableWidget_bertopic.setRowCount(0)
        self.label_bertopic_info.setText("")
        self._remove_embedded_figure("_topics_canvas")
        self._update_bertopic_distribution()

    def _update_bertopic_distribution(self):
        """ Topic distribution per modality of the selected variable, from the
        last BERTopic result (no new embeddings needed). """

        variable = self.comboBox_bertopic_variable.currentData() or None
        self.bertopic_distribution = None
        self.bertopic_distribution_variable = variable
        left_out = 0
        self.tableWidget_bertopic_dist.setRowCount(0)
        self._remove_embedded_figure("_topics_dist_canvas")
        if variable and self.bertopic_result is not None and self.bertopic_result["topics"]:
            counted = []  # a text with several codes or cases counts in each of them
            for label, segment in zip(self.bertopic_result["labels"], self._bertopic_segments):
                if variable == "code":
                    values = [{"code": code} for code in segment["codes"]]
                elif variable == "case" or variable.startswith("case:"):
                    values = segment["cases"]
                else:
                    values = [segment["variables"]]
                values = [value for value in values if value.get(variable, "") != ""]
                counted += [(label, value) for value in values]
                left_out += label != -1 and not values
            self.bertopic_distribution = topic_by_variable([label for label, _value in counted],
                                                           [value for _label, value in counted], variable)
        self._show_distribution_hint(left_out)
        if self.bertopic_distribution is None:
            return
        modalities, topic_ids, counts = self.bertopic_distribution
        table = self.tableWidget_bertopic_dist
        table.setColumnCount(1 + len(topic_ids))
        table.setHorizontalHeaderLabels([variable] + [self._topic_label(topic) for topic in topic_ids])
        self._fill_table(table, [[modality] + list(row) for modality, row in zip(modalities, counts)])
        self._fit_table(table)

    def _show_distribution_hint(self, left_out: int = 0):
        """ A line of guidance instead of an empty table and chart, or the number of
        texts left out of them. """

        variable = self.bertopic_distribution_variable
        has_values = bool(self.bertopic_distribution and self.bertopic_distribution[0])
        if self.bertopic_result is None or not variable:
            hint = _('Choose a variable in "Distribution by variable" to see how the topics spread across its values.')
        elif not self.bertopic_result["topics"]:
            hint = _("No topic reaches the minimum number of documents.")
        elif not has_values:
            hint = _("The selected variable has no values in the analysed units: ") + variable
        else:
            hint = _("Texts left out, as they have no value for this variable: ") + str(left_out) if left_out else ""
        if left_out and variable.startswith("case") and not self.case_ids:
            hint += "\n" + _("When several cases share a document, select the cases in the Corpus tab to compare them.")
        self.label_bertopic_dist_hint.setText(hint)
        self.label_bertopic_dist_hint.setVisible(bool(hint))
        self.splitter_bertopic_dist.setVisible(has_values)

    def _has_bertopic_distribution(self) -> bool:
        """ False, with a message, when there is no distribution to draw. """

        if self.bertopic_distribution and self.bertopic_distribution[0]:
            return True
        Message(self.app, _("Topics"), self.label_bertopic_dist_hint.text()).exec()
        return False

    def _topic_distribution_figure(self):
        modalities, topic_ids, counts = self.bertopic_distribution
        return plot_topic_distribution(modalities, topic_ids, counts, variable=self.bertopic_distribution_variable)

    def _show_bertopic_view(self, _index=None):
        """ Draws the chart of the selected view the first time it is shown. """

        if self.bertopic_result is None:
            return
        page = self.tabWidget_bertopic_views.currentWidget()
        if page is self.page_bertopic_sizes and self._topics_canvas is None:
            self._embed_figure("widget_topics_plot", plot_topic_sizes(self.bertopic_result), "_topics_canvas")
        elif page is self.page_bertopic_distribution and self._topics_dist_canvas is None \
                and self.bertopic_distribution and self.bertopic_distribution[0]:
            self._embed_figure("widget_topics_dist_plot", self._topic_distribution_figure(), "_topics_dist_canvas")

    def _bertopic_variable_changed(self):
        """ New distribution from the last result (no new embeddings needed). """

        self._update_bertopic_distribution()
        self._show_bertopic_view()

    def _popout_bertopic_view(self):
        if not self._ensure_bertopic_current():
            return
        if self.tabWidget_bertopic_views.currentWidget() is not self.page_bertopic_distribution:
            self._popout(plot_topic_sizes(self.bertopic_result), _("Topics") + ": " + _("topic sizes"))
        elif self._has_bertopic_distribution():
            self._popout(self._topic_distribution_figure(), _("Topics") + ": " + _("topic distribution"))

    def export_topics_chart_png(self):
        if self._ensure_bertopic_current():
            self._export_png("Topic_sizes.png", plot_topic_sizes(self.bertopic_result),
                             _("Topic sizes chart exported to: "))

    def export_topics_distribution_png(self):
        if self._ensure_bertopic_current() and self._has_bertopic_distribution():
            self._export_png("Topic_distribution.png", self._topic_distribution_figure(),
                             _("Topic distribution chart exported to: "))

    def export_bertopic_csv(self):
        if not self._ensure_bertopic_current():
            return
        result = self.bertopic_result
        rows = [[_("Model"), result["model"]],
                [_("Unit of analysis"), self.comboBox_bertopic_unit.currentText()],
                [_("Documents"), result["n_docs"], _("Topics"), result["n_topics"],
                 _("Noise documents"), result["n_noise"]],
                [],
                [_("Topic"), _("Size"), _("Top words"), _("Representative segment")]]
        rows += [[self._topic_label(topic['topic']), topic["size"],
                  " | ".join(f"{word} ({score:.4f})" for word, score in topic["top_words"]),
                  topic["representative_texts"][0] if topic["representative_texts"] else ""]
                 for topic in result["topics"]]
        if self.bertopic_distribution is not None:
            modalities, topic_ids, counts = self.bertopic_distribution
            rows += [[], [_("Distribution by variable") + ": " + self.bertopic_distribution_variable]
                     + [self._topic_label(topic) for topic in topic_ids]]
            rows += [[modality] + [int(count) for count in row] for modality, row in zip(modalities, counts)]
            rows += [[line] for line in self.label_bertopic_dist_hint.text().splitlines()]
        self._export_csv("BERTopic_topics.csv", rows, _("BERTopic topics exported to: "))

    # --- Embedding models ---

    def _show_model_download_status(self):
        """Icon and tooltip on each listed model telling whether it is on this computer. """

        for index in range(self.comboBox_bertopic_model.count()):
            name = self.comboBox_bertopic_model.itemText(index)
            downloaded = local_model_path(name) is not None
            self.comboBox_bertopic_model.setItemIcon(
                index, qta.icon("mdi6.check-circle-outline" if downloaded else "mdi6.cloud-download-outline"))
            self.comboBox_bertopic_model.setItemData(
                index, _("Downloaded") if downloaded else _("Not downloaded"), QtCore.Qt.ItemDataRole.ToolTipRole)

    def _open_model_manager(self):
        model_name = self.comboBox_bertopic_model.currentText().strip() or DEFAULT_MODEL
        DialogEmbeddingModels(self.app, model_name, self).exec()
        self._show_model_download_status()

    def _check_embedding_model(self, model_name: str) -> bool:
        """True when Topics can run: sentence-transformers is installed and the model is
        downloaded. Otherwise explains why, and offers the model manager. """

        if importlib.util.find_spec("sentence_transformers") is None:
            Message(self.app, _("BERT embeddings unavailable"),
                    _("BERTopic needs the sentence-transformers and torch packages "
                      "(pip install sentence-transformers torch)."), "warning").exec()
            return False
        if local_model_path(model_name) is None:
            return self._offer_model_manager(model_name)
        return True

    def _offer_model_manager(self, model_name: str) -> bool:
        """Says the model is missing and offers the model manager.
        Returns True if the model was downloaded from there. """

        answer = QtWidgets.QMessageBox.question(
            self, _("Model not downloaded"),
            _("The embedding model {name} is not on this computer. Topics does not download models on its own.\n"
              "Open the model manager to download it?").format(name=model_name))
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return False
        DialogEmbeddingModels(self.app, model_name, self).exec()
        self._show_model_download_status()
        return local_model_path(model_name) is not None


class DialogFigure(QtWidgets.QDialog):
    """ Non-blocking dialog showing a matplotlib Figure (canvas + Save PNG button). """

    def __init__(self, app, figure, title=""):
        QtWidgets.QDialog.__init__(self)
        self.app = app
        self.figure = figure
        self.setWindowTitle(title)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QtWidgets.QVBoxLayout(self)
        figure.set_layout_engine("tight")
        self.canvas = FigureCanvas(figure)
        layout.addWidget(self.canvas)
        buttons = QtWidgets.QHBoxLayout()
        self.pushButton_save = QtWidgets.QPushButton("")
        self.pushButton_save.setIcon(qta.icon("mdi6.image-outline"))
        self.pushButton_save.setToolTip(_("Save PNG"))
        self.pushButton_save.setAccessibleName(_("Save PNG"))
        # same square icon-button size as the .ui dialogs (32x32)
        self.pushButton_save.setMinimumSize(32, 32)
        self.pushButton_save.setMaximumSize(32, 32)
        self.pushButton_save.clicked.connect(self.save_png)
        buttons.addWidget(self.pushButton_save)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.resize(900, 700)

    def save_png(self):
        filepath = select_file_to_save(self.app, "Figure.png", _("Save figure"), "PNG (*.png)", self)
        if not filepath:
            return
        try:
            self.figure.savefig(filepath, dpi=150)
        except Exception as err:
            show_error(self.app, err)
            return
        Message(self.app, _("Figure saved"), _("Figure saved to: ") + filepath).exec()
