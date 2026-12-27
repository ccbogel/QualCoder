"""Regression tests for upstream i18n fixes (attributes.py, _() patterns, N_() extraction, .ui sync)."""

import ast
import builtins
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import polib
from lxml import etree

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src" / "qualcoder"
UI_DIR = REPO_ROOT / "src" / "GUI_UIs"


class TestI18nSourceSafety(unittest.TestCase):
    """Static and extractor regression tests for QualCoder i18n hygiene."""

    def test_no_runtime_interpolation_inside_gettext_in_fixed_modules(self):
        for rel in ("__main__.py", "ai_chat.py", "ai_prompt_library.py", "refi.py"):
            path = SRC_DIR / rel
            tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_":
                    if not node.args:
                        continue
                    arg = node.args[0]
                    if isinstance(arg, ast.JoinedStr):
                        self.fail(f"{rel}:{node.lineno} passes f-string directly into _()")
                    if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "format":
                        self.fail(f"{rel}:{node.lineno} calls .format() inside _()")
                    if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add):
                        # Disallow dynamic concatenation like _("prefix " + var) inside _()
                        def _is_const_str(n):
                            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                                return True
                            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
                                return _is_const_str(n.left) and _is_const_str(n.right)
                            return False
                        if not _is_const_str(arg):
                            self.fail(f"{rel}:{node.lineno} concatenates runtime variable inside _()")

    @unittest.skipUnless(shutil.which("xgettext"), "xgettext not installed")
    def test_xgettext_extracts_n_marked_dynamic_keys(self):
        with TemporaryDirectory() as tmp:
            pot = Path(tmp) / "test.pot"
            subprocess.run(
                [
                    shutil.which("xgettext"),
                    "--language=Python",
                    "--keyword=_",
                    "--keyword=N_",
                    "--output",
                    str(pot),
                    str(SRC_DIR / "themes.py"),
                    str(SRC_DIR / "view_graph_models.py"),
                    str(SRC_DIR / "attributes.py"),
                    str(SRC_DIR / "ai_chat.py"),
                    str(SRC_DIR / "ai_search_dialog.py"),
                    str(SRC_DIR / "ai_mcp_server.py"),
                ],
                check=True,
            )
            msgids = {e.msgid for e in polib.pofile(str(pot))}
            for expected in (
                "native",
                "original",
                "dark",
                "case",
                "file",
                "journal",
                "numeric",
                "character",
                "Category hierarchy: Categories > Subcategories > Codes > Coded segments.",
                "Network of code co-occurrences with configurable overlap types and edge weights.",
                "(unknown reference)",
                "Visible coders; ",
                "explicit file filter",
                "Internal reflection timed out; proceeding with the collected evidence.",
            ):
                self.assertIn(expected, msgids)
            for internal in (
                "(empty prompt)",
                "(no description provided)",
                "(no memo provided)",
                "one selected code",
                "{} selected codes",
                "Invalid MCP response.",
                "Tool execution failed.",
                "Prepared the selected text passage for analysis.",
            ):
                self.assertNotIn(internal, msgids)

    @unittest.skipUnless(shutil.which("pylupdate6"), "pylupdate6 not installed")
    def test_pylupdate6_extracts_synced_ui_keys(self):
        with TemporaryDirectory() as tmp:
            ts_path = Path(tmp) / "test.ts"
            subprocess.run(
                [
                    shutil.which("pylupdate6"),
                    "--ts",
                    str(ts_path),
                    "ui_dialog_report_comparisons.ui",
                    "ui_dialog_text_stats.ui",
                    "ui_dialog_SQL.ui",
                ],
                cwd=str(UI_DIR),
                check=True,
            )
            root = etree.parse(str(ts_path)).getroot()
            by_ctx = {}
            for ctx in root.xpath("//context"):
                cname = ctx.findtext("name")
                by_ctx[cname] = {m.findtext("source") for m in ctx.xpath("./message")}
            for expected in ("Coders:", "Files: all text files", "Select Files", "Run comparison", "Export Excel"):
                self.assertIn(expected, by_ctx.get("Dialog_reportComparisons", set()))
            for expected in ("Topics", "chi2"):
                self.assertIn(expected, by_ctx.get("DialogTextStats", set()))
            self.assertIn("Tables", by_ctx.get("Dialog_sql", set()))


class TestAttributesTranslatedContextMenu(unittest.TestCase):
    """Regression test for RT-01: 'Change to character' works when 'numeric' is translated."""

    def test_numeric_context_menu_works_when_localized(self):
        from PyQt6 import QtCore, QtWidgets
        from qualcoder.attributes import DialogManageAttributes

        app_qt = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

        class DummySignal:
            def emit(self, *args, **kwargs):
                pass

        class DummyApp:
            settings = {"fontsize": 10, "font": "Sans"}
            conn = None

        prev_tr = getattr(builtins, "_", None)
        tr_map = {
            "numeric": "数值型",
            "character": "字符型",
            "case": "个案",
            "Change to character": "更改为字符型",
        }
        builtins._ = lambda s: tr_map.get(s, s)
        try:
            dlg = DialogManageAttributes.__new__(DialogManageAttributes)
            QtWidgets.QDialog.__init__(dlg)
            dlg.app = DummyApp()
            from qualcoder.GUI.ui_manage_attributes import Ui_Dialog_manage_attributes
            dlg.ui = Ui_Dialog_manage_attributes()
            dlg.ui.setupUi(dlg)
            dlg.attributes = [
                {
                    "name": "Age",
                    "date": "2026-12-10",
                    "owner": "tester",
                    "memo": "",
                    "caseOrFile": "case",
                    "valuetype": "numeric",
                }
            ]
            dlg.fill_table_widget()
            # Table displays localized strings
            self.assertEqual(dlg.ui.tableWidget.item(0, dlg.CASE_FILE_COLUMN).text(), "个案")
            self.assertEqual(dlg.ui.tableWidget.item(0, dlg.VALUETYPE_COLUMN).text(), "数值型")

            dlg.ui.tableWidget.setCurrentCell(0, dlg.VALUETYPE_COLUMN)
            captured_actions = []

            def fake_exec(menu_self, _pos):
                captured_actions.extend(a.text() for a in menu_self.actions())
                return None

            with patch.object(QtWidgets.QMenu, "exec", fake_exec):
                dlg.table_menu(QtCore.QPoint(0, 0))

            self.assertIn("更改为字符型", captured_actions)
            dlg.close()
        finally:
            if prev_tr is None:
                delattr(builtins, "_")
            else:
                builtins._ = prev_tr


if __name__ == "__main__":
    unittest.main()
