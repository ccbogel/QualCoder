"""
Metadata update/addition inside the appimage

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
import re
import sys
import tomllib
from datetime import datetime
from pathlib import Path
from textwrap import dedent
from typing import Any, Literal
from xml.etree import ElementTree as ET

from packaging.version import Version

_THIS_FILE=Path(__file__)
_ROOT=_THIS_FILE.parent.parent.parent.parent.parent
"""Project root"""

def create_new_version_on_metadata(logger:logging.Logger|None=None) -> int:
    """Update AppStream metadata with the current project version."""
    _TODAY=datetime.now().strftime("%Y-%m-%d")
    """Today's date"""

    if logger is not None:
        print("Using logger")
    else:
        print("Printing only")

    _METADATA_FILE=_THIS_FILE.parent.parent.parent/"org.qualcoder.QualCoder.appdata.xml"
    _print_or_log("Starting metdata Update","info",logger)
    _print_or_log("Finding pyproject.toml","info",logger)
    pyproject=_ROOT/"pyproject.toml"
    if pyproject.exists():
        with open(pyproject,"rb") as toml_file:
                pyptoject_data: dict[str, Any]= tomllib.load(toml_file,parse_float=str)

        _ver:str=pyptoject_data["project"]["version"]
    else:
        _print_or_log(f"pyproject.toml not found at {pyproject}","error",logger=logger)
        _print_or_log("Aborting...","info",logger=logger)
        return 1
    
    if not _METADATA_FILE.exists():
        _print_or_log(f"Metdata file ({_METADATA_FILE}) not found",value="error",logger=logger)
        return 1

    _print_or_log(f"Metdata file found at {_METADATA_FILE}",value="info",logger=logger)
    tree: ET.ElementTree[ET.Element[str]]= ET.parse(_METADATA_FILE)
    root: ET.Element[str]=tree.getroot()
    _releases=root.find("releases")
    if _releases is None:
        _print_or_log(f"No <releases> block find in {_METADATA_FILE}!",value="error",logger=logger)
        _print_or_log("Aborting...",value="info",logger=logger)
        return 1
    release_list = _releases.findall("release")
    
    if not release_list:
        _print_or_log("No existing releases found in metadata",value="error",logger=logger)
        return 1
    
    # Keep only the latest five entries
    if len(release_list) > 5:
        _print_or_log("WARNING: More than 5 <release> entries detected; stripping the oldest",value="warning",logger=logger)
        for release in release_list[:-5]:
            _releases.remove(release)

    if (most_recent_ver_on_xml := release_list[0].get("version",None)) is None:
        _print_or_log("No result on the version field of the most recent <release>","error",logger)
        _print_or_log("The XML is probably malformated. Please fix it manually","error",logger)
        _print_or_log("Aborting...",value="info",logger=logger)
        return 1

    if Version(_ver) <= Version(most_recent_ver_on_xml):
        _print_or_log("Proposed version already on the XML",value="warning",logger=logger)
        _print_or_log("Aborting...",value="info",logger=logger)
        return 0 # Since the entry is already on file its not an error per se

    new_release_dict: dict[str, str]= {
        "version": _ver,
        "date": _TODAY
    }

    new_release = ET.Element("release", new_release_dict)

    description = ET.SubElement(new_release, "description")
    paragraph = ET.SubElement(description, "p")
    paragraph.text = f"QualCoder Version {_ver}"

    ul = ET.SubElement(description, "ul")

    # Maybe There's a way to add better ones?
    release_notes_in_bullet_form_as_list=fetch_items_from_road_map(_ver)
    if release_notes_in_bullet_form_as_list is None:
        _print_or_log(f"No release goals for {_ver} in docs/ROADMAP.md adding dummy ones",value="warning",logger=logger)
        release_notes_in_bullet_form_as_list=["foo","bar","tar","cat","dog"]
    
    for item in release_notes_in_bullet_form_as_list:
        li = ET.SubElement(ul, "li")
        markdown_to_xml(li, item)

    ET.indent(tree, space="  ")
    
    #Adds new relese at the top
    _releases.insert(0,new_release)

    tree.write(
        file_or_filename=_METADATA_FILE,
        encoding="utf_8",
        xml_declaration=True,
        method="xml")
    _print_or_log(f"""The following block:
<release version:"{_ver}" date="{_TODAY}">
  <description>
    <p>{paragraph.text}</p>
      <ul>
          {_format_li_items_str(
              release_notes_in_bullet_form_as_list
          )}
      </ul>
  </description>
</release>""",
value="info",
logger=logger
)
    fomrat_metadata_file(_METADATA_FILE,_ver,_TODAY,logger)
    return 0

def _format_li_items_str(li_items:list[str]) -> str:
    return "\n".join(
        f"    <li>{item}</li>"
        for item in li_items
    )

def fomrat_metadata_file(_METADATA_FILE:Path,_ver:str,_TODAY:str,logger:logging.Logger|None)->None:
    """
    xml tree do not format the xml file with proper indentation
    So I manually added it to fi it
    """
    with open(_METADATA_FILE,"r") as r:
        file_str: str=r.read()
        _print_or_log("Formatting...")
    file_str=file_str.replace("><",">\n\t<").replace("</a>\n\t</li>","</a></li>")
    file_str=file_str.replace("</release>","\t</release>")
    file_str=file_str.replace("<release ","\t<release ")
    file_str=file_str.replace(
        f"\t<release version=\"{_ver}\" date=\"{_TODAY}\">",
        f"<release version=\"{_ver}\" date=\"{_TODAY}\">",
        1
    )
    file_str=file_str.replace("\t<description>","\t\t\t<description>")
    file_str=file_str.replace("\t</description>","\t\t\t</description>")
    file_str=file_str.replace("\t<p>","\t\t\t\t<p>")
    file_str=file_str.replace("\t<ul>","\t\t\t\t\t<ul>")
    file_str=file_str.replace("\t</ul>","\t\t\t\t\t</ul>")
    file_str=file_str.replace("\t<li>","\t\t\t\t\t\t<li>")

    # Add header comment below xml mark
    file_str=file_str.replace(
        "<?xml version='1.0' encoding='utf_8'?>",
        dedent(
            """<?xml version='1.0' encoding='utf_8'?>
            <!--
            The AppStream metadata for building QualCoder AppImage
            ===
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
            
            ===
            Notes (here because stdlib.xmltree throws away all comments):
            a) The <id> tag MUST be a reverse DNS as per the AppImage specification
            b) The AppImage Specification notes that <id> MUST NOT HAVE ".desktop".
            However appimagetool (the backend which many tools that build appimage 
            use) is notoriously inconstant and during testing the build only did not fail 
            with id = desktop-id
            c) The pedantic error it might happen is because I have QualCoder instead of QualCoder
            in the id (org.qualcoder.QualCoder) 
             - Beto/Alberto
            -->"""))

    with open(_METADATA_FILE,"w") as w:
        w.write(file_str)
    _print_or_log("XML Formated!",value="info",logger=logger)

def markdown_to_xml(parent: ET.Element, text: str) -> None:
    """Convert Markdown links into plain text for AppStream."""

    pattern = re.compile(r"\[([^\]]+)\]\(https?://[^)]+\)")

    text = pattern.sub(r"\1", text)

    parent.text = text

# ROADMAP was the only reliable file that I found that had any info
# about the "RELEASE notes" thats easily parsable. Maybe another one can
# be built with a standart name between releases
def fetch_items_from_road_map(section: str) -> list[str]|None:
    """Reads docs/ROADMAP.md to have an idea to """
    roadmap_md=_ROOT/"docs"/"ROADMAP.md"
    content = roadmap_md.read_text(encoding="utf-8")

    match = re.search(
        rf"^## {re.escape(section)}\s*$([\s\S]*?)(?=^## |\Z)",
        content,
        re.MULTILINE
    )

    if match is None:
        return []

    out_List:list[str]= [
        line.strip()[2:].strip()
        for line in match.group(1).splitlines()
        if line.strip().startswith("- ")
    ]
    return out_List

def _print_or_log(
    object:str,
    value:None|Literal["warning","info","error"]=None, 
    logger:logging.Logger|None=None
)->None:
    """print or logs depending on the value"""
    if value is not None and logger is not None:
        match value:
            case "info":
                logger.info(object)
            case "error":
                logger.error(object)
            case "warning":
                logger.warning(object)
    else:
        print(object)


def _main()->int:
    return  create_new_version_on_metadata()

if __name__ == "__main__":
    num=_main()
    sys.exit(num)
