"""
A script for orchestrating docker/local build for QualCoder"s AppImage
using Ubuntu eraliest LTS an Python oldest maintained version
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

import argparse
import json
import logging
import subprocess
import sys
from datetime import datetime
from operator import itemgetter
from pathlib import Path

import requests

from qualcoder_appimage.logger import logger
from qualcoder_appimage.metadata import create_new_version_on_metadata

try:
    import docker
    import docker.errors
    import docker.models.containers
except (ModuleNotFoundError, FileNotFoundError, TypeError, ImportError, ImportWarning):
    print("Docker python bindings not installed, please install it and ensure it is running before trying again")
    sys.exit(1)

# ============================
# Const definitipn
# ============================

TODAY=datetime.now()
"""Today's date"""
ROOT=Path(__file__).parent.parent.parent.parent.parent.parent
"""Project root"""
BUILD = ROOT/"appimage-runtime-cache"
"""build_dir"""
METAINFO_XML=ROOT/"dev"/"qualcoder-appimage"/"usr"/"share"/"metainfo"/"io.github.ccbogel.qualcoder.appdata.xml"
"io.github.ccbogel.qualcoder.appdata.xml's path"
SCRIPT=ROOT/"build_appimage.sh"
"""bash script the container runs"""


DOCKER_ERR:tuple=(
    docker.errors.ImageNotFound,
    docker.errors.BuildError,
    docker.errors.APIError,
    docker.errors.NotFound
)

# ============================
# Version buildtime functions
# ============================

def _calculate_aprox_ubuntu_version(logger:logging.Logger=logger) -> str:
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
    logger.info("API failed: fallback to math")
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
    logger.info(f"Ubuntu Vesion: {ver}")
    return ver

def define_ubuntu_version(logger:logging.Logger=logger)-> str|None:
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
        logger.info(f"{possible_versions[0]["version"]} has less then 1 year of support left, skipping it for {possible_versions[1]["version"]}")
        returned:str=possible_versions[1]["version"] # Just so ruff don't complain about wrong type on the function
       logger.info(f"Ubuntu Vesion: {returned}")
       return returned
    else:
         _calculate_aprox_ubuntu_version(logger)

def _define_python_version(logger:logging.Logger=logger)->str:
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
        logger.info(f"{possible_versions[0]["version"]} has less then 1 year of support left, skipping it for {possible_versions[1]["version"]}")
        returned:str=possible_versions[1]["version"] # Just so ruff don't complain about wrong type on the function
       logger.info(f"Ubuntu Vesion: {returned}")
       return returned
    else:
        return f"{sys.version_info.major}.{sys.version_info.minor}"

def check_python_version(logger:logging.Logger=logger)->str:
    """
    Check the "defined" version against the version in ROOT/.python-version.
    """
    assumed_pyver=_define_python_version(logger)
    if (ROOT/".python-version").exists():

        with open(ROOT/".python-version", "r") as f:
            dot_python_version=f.read()
        
        if int(assumed_pyver.split(".")[1]) > int(dot_python_version.strip().split(".")[1]) or \
        int(assumed_pyver.split(".")[0]) > int(dot_python_version.strip().split(".")[0]):
            logger.info(".python-version is unmaintained, fixing")
            (ROOT/".python-version").unlink()
            with open(ROOT/".python-version","x") as x:
                x.write(assumed_pyver)
        
        with open(ROOT/".python-version", "r") as f:
            checked_py_version=f.read()
        return checked_py_version
    else:
        logger.info("No .python-version on ROOT, creating one")
        with open(ROOT/".python-version","x") as x:
            x.write(assumed_pyver.strip())
        return assumed_pyver.strip()

# ============================
# Setup functions
# ============================

def argument_parser()->argparse.Namespace:
    """
    Argparsser

    Implemented

    -h | --help (builtin)
    -c | --container
    """
    parser= argparse.ArgumentParser(
        prog="build-appimage",
        description= "A system agnostic script to build AppImage",
    )

    parser.add_argument(
        "-c","--container",action="store_true",
        help="weather the AppImage Would be built on a container or not"   
    )

    args=parser.parse_args()
    return args

def recursive_cleanup(dir:Path,logger:logging.Logger=logger):
    for file in dir.iterdir():
        if file.is_dir():
            logger.info(f"{file} is a dir! Going inside...")
            recursive_cleanup(file,logger)
            if len(list(dir.iterdir())) > 0:
                dir.rmdir()
                logger.info(f"{file} removed!")
        else:
            file.unlink()
            logger.info(f"{file} removed!")

def cleanup(logger:logging.Logger=logger)->None:
    """
    Cleanup build Artifacts
    """
    logger.info("-----------------------------")
    logger.info("Starting to Build QC AppImage")
    logger.info("--------------------------------")
    logger.info("Starting to Build QC AppImage")
    logger.info("Cleaning up cache")
    (ROOT/"pylock.toml").unlink(missing_ok=True)
    (ROOT/"pylock.build.toml").unlink(missing_ok=True)
    (ROOT/"uv.lock").unlink(missing_ok=True)
    for file in BUILD.iterdir():
        recursive_cleanup(file,logger)

    if len(list(BUILD.iterdir())) > 0:
        BUILD.rmdir()
    logger.info("-----------------------------")
    logger.info("Cleanup Done")
    logger.info("--------------------------------")

# ============================
# Container
# ============================
def check_appimage_dist()->bool:
    dist=ROOT/"dist"/"AppImage"
    for file in dist.iterdir():
        if file.suffix == ".AppImage":
            return True
    return False

def docker_container_run(logger:logging.Logger=logger):
    """
    Run the AppImage Build Container with docker
    """

    args=argument_parser()
    
    logger.info("-----------------------------")
    logger.info("Starting to Build QC AppImage")
    logger.info("--------------------------------")
    logger.info("Determining Python version")
    logger.info("--------------------------------")
    
    # Checks the earliest maintained python version from 3.12
    py_ver=check_python_version(logger)
    logger.info(f"Python Version: {py_ver}")

    dist=ROOT/"dist"
    dist_AppImage=dist/"AppImage"
    dist_AppImage.mkdir(exist_ok=True,parents=True)

    volumes_list: dict[str, dict[str, str]]={
        f"{ROOT}":{"bind":"/src","mode":"ro"},
        f"{dist_AppImage}":{"bind":"/out","mode":"rw"},
    }
    """Each Volume follow the following schema:
    ```python
    volume:dict[str, dict[str, str]]]={
        "host/volume/path" : {
            "bind" : "container/volume/path",
            "mode" : "mode"}}"""
    
    logger.info("--------------------------------")
    logger.info("Parsing args")
    logger.info("--------------------------------")

    container_PyBool:bool=args.container

    if container_PyBool is False:
        container_bash_bool="false"
    
    if container_PyBool is True:
        container_bash_bool="true"

    # Nuclear fallback option
    if sys.platform != 'linux' and container_PyBool is False:
        logger.warning("Host system is not a Linux machine, using the container option")
        container_bash_bool="true"

    logger.info(f"Container: {container_bash_bool}")
    
    bash_script_callup=f"bash /tmp/build_appimage.sh {container_bash_bool}"
    command=["bash","-c",
    f"cp src/build_appimage.sh /tmp/ && {bash_script_callup}"
    ]
    """
    the command to run the script
    """

    logger.info("Updating metadata...")
    if (metadata_returncode:=create_new_version_on_metadata(logger)) != 0:
        logger.error("AppStream Metadata failed to be updated")
        logger.info("Aborted") 
    else:
        logger.info(f"Metdata was updated: create_new_version_on_metadata returned {metadata_returncode}")

    #Make pre-pacakge hook executable
    _hook_cmd=["chmod", "+x", f"{ROOT}/dev/qualcoder-appimage/prepackage_hook.sh"]
    subprocess.run(_hook_cmd, check=False,)
    

    if container_PyBool is True:
        # Container
        ubuntu_ver=define_ubuntu_version(logger)
        logger.info("--------------------------------")
        logger.info(f"Starting Ubuntu {ubuntu_ver} Container")
        logger.info(f"Running: {bash_script_callup}")

        try:
            client:docker.client.DockerClient=docker.from_env()
            container:docker.models.containers.Container=client.containers.run(
                image=f"ubuntu:{ubuntu_ver}",
                remove=True, # Make it a throwaway container
                tmpfs={"/work": "rw,exec,mode=0755,size=10g"},
                volumes=volumes_list,
                #mounts=mounts,
                detach=True,
                command=command,
            )
            for chunk in container.logs(stream=True, follow=True, stdout=True, stderr=True):
                line = chunk.decode(errors="replace").rstrip("\n")
                if line:
                    logger.info(line)

            container_exit_code = container.wait()["StatusCode"]  
            logger.info(f"Container Exit Code: {container_exit_code}")
            if container_exit_code != 0:
                logger.info(f"AppImage Build failed! Check {(ROOT/'appimage.log')} for more info")
                sys.exit(1)
        except DOCKER_ERR:
            logger.exception("Please install docker an verify it is running before trying agains")
            sys.exit(1)
    else:
        local_cmd=["bash", f"{SCRIPT}", f"{container_bash_bool}"]
        logger.info("--------------------------------")
        logger.info("Starting Build Script\n(locally)")
        logger.info("--------------------------------")
        with subprocess.Popen(
            local_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,  # Line-buffered
        ) as proc:
            if proc.stdout is not None and proc.stderr is not None:
                for line in proc.stdout:
                    logger.info("[subprocess] %s", line.rstrip())
                for line in proc.stderr:
                    logger.warning("[subprocess] %s", line.rstrip())
        proc.wait()
    
    if proc.returncode != 0 or container:
        logger.warning("The AppImage is missing. The build failed can have failed. Please check the build log")
        sys.exit(1)
    
    logger.info("Finished: %s (returncode=%d)", local_cmd, proc.returncode)


    if check_appimage_dist() is True and (proc.returncode == 0 or container_exit_code == 0):
        logger.info("Build Done!")
        cleanup(logger)
        sys.exit(0)
    else:
        logger.warning("The AppImage is missing. The build failed have failed. Please check the build log")
        sys.exit(1)

def main():
    docker_container_run()

if __name__ == "__main__":
    main()
