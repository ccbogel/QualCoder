import logging
from datetime import datetime
from pathlib import Path
from sys import stderr

_THIS_FILE=Path(__file__)
ROOT=_THIS_FILE.parent.parent.parent.parent.parent.parent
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