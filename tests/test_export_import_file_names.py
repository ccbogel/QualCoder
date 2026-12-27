"""Tests for file names and messages of Manage Files exports, A/V segment export and survey import."""

import builtins
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
import xml.etree.ElementTree as etree

builtins._ = getattr(builtins, '_', lambda value: value)

from PyQt6 import QtWidgets

from qualcoder import code_av, helpers, import_survey, manage_files
from qualcoder.code_av import SegmentGraphicsItem
from qualcoder.codebook import Codebook
from qualcoder.import_survey import DialogImportSurvey
from qualcoder.manage_files import DialogManageFiles
from qualcoder.refi import RefiImport
from qualcoder.view_charts import ViewCharts

NO = QtWidgets.QMessageBox.StandardButton.No


class TestExportImportFileNames(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        # No test may wait on a real message box
        message_boxes = patch.object(helpers.Message, "exec", return_value=NO)
        message_boxes.start()
        self.addCleanup(message_boxes.stop)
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
        dialog._folder_is_inside_project = lambda folder: DialogManageFiles._folder_is_inside_project(dialog, folder)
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

    def test_export_copies_a_linked_media_file_that_has_no_text(self):
        linked_folder = self.base / "linked"
        linked_folder.mkdir()
        (linked_folder / "photo.png").write_text("png")
        dialog = self.manage_files_dialog([
            {'name': 'photo.png', 'mediapath': 'images:' + (linked_folder / "photo.png").as_posix(), 'fulltext': None}])
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory", return_value=self.export_folder.as_posix()), \
                patch.object(manage_files, "Message") as message:
            DialogManageFiles.export(dialog)
        self.assertEqual(["photo.png"], [path.name for path in self.export_folder.iterdir()])
        self.assertEqual("png", (self.export_folder / "photo.png").read_text())
        self.assertNotIn("Files not exported", message.call_args.args[2])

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

    def test_export_refuses_a_folder_inside_the_project(self):
        (self.project / "images" / "pic.png").write_text("png")
        (self.project / "documents" / "notes.txt").write_text("text")
        self.conn.execute("insert into source (id, name, mediapath) values (1, 'notes.txt', '/docs/notes.txt')")
        dialog = self.manage_files_dialog([{'name': 'pic.png', 'mediapath': '/images/pic.png', 'fulltext': ''}])
        folders = [(self.project / "images").as_posix(), self.project.as_posix(), self.export_folder.as_posix()]
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory", side_effect=folders) as folder_dialog, \
                patch.object(manage_files, "Message") as message:
            DialogManageFiles.export(dialog)
        self.assertEqual(3, folder_dialog.call_count)
        self.assertEqual(["pic.png"], [path.name for path in self.export_folder.iterdir()])
        self.assertEqual(2, sum("outside the project" in call.args[2] for call in message.call_args_list))
        with patch.object(QtWidgets.QFileDialog, "getExistingDirectory",
                          return_value=(self.project / "documents").as_posix()), \
                patch.object(manage_files, "Message"):
            DialogManageFiles.export_file_as_linked_file(dialog, 1, "/docs/notes.txt")
        self.assertEqual("/docs/notes.txt", self.conn.execute("select mediapath from source").fetchone()[0])
        self.assertEqual("text", (self.project / "documents" / "notes.txt").read_text())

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

    def test_chart_export_name_includes_the_chart_type(self):
        charts = SimpleNamespace(app=self.app, current_wordcloud_png=None, current_fig=MagicMock(),
                                 current_chart_name=ViewCharts._chart_export_name("pie", "freq"))
        with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=("", "")) as dialog:
            ViewCharts.export_html_file(charts)
        self.assertEqual("project_Pie_chart_code_count.html", Path(dialog.call_args.args[2]).name)
        charts.current_fig.write_html.assert_not_called()
        with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=("", "")) as dialog:
            ViewCharts.export_png(charts)
        self.assertEqual("project_Pie_chart_code_count.png", Path(dialog.call_args.args[2]).name)

    def test_codebook_export_names_include_the_project_and_with_memos(self):
        for memos, expected in ((False, "project_Codebook.odt"), (True, "project_Codebook_with_memos.odt")):
            codebook = SimpleNamespace(app=self.app, memos=memos)
            with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=("", "")) as dialog:
                Codebook.export_odt(codebook)
            self.assertEqual(expected, Path(dialog.call_args.args[2]).name)

    def test_refi_codebook_import_adds_a_suffix_to_a_category_that_already_exists(self):
        self.conn.execute("create table code_cat (catid integer primary key, name text, owner text, date text, "
                          "memo text, supercatid integer, unique(name))")
        self.conn.execute("create table code_name (cid integer primary key, name text, memo text, catid integer, "
                          "owner text, date text, color text, supercid integer, unique(name))")
        self.conn.execute("insert into code_cat (name) values ('Teaching')")
        self.conn.execute("insert into code_name (name) values ('Evaluation')")
        importer = object.__new__(RefiImport)
        importer.app, importer.parent_textedit = self.app, MagicMock()
        importer.codes, importer.xmlns_version = [], "1.0"
        category = etree.fromstring(
            '<Code xmlns="urn:QDA-XML:codebook:1.0" guid="a" name="Teaching" isCodable="false">'
            '<Code guid="b" name="Evaluation" isCodable="true" color="#ff0000"/></Code>')
        self.assertEqual(2, importer.sub_codes(category, None))
        self.assertEqual(["Teaching", "Teaching_2"], [row[0] for row in self.conn.execute("select name from code_cat")])
        self.assertEqual(["Evaluation", "Evaluation_2"],
                         [row[0] for row in self.conn.execute("select name from code_name order by cid")])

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
