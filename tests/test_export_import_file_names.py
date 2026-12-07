"""Tests for file names and messages of Manage Files exports, A/V segment export and survey import."""

import builtins
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

builtins._ = getattr(builtins, '_', lambda value: value)

from PyQt6 import QtWidgets

from qualcoder import code_av, helpers, import_survey, manage_files
from qualcoder.code_av import SegmentGraphicsItem
from qualcoder.codebook import Codebook
from qualcoder.import_survey import DialogImportSurvey
from qualcoder.manage_files import DialogManageFiles

NO = QtWidgets.QMessageBox.StandardButton.No


class TestExportImportFileNames(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base / "project.qda"
        for folder in ("documents", "images", "audio"):
            (self.project / folder).mkdir(parents=True)
        self.export_folder = self.base / "exports"
        self.export_folder.mkdir()
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.execute("create table source (id integer primary key, name text, mediapath text)")
        self.app = SimpleNamespace(settings={'fontsize': 10, 'directory': str(self.base)}, conn=self.conn,
                                   project_path=str(self.project), project_name="project.qda",
                                   last_export_directory=str(self.base), last_import_directory=str(self.base),
                                   delete_backup=True)

    def manage_files_dialog(self, source):
        dialog = SimpleNamespace(app=self.app, av_dialog_open=None, source=source, parent_text_edit=MagicMock(),
                                 visible_selected_rows=lambda: list(range(len(source))),
                                 update_files_in_dialogs=MagicMock(), load_file_data=MagicMock(),
                                 _emit_project_table_changes=MagicMock())
        dialog._export_target_filenames = lambda row: DialogManageFiles._export_target_filenames(dialog, row)
        return dialog

    def test_export_reports_a_missing_file_and_counts_it(self):
        (self.project / "images" / "pic.png").write_text("png")
        dialog = self.manage_files_dialog([
            {'name': 'pic.png', 'mediapath': '/images/pic.png', 'fulltext': ''},
            {'name': 'gone.mp3', 'mediapath': '/audio/gone.mp3', 'fulltext': ''}])
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory", return_value=self.export_folder.as_posix()), \
                patch.object(manage_files, "Message") as message:
            DialogManageFiles.export(dialog)
        self.assertEqual(["pic.png"], [path.name for path in self.export_folder.iterdir()])
        messages = [call.args[2] for call in message.call_args_list]
        self.assertTrue(any("gone.mp3" in text for text in messages))
        self.assertIn("Files not exported: 1", messages[-1])

    def test_export_asks_before_replacing_and_offers_another_folder(self):
        other_folder = self.base / "other"
        other_folder.mkdir()
        (self.export_folder / "note.txt").write_text("keep")
        dialog = self.manage_files_dialog([{'name': 'note', 'mediapath': None, 'fulltext': 'internal'}])
        folders = [self.export_folder.as_posix(), other_folder.as_posix()]
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory", side_effect=folders), \
                patch.object(manage_files, "Message"), \
                patch.object(helpers.Message, "exec", return_value=NO) as question:
            DialogManageFiles.export(dialog)
        question.assert_called_once()
        self.assertEqual("keep", (self.export_folder / "note.txt").read_text())
        self.assertTrue((other_folder / "note.txt").exists())

    def test_export_as_linked_file_updates_the_link_of_a_text_file_without_mediapath(self):
        (self.project / "documents" / "notes.txt").write_text("text")
        self.conn.execute("insert into source (id, name, mediapath) values (1, 'notes.txt', null)")
        dialog = self.manage_files_dialog([])
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory", return_value=self.export_folder.as_posix()), \
                patch.object(manage_files, "Message") as message:
            DialogManageFiles.export_file_as_linked_file(dialog, 1, None)
        message.assert_not_called()
        destination = f"{self.export_folder.as_posix()}/notes.txt"
        self.assertEqual("text", Path(destination).read_text())
        self.assertFalse((self.project / "documents" / "notes.txt").exists())
        self.assertEqual("docs:" + destination, self.conn.execute("select mediapath from source").fetchone()[0])

    def test_av_segment_suggested_name_keeps_long_extensions(self):
        names = {}
        for name, mediapath in (("clip.webm", "/video/clip.webm"), ("song.flac", "audio:/music/song.flac"),
                                ("talk.mp3", "/audio/talk.mp3")):
            segment_item = SimpleNamespace(app=self.app, segment={'pos0': 1000, 'pos1': 62000},
                                           code_av_dialog=SimpleNamespace(file_={'name': name, 'mediapath': mediapath}))
            with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=("", "")) as dialog, \
                    patch.object(code_av, "Message"):
                SegmentGraphicsItem.export_segment(segment_item)
            names[name] = Path(dialog.call_args.args[2]).name
        self.assertRegex(names["clip.webm"], r"^project_clip_\w+_to_\w+\.webm$")
        self.assertRegex(names["song.flac"], r"^project_song_\w+_to_\w+\.flac$")
        self.assertRegex(names["talk.mp3"], r"^project_talk_\w+_to_\w+\.mp3$")

    def test_codebook_export_names_include_the_project_and_with_memos(self):
        for memos, expected in ((False, "project_Codebook.odt"), (True, "project_Codebook_with_memos.odt")):
            codebook = SimpleNamespace(app=self.app, memos=memos)
            with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=("", "")) as dialog:
                Codebook.export_odt(codebook)
            self.assertEqual(expected, Path(dialog.call_args.args[2]).name)

    def test_survey_file_is_copied_with_its_name_and_never_replaces_a_project_file(self):
        survey = self.base / "survey answers.csv"
        survey.write_text("id,answer\n1,yes\n")
        dialog = SimpleNamespace(app=self.app, parent_textEdit=MagicMock(), filepath="", success=True)
        with patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(survey.as_posix(), "")):
            DialogImportSurvey.select_file(dialog)
        copied = self.project / "documents" / "survey answers.csv"
        self.assertEqual(survey.as_posix(), dialog.filepath)
        self.assertEqual([copied.name], [path.name for path in (self.project / "documents").iterdir()])
        copied.write_text("project file")
        with patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(survey.as_posix(), "")):
            DialogImportSurvey.select_file(dialog)
        self.assertEqual("project file", copied.read_text())
        self.assertTrue(import_survey.os.path.exists(survey))
