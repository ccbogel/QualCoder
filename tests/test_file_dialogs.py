"""Tests for the shared open, select folder and save file dialogs in helpers."""

import builtins
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

builtins._ = getattr(builtins, '_', lambda value: value)

from PyQt6 import QtWidgets

from qualcoder import helpers

YES = QtWidgets.QMessageBox.StandardButton.Yes
NO = QtWidgets.QMessageBox.StandardButton.No


class TestFileDialogs(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve().as_posix()
        self.other_directory = f"{self.directory}/other"
        Path(self.other_directory).mkdir()
        self.app = SimpleNamespace(settings={'fontsize': 10}, last_export_directory=self.directory,
                                   last_import_directory=self.directory)

    def save(self, answers, suggested="Report.xlsx", file_filter="", replace=YES):
        """ Run select_file_to_save. answers are the (file path, selected filter) the user gives in turn. """

        with patch.object(QtWidgets.QFileDialog, "getSaveFileName", side_effect=answers) as dialog, \
                patch.object(helpers.Message, "exec", return_value=replace) as question:
            filepath = helpers.select_file_to_save(self.app, suggested, file_filter=file_filter)
        return filepath, dialog, question

    def test_save_prefills_the_suggested_name_in_the_last_export_folder(self):
        filepath, dialog, question = self.save([(f"{self.other_directory}/Mine.xlsx", "")])
        self.assertEqual(f"{self.other_directory}/Mine.xlsx", filepath)
        self.assertEqual(Path(self.directory) / "Report.xlsx", Path(dialog.call_args.args[2]))
        self.assertEqual("XLSX (*.xlsx)", dialog.call_args.args[3])
        self.assertEqual(self.other_directory, self.app.last_export_directory)
        question.assert_not_called()

    def test_save_adds_the_missing_extension_once(self):
        self.assertEqual(f"{self.directory}/Mine.xlsx", self.save([(f"{self.directory}/Mine", "")])[0])
        self.assertEqual(f"{self.directory}/Mine.XLSX", self.save([(f"{self.directory}/Mine.XLSX", "")])[0])

    def test_save_uses_the_selected_filter_extension(self):
        file_filter = "HTML (*.html);;Text only (*.txt)"
        filepath = self.save([(f"{self.directory}/chat", "Text only (*.txt)")], "chat.html", file_filter)[0]
        self.assertEqual(f"{self.directory}/chat.txt", filepath)
        filepath = self.save([(f"{self.directory}/chat.html", "Text only (*.txt)")], "chat.html", file_filter)[0]
        self.assertEqual(f"{self.directory}/chat.html", filepath)

    def test_save_cancel_returns_empty_and_keeps_the_last_folder(self):
        self.assertEqual("", self.save([("", "")])[0])
        self.assertEqual(self.directory, self.app.last_export_directory)
        with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=("", "")):
            self.assertIsNone(helpers.ExportDirectoryPathDialog(self.app, "Report.xlsx").filepath)

    def test_existing_file_declined_reopens_the_dialog_to_edit_the_name(self):
        Path(self.directory, "Mine.xlsx").write_text("old")
        answers = [(f"{self.directory}/Mine", ""), (f"{self.directory}/Mine_2.xlsx", "")]
        filepath, dialog, question = self.save(answers, replace=NO)
        self.assertEqual(f"{self.directory}/Mine_2.xlsx", filepath)
        self.assertEqual(2, dialog.call_count)
        self.assertEqual(Path(self.directory) / "Mine.xlsx", Path(dialog.call_args.args[2]))
        question.assert_called_once()

    def test_existing_file_accepted_is_returned(self):
        Path(self.directory, "Mine.xlsx").write_text("old")
        filepath, dialog, question = self.save([(f"{self.directory}/Mine", "")], replace=YES)
        self.assertEqual(f"{self.directory}/Mine.xlsx", filepath)
        question.assert_called_once()

    def test_existing_file_confirmed_by_the_system_dialog_is_not_asked_twice(self):
        Path(self.directory, "Mine.xlsx").write_text("old")
        filepath, dialog, question = self.save([(f"{self.directory}/Mine.xlsx", "")], replace=NO)
        self.assertEqual(f"{self.directory}/Mine.xlsx", filepath)
        question.assert_not_called()

    def test_save_cleans_invalid_characters_and_missing_start_folder(self):
        self.app.last_export_directory = f"{self.directory}/missing"
        filepath, dialog, question = self.save([("", "")], 'Journal: 1/2 "a"?.odt')
        start_path = Path(dialog.call_args.args[2])
        self.assertEqual("Journal_ 1_2 _a__.odt", start_path.name)
        self.assertTrue(start_path.parent.is_dir())

    def test_save_suggestion_starts_with_the_project_name(self):
        self.app.project_name = "Study.qda"
        dialog = self.save([("", "")])[1]
        self.assertEqual("Study_Report.xlsx", Path(dialog.call_args.args[2]).name)
        dialog = self.save([("", "")], "study_relations.xlsx")[1]
        self.assertEqual("study_relations.xlsx", Path(dialog.call_args.args[2]).name)
        with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=("", "")) as dialog:
            helpers.select_file_to_save(self.app, "Report.xlsx", add_project_name=False)
        self.assertEqual("Report.xlsx", Path(dialog.call_args.args[2]).name)

    def test_project_name_in_suggestions_is_cut_to_four_words(self):
        for project_name, expected in (("Study.qda", "Study"), ("", ""),
                                       ("My long project name about teaching.qda", "My long project name"),
                                       ("Estudio_migracion-Sinaloa 2026_version_final.qda", "Estudio_migracion-Sinaloa 2026"),
                                       ("Uno dos tres cuatro.qda", "Uno dos tres cuatro")):
            self.app.project_name = project_name
            self.assertEqual(expected, helpers.project_name_for_filenames(self.app))
        self.app.project_name = "My long project name about teaching.qda"
        dialog = self.save([("", "")])[1]
        self.assertEqual("My long project name_Report.xlsx", Path(dialog.call_args.args[2]).name)

    def test_open_starts_in_and_remembers_the_last_import_folder(self):
        selected = f"{self.other_directory}/data.csv"
        with patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(selected, "")) as dialog:
            self.assertEqual(selected, helpers.select_file_to_open(self.app, "Title", "(*.csv)"))
        self.assertEqual(self.directory, dialog.call_args.args[2])
        self.assertEqual(self.other_directory, self.app.last_import_directory)
        self.assertEqual(self.directory, self.app.last_export_directory)
        with patch.object(QtWidgets.QFileDialog, "getOpenFileNames", return_value=([], "")):
            self.assertEqual([], helpers.select_files_to_open(self.app, "Title"))
        self.assertEqual(self.other_directory, self.app.last_import_directory)

    def test_open_with_a_given_directory_does_not_change_the_remembered_folder(self):
        selected = f"{self.other_directory}/data.csv"
        with patch.object(QtWidgets.QFileDialog, "getOpenFileNames", return_value=([selected], "")) as dialog:
            files = helpers.select_files_to_open(self.app, "Title", directory=self.other_directory)
        self.assertEqual([selected], files)
        self.assertEqual(self.other_directory, dialog.call_args.args[2])
        self.assertEqual(self.directory, self.app.last_import_directory)

    def test_select_folder_remembers_export_and_import_folders_separately(self):
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory", return_value=self.other_directory):
            self.assertEqual(self.other_directory, helpers.select_folder(self.app, "Title"))
            self.assertEqual(self.other_directory, self.app.last_export_directory)
            self.assertEqual(self.directory, self.app.last_import_directory)
            helpers.select_folder(self.app, "Title", for_import=True)
            self.assertEqual(self.other_directory, self.app.last_import_directory)
        self.app.last_export_directory = self.directory
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory", return_value=self.other_directory):
            helpers.select_folder(self.app, "Title", directory="")
        self.assertEqual(self.directory, self.app.last_export_directory)

    def test_confirm_replace_only_asks_for_existing_files(self):
        existing = Path(self.directory, "a.txt")
        existing.write_text("old")
        with patch.object(helpers.Message, "exec", return_value=NO) as question:
            self.assertTrue(helpers.confirm_replace_existing_files(self.app, [f"{self.directory}/new.txt"]))
            question.assert_not_called()
            self.assertFalse(helpers.confirm_replace_existing_files(self.app, [existing, f"{self.directory}/b"]))
            question.assert_called_once()
