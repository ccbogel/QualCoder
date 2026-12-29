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

Authors: Colin Curtain C, Kai Dröge, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

import json
import logging
from pathlib import Path

from .simple_wordcloud import Wordcloud

logger = logging.getLogger(__name__)

EXCLUDED = "excluded"  # Not counted, as a stop word
HIDDEN = "hidden"  # Counted, not drawn until Charts is opened again


def single_word(text):
    """The text as the word cloud counts it, an empty string when it is not one word."""

    words = Wordcloud.clean_text(text).split()
    return words[0] if len(words) == 1 else ""


def read_words_file(file_path):
    """Words of a text file with one word per line.
    Returns: list of words, and the number of lines skipped because they are not one word"""

    data = Path(file_path).read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    lines = [line for line in text.splitlines() if line.strip() != ""]
    words = [word for word in map(single_word, lines) if word != ""]
    return list(dict.fromkeys(words)), len(lines) - len(words)


class ExcludeList:
    """Words left out of the word cloud. The excluded ones are kept in exclude_list.json of the project folder,
    the hidden ones are forgotten with this object."""

    def __init__(self, project_path):
        self.path = Path(project_path) / "exclude_list.json"
        self.hidden = set()
        self.excluded = []
        try:
            self.excluded = self._read()
        except OSError as err:
            logger.warning(err)

    def words(self):
        """{word: EXCLUDED or HIDDEN}"""

        return {**dict.fromkeys(self.hidden, HIDDEN), **dict.fromkeys(self.excluded, EXCLUDED)}

    def hide(self, word):
        self.hidden.add(word)

    def exclude(self, words):
        """Add words as excluded. Raises OSError when the file cannot be read or saved."""

        self._save(self._read() + list(words))
        self.hidden.difference_update(words)

    def remove(self, words):
        """Take words off the list. Raises OSError when the file cannot be read or saved."""

        if any(word in self.excluded for word in words):
            self._save([word for word in self._read() if word not in words])
        self.hidden.difference_update(words)

    def export_words(self, file_path):
        """Save the excluded words as a text file, one per line. Raises OSError."""

        Path(file_path).write_text("".join(f"{word}\n" for word in sorted(self.excluded)), encoding="utf-8")

    def _read(self):
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return []
        except ValueError as err:
            logger.warning(f"{self.path} {err}")
            self.path.replace(self.path.with_suffix(".bak"))  # The next save would overwrite it
            return []
        if not isinstance(entries, list):
            return []
        return [entry["word"].strip().lower() for entry in entries
                if isinstance(entry, dict) and isinstance(entry.get("word"), str) and entry.get("status") == EXCLUDED]

    def _save(self, words):
        words = list(dict.fromkeys(words))
        entries = [{"word": word, "status": EXCLUDED} for word in words]
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)
        self.excluded = words
