from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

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

