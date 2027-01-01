"""
Unified place for the logger to come from

---

This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Author: Alberto Antonio Rebonatto Neto (BetoNetu)
https://github.com/ccbogel/QualCoder
https://qualcoder-org.github.io
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

import logging
from datetime import datetime
from pathlib import Path
from sys import stderr

_THIS_FILE=Path(__file__)
ROOT=_THIS_FILE.parent.parent.parent.parent.parent
"""Project root"""

log_dir=ROOT/"log"
log_dir.mkdir(exist_ok=True)
date_time=datetime.now().strftime("%Y-%m-%d.%H.%M.%S")
log_path=log_dir/f'appimage-{date_time}.log'

def setup_logger(name: str, logfile: str | Path, level: int = logging.INFO) -> logging.Logger:
    """Logger that writes to both stderr and a file."""
    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Don't add handlers twice if this is called more than once
    if logger.handlers:
        return logger

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    fh = logging.FileHandler(logfile, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    sh = logging.StreamHandler(stderr)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    return logger

logger=setup_logger("qc-appimage-builder",log_path)