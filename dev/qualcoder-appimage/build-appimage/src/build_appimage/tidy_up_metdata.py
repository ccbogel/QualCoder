import logging
import sys
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.etree.ElementTree import Element, ElementTree

from .logger import logger

_TODAY=datetime.now().strftime("%Y-%m-%d")
"""Today's date"""
_THIS_FILE=Path(__file__)
_ROOT=_THIS_FILE.parent.parent.parent.parent.parent.parent
"""Project root"""
_METADATA_FILE=_THIS_FILE.parent.parent.parent/"io.github.ccbogel.qualcoder.appdata.xml"

def tidy_up_metadata(logger:logging.Logger=logger) -> int:
    if not _METADATA_FILE.exists():
        logger.error(f"Metdata file ({_METADATA_FILE}) not found")
        return 1
    logger.info(f"Metdata file found at {_METADATA_FILE}")
    tree: ElementTree[Element[str]]= ET.parse(_METADATA_FILE)
    root: Element[str]=tree.getroot()
    _releases=root.find("releases")
    if _releases is None:
        logger.error("No <releases> block find in _METADATA_FILE!")
        logger.info("Aborting...")
        return 1
    release_list=_releases.findall("release")
    
    # Keep only the latest five entries
    if len(release_list) >= 5:
        logger.warning("More then 5 <release> detecting stripping the oldest")
        for n in range(5,len(release_list)+1):
            release_list.pop(n)
    



    return 0

def _main()->int:
    return  tidy_up_metadata()

if __name__ == "__main__":
    sys.exit(_main())