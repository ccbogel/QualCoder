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

"""Run upstream QualCoder's tests and compare them with the known failures.

Each test file runs in its own pytest process, because some upstream tests crash the
interpreter on some platforms and would otherwise take the rest of the suite down.
The run fails only for failures that are not listed in tests/upstream_known_failures.txt,
so fork changes cannot break upstream behaviour unnoticed while upstream's own broken
tests stay visible but do not block.

    uv run python tools/run_upstream_tests.py            # all tests/test_*.py
    uv run python tools/run_upstream_tests.py --list-only   # print current failures in list format
"""

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

REPO = Path(__file__).resolve().parents[1]
KNOWN_FILE = REPO / "tests" / "upstream_known_failures.txt"
PLATFORM = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")


def load_known(path: Path) -> set[str]:
    """Known failures that apply to this platform.

    Format: one test id per line, optionally followed by platforms in brackets,
    e.g. `tests/test_x.py::TestA::test_b  [macos, windows]`. `#` starts a comment.
    A whole file that crashes is written as `tests/test_x.py::CRASH`.
    """
    known = set()
    if not path.exists():
        return known
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        test_id, _sep, rest = line.partition("[")
        platforms = {p.strip() for p in rest.rstrip("]").split(",") if p.strip()}
        if not platforms or PLATFORM in platforms:
            known.add(test_id.strip())
    return known


def run_file(test_file: Path, tmp: Path) -> tuple[set[str], int, bool]:
    """Return (failed test ids, number of tests run, crashed)."""
    junit = tmp / (test_file.stem + ".xml")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(test_file.relative_to(REPO)), "-q",
         f"--junitxml={junit}", "-o", "junit_family=xunit2"],
        cwd=REPO, capture_output=True, text=True)
    rel = test_file.relative_to(REPO).as_posix()
    if not junit.exists():
        # The interpreter died before pytest wrote its report. If pytest's summary line
        # was printed without failures, the tests passed and only the teardown crashed.
        summary = re.findall(r"=+ (.*?) in [\d.]+s", proc.stdout)
        counts = dict((k, int(n)) for n, k in re.findall(r"(\d+) (passed|failed|errors?)", summary[-1])) \
            if summary else {}
        if counts.get("passed") and not counts.get("failed") and not counts.get("error") \
                and not counts.get("errors"):
            return set(), counts["passed"], True
        return {f"{rel}::CRASH"}, 0, True
    failed, total = set(), 0
    for case in ET.parse(junit).getroot().iter("testcase"):
        total += 1
        if case.find("failure") is not None or case.find("error") is not None:
            name = case.get("name", "")
            classname = case.get("classname", "")
            parts = classname.split(".")
            # classname is 'tests.test_x.TestClass' or 'tests.test_x'
            cls = parts[-1] if parts and parts[-1].startswith("Test") else ""
            test_id = f"{rel}::{cls}::{name}" if cls else f"{rel}::{name}"
            if not name:  # collection error
                test_id = f"{rel}::COLLECTION"
            failed.add(test_id)
    # A non-zero exit with all tests passed means a crash at interpreter exit
    crashed_at_exit = proc.returncode < 0 and not failed
    return failed, total, crashed_at_exit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("files", nargs="*", help="test files (default: tests/test_*.py)")
    parser.add_argument("--list-only", action="store_true", help="print failures in list format")
    args = parser.parse_args()
    files = [REPO / f for f in args.files] or sorted((REPO / "tests").glob("test_*.py"))
    known = load_known(KNOWN_FILE)
    all_failed, total, exit_crashes = set(), 0, []
    with tempfile.TemporaryDirectory() as tmp:
        for test_file in files:
            failed, count, crashed = run_file(test_file, Path(tmp))
            total += count
            all_failed |= failed
            if crashed and not failed:
                exit_crashes.append(test_file.relative_to(REPO).as_posix())
            status = "ok" if not failed else f"{len(failed)} failing"
            print(f"{test_file.relative_to(REPO).as_posix():55} {count:4} tests  {status}"
                  + ("  (crash at exit)" if crashed and not failed else ""), flush=True)
    if args.list_only:
        print("\n# platform:", PLATFORM)
        for test_id in sorted(all_failed):
            print(f"{test_id}  [{PLATFORM}]")
        return 0
    new = sorted(all_failed - known)
    fixed = sorted(k for k in known if k not in all_failed
                   and any(k.startswith(f.relative_to(REPO).as_posix()) for f in files))
    print(f"\n{total} tests on {PLATFORM}: {len(all_failed)} failing, {len(all_failed & known)} of them known.")
    for name in exit_crashes:
        print(f"note: {name} passed but the interpreter crashed at exit")
    for test_id in fixed:
        print(f"note: known failure now passes, remove it from the list: {test_id}")
    for test_id in new:
        print(f"NEW FAILURE: {test_id}")
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main())
