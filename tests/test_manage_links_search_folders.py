"""Test for the folder search of Manage links."""

import builtins
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

builtins._ = getattr(builtins, '_', lambda value: value)

from PyQt6 import QtWidgets

from qualcoder.manage_links import DialogManageLinks


class TestManageLinksSearchFolders(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_search_finds_the_file_in_a_sub_folder_of_home(self):
        with TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            found = home / "a folder with a rather long name for the label" / "inner" / "interview.txt"
            found.parent.mkdir(parents=True)
            found.write_text("text", encoding="utf-8")
            links = [{'name': "interview.txt"}, {'name': "missing.txt"}]
            dialog = SimpleNamespace(home=home, links=links, fill_table=MagicMock())
            progress = MagicMock()
            progress.wasCanceled.return_value = False
            with patch.object(QtWidgets, "QProgressDialog", return_value=progress) as progress_class:
                DialogManageLinks.find_filepaths(dialog)
            self.assertEqual([str(found)], links[0]['filepaths'])
            self.assertEqual([], links[1]['filepaths'])
            self.assertEqual(str(home)[-30:], progress_class.call_args.kwargs['labelText'])
            dialog.fill_table.assert_called_once()
            progress.close.assert_called_once()
