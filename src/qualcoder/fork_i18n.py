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

"""Translations of the fork's own strings (gettext domain "qualcoder_fork").

Upstream translates through the builtin _() that __main__ installs from i18n/<lang>.mo.
Fork strings live in their own catalogue, i18n/fork/<lang>.po and .mo, so that merging a
new upstream qualcoder.pot never conflicts with them. tools/build_fork_i18n.py extracts the
strings and compiles the .mo files.

Use: from .fork_i18n import tr as _f; _f("Source")
"""

import gettext
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

DOMAIN = "qualcoder_fork"
_translation = gettext.NullTranslations()
_language = "en"


def fork_i18n_dir() -> Path:
    """Folder with the fork's .po and .mo files, also inside a PyInstaller build."""

    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return Path(sys._MEIPASS) / 'qualcoder' / 'i18n' / 'fork'
    return Path(__file__).resolve().parent / 'i18n' / 'fork'


def set_language(lang: str | None) -> None:
    """Switch the fork's strings to lang (e.g. "de"); unknown languages fall back to English."""

    global _translation, _language
    lang = (lang or "en").split("_")[0]
    if lang == _language:
        return
    _language = lang
    _translation = gettext.NullTranslations()
    mo_file = fork_i18n_dir() / f"{lang}.mo"
    if lang != "en" and mo_file.exists():
        try:
            with open(mo_file, 'rb') as file_:
                _translation = gettext.GNUTranslations(file_)
        except (OSError, ValueError) as err:
            logger.warning(f"Fork translation {mo_file} not loaded: {err}")


def tr(text: str) -> str:
    """Translate one fork string."""

    return _translation.gettext(text)
