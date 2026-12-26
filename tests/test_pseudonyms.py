"""Tests for the pseudonyms list and its use in every text import."""

import builtins
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import unicodedata

builtins._ = getattr(builtins, "_", lambda value: value)  # gettext is normally installed by the app

from PyQt6 import QtWidgets
import pymupdf

from qualcoder.manage_files import DialogManageFiles
from qualcoder.pseudonyms import load_pseudonyms, PseudonymReplacer, Pseudonyms
from qualcoder.text_file_replacement import ReplaceTextFile
from qualcoder.view_av import DialogViewAV

BUTTONS = QtWidgets.QMessageBox.StandardButton
UNUSABLE_LISTS = {
    "cut short": b'[{"original": "Rosa", "pseudonym": "Pers',
    "empty file": b"",
    "not a list": b'{"Rosa": "Person"}',
    "no pairs": b'["Rosa"]',
    "missing pseudonym": b'[{"original": "Rosa"}]',
    "blank original": b'[{"original": " ", "pseudonym": "Person"}]',
    "number": b'[{"original": 12, "pseudonym": "Person"}]',
    "not utf-8": '[{"original": "José", "pseudonym": "Person"}]'.encode("cp1252"),
}


def pairs(names):
    return [{'original': original, 'pseudonym': pseudonym} for original, pseudonym in names]


class TestPseudonymReplacer(TestCase):

    def check(self, names, text, expected):
        with self.subTest(names=names, text=text):
            self.assertEqual(PseudonymReplacer(pairs(names)).replace_names(text)[0], expected)

    def test_pseudonyms_are_not_replaced_again(self):
        self.check([("Ana", "María"), ("María", "Lucía")], "Ana met María", "María met Lucía")
        self.check([("María", "Lucía"), ("Ana", "María")], "Ana met María", "María met Lucía")
        self.check([("Ana", "María"), ("María", "Ana")], "Ana met María", "María met Ana")

    def test_longest_name_goes_first(self):
        for names in ([("Juan", "Pedro"), ("Juan Pérez", "P1")], [("Juan Pérez", "P1"), ("Juan", "Pedro")]):
            self.check(names, "Juan Pérez and Juan", "P1 and Pedro")

    def test_extra_spaces_and_one_line_break(self):
        for spaces in (" ", "  ", "\t", "\u00a0", "\n", " \n "):
            self.check([("Rosa Díaz", "P7")], f"It was Rosa{spaces}Díaz.", "It was P7.")
        self.check([(" Rosa  Díaz ", " P7 ")], "It was Rosa Díaz.", "It was P7.")
        for name in ("Rosa Díaz", "Rosa  Díaz"):
            self.check([(name, "P7")], "Rosa\n\nDíaz", "Rosa\n\nDíaz")

    def test_speaker_label_is_not_joined_to_the_line_above(self):
        names = [("Ana María", "P1"), ("María", "P2"), ("Ana", "P3")]
        self.check(names, "What do you say Ana\nMaría: yes", "What do you say P3\nP2: yes")
        self.check(names[:2], "What do you say Ana\nMaría : yes", "What do you say Ana\nP2 : yes")
        self.check(names + [("María Soto", "P4")], "Thanks Ana\nMaría Soto: yes", "Thanks P3\nP4: yes")
        self.check(names, "It was Ana\nMaría, yes", "It was P1, yes")
        self.check(names, "Ana María: yes", "P1: yes")
        # Without a speaker of that name in the list, it is a name split by the line break
        self.check([("Rosa Díaz", "P7")], "Told by Rosa\nDíaz: yes", "Told by P7: yes")

    def test_accents_stored_apart(self):
        joined, apart = "José", unicodedata.normalize("NFD", "José")
        for name in (joined, apart):
            for text in (joined, apart):
                self.check([(name, "Pedro")], f"{text}.", "Pedro.")
        self.check([("Jose", "Pedro")], apart, apart)
        names = [(unicodedata.normalize("NFD", "Nguyễn"), "P1"), ("Nguyễn A", "P2")]
        self.check(names, unicodedata.normalize("NFD", "Nguyễn A"), "P2")

    def test_names_next_to_vowel_signs(self):
        # Arabic name with a case ending, and Thai name after a word that ends with a tone mark
        self.check([("\u0645\u062d\u0645\u062f", "P1")], "\u0645\u062d\u0645\u062f\u064c", "P1\u064c")
        self.check([("\u0e2a\u0e21", "P1")], "\u0e1e\u0e35\u0e48\u0e2a\u0e21", "\u0e1e\u0e35\u0e48P1")

    def test_apostrophes_and_hyphens_changed_by_word_processors(self):
        for apostrophe in "'\u2018\u2019\u02bc\u00b4\u2032`":
            self.check([("O'Farrill", "P3")], f"O{apostrophe}Farrill", "P3")
        for hyphen in "-\u2010\u2011":
            self.check([("Ana-Luz", "P4")], f"Ana{hyphen}Luz", "P4")

    def test_each_form_in_the_list_keeps_its_pseudonym(self):
        names = [("O'Farrill", "P3"), ("O\u2019Farrill", "P4")]
        for ordered_names in (names, names[::-1]):
            self.check(ordered_names, "O'Farrill and O\u2019Farrill", "P3 and P4")
        names = [("Juan ", "P5"), ("Juan", "P6")]
        for ordered_names in (names, names[::-1]):
            self.check(ordered_names, "Juan left", "P6 left")

    def test_whole_names_in_the_same_case_only(self):
        for text in ("Rosalía", "AnaRosa", "Rosa2", "2Rosa", "ROSA", "rosa"):
            self.check([("Rosa", "P1")], text, text)
        self.check([("Rosa", "P1")], "(Rosa), _Rosa_ and Rosa's Rosa_2", "(P1), _P1_ and P1's P1_2")

    def test_punctuation_is_literal(self):
        self.check([("Soto Jr.", "P2")], "Soto Jr. left", "P2 left")
        self.check([("Juan (son)", "P5"), ("Juan (", "P6")], "Juan (son) and Juan (", "P5 and P6")
        self.check([("Rosa", r"P\1 \g<0>")], "Rosa", r"P\1 \g<0>")

    def test_number_of_names_replaced(self):
        replacer = PseudonymReplacer(pairs([("Ana", "María"), ("Rosa", "P1")]))
        self.assertEqual(replacer.replace_names("Ana, Rosa and Ana"), ("María, P1 and María", 3))
        self.assertEqual(replacer.replace_names("Thanks Ana\nRosa: yes"), ("Thanks María\nP1: yes", 2))
        self.assertEqual(replacer.replace_names("Nobody"), ("Nobody", 0))
        self.assertEqual(PseudonymReplacer([]).replace_names("Ana"), ("Ana", 0))


class TestPseudonymsInProject(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.project = self.folder / "project.qda"
        (self.project / "documents").mkdir(parents=True)
        self.list_path = self.project / "pseudonyms.json"
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
            create table source (id integer primary key, name text, fulltext text, mediapath text, memo text,
                owner text, date text, av_text_id integer, risid integer);
            create table code_cat (catid integer primary key, name text, memo text, owner text, date text,
                supercatid integer);
            create table code_name (cid integer primary key, name text, memo text, owner text, date text,
                color text, catid integer);
            create table code_text (ctid integer primary key, cid integer, fid integer, seltext text, pos0 integer,
                pos1 integer, owner text, date text, memo text);
            create table annotation (anid integer primary key, fid integer, pos0 integer, pos1 integer);
            create table cases (caseid integer primary key, name text, memo text, owner text, date text);
            create table case_text (id integer primary key, caseid integer, fid integer, pos0 integer, pos1 integer,
                owner text, date text, memo text);
            create table attribute_type (name text, date text, owner text, memo text, caseOrFile text, valuetype text);
            create table attribute (attrid integer primary key, name text, attr_type text, value text, id integer,
                date text, owner text);
        """)
        self.app = SimpleNamespace(conn=self.conn, project_path=str(self.project), delete_backup=True,
                                   settings={'codername': "coder", 'fontsize': 10, 'font': "Sans"},
                                   get_filenames=lambda: [], get_text_filenames=lambda: [],
                                   vectorstore_import_document=Mock())
        self.dialog = DialogManageFiles.__new__(DialogManageFiles)
        QtWidgets.QDialog.__init__(self.dialog)
        self.dialog.app = self.app
        self.dialog.source = []
        self.dialog.av_dialog_open = None
        self.dialog.parent_text_edit = Mock()
        for name in ("load_file_data", "fill_table", "update_files_in_dialogs"):
            setattr(self.dialog, name, Mock())
        # No test may wait on a real message box
        self.message = Mock()
        patchers = [patch(f"qualcoder.{module}.Message", self.message)
                    for module in ("pseudonyms", "manage_files", "view_av", "text_file_replacement")]
        patchers.append(patch.multiple(QtWidgets.QMessageBox, question=Mock(return_value=BUTTONS.No), warning=Mock()))
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def save_list(self, names):
        self.list_path.write_text(json.dumps(pairs(names)), encoding="utf-8")

    def write_file(self, name, text):
        path = self.folder / name
        path.write_bytes(text.encode("utf-8"))
        return path.as_posix()  # As Qt file dialogs do

    def add_source(self, name, text="", mediapath=None, av_text_id=None):
        self.dialog.source.append({'name': name, 'mediapath': mediapath})
        self.dialog.source[-1]['id'] = self.conn.execute(
            "insert into source (name, fulltext, mediapath, memo, av_text_id) values (?,?,?,'',?)",
            (name, text, mediapath, av_text_id)).lastrowid
        return self.dialog.source[-1]['id']

    def text_of(self, name):
        return self.conn.execute("select fulltext from source where name=?", [name]).fetchone()[0]

    def log(self):
        return "\n".join(call.args[0] for call in self.dialog.parent_text_edit.append.call_args_list)

    # --- One method for each way to bring text into the project ---

    def import_file(self, name, text):
        with patch("qualcoder.manage_files.select_files_to_open", return_value=[self.write_file(name, text)]):
            self.dialog.import_files()

    def import_survey(self, text):
        assistant = Mock()
        assistant.return_value.get_selections.return_value = (["Your\r\nstory", "About Ana"], ["id"], [])
        assistant.return_value.get_autocode_setting.return_value = True
        with patch("qualcoder.manage_files.select_file_to_open", return_value=self.write_file("survey.csv", text)), \
                patch("qualcoder.manage_files.DialogSurveyImport", assistant):
            self.dialog.import_survey()

    def import_transcription(self, text):
        audio_id = self.add_source("a.mp3", None, "/audio/a.mp3", self.add_source("a.mp3.txt"))
        with patch("qualcoder.manage_files.select_file_to_open", return_value=self.write_file("a.srt", text)):
            self.dialog.import_transcription_from_file(audio_id)

    def import_transcriptions_of_folder(self, text):
        self.write_file("b.vtt", text)
        self.add_source("b.mp3", None, "/audio/b.mp3", self.add_source("b.mp3.txt"))
        with patch("qualcoder.manage_files.select_folder", return_value=str(self.folder)):
            self.dialog.import_matching_transcriptions([self.dialog.source[-1]])

    def import_transcription_in_view_av(self, text):
        viewer = Mock(app=self.app, transcription=(self.add_source("c.mp3.txt"), "", "c.mp3.txt"))
        viewer.ui.textEdit = QtWidgets.QTextEdit()
        with patch("qualcoder.view_av.select_file_to_open", return_value=self.write_file("c.txt", text)):
            DialogViewAV.load_transcription(viewer)

    def replace_file(self, text):
        old_file = {'name': "old.html", 'fulltext': "", 'memo': ""}
        old_file['id'] = self.add_source("old.html")
        ReplaceTextFile(self.app, old_file, self.write_file("new.html", f"<p>{text}</p>"))

    def extract_pdf_text(self, text, answer=BUTTONS.Yes):
        self.add_source("d.pdf", text, "/docs/d.pdf")
        with patch.object(QtWidgets.QMessageBox, "question", return_value=answer) as question:
            self.dialog.extract_pdf_text_copy(len(self.dialog.source) - 1)
        return question

    # --- Tests ---

    def test_no_list(self):
        self.assertEqual(load_pseudonyms(self.app), [])
        self.import_file("a.txt", "Rosa  Díaz\nO\u2019Farrill")
        self.assertEqual(self.text_of("a.txt"), "Rosa  Díaz\nO\u2019Farrill")
        self.assertNotIn("Names replaced", self.log())
        self.message.assert_not_called()

    def test_list_saved_with_notepad(self):
        self.list_path.write_bytes('\ufeff[{"original": "José", "pseudonym": "Pedro"}]'.encode("utf-8"))
        self.assertEqual(load_pseudonyms(self.app), pairs([("José", "Pedro")]))

    def test_every_import_uses_the_list(self):
        self.save_list([("Ana", "María"), ("María", "Lucía"), ("Rosa (nurse)", "P7")])
        text = "Ana met María and Rosa (nurse)."
        expected = "María met Lucía and P7."
        self.import_file("a.txt", text)
        self.import_transcription(text)
        self.import_transcriptions_of_folder(text)
        self.import_transcription_in_view_av(text)
        self.replace_file(text)
        self.extract_pdf_text(text)
        for name in ("a.txt", "a.mp3.txt", "b.mp3.txt", "c.mp3.txt", "new.html", "d.pdf.txt"):
            with self.subTest(name=name):
                self.assertEqual(self.text_of(name).strip(), expected)
        self.assertEqual(self.log().count("Names replaced: 3"), 2)
        summaries = [call.args[2] for call in self.message.call_args_list if "Skipped" in call.args[2]]
        self.assertEqual(summaries, ["Imported: 1\nSkipped: 0\nNames replaced: 3"])

    def test_survey_uses_the_list_and_keeps_coding_positions(self):
        self.save_list([("Rosa Díaz", "P7"), ("Rosa", "Person"), ("Ana", "P8")])
        self.import_survey('id,"Your\r\nstory",About Ana\r\n1,"I am Rosa Díaz.\r\nRosa.","Bye, Rosa Díaz"\r\n')
        text = self.text_of("Survey_1.txt")
        self.assertEqual(text, "[Your\nstory]:\nI am P7.\nPerson.\n\n[About P8]:\nBye, P7")
        codings = self.conn.execute("select pos0, pos1, seltext from code_text order by pos0").fetchall()
        self.assertEqual([coding[2] for coding in codings], ["I am P7.\nPerson.", "Bye, P7"])
        for pos0, pos1, seltext in codings:
            self.assertEqual(text[pos0:pos1], seltext)
        self.assertEqual((self.project / "documents" / "Survey_1.txt").read_text(encoding="utf-8"), text)
        self.assertIn("Names replaced: 4", self.log())

    def test_imported_pdf_keeps_its_text(self):
        self.save_list([("Rosa", "P1")])
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), "Rosa")
            pdf.save(self.folder / "e.pdf")
        with patch("qualcoder.manage_files.select_files_to_open", return_value=[(self.folder / "e.pdf").as_posix()]):
            self.dialog.import_files()
        self.assertEqual(self.text_of("e.pdf").strip(), "Rosa")
        self.assertIn("Pseudonyms do not apply to PDF files", self.log())

    def test_pdf_text_asks_before_replacing(self):
        self.save_list([("Rosa", "P1")])
        self.assertEqual(self.extract_pdf_text("Rosa", BUTTONS.Cancel).call_count, 1)
        self.assertEqual(self.conn.execute("select count(*) from source").fetchone()[0], 1)
        self.extract_pdf_text("Rosa", BUTTONS.No)
        self.assertEqual(self.text_of("d.pdf.txt"), "Rosa")
        self.conn.execute("delete from source")
        self.assertEqual(self.extract_pdf_text("Nobody").call_count, 0)
        self.assertEqual(self.text_of("d.pdf.txt"), "Nobody")

    def test_nothing_is_done_with_an_unusable_list(self):
        imports = {
            "file": lambda: self.import_file("a.txt", "Rosa"),
            "survey": lambda: self.import_survey('id,"Your\r\nstory",About Ana\r\n1,Rosa,Rosa\r\n'),
            "transcription": lambda: self.import_transcription("Rosa"),
            "transcriptions of a folder": lambda: self.import_transcriptions_of_folder("Rosa"),
            "transcription in View A/V": lambda: self.import_transcription_in_view_av("Rosa"),
            "replacement": lambda: self.replace_file("Rosa"),
            "PDF text": lambda: self.extract_pdf_text("Rosa"),
            "dialog": self.dialog.pseudonyms,
        }
        for problem, content in UNUSABLE_LISTS.items():
            for name, import_text in imports.items():
                with self.subTest(problem=problem, name=name):
                    self.list_path.write_bytes(content)
                    self.conn.execute("delete from source")
                    self.message.reset_mock()
                    with patch("qualcoder.manage_files.Pseudonyms") as dialog, \
                            self.assertLogs("qualcoder.pseudonyms", "WARNING"):
                        import_text()
                    dialog.assert_not_called()
                    self.message.assert_called_once()
                    imported = self.conn.execute(
                        "select name from source where fulltext like '%Rosa%' and name<>'d.pdf'").fetchall()
                    self.assertEqual(imported, [])
                    self.assertEqual(list((self.project / "documents").iterdir()), [])
                    self.assertEqual(self.list_path.read_bytes(), content)

    def test_dialog_saves_names_without_outer_spaces(self):
        dialog = Pseudonyms(self.app)
        dialog.ui.lineEdit_original.setText("Rosa Díaz ")
        dialog.ui.lineEdit_pseudonym.setText(" Person 7")
        dialog.add_pseudonym()
        self.assertEqual(load_pseudonyms(self.app), pairs([("Rosa Díaz", "Person 7")]))
