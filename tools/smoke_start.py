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

"""Start a built QualCoder executable and check that it comes up.

Used by the release workflow after packaging. Starts the program offscreen with a
throwaway home folder, waits, and fails if the process exited early or the QualCoder log
contains a traceback.

    python tools/smoke_start.py path/to/QualCoder[.exe] [--seconds 30]
"""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("executable")
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("args", nargs="*", help="extra arguments, e.g. --appimage-extract-and-run")
    opts = parser.parse_args()

    home = Path(tempfile.mkdtemp(prefix="qc_smoke_home_"))
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), QT_QPA_PLATFORM="offscreen")
    proc = subprocess.Popen([opts.executable, *opts.args], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + opts.seconds
    while time.monotonic() < deadline and proc.poll() is None:
        time.sleep(1)
    alive = proc.poll() is None
    if alive:
        proc.kill()
    output = proc.communicate(timeout=30)[0].decode("utf-8", "replace")
    log_file = home / ".qualcoder" / "QualCoder.log"
    log = log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""
    settings_created = log_file.parent.exists()
    shutil.rmtree(home, ignore_errors=True)

    print(output[-3000:])
    print("--- QualCoder.log ---")
    print(log[-3000:] or "(no log written)")
    if not alive:
        print(f"FAIL: process exited after less than {opts.seconds} s (code {proc.returncode})")
        return 1
    if "Traceback" in log:
        print("FAIL: traceback in QualCoder.log")
        return 1
    if not settings_created:
        print("FAIL: the program never created its settings folder")
        return 1
    print(f"OK: still running after {opts.seconds} s, no traceback in the log")
    return 0


if __name__ == "__main__":
    sys.exit(main())
