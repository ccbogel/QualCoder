"""
Using --update option: Updates translation placeholders in .po and Qt .ts files.
Using --compile option: Compiles .po to .mo files, and .ts to .qm files.
Using --lang option: Change only a specific language.
Using --status option: Check status of translation.
Using --zip option: Create zip for community languages.
Using --check option: Check translation files for errors.

Requires polib and PyQt6.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.

https://github.com/ccbogel/QualCoder
https://qualcoder.org/
"""

import argparse
import os
import re
import shutil
import string
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import polib
from lxml import etree

# --- Constants ---
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
I18N_DIR = os.path.join(PROJECT_ROOT, "src", "qualcoder", "i18n")
OTHER_LANGS_DIR = os.path.join(PROJECT_ROOT, "other_languages")
GUI_UI_DIR = os.path.join(PROJECT_ROOT, "src", "GUI_UIs")

PathInput = Union[str, Path]

# --- Utility Functions ---
def translation_dirs() -> Tuple[Path, Path]:
    """Return the (i18n, other_languages) directories as Paths."""
    return Path(I18N_DIR), Path(OTHER_LANGS_DIR)

def get_all_languages() -> List[str]:
    """Collect all 2-3 letter language codes from i18n and other_languages directories."""
    languages = []
    for directory in translation_dirs():
        if not directory.exists():
            continue
        for path in directory.rglob("*"):
            if not path.is_file():
                continue
            stem = path.stem
            if len(stem) in (2, 3) and stem not in languages:
                languages.append(stem)
    return languages

def filter_languages(lang: Optional[str], all_langs: List[str]) -> List[str]:
    """Return filtered list of languages based on `lang` argument."""
    if lang is None:
        return all_langs
    if lang not in all_langs:
        print(f"Error: unknown language '{lang}'.")
        return []
    return [lang]

def find_files(directory: PathInput, extensions: Tuple[str, ...], lang: Optional[str] = None) -> List[Path]:
    """Find files with given extensions in directory, optionally filtered by language."""
    directory = Path(directory)
    if not directory.exists():
        return []
    files = []
    for path in directory.rglob("*"):
        if not path.is_file() or path.suffix not in extensions:
            continue
        if lang is None or path.stem == lang:
            files.append(path)
    return files

def run_subprocess(command: List[str], **kwargs) -> bool:
    """Run a subprocess command with error handling."""
    try:
        subprocess.run(command, check=True, **kwargs)
        return True
    except subprocess.CalledProcessError as e:
        print(f"Error running command: {e}")
        return False


def find_executable(name: str, fallback_paths: Tuple[str, ...] = ()) -> str:
    """Locate an external CLI tool on PATH or common platform fallback paths."""
    found = shutil.which(name)
    if found:
        return found
    for candidate in fallback_paths:
        if Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return name


# --- Translation Placeholder Updates ---
def extract_pot_file(directory: PathInput, pot_filename: PathInput) -> bool:
    """Extract strings from .py files into a .pot file using xgettext."""
    py_files = find_files(directory, (".py",))
    if not py_files:
        print("No Python files found to extract translatable strings from.")
        return False
    xgettext_bin = find_executable("xgettext", ("/usr/local/bin/xgettext", "/opt/homebrew/bin/xgettext"))
    success = run_subprocess(
        [
            xgettext_bin,
            "--language=Python",
            "--keyword=_",
            "--keyword=N_",
            "--output",
            str(pot_filename),
        ]
        + [str(path) for path in py_files]
    )
    if success:
        print(f"Extracted POT file: {pot_filename}")
    return success

def update_po_files(directory: PathInput, pot_filename: PathInput, lang: Optional[str] = None) -> bool:
    """Update .po files using msgmerge with the given .pot file."""
    success = True
    for po_file in find_files(directory, (".po",), lang):
        if run_subprocess(["msgmerge", "--update", str(po_file), str(pot_filename)]):
            delete_obsolete_po(po_file)
            print(f"Updated PO file: {po_file}")
            print(f"Cleaned inactive entries in {po_file}")
        else:
            success = False

        # Remove backup files created by msgmerge
        backup_file = Path(str(po_file) + "~")
        if backup_file.exists():
            try:
                backup_file.unlink()
            except FileNotFoundError:
                pass
    return success

def delete_obsolete_po(file_po: PathInput) -> None:
    """Remove obsolete entries from a `.po` file."""
    po = polib.pofile(str(file_po))
    obsolete_entries = [entry for entry in po if entry.obsolete]
    for entry in obsolete_entries:
        po.remove(entry)
    if obsolete_entries:
        po.save(str(file_po))

def delete_obsolete_ts(file_ts: PathInput) -> None:
    """Remove obsolete and vanished entries from a `.ts` file."""
    parser = etree.XMLParser(remove_blank_text=True)
    tree = etree.parse(str(file_ts), parser)
    root = tree.getroot()
    inactive_messages = root.xpath(
        '//message[translation[@type="obsolete" or @type="vanished"]]'
    )
    for message in inactive_messages:
        message.getparent().remove(message)
    tree.write(str(file_ts), encoding="utf-8", xml_declaration=True, pretty_print=True)

def run_pylupdate6(ts_files: List[PathInput]) -> bool:
    """Update Qt translation files from the Qt Designer sources.

    Args:
        ts_files: Paths of the Qt translation files to update or create.
    """
    ui_dir = Path(GUI_UI_DIR)
    ui_files = []
    if ui_dir.exists():
        ui_files = sorted(
            path.name
            for path in ui_dir.iterdir()
            if path.name.startswith("ui_") and path.name.endswith(".ui")
        )

    if not ui_files:
        print(f"No Qt Designer UI files found in {GUI_UI_DIR}.")
        return False

    command = ["pylupdate6"]
    for ts_file in ts_files:
        command.extend(["--ts", str(ts_file)])
    command.extend(ui_files)
    return run_subprocess(command, cwd=GUI_UI_DIR)

def update_qt_ts_files(lang: Optional[str] = None) -> None:
    """Update Qt .ts files using pylupdate6."""
    # Find all .ts files
    ts_files = []
    for directory in translation_dirs():
        if directory.exists():
            for path in directory.iterdir():
                if path.suffix == ".ts":
                    stem = path.stem
                    if len(stem) in (2, 3) and path.name not in ts_files:
                        ts_files.append(path.name)

    if lang:
        ts_files = [f for f in ts_files if Path(f).stem == lang]

    ts_paths = []
    for ts_file in ts_files:
        for directory in translation_dirs():
            ts_path = directory / ts_file
            if ts_path.exists():
                ts_paths.append(ts_path)
                break

    if not ts_paths:
        print("No Qt .ts files found to update.")
        return

    if not run_pylupdate6(ts_paths):
        return
    print("Updated ts translation files")

    # Clean inactive entries
    for ts_file in ts_files:
        for directory in translation_dirs():
            ts_path = directory / ts_file
            if ts_path.exists():
                delete_obsolete_ts(ts_path)
                print(f"Cleaned inactive entries in {ts_file}")

def update_translation_placeholders(language: Optional[str] = None) -> bool:
    """Update .pot, .po, and .ts files for all or a specific language."""
    project_root = Path(PROJECT_ROOT)
    pot_filename = project_root / "src" / "qualcoder" / "qualcoder.pot"
    if not extract_pot_file(project_root / "src" / "qualcoder", pot_filename):
        print("POT extraction failed; skipping PO/TS update.")
        return False
    success = update_po_files(I18N_DIR, pot_filename, language)
    success = update_po_files(OTHER_LANGS_DIR, pot_filename, language) and success
    update_qt_ts_files(language)
    return success

# --- New Language Placeholders ---
def create_new_language_placeholders(language: str) -> bool:
    """Create empty .po and .ts files for a new language in other_languages."""
    print(f"Creating placeholder files for language: {language}")
    other_langs_dir = Path(OTHER_LANGS_DIR)
    other_langs_dir.mkdir(parents=True, exist_ok=True)

    new_po_file = other_langs_dir / f"{language}.po"
    new_ts_file = other_langs_dir / f"{language}.ts"
    for existing_file in (new_po_file, new_ts_file):
        if existing_file.exists():
            print(f"Error: {existing_file} already exists; refusing to overwrite it.")
            return False

    with open(new_po_file, "w", encoding="utf-8") as f:
        f.write(
            'msgid ""\n'
            'msgstr ""\n'
            '"Content-Type: text/plain; charset=UTF-8\\n"\n'
            '"Content-Transfer-Encoding: 8bit\\n"\n'
        )
    print(f"Created .po file: {new_po_file}")

    # Create the .ts file with pylupdate6
    if not Path(GUI_UI_DIR).exists():
        print(f"Error: {GUI_UI_DIR} does not exist.")
        return False

    if not run_pylupdate6([new_ts_file]):
        return False
    print(f"Created/updated .ts file: {new_ts_file}")

    if not update_translation_placeholders(language):
        return False
    print("New placeholder files created.")
    return True

# --- Compilation ---
def confirm_action(prompt: str) -> bool:
    """Ask for confirmation; return False when input is unavailable."""
    try:
        answer = input(prompt)
    except EOFError:
        print("\nNo input available; skipping.")
        return False
    return answer.strip().lower() in ("y", "yes")

def recompile_translation(language: Optional[str] = None) -> None:
    """Compile .po to .mo and .ts to .qm files."""
    languages = filter_languages(language, get_all_languages())
    if language and not languages:
        return
    directories = translation_dirs()

    # GETTEXT: .po -> .mo
    for lang in languages:
        for directory in directories:
            po_file = directory / f"{lang}.po"
            mo_file = directory / f"{lang}.mo"
            if po_file.exists():
                if not mo_file.exists() or (
                    po_file.stat().st_mtime > mo_file.stat().st_mtime
                ):
                    if confirm_action(f'Do you want to create/update "{mo_file}"? (y/n)'):
                        polib.pofile(str(po_file)).save_as_mofile(str(mo_file))
                        print(f"{mo_file} has been updated.")
                    else:
                        print(f'Skipping "{mo_file}".')

    # QT: .ts -> .qm
    lrelease_bin = find_executable("lrelease", ("/usr/lib/qt6/bin/lrelease", "/usr/local/bin/lrelease"))
    for lang in languages:
        for directory in directories:
            ts_file = directory / f"{lang}.ts"
            qm_file = directory / f"{lang}.qm"
            if ts_file.exists():
                if not qm_file.exists() or (
                    ts_file.stat().st_mtime > qm_file.stat().st_mtime
                ):
                    if confirm_action(f'Do you want to create/update "{qm_file}"? (y/n)'):
                        run_subprocess([lrelease_bin, str(ts_file), "-qm", str(qm_file)])
                        print(f"{qm_file} has been updated.")
                    else:
                        print(f'Skipping "{qm_file}".')

    # Cleanup .po~ files
    for directory in directories:
        if directory.exists():
            for path in directory.rglob("*.po~"):
                try:
                    path.unlink()
                    print(f"Deleted {path.name}")
                except FileNotFoundError:
                    pass

# --- Translation Status Analysis ---
def generate_progress_bar(translated_percent: float, partial_percent: float) -> str:
    """Generate a 10-character ASCII progress bar."""
    total_squares = 10
    translated = min(total_squares, int(round(translated_percent / 10)))
    partial = min(total_squares - translated, int(round(partial_percent / 10)))
    untranslated = total_squares - translated - partial
    return "[" + "#" * translated + "-" * partial + " " * untranslated + "]"

def analyze_translation_file(file_path: PathInput, file_type: str) -> Dict[str, Any]:
    """Analyze a .po or .ts file and return translation statistics."""
    stats: Dict[str, Any] = {"error": None, "missing": False}
    file_path = Path(file_path)
    if not file_path.exists():
        stats["missing"] = True
        return stats

    try:
        if file_type == "po":
            po = polib.pofile(str(file_path))
            total = len(po)
            translated = sum(1 for entry in po if entry.translated())
            partial = sum(1 for entry in po if "fuzzy" in entry.flags)
            stats.update({
                "total": total,
                "translated": translated,
                "partial": partial,
                "untranslated": max(0, total - translated - partial),
            })
        elif file_type == "ts":
            parser = etree.XMLParser(remove_blank_text=True)
            tree = etree.parse(str(file_path), parser)
            root = tree.getroot()
            messages = root.xpath("//message")
            stats.update({
                "total": len(messages),
                "translated": len(root.xpath(
                    '//message[translation and not(translation[@type="unfinished"]) and not(translation[@type="obsolete"])]'
                )),
                "partial": len(root.xpath('//message[translation[@type="obsolete"]]')),
                "untranslated": len(root.xpath(
                    '//message[not(translation) or translation[@type="unfinished"]]'
                )),
            })
    except Exception as e:
        stats["error"] = str(e)
    return stats

def analyze_translation_status(language: Optional[str] = None) -> str:
    """Generate a LANGUAGES_REPORT.md with translation status."""
    language_names = {
        "de": "Deutsch", "en": "English", "es": "Español", "fr": "Français", "ht": "Kreyòl ayisyen",
        "it": "Italiano", "ja": "日本語", "pt": "Português", "ro": "Română",
        "sv": "Svenska", "zh": "中文", "eu": "Euskara", "eo": "Esperanto", "oc": "Occitan", "fa": "فارسی",
    }

    # Collect languages
    all_languages = {}
    official_dir, community_dir = translation_dirs()
    for directory, status in [(official_dir, "officially maintained"), (community_dir, "community maintained")]:
        if not directory.exists():
            continue
        for path in directory.rglob("*"):
            if not path.is_file():
                continue
            stem = path.stem
            if len(stem) in (2, 3) and stem not in all_languages:
                all_languages[stem] = {"source": directory, "status": status}

    # Filter by language
    if language and language in all_languages:
        all_languages = {language: all_languages[language]}
    elif language:
        print(f"Error: unknown language '{language}'.")
        return ""

    # Generate report
    markdown_lines = [
        "# Translation Status Report\n",
        "",
        "Legend:",
        "- #: fully translated",
        "- -: partially translated (fuzzy/obsolete)",
        "- (space): untranslated",
        "- Missing/Error: file missing or unreadable",
        "",
        "| Language | Progress | Status |",
        "|----------|----------|--------|",
    ]

    for lang, lang_info in all_languages.items():
        source_dir = lang_info["source"]
        gettext_stats = analyze_translation_file(source_dir / f"{lang}.po", "po")
        qt_stats = analyze_translation_file(source_dir / f"{lang}.ts", "ts")
        status = lang_info["status"]

        if lang_info["status"] == "community maintained":
            lang_display = f"[{language_names.get(lang, lang)}](https://github.com/ccbogel/QualCoder/raw/refs/heads/master/other_languages/{lang}.zip) ({lang})"
        else:
            lang_display = f"{language_names.get(lang, lang)} ({lang})"

        # Handle Gettext
        if gettext_stats.get("missing") or gettext_stats.get("error"):
            gettext_total = gettext_translated = gettext_partial = 0
        else:
            gettext_total = gettext_stats["total"]
            gettext_translated = gettext_stats["translated"]
            gettext_partial = gettext_stats["partial"]

        # Handle Qt
        if qt_stats.get("missing") or qt_stats.get("error"):
            qt_total = qt_translated = qt_partial = 0
        else:
            qt_total = qt_stats["total"]
            qt_translated = qt_stats["translated"]
            qt_partial = qt_stats["partial"]

        # Combined stats
        total_entries = gettext_total + qt_total
        total_translated = gettext_translated + qt_translated
        total_partial = gettext_partial + qt_partial
        percent_complete = (total_translated / total_entries * 100) if total_entries > 0 else 0
        percent_partial = (total_partial / total_entries * 100) if total_entries > 0 else 0

        progress_bar = generate_progress_bar(percent_complete, percent_partial)
        markdown_lines.append(
            f"| {lang_display} | {progress_bar} {percent_complete:.1f}% ({total_translated}/{total_entries}) | {status} |"
        )

    markdown_lines.extend(["", "---", "> **Note:** Run `--status` to update this report."])

    # Write report
    output_path = Path(PROJECT_ROOT) / "LANGUAGES_REPORT.md"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(markdown_lines))
    print(f"Translation status report generated: {output_path}")
    return str(output_path)

# --- Translation Checks ---
_PERCENT_SPEC_RE = re.compile(
    r"%(?:\((?P<key>[^)]*)\))?"
    r"(?P<flags>[-+ #0]*)"
    r"(?P<width>[0-9]+|\*)?"
    r"(?P<precision>\.(?:[0-9]+|\*))?"
    r"(?P<length>[hlL])?"
    r"(?P<conversion>[diouxXeEfFgGcrsa])"
)
_PERCENT_CANDIDATE_RE = re.compile(
    r"%(?:\([^)]*\))?[-+ #0]*(?:[0-9]+|\*)?(?:\.(?:[0-9]+|\*))?[hlL]?[a-zA-Z]?"
)
_QT_PLACEHOLDER_RE = re.compile(r"%(?:L[1-9][0-9]?|[1-9][0-9]?)(?![0-9])|%n\b")


def _canonical_field_name(name: str) -> Optional[str]:
    if not name:
        return None
    root_end = len(name)
    for index, char in enumerate(name):
        if char in ".[":
            root_end = index
            break
    root = name[:root_end]
    if not root:
        return None
    if root.isdigit():
        try:
            root = str(int(root))
        except ValueError:
            return None
    elif not root.isidentifier() and any(
        char.isspace() or char in "\"'{}[],:" for char in root
    ):
        return None
    result = root
    position = root_end
    while position < len(name):
        if name[position] == ".":
            position += 1
            start = position
            while position < len(name) and name[position] not in ".[":
                if name[position] in "]}":
                    return None
                position += 1
            attribute = name[start:position]
            if not attribute or any(
                char.isspace() or char in "\"'[]{}" for char in attribute
            ):
                return None
            result += "." + attribute
        elif name[position] == "[":
            end = name.find("]", position + 1)
            if end == -1:
                return None
            index = name[position + 1:end]
            if not index or "[" in index or "]" in index:
                return None
            if index.isdigit():
                try:
                    index = str(int(index))
                except ValueError:
                    return None
            result += "[" + index + "]"
            position = end + 1
        else:
            return None
    return result


def _is_positional_field(name: str) -> bool:
    root_end = len(name)
    for index, char in enumerate(name):
        if char in ".[":
            root_end = index
            break
    return name[:root_end].isdigit()


def _brace_fields(text: str) -> Optional[tuple]:
    """Return canonical replacement fields, including nested format specifications."""
    auto_index = 0

    def parse_template(template: str) -> tuple:
        nonlocal auto_index
        tokens = []
        for literal, name, format_spec, conversion in string.Formatter().parse(template):
            if literal:
                tokens.append(("literal", literal))
            if name is None:
                continue
            if conversion not in (None, "r", "s", "a"):
                raise ValueError
            if name == "":
                name = str(auto_index)
                auto_index += 1
            name = _canonical_field_name(name)
            if name is None:
                raise ValueError
            nested = parse_template(format_spec) if format_spec else ()
            tokens.append(("field", (name, conversion, nested)))
        return tuple(tokens)

    try:
        tokens = parse_template(text)
    except ValueError:
        return None
    return tuple(token[1] for token in tokens if token[0] == "field")


def _brace_fields_equal(source: tuple, translated: tuple) -> bool:
    source_positional = tuple(field for field in source if _is_positional_field(field[0]))
    translated_positional = tuple(field for field in translated if _is_positional_field(field[0]))
    source_named = Counter(field for field in source if not _is_positional_field(field[0]))
    translated_named = Counter(field for field in translated if not _is_positional_field(field[0]))
    return source_positional == translated_positional and source_named == translated_named


def _format_brace_field(field: tuple) -> str:
    name, conversion, spec = field
    result = name + (("!" + conversion) if conversion else "")
    if spec:
        result += ":" + "".join(
            token[1] if token[0] == "literal" else "{" + _format_brace_field(token[1]) + "}"
            for token in spec
        )
    return result


def _normalize_percent_spec(spec: str) -> tuple:
    match = _PERCENT_SPEC_RE.fullmatch(spec)
    if match is None:
        return None, "", "", "", "invalid:" + spec
    key = match.group("key")
    flags = set(match.group("flags"))
    width = match.group("width") or ""
    precision = match.group("precision") or ""
    conversion = match.group("conversion")
    if conversion in "iu":
        conversion = "d"
    if width.isdigit():
        width = str(int(width))
    if precision.startswith(".") and precision[1:].isdigit():
        precision = "." + str(int(precision[1:]))
    if conversion in "srac":
        flags -= set("#0+ ")
    else:
        if conversion in "diu" or (conversion in "eEfF" and precision not in (".0", ".*")):
            flags.discard("#")
        if not width or "-" in flags:
            flags.discard("0")
        if "+" in flags:
            flags.discard(" ")
    if not width:
        flags.discard("-")
        flags.discard("0")
    normalized_flags = "".join(flag for flag in "-+ #0" if flag in flags)
    return key, normalized_flags, width, precision, conversion


def _percent_specs(text: str) -> list[str]:
    specs = []
    position = 0
    while position < len(text):
        if text[position] != "%":
            position += 1
            continue
        if position + 1 < len(text) and text[position + 1] == "%":
            position += 2
            continue
        match = _PERCENT_CANDIDATE_RE.match(text, position)
        if match is None:
            position += 1
            continue
        specs.append(match.group(0))
        position = match.end()
    return specs


def _percent_placeholder_problem(msgid: str, msgstr: str) -> str:
    source_specs = _percent_specs(msgid)
    translated_specs = _percent_specs(msgstr)
    source_normalized = [_normalize_percent_spec(spec) for spec in source_specs]
    translated_normalized = [_normalize_percent_spec(spec) for spec in translated_specs]
    named = any(spec[0] is not None for spec in source_normalized + translated_normalized)
    if named:
        equal = Counter(source_normalized) == Counter(translated_normalized)
    else:
        equal = source_normalized == translated_normalized
    if not equal:
        return f"expected {source_specs}, found {translated_specs}"
    return ""


def _qt_placeholders(text: str) -> Counter:
    placeholders = Counter()
    position = 0
    while position < len(text):
        if text[position] != "%":
            position += 1
            continue
        if position + 1 < len(text) and text[position + 1] == "%":
            position += 2
            continue
        match = _QT_PLACEHOLDER_RE.match(text, position)
        if match is None:
            position += 1
            continue
        placeholders[match.group(0)] += 1
        position = match.end()
    return placeholders


def _qt_placeholder_problem(source: str, translation: str) -> str:
    source_placeholders = _qt_placeholders(source)
    translated_placeholders = _qt_placeholders(translation)
    if source_placeholders != translated_placeholders:
        expected = sorted(source_placeholders.elements())
        found = sorted(translated_placeholders.elements())
        return f"expected {expected}, found {found}"
    return ""


def _ts_placeholder_problem(source, translation) -> str:
    source_text = "".join(source.itertext())
    forms = translation.findall("numerusform")
    if forms:
        for form in forms:
            problem = _qt_placeholder_problem(source_text, "".join(form.itertext()))
            if problem:
                return problem
        return ""
    return _qt_placeholder_problem(source_text, "".join(translation.itertext()))


def find_placeholder_problem(msgid: str, msgstr: str, flags: Tuple[str, ...] = ()) -> str:
    """Describe how the placeholders of a translation differ from its source, or return "".

    A lost or renamed placeholder hides information or raises an error at runtime.
    """
    source_fields = _brace_fields(msgid)
    if source_fields:
        translated_fields = _brace_fields(msgstr)
        if translated_fields is None:
            return "invalid braces"
        if not _brace_fields_equal(source_fields, translated_fields):
            expected = sorted(_format_brace_field(field) for field in source_fields)
            found = sorted(_format_brace_field(field) for field in translated_fields)
            return f"expected {expected}, found {found}"

    if "python-format" in flags:
        return _percent_placeholder_problem(msgid, msgstr)
    return ""


def check_translations(language: Optional[str] = None) -> str:
    """Check .po and .ts files for errors and generate a report."""
    print("\n--- Starting translation check ---")
    issues = []
    languages_to_check = filter_languages(language, get_all_languages())
    if language and not languages_to_check:
        return ""

    # Check .po files
    for directory in translation_dirs():
        if not directory.exists():
            continue
        for po_file in find_files(directory, (".po",)):
            lang = po_file.stem
            if lang not in languages_to_check:
                continue
            try:
                po = polib.pofile(str(po_file))
                for entry in po:
                    if not entry.translated():
                        issues.append(f"[PO] {lang}: Untranslated entry -> '{entry.msgid}'")
                    if "fuzzy" in entry.flags:
                        issues.append(f"[PO] {lang}: Fuzzy entry -> '{entry.msgid}'")
                    if entry.msgstr and not entry.obsolete:
                        problem = find_placeholder_problem(entry.msgid, entry.msgstr, tuple(entry.flags))
                        if problem:
                            issues.append(f"[PO] {lang}: Placeholder mismatch ({problem}) -> '{entry.msgid}'")
            except Exception as e:
                issues.append(f"[PO] {lang}: Error reading file -> {str(e)}")

    # Check .ts files
    for directory in translation_dirs():
        if not directory.exists():
            continue
        for ts_file in find_files(directory, (".ts",)):
            lang = ts_file.stem
            if lang not in languages_to_check:
                continue
            try:
                parser = etree.XMLParser(remove_blank_text=True)
                tree = etree.parse(str(ts_file), parser)
                root = tree.getroot()
                for message in root.xpath("//message"):
                    source = message.find("source")
                    translation = message.find("translation")
                    source_text = "".join(source.itertext()) if source is not None else ""
                    translation_text = "".join(translation.itertext()) if translation is not None else ""
                    if source is not None and translation is None:
                        issues.append(f"[TS] {lang}: Missing translation for -> '{source_text}'")
                    elif translation is not None:
                        if not translation_text.strip():
                            issues.append(f"[TS] {lang}: Empty translation for -> '{source_text}'")
                        if translation.get("type") == "unfinished":
                            issues.append(f"[TS] {lang}: Unfinished translation for -> '{source_text}'")
                        if source is not None and translation_text.strip():
                            problem = _ts_placeholder_problem(source, translation)
                            if problem:
                                issues.append(f"[TS] {lang}: Placeholder mismatch ({problem}) -> '{source_text}'")
            except Exception as e:
                issues.append(f"[TS] {lang}: Error reading file -> {str(e)}")

    if not issues:
        print("No issues detected in translation files.")
        return ""

    print("\n--- Detected Issues ---")
    for issue in issues:
        print(f"ERROR: {issue}")

    report_path = Path(PROJECT_ROOT) / "TRANSLATION_CHECK_REPORT.txt"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(issues))
    print(f"\nReport saved to: {report_path}")
    return str(report_path)

# --- Zip Creation ---
def zip_language_files(language: Optional[str] = None) -> None:
    """Zip .mo, .qm, and .txt files for languages in other_languages."""
    other_langs_dir = Path(OTHER_LANGS_DIR)
    if not other_langs_dir.exists():
        print(f"Directory {OTHER_LANGS_DIR} does not exist.")
        return

    languages = []
    for path in other_langs_dir.iterdir():
        stem = path.stem
        if len(stem) in (2, 3) and stem not in languages:
            languages.append(stem)

    if language:
        if language in languages:
            languages = [language]
        else:
            print(f"Language {language} not found in {OTHER_LANGS_DIR}")
            return

    for lang in languages:
        files_to_zip = [
            path.name
            for path in other_langs_dir.iterdir()
            if path.name.startswith(f"{lang}.") and path.name.endswith((".mo", ".qm", ".txt"))
        ]
        if not files_to_zip:
            print(f"No files found for language {lang}")
            continue

        zip_path = other_langs_dir / f"{lang}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            for file in files_to_zip:
                zipf.write(other_langs_dir / file, file)
                print(f"Added {file} to {zip_path}")
        print(f"Created zip file: {zip_path}")

# --- CLI and Main ---
def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Update, compile, and check QualCoder translation files."
    )
    parser.add_argument("--update", action="store_true",
                        help="Update language placeholders for .po and .ts files (i18n and other_languages).")
    parser.add_argument("--compile", action="store_true",
                        help="Compile .po to .mo and .ts to .qm files (i18n and other_languages).")
    parser.add_argument("--zip", action="store_true",
                        help="Zip .mo, .qm, and .txt files in other_languages directory.")
    parser.add_argument("--status", action="store_true",
                        help="Generate LANGUAGES_REPORT.md with translation status.")
    parser.add_argument("--check", action="store_true",
                        help="Check translation files for errors.")
    parser.add_argument("--create", action="store_true",
                        help="Create placeholder files for a new language (use 2-3 letter ISO639 codes).")
    parser.add_argument("--lang", metavar="LANG",
                        help="Specify a language code (e.g., 'fr', 'es').")
    return parser

def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.create and not args.lang:
        parser.error("--create requires --lang LANG")

    if not any([args.update, args.compile, args.zip, args.status, args.check, args.create]):
        parser.print_help()
        return 0 if len(sys.argv) < 2 else 2

    if args.lang is not None and not args.create and args.lang not in get_all_languages():
        print(f"Error: unknown language '{args.lang}'.")
        return 2

    if args.create:
        return 0 if create_new_language_placeholders(args.lang) else 1
    if args.update:
        return 0 if update_translation_placeholders(args.lang) else 1
    if args.compile:
        recompile_translation(args.lang)
        zip_language_files(args.lang)  # Auto-zip after compile
    elif args.status:
        analyze_translation_status(args.lang)
    elif args.zip:
        zip_language_files(args.lang)
    elif args.check:
        check_translations(args.lang)
    return 0

if __name__ == "__main__":
    sys.exit(main())

