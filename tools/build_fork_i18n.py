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

"""Extract the fork's translatable strings and build its catalogues.

Every call tr("...") in the fork's modules is a fork string (gettext domain qualcoder_fork,
see src/qualcoder/fork_i18n.py). This tool
  - collects them from src/qualcoder/fork_*.py, relations/, importers/ and design/,
  - updates src/qualcoder/i18n/fork/<lang>.po (keeps existing translations, marks new
    strings untranslated, drops unused ones),
  - compiles <lang>.mo next to it.
With --check it changes nothing and exits 1 when a string has no translation.

    uv run python tools/build_fork_i18n.py [--check]
"""

import argparse
import ast
import sys
from pathlib import Path

import polib

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "qualcoder"
I18N = PACKAGE / "i18n" / "fork"
LANGUAGES = ("de",)
FORK_SOURCES = ("fork_*.py", "relations/*.py", "importers/*.py", "design/*.py")


def fork_strings() -> dict[str, list[str]]:
    """msgid -> list of 'file:line' where it occurs."""

    found: dict[str, list[str]] = {}
    for pattern in FORK_SOURCES:
        for path in sorted(PACKAGE.glob(pattern)):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tr", "_f")
                        and node.args and isinstance(node.args[0], ast.Constant)
                        and isinstance(node.args[0].value, str)):
                    rel = path.relative_to(PACKAGE).as_posix()
                    found.setdefault(node.args[0].value, []).append(f"{rel}:{node.lineno}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only check that every string is translated")
    args = parser.parse_args()
    strings = fork_strings()
    missing = []
    for lang in LANGUAGES:
        po_path = I18N / f"{lang}.po"
        po = polib.pofile(str(po_path)) if po_path.exists() else polib.POFile()
        old = {e.msgid: e.msgstr for e in po}
        new = polib.POFile()
        new.metadata = po.metadata or {
            "Project-Id-Version": "QualCoder fork",
            "Language": lang,
            "MIME-Version": "1.0",
            "Content-Type": "text/plain; charset=UTF-8",
            "Content-Transfer-Encoding": "8bit",
        }
        for msgid in sorted(strings):
            entry = polib.POEntry(msgid=msgid, msgstr=old.get(msgid, ""),
                                  occurrences=[tuple(o.split(":")) for o in strings[msgid]])
            new.append(entry)
            if not entry.msgstr:
                missing.append(f"{lang}: {msgid}")
        if not args.check:
            I18N.mkdir(parents=True, exist_ok=True)
            new.save(str(po_path))
            new.save_as_mofile(str(I18N / f"{lang}.mo"))
    for m in missing:
        print("untranslated:", m)
    return 1 if (args.check and missing) else 0


if __name__ == "__main__":
    sys.exit(main())
