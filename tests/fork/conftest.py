# -*- coding: utf-8 -*-

"""
This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Author: Volker Peter Strauß (fork with relation level)
https://github.com/v-strauss/QualCoder
https://github.com/ccbogel/QualCoder
"""

"""Fixtures for the fork's own tests."""

import os
import sys
import traceback
from unittest.mock import patch

import pytest


@pytest.fixture
def headless_main_window(qtbot, test_home):
    """Build QualCoder's real MainWindow offscreen with a fresh default config.

    Modal message boxes return immediately; the first-start AI offer is replaced by a
    mock (returned as window.first_ai_offer) so tests can check it without blocking.
    Unhandled exceptions fail fast instead of opening QualCoder's error dialog.
    """
    import qualcoder.__main__ as qc_main

    config = test_home / ".qualcoder" / "config.ini"
    config.parent.mkdir(exist_ok=True)
    if config.exists():
        config.unlink()  # start from QualCoder's built-in defaults
    old_hook = sys.excepthook
    sys.excepthook = lambda typ, val, tb: (traceback.print_exception(typ, val, tb), os._exit(3))
    with patch.object(qc_main.Message, "exec", return_value=0), \
            patch.object(qc_main.MainWindow, "_offer_first_ai_setup") as first_ai_offer:
        window = qc_main.MainWindow(qc_main.App())
        window.force_quit = True  # no "Are you sure you want to quit?" box on close
        window.first_ai_offer = first_ai_offer
        qtbot.addWidget(window)
        try:
            yield window
        finally:
            if window.app.conn is not None:
                window.close_project()
            sys.excepthook = old_hook
