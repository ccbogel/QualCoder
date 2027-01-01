from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import polib
from lxml import etree

import rebuild_lang


class TestQtTranslationUpdate(TestCase):
    """Regression tests for Qt translation source extraction."""

    def test_pylupdate_uses_qt_designer_sources(self):
        with TemporaryDirectory() as temp_dir:
            ui_dir = Path(temp_dir)
            (ui_dir / "ui_second.ui").touch()
            (ui_dir / "ui_first.ui").touch()
            (ui_dir / "ui_generated.py").touch()

            with (
                patch.object(rebuild_lang, "GUI_UI_DIR", str(ui_dir)),
                patch.object(rebuild_lang, "run_subprocess", return_value=True) as run,
            ):
                result = rebuild_lang.run_pylupdate6(["de.ts"])

            self.assertTrue(result)
            run.assert_called_once_with(
                [
                    "pylupdate6",
                    "--ts",
                    "de.ts",
                    "ui_first.ui",
                    "ui_second.ui",
                ],
                cwd=str(ui_dir),
            )

    def test_delete_obsolete_ts_removes_inactive_messages(self):
        with TemporaryDirectory() as temp_dir:
            ts_path = Path(temp_dir) / "de.ts"
            ts_path.write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE TS>
<TS version="2.1">
  <context>
    <name>MainWindow</name>
    <message><source>Active</source><translation>Aktiv</translation></message>
    <message><source>Pending</source><translation type="unfinished" /></message>
    <message><source>Old</source><translation type="obsolete">Alt</translation></message>
    <message><source>Gone</source><translation type="vanished">Weg</translation></message>
  </context>
</TS>
""",
                encoding="utf-8",
            )

            rebuild_lang.delete_obsolete_ts(str(ts_path))

            tree = etree.parse(str(ts_path))
            sources = tree.xpath("//message/source/text()")
            self.assertEqual(["Active", "Pending"], sources)

    def test_update_po_files_removes_inactive_entries(self):
        with TemporaryDirectory() as temp_dir:
            po_path = Path(temp_dir) / "de.po"
            po_path.write_text(
                'msgid ""\n'
                'msgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
                'msgid "Active"\n'
                'msgstr "Aktiv"\n\n'
                '#, fuzzy\n'
                'msgid "Pending"\n'
                'msgstr "Alt"\n\n'
                'msgid "Untranslated"\n'
                'msgstr ""\n\n'
                '#~ msgid "Old"\n'
                '#~ msgstr ""\n'
                '#~ "Veraltet"\n',
                encoding="utf-8",
            )
            pot_path = Path(temp_dir) / "qualcoder.pot"
            pot_path.touch()

            with patch.object(rebuild_lang, "run_subprocess", return_value=True):
                result = rebuild_lang.update_po_files(temp_dir, pot_path)

            po = polib.pofile(str(po_path))
            self.assertTrue(result)
            self.assertEqual(["Active", "Pending", "Untranslated"], [entry.msgid for entry in po])
            self.assertIn("fuzzy", po[1].flags)
            self.assertEqual([], po.obsolete_entries())

    def test_analyze_po_counts_translated_fuzzy_and_untranslated(self):
        with TemporaryDirectory() as temp_dir:
            po_path = Path(temp_dir) / "sample.po"
            po_path.write_text(
                'msgid ""\n'
                'msgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
                'msgid "Hello"\n'
                'msgstr "你好"\n\n'
                '#, fuzzy\n'
                'msgid "World"\n'
                'msgstr "旧译"\n\n'
                'msgid "Untranslated"\n'
                'msgstr ""\n',
                encoding="utf-8",
            )

            stats = rebuild_lang.analyze_translation_file(str(po_path), "po")
            self.assertIsNone(stats["error"])
            self.assertEqual(stats["total"], 3)
            self.assertEqual(stats["translated"], 1)
            self.assertEqual(stats["partial"], 1)
            self.assertEqual(stats["untranslated"], 1)

    def test_extract_pot_uses_portable_xgettext_and_n_keyword(self):
        with TemporaryDirectory() as temp_dir:
            src_dir = Path(temp_dir) / "src"
            src_dir.mkdir()
            py_file = src_dir / "sample.py"
            py_file.write_text('x = _("Hello")\ny = N_("native")\n', encoding="utf-8")
            pot_file = Path(temp_dir) / "out.pot"

            with (
                patch.object(rebuild_lang, "find_executable", return_value="/usr/bin/xgettext"),
                patch.object(rebuild_lang, "run_subprocess", return_value=True) as run,
            ):
                rebuild_lang.extract_pot_file(str(src_dir), str(pot_file))

            run.assert_called_once_with(
                [
                    "/usr/bin/xgettext",
                    "--language=Python",
                    "--keyword=_",
                    "--keyword=N_",
                    "--output",
                    str(pot_file),
                    str(py_file),
                ]
            )


class TestPlaceholderCheck(TestCase):
    """Tests for detecting translations that lost or damaged their placeholders."""

    def test_equivalent_placeholders_are_accepted(self):
        for msgid, msgstr, flags in (
            ("Undo {count} changes", "Annuler {count} modifications", ()),
            ("{} of {} files", "{0} di {1} file", ()),
            ("Code {code} in {doc}", "{doc} : code {code}", ()),
            ("Average: {value:.1f}", "Moyenne : {value:.1f}", ()),
            ("Value {value!r}", "Valeur {value!r}", ()),
            ("About %s seconds", "Environ %s secondes", ("python-format",)),
            ("About %s seconds", "Environ % s secondes", ("python-format",)),
            ("About %d seconds", "Environ %i secondes", ("python-format",)),
            ("About %f seconds", "Environ %#f secondes", ("python-format",)),
            ("Value {value:{width}}", "Valeur {value:{width}}", ()),
            ("Hello {user[name]}", "Bonjour {user[name]}", ()),
            ("Hello {self.prompt_type}", "Bonjour {self.prompt_type}", ()),
            ('Return {"name": "x"} as JSON', "Retourner du JSON", ()),
            ("100% done", "Fini", ()),
        ):
            with self.subTest(msgid=msgid):
                self.assertEqual("", rebuild_lang.find_placeholder_problem(msgid, msgstr, flags))

    def test_damaged_placeholders_are_reported(self):
        for msgid, msgstr, flags in (
            ("Undo {count} changes", "Annuler les modifications", ()),
            ("First {limit} characters", "{limo} karakteroj", ()),
            ("Creating {name}", "Kreante {", ()),
            ("{} of {} files", "{} file", ()),
            ("About %s seconds", "Environ secondes", ("python-format",)),
            ("About %s seconds", "Environ %10s secondes", ("python-format",)),
            ("About %s seconds", "Environ %", ("python-format",)),
            ("About %s seconds", "Environ %s %s secondes", ("python-format",)),
            ("About %.0f seconds", "Environ %#.0f secondes", ("python-format",)),
            ("Average: {value:.1f}", "Moyenne : {value:.2f}", ()),
            ("Value {value}", "Valeur {value!r}", ()),
            ("{0} {1}", "{1} {0}", ()),
            ("{name} {name}", "{name}", ()),
            ("Value {value:{width}}", "Valeur {value}", ()),
            ("Value {value:{width}}", "Valeur {value:{largeur}}", ()),
            ("Hello {user[name]}", "Bonjour", ()),
            ("Hello {user[name]}", "Bonjour {user[other]}", ()),
            ("Hello {self.prompt_type}", "Bonjour", ()),
        ):
            with self.subTest(msgid=msgid):
                self.assertNotEqual("", rebuild_lang.find_placeholder_problem(msgid, msgstr, flags))

    def test_check_translations_reports_placeholder_mismatch(self):
        with TemporaryDirectory() as temp_dir:
            po_path = Path(temp_dir) / "xx.po"
            po_path.write_text(
                'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
                'msgid "Good {name}"\nmsgstr "Bon {name}"\n\n'
                'msgid "Bad {name}"\nmsgstr "Mauvais {nom}"\n',
                encoding="utf-8",
            )
            with (
                patch.object(rebuild_lang, "I18N_DIR", temp_dir),
                patch.object(rebuild_lang, "OTHER_LANGS_DIR", str(Path(temp_dir) / "none")),
                patch.object(rebuild_lang, "PROJECT_ROOT", temp_dir),
            ):
                report = Path(rebuild_lang.check_translations()).read_text(encoding="utf-8")
        self.assertIn("Placeholder mismatch", report)
        self.assertIn("Bad {name}", report)
        self.assertNotIn("Good {name}", report)

    def test_check_translations_reports_qt_placeholder_mismatch(self):
        with TemporaryDirectory() as temp_dir:
            ts_path = Path(temp_dir) / "xx.ts"
            ts_path.write_text(
                '<TS version="2.1"><context><name>Test</name>'
                '<message><source>Good %1</source><translation>Bon %1</translation></message>'
                '<message><source>Bad %1</source><translation>Mauvais</translation></message>'
                '<message><source>%n file</source><translation numerus="yes">'
                '<numerusform>%n fichier</numerusform><numerusform>%n fichiers</numerusform>'
                '</translation></message>'
                '<message><source>Bad %n file</source><translation numerus="yes">'
                '<numerusform>fichier</numerusform><numerusform>%n fichiers</numerusform>'
                '</translation></message>'
                '<message><source>100%</source><translation>%100</translation></message>'
                '</context></TS>',
                encoding="utf-8",
            )
            with (
                patch.object(rebuild_lang, "I18N_DIR", temp_dir),
                patch.object(rebuild_lang, "OTHER_LANGS_DIR", str(Path(temp_dir) / "none")),
                patch.object(rebuild_lang, "PROJECT_ROOT", temp_dir),
            ):
                report = Path(rebuild_lang.check_translations()).read_text(encoding="utf-8")
        self.assertIn("[TS] xx: Placeholder mismatch", report)
        self.assertIn("Bad %1", report)
        self.assertNotIn("Good %1", report)
        self.assertNotIn("-> '%n file'", report)
        self.assertIn("Bad %n file", report)
        self.assertNotIn("100%", report)


