"""Tests for the lifetime of the memo dialog.

A closed dialog kept alive by a reference cycle stays as a hidden window until the garbage collector runs.
"""

import builtins
import gc
import os
from types import SimpleNamespace
from unittest import TestCase
import weakref

builtins._ = getattr(builtins, '_', lambda value: value)

from PyQt6 import QtWidgets

from qualcoder.memo import DialogMemo, SegmentLinksInEditor


class TestMemoDialogLifetime(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.app = SimpleNamespace(settings={'fontsize': 10, 'font': 'Noto Sans', 'docfontsize': 10})
        # Only reference counting may free the dialogs, so a reference cycle is not hidden by the collector
        gc.collect()
        gc.disable()
        self.addCleanup(gc.enable)

    def test_memo_dialog_is_destroyed_when_released(self):
        for arguments in ({'entity_type': "code", 'entity_id': 1}, {}, {'clear_button': "hide"}):
            dialog = DialogMemo(self.app, "Memo", "Text {quote:1_0_4}", **arguments)
            dialog_reference = weakref.ref(dialog)
            del dialog
            self.assertIsNone(dialog_reference(), arguments)
        memo_dialogs = [widget for widget in QtWidgets.QApplication.topLevelWidgets()
                        if isinstance(widget, DialogMemo)]
        self.assertEqual([], memo_dialogs)

    def test_segment_link_reaches_the_method_of_its_dialog(self):
        followed = []

        class Owner:
            def open_segment_link(self, kind, values):
                followed.append((kind, values))

        owner = Owner()
        editor = QtWidgets.QTextEdit()
        links = SegmentLinksInEditor(editor, owner.open_segment_link, self.app)
        links._follow_link("quote", (1, 0, 4))
        self.assertEqual([("quote", (1, 0, 4))], followed)
        del owner
        links._follow_link("quote", (1, 0, 4))  # With the owner gone nothing is called and nothing fails
        self.assertEqual(1, len(followed))

    def test_segment_link_reaches_a_plain_function(self):
        followed = []
        editor = QtWidgets.QTextEdit()
        links = SegmentLinksInEditor(editor, lambda kind, values: followed.append((kind, values)), self.app)
        links._follow_link("imquote", (5,))
        self.assertEqual([("imquote", (5,))], followed)
