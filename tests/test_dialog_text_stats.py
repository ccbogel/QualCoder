"""Tests of the Text statistics window: the texts each analysis uses, results after a change of settings
or of the project, background calculations and missing embedding models."""

import builtins
import csv
import os
import tempfile
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

builtins._ = getattr(builtins, '_', lambda value: value)

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from qualcoder import dialog_text_stats
from qualcoder.app import ProjectEventBus

try:
    from test_irastats_corpus import make_conn  # unittest discover, pytest
except ImportError:
    from tests.test_irastats_corpus import make_conn  # python -m unittest tests.<module>

FAMILY = "La madre cuida al hijo en la casa. La madre y el hijo comen en la casa. " * 6
JOURNEY = "El tren cruza la frontera de noche. El camino de la frontera es largo y el tren espera. " * 6


class TestDialogTextStats(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.conn = make_conn()
        self.addCleanup(self.conn.close)
        # one document with a part for each case, and another one
        self.conn.executescript(f"""
            DELETE FROM source; DELETE FROM code_text; DELETE FROM case_text; DELETE FROM attribute;
            INSERT INTO source VALUES (1, 'Entrevista 1', '{FAMILY}{JOURNEY}', NULL),
                                      (2, 'Entrevista 2', '{JOURNEY}', NULL);
            INSERT INTO case_text VALUES (1, 1, 1, 0, {len(FAMILY)}),
                                         (2, 2, 1, {len(FAMILY)}, {len(FAMILY + JOURNEY)});
            INSERT INTO code_text VALUES (1, 1, 1, 'La madre cuida al hijo', 0, 22, 'bob'),
                                         (2, 2, 1, 'cuida al hijo en la casa', 9, 33, 'bob');
            INSERT INTO attribute VALUES (1, 'sexe', 'case', 'F', 1), (2, 'sexe', 'case', 'M', 2),
                                         (3, 'lang', 'file', 'es', 1), (4, 'lang', 'file', 'fr', 2);""")
        self.app = SimpleNamespace(
            conn=self.conn, project_events=ProjectEventBus(), get_coder_names_in_project=lambda **_options: ["bob"],
            settings={"fontsize": 10, "font": "Noto Sans", "docfontsize": 10, "language": "es"})
        self.messages = []
        self.replace(dialog_text_stats.Message, "exec", lambda message: self.messages.append(message.windowTitle()))
        self.replace(dialog_text_stats, "ExportDirectoryPathDialog",
                     lambda _app, name: SimpleNamespace(filepath=os.path.join(self.folder, name)))
        self.dialog = dialog_text_stats.DialogTextStats(self.app, QtWidgets.QTextEdit())
        self.addCleanup(self.dialog.deleteLater)

    def replace(self, target, name, stand_in):
        patcher = patch.object(target, name, stand_in)
        patcher.start()
        self.addCleanup(patcher.stop)

    def choose(self, combo, value):
        self.assertGreaterEqual(combo.findData(value), 0, value)
        combo.setCurrentIndex(combo.findData(value))

    def exported(self, name):
        with open(os.path.join(self.folder, name), encoding="utf-8-sig", newline="") as file_:
            return list(csv.reader(file_))

    def cancel_next_calculation(self):
        """The next calculation ends as with its Cancel button."""

        def cancelled(_message, _function):
            del self.dialog._run_in_background
            raise dialog_text_stats.BackgroundCancelled()

        self.dialog._run_in_background = cancelled

    def change_project(self, sql, tables):
        """Change the project from another dialog."""

        self.conn.executescript(sql)
        self.app.project_events.emit_table_changes(tables, None)
        QTest.qWait(1)

    # --- Texts of each analysis ---

    def test_selected_case_brings_only_its_text(self):
        # regression: the whole document came in, with what the other case said
        self.dialog.case_ids = [1]
        self.assertTrue(self.dialog.run_statistics())
        forms = dict(self.dialog.descstats["frequencies"])
        self.assertEqual(forms["madre"], 12)
        self.assertNotIn("frontera", forms)

    def test_case_attribute_without_selecting_cases(self):
        self.choose(self.dialog.comboBox_stats_variable, "case:sexe")
        self.assertTrue(self.dialog.run_statistics())
        breakdown = self.dialog.descstats["by_variable"]
        self.assertEqual({name: row["occurrences"] for name, row in breakdown.items()},
                         {"F": len(FAMILY.split()), "M": len(JOURNEY.split())})
        signs = {(row["forme"], row["modalite"]): row["signe"] for row in self.dialog.specificites_results}
        self.assertEqual((signs["madre", "F"], signs["madre", "M"]), (1, -1))

    def test_overlapping_codes_are_compared_with_their_own_text(self):
        # regression: both codes became the single category "alpha + beta"
        self.dialog.code_ids = [1, 2]
        self.choose(self.dialog.comboBox_stats_variable, "code")
        self.assertTrue(self.dialog.run_statistics())
        self.assertEqual(self.dialog.descstats["total_occurrences"], 8)  # each word once
        self.assertEqual({name: row["occurrences"] for name, row in self.dialog.descstats["by_variable"].items()},
                         {"alpha": 5, "beta": 6})

    # --- Exports after a change ---

    def test_export_follows_the_settings_on_the_screen(self):
        self.dialog.run_statistics()
        self.dialog.export_descstats_csv()
        self.assertIn("frontera", [row[0] for row in self.exported("Text_statistics.csv") if row])
        self.dialog.case_ids = [1]
        self.dialog.export_descstats_csv()
        self.assertNotIn("frontera", [row[0] for row in self.exported("Text_statistics.csv") if row])

    def test_nothing_is_exported_when_the_recalculation_is_cancelled(self):
        # regression: the old result was saved without a warning
        self.assertTrue(self.dialog.run_reinert())
        previous = self.dialog.reinert_result
        self.dialog.spinBox_reinert_max_classes.setValue(3)
        self.cancel_next_calculation()
        self.dialog.export_reinert_csv()
        self.assertEqual(os.listdir(self.folder), [])
        self.assertIs(self.dialog.reinert_result, previous)  # still on the screen

    def test_new_classification_updates_every_view(self):
        self.dialog.run_reinert()
        for page in (self.dialog.page_reinert_dendrogram, self.dialog.page_reinert_map,
                     self.dialog.page_reinert_keyness):
            self.dialog.tabWidget_reinert_views.setCurrentWidget(page)
        self.dialog.spinBox_reinert_min_size.setValue(1000)  # a single class
        self.dialog.run_reinert()
        self.assertEqual(self.dialog.treeWidget_reinert.topLevelItemCount(), 1)
        self.assertIsNone(self.dialog._reinert_dendro_canvas)
        self.assertIsNone(self.dialog._reinert_ca_canvas)
        table = self.dialog.tableWidget_reinert_keyness
        self.assertLessEqual({table.item(row, 0).text() for row in range(table.rowCount())}, {"Class 1"})

    # --- Changes made in other dialogs ---

    def test_deleted_code_leaves_the_selection(self):
        self.dialog.code_ids = [1]
        self.change_project("DELETE FROM code_text WHERE cid = 1; DELETE FROM code_name WHERE cid = 1;",
                            ["code_name", "code_text"])
        self.assertEqual(self.dialog.code_ids, [])
        self.assertTrue(self.dialog.run_statistics())
        self.assertEqual(self.messages, [])

    def test_new_attribute_can_be_chosen(self):
        self.choose(self.dialog.comboBox_ca_variable, "file:lang")
        self.change_project("INSERT INTO attribute_type VALUES ('place', 'file');", ["attribute_type"])
        for name in dialog_text_stats.VARIABLE_COMBOS:
            self.assertGreaterEqual(getattr(self.dialog, name).findData("file:place"), 0, name)
        self.assertEqual(self.dialog.comboBox_ca_variable.currentData(), "file:lang")

    def test_unchecked_variables_stay_unchecked(self):
        variables = self.dialog.listWidget_mca_vars
        self.assertEqual(self.dialog._mca_variables(), ["case:empty", "case:sexe", "file:lang"])
        for row in range(variables.count()):
            variables.item(row).setCheckState(QtCore.Qt.CheckState.Unchecked)
        self.change_project("INSERT INTO attribute_type VALUES ('place', 'file');", ["attribute_type"])
        self.assertEqual(self.dialog._mca_variables(), [])

    # --- Tests and searches ---

    def test_mcnemar_needs_the_same_two_categories(self):
        self.choose(self.dialog.comboBox_ct_row, "case:sexe")
        self.choose(self.dialog.comboBox_ct_col, "case")
        self.choose(self.dialog.comboBox_ct_test, "mcnemar")
        self.assertTrue(self.dialog.run_crosstab())
        self.assertEqual(self.messages, ["McNemar test"])
        self.assertNotIn("mcnemar", self.dialog.crosstab_result)

    def test_enter_searches_in_the_concordance(self):
        self.dialog.tabWidget.setCurrentWidget(self.dialog.tab_concordance)
        self.dialog.show()
        self.dialog.lineEdit_conc_query.setText("madre")
        QTest.keyClick(self.dialog.lineEdit_conc_query, QtCore.Qt.Key.Key_Return)
        self.assertEqual(self.dialog.tableWidget_conc.rowCount(), 12)
        self.assertIsNone(self.dialog.descstats)

    def test_no_word_reaches_the_minimum_frequency(self):
        # regression: "G has no nodes." and "There is no text to analyse."
        errors = []
        self.replace(dialog_text_stats, "show_error", lambda _app, err: errors.append(str(err)))
        self.dialog.spinBox_graph_min_freq.setValue(5000)
        self.dialog.spinBox_ca_min_freq.setValue(5000)
        self.choose(self.dialog.comboBox_ca_variable, "document")
        self.assertFalse(self.dialog.run_similarity())
        self.assertFalse(self.dialog.run_ca())
        self.assertEqual(errors, ["No active form reaches the minimum frequency. Lower it and try again."] * 2)

    # --- Charts and files ---

    def test_chart_that_cannot_be_saved(self):
        self.dialog.run_similarity()
        self.dialog.popout_similarity()
        window = self.dialog._popout_dialogs[0]
        self.addCleanup(window.close)
        self.replace(dialog_text_stats, "select_file_to_save",
                     lambda *_args: os.path.join(self.folder, "missing", "x.png"))
        window.save_png()
        self.assertEqual(self.messages, ["Error"])

    def test_error_without_a_text(self):
        texts = []
        self.replace(dialog_text_stats.Message, "exec", lambda message: texts.append(message.text()))

        def out_of_memory(_cancel_check):
            raise MemoryError()

        with self.assertLogs("qualcoder.dialog_text_stats", level="ERROR") as logs:
            self.assertIsNone(self.dialog._calculate("Working", out_of_memory))
        self.assertEqual(texts, ["MemoryError"])
        self.assertIn("out_of_memory", logs.output[0])  # where it failed

    # --- Background calculations ---

    def test_background_calculation(self):
        self.assertEqual(self.dialog._run_in_background("Working", lambda _cancel_check: 42), 42)
        self.assertEqual(self.dialog._run_in_background("Working", lambda _cancel_check: time.sleep(0.4) or 43), 43)
        with self.assertRaises(ZeroDivisionError):
            self.dialog._run_in_background("Working", lambda _cancel_check: 1 / 0)

    def test_closing_qualcoder_during_a_calculation(self):
        stopped = []

        def long_calculation(cancel_check):
            while not cancel_check():
                time.sleep(0.01)
            stopped.append(True)

        self.replace(QtCore.QEventLoop, "exec", lambda _loop: 0)  # every event loop ends with the program
        with self.assertRaises(dialog_text_stats.BackgroundCancelled):
            self.dialog._run_in_background("Working", long_calculation)
        self.dialog._background_thread.join(5)
        self.assertEqual(stopped, [True])

    def test_cancel_button_stops_the_calculation(self):
        stopped = []

        def long_calculation(cancel_check):
            while not cancel_check():
                time.sleep(0.01)
            stopped.append(True)

        def press_cancel():
            progress = self.dialog.findChild(QtWidgets.QProgressDialog)
            QTest.mouseClick(progress.findChild(QtWidgets.QPushButton), QtCore.Qt.MouseButton.LeftButton)

        QtCore.QTimer.singleShot(400, press_cancel)
        with self.assertRaises(dialog_text_stats.BackgroundCancelled):
            self.dialog._run_in_background("Working", long_calculation)
        self.dialog._background_thread.join(5)
        self.assertEqual(stopped, [True])
        self.assertTrue(self.dialog._background_thread.daemon)  # it never keeps QualCoder open

    # --- Topics ---

    def test_topics_never_download_a_model(self):
        questions = []
        self.replace(dialog_text_stats.importlib.util, "find_spec", lambda _name: True)
        self.replace(dialog_text_stats, "local_model_path", lambda _name: None)
        self.replace(dialog_text_stats, "bertopic_analysis", lambda *_args, **_options: self.fail("no model"))
        self.replace(QtWidgets.QMessageBox, "question",
                     lambda _parent, title, _text: questions.append(title) or QtWidgets.QMessageBox.StandardButton.No)
        self.assertFalse(self.dialog.run_bertopic())
        self.assertEqual(questions, ["Model not downloaded"])

    def run_topics(self, labels):
        """Topics of the texts on the screen, with the given topic of each one."""

        self.replace(self.dialog, "_check_embedding_model", lambda _name: True)
        self.replace(dialog_text_stats, "bertopic_analysis", lambda segments, **_options: {
            "model": "model", "n_docs": len(segments), "n_topics": 1, "n_noise": 0, "n_long": 0,
            "labels": labels[:len(segments)],
            "topics": [{"topic": 0, "size": len(segments), "top_words": [], "representative_texts": []}]})
        self.choose(self.dialog.comboBox_bertopic_unit, "segments")
        self.assertTrue(self.dialog.run_bertopic())

    def topics_by(self, variable):
        self.choose(self.dialog.comboBox_bertopic_variable, variable)
        modalities, _topics, counts = self.dialog.bertopic_distribution
        return dict(zip(modalities, counts.sum(axis=1).tolist())), self.dialog.label_bertopic_dist_hint.text()

    def test_topics_of_the_cases_that_share_a_document(self):
        # regression: a document with several cases was left out without a word
        self.conn.execute("UPDATE case_text SET pos0 = 0, pos1 = ?", [len(FAMILY + JOURNEY)])
        self.run_topics([0, 0])
        self.assertEqual(self.topics_by("document"), ({"Entrevista 1": 1, "Entrevista 2": 1}, ""))
        counts, hint = self.topics_by("case:sexe")
        self.assertEqual(counts, {"F": 1, "M": 1})
        self.assertIn("no value for this variable: 1\n", hint)  # Entrevista 2 has no case
        self.dialog.export_bertopic_csv()
        self.assertEqual(self.exported("BERTopic_topics.csv")[-4:-2], [["F", "1"], ["M", "1"]])

    def test_topics_without_a_distribution(self):
        self.run_topics([-1, -1])
        self.choose(self.dialog.comboBox_bertopic_variable, "code")
        self.assertIn("no values in the analysed units: code", self.dialog.label_bertopic_dist_hint.text())
        self.dialog.export_topics_distribution_png()
        self.assertEqual((self.messages, os.listdir(self.folder)), (["Topics"], []))
