"""
dev/qualcoder-appimage/container-script/src/container-script/importables.py

A series of importable values, or functions to be use across the container-script
"""
import json
import sys
from datetime import datetime
from operator import itemgetter
from pathlib import Path

import requests

TODAY=datetime.now()
"""
Today's date
"""

ROOT=Path(__file__).parent.parent.parent.parent.parent.parent
"""
Project root
"""

def _calculate_aprox_ubuntu_version() -> str:
    """A less reliable way to detrmine the an
    approximate version based on current date.
    A fallback if the API version fails.
    
    Calculates the earliest LTS. Assumes the EVEN.04
    schema for Ubuntu based on Ubuntu Release Cycle 
    for LTS versions:
    
    1.  Every even year in April a new LTS is launched
    2.  Every LTS has 5 years of maintenance
    3.  Every odd year in October the earliest (year-5) is retired
    """
    print("API failed: fallback to math")
    now=TODAY.strftime("%d/%m/%y")
    parts = now.split("/")
       
    day:int   = int(parts[0])
    month:int = int(parts[1])
    year:int  = int(parts[2])
        
    # Normalization
    if day >= 20:
        # Asummes next month's 1st
        # after the 20th (update early)
        month += 1
        # day=1 # Unused, but nice to keep 
        # it as a "logic reminder" 
        if month > 12:
        # January if month overflows 12
            year += 1
            month = 1
            
    lts_year = year - 5
    # LTS years must be even
    if lts_year % 2 == 1: 
        lts_year += 1

    # retired this October
    if year == lts_year + 5 and month >= 10:   
        lts_year += 2
    
    ver=f"{lts_year}.04"
    print(f"Ubuntu Vesion: {ver}")
    return ver

def define_ubuntu_version()-> str|None:
    """
    A way to decide with version fo ubuntu is 
    the latest LTS based on the date using an 
    API. If the request to the API fails, fall
    back to a simple math calculation
    """
    r=requests.get("https://endoflife.date/api/v1/products/ubuntu")
    if r.ok:
       release=json.loads(r.content)["result"]["releases"]
       possible_versions: list[dict]=[]
       for v in release:
            # Skips interim (XX.10) or other, Skips odd years (not LTS),
            # tries to manage eventual filling error and/or eolDate
            if v['name'].split(".")[1] != "04" or \
            int(v['name'].split(".")[0]) % 2 ==1 or \
            datetime.strptime(v['eolFrom'],"%Y-%m-%d") <= TODAY or \
            v['isEol'] is True:
                continue
            possible_versions.append(
                {
                'version_year': v['name'].split(".")[0], # gets the year number
                'version': v['name'],
                'codename':v['codename'],
                'eolDate':v['eolFrom']
                }
            )
       possible_versions= sorted(possible_versions,key=itemgetter("version_year"))
       date_earliest=datetime.strptime(possible_versions[0]["eolDate"],"%Y-%m-%d")
       delta=(date_earliest-TODAY).days
       returned:str=possible_versions[0]["version"]
       if delta < 365: # If the version has less then 1 year support left skip it for the next
        print(f"{possible_versions[0]["version"]} has less then 1 year of support left, skipping it for {possible_versions[1]["version"]}")
        returned:str=possible_versions[1]["version"] # Just so ruff don't complain about wrong type on the function
       print(f"Ubuntu Vesion: {returned}")
       return returned
    else:
         _calculate_aprox_ubuntu_version()

def _define_python_version()->str:
    """
    Define the earliest maintained python version first by the API
    (respecting the minimal 3.12), if it fails, deafault to users version
    """
    r=requests.get("https://endoflife.date/api/v1/products/python")
    if r.ok:
       release=json.loads(r.content)["result"]["releases"]
       possible_versions: list[dict]=[]
       for v in release:
            if int(v['name'].split(".")[0]) < 3 or \
            datetime.strptime(v['eolFrom'],"%Y-%m-%d") <= TODAY or \
            v['isMaintained'] is False or \
            v['isEol'] is True:
                continue
            possible_versions.append(
                {
                'version_minor': v['name'].split(".")[1], # gets the year number
                'version': v['name'],
                'eolDate':v['eolFrom']
                }
            )
       possible_versions= sorted(possible_versions,key=itemgetter("version_minor"))
       date_earliest=datetime.strptime(possible_versions[0]["eolDate"],"%Y-%m-%d")
       delta=(date_earliest-TODAY).days
       returned:str=possible_versions[0]["version"]
       if delta < 365: # If the version has less then 1 year support left skip it
        print(f"{possible_versions[0]["version"]} has less then 1 year of support left, skipping it for {possible_versions[1]["version"]}")
        returned:str=possible_versions[1]["version"] # Just so ruff don't complain about wrong type on the function
       print(f"Ubuntu Vesion: {returned}")
       return returned
    else:
        return f"{sys.version_info.major}.{sys.version_info.minor}"

def check_python_version()->str:
    """
    Check the "defined" version against the version in ROOT/.python-version.
    """
    assumed_pyver=_define_python_version()
    if (ROOT/".python-version").exists():

        with open(ROOT/".python-version", "r") as f:
            dot_python_version=f.read()
        
        if int(assumed_pyver.split(".")[1]) > int(dot_python_version.strip().split(".")[1]) or \
        int(assumed_pyver.split(".")[0]) > int(dot_python_version.strip().split(".")[0]):
            print(".python-version is unmaintained, fixing")
            (ROOT/".python-version").unlink()
            with open(ROOT/".python-version","x") as x:
                x.write(assumed_pyver)
        
        with open(ROOT/".python-version", "r") as f:
            checked_py_version=f.read()
        return checked_py_version
    else:
        print("No .python-version on ROOT, creating one")
        with open(ROOT/".python-version","x") as x:
            x.write(assumed_pyver.strip())
        return assumed_pyver.strip()

# A quick way for testing this values and if the logic works
if __name__ == "__main__":
    print("Importables Test")
    print("------------------")
    print(f"Today: {TODAY}")
    print(f"Project root: {ROOT}")
    print(f"Ubuntu (aprox.): {_calculate_aprox_ubuntu_version()}")
    print(f"Ubuntu: {define_ubuntu_version()}")
    print(f"Py (API): {_define_python_version()}")
    print(f"Py (sys.info): {sys.version_info.major}.{sys.version_info.minor}")
    check_python_version()