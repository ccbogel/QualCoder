import sys
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from packaging.version import Version


def create_new_version_on_metadata() -> int:
    """Update AppStream metadata with the current project version."""
    _TODAY=datetime.now().strftime("%Y-%m-%d")
    """Today's date"""
    _THIS_FILE=Path(__file__)
    _ROOT=_THIS_FILE.parent.parent.parent.parent.parent.parent
    """Project root"""
    _METADATA_FILE=_THIS_FILE.parent.parent.parent/"org.qualcoder.QualCoder.appdata.xml"
        
    pyproject=_ROOT/"pyproject.toml"
    if pyproject.exists():
        with open(pyproject,"rb") as toml_file:
                pyptoject_data: dict[str, Any]= tomllib.load(toml_file,parse_float=str)

        _ver:str=pyptoject_data["project"]["version"]
    else:
        print(f"Error: pyproject.toml not found at {pyproject}")
        print("Aborting...\n")
        return 1
    
    if not _METADATA_FILE.exists():
        print(f"Error:Metdata file ({_METADATA_FILE}) not found")
        return 1
    print(f"Metdata file found at {_METADATA_FILE}")
    tree: ET.ElementTree[ET.Element[str]]= ET.parse(_METADATA_FILE)
    root: ET.Element[str]=tree.getroot()
    _releases=root.find("releases")
    if _releases is None:
        print(f"Error: No <releases> block find in {_METADATA_FILE}!")
        print("Aborting...\n")
        return 1
    release_list = _releases.findall("release")
    
    if not release_list:
        print("Error:No existing releases found in metadata")
        return 1
    
    # Keep only the latest five entries
    if len(release_list) > 5:
        print("WARNING: More than 5 <release> entries detected; stripping the oldest")
        for release in release_list[:-5]:
            _releases.remove(release)

    if (most_recent_ver_on_xml := release_list[0].get("version")) is None:
        print("Error:No result on the version field of the most recent <release>")
        print("Error:The XML is probably malformated. Please fix it manually")
        print("Aborting...")
        return 1

    if Version(_ver) <= Version(most_recent_ver_on_xml):
        print("WARNING: Proposed version already on the XML")
        print("Aborting...")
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
    release_notes_in_bullet_form_as_list=["foo","bar","tar","cat","dog"]
    for item in release_notes_in_bullet_form_as_list:
        li = ET.SubElement(ul, "li")
        li.text = item
    
    ET.indent(tree, space="  ")
    
    #Adds new relese at the top
    _releases.insert(0,new_release)

    tree.write(
        file_or_filename=_METADATA_FILE,
        encoding="utf_8",
        xml_declaration=True,
        method="xml")
    print(f"""The following block:
<release version:"{_ver}" date="">
    <description>
    <p>{paragraph.text}</p>
        <ul>
            {_format_li_items_str(
                release_notes_in_bullet_form_as_list
            )}
        </ul>
    </description>
</release>""")

    return 0

def _format_li_items_str(li_items:list[str])->str:
    _str=""
    for i in li_items:
        addition=(f"<li>{i}</li>\n")
        _str.join([addition])
    return _str

def _main()->int:
    return  create_new_version_on_metadata()

if __name__ == "__main__":
    sys.exit(_main())