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
import xml.etree.ElementTree as ET
from datetime import datetime
from operator import itemgetter
from pathlib import Path

import requests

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
CACHE = ROOT/"cache"
"""x86_64 runtime dir"""
RUNTIME = CACHE / "runtime-x86_64"
"""Place where the runtime file will be downloaded"""
METAINFO_XML=ROOT/"dev"/"qualcoder-appimage"/"usr"/"share"/"metainfo"/"io.github.ccbogel.qualcoder.appdata.xml"
"io.github.ccbogel.qualcoder.appdata.xml's path"
SCRIPT=ROOT/"dev"/"qualcoder-appimage"/"container-script"/"build_appimage.sh"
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

def _calculate_aprox_ubuntu_version(logger:logging.Logger) -> str:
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

def define_ubuntu_version(logger:logging.Logger)-> str|None:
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

def _define_python_version(logger:logging.Logger)->str:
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

def check_python_version(logger:logging.Logger)->str:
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
    -v | -version
    -c | --container
    """
    parser= argparse.ArgumentParser(
        prog="build-appimage",
        description= "A system agnostic script to build AppImage",
    )

    parser.add_argument(
        "-v","--version",default="latest",
        help="the version to be passed to be renamed later by the buildscript"
    )

    parser.add_argument(
        "-c","--container",action="store_true",
        help="weather the AppImage Would be built on a container or not"   
    )

    args=parser.parse_args()
    return args

def version_edit_xml(logger:logging.Logger,version:str):
    tree = ET.parse(METAINFO_XML)
    root = tree.getroot()
    releases=root.find('releases')
    if releases is None:
        logger.error("Unable to change the XML version tag")
        return
    release=releases.find('release')
    if release is None:
        logger.error("Unable to change the XML version tag")
        return
    oldver=str(release.get("version"))
    if version != oldver:
        release.set("version", f"{version}")
        release.set("date", f"{TODAY.strftime('%Y-%m-%d')}")
        tree.write(METAINFO_XML, encoding="utf-8", xml_declaration=True)
        logger.info(f"Version changed from {oldver} to {version}")

def resolve_update_info(version: str, logger: logging.Logger) -> str:
    """Return the update-information string for a local AppImage build of `version`.
    Checks the GitHub Releases URL for the corresponding .zsync; if reachable,
    returns ``zsync|<remote_url>``. Otherwise falls back to
    ``zsync|file://<abs(local_zsync)>`` for local-only testing.
    """
    timeout: float = 5.0 
    owner="ccbogel"
    repo="QualCoder"
    remote_url=f"https://github.com/{owner}/{repo}/releases/download/{version}/QualCoder-{version}-x86_64.AppImage.zsync"
    local_path=Path(f"./QualCoder-{version}-x86_64.AppImage.zsync")
    logger.debug("Remote zsync candidate: %s", remote_url)

    try:
        resp = requests.head(remote_url, allow_redirects=True, timeout=timeout)
        if resp.status_code == 405:
            # Some servers reject HEAD; retry with a streaming GET (headers only).
            resp = requests.get(remote_url, allow_redirects=True, timeout=timeout, stream=True)
            resp.close()
        
        reachable = 200 <= resp.status_code < 300
        if not reachable:
            logger.warning("Remote zsync for %s returned HTTP %s", version, resp.status_code)
    except requests.RequestException as exc:
        logger.warning("Remote zsync for %s unreachable: %s", version, exc)
        reachable = False

    if reachable:
        logger.info("Using remote update information for %s: %s", version, remote_url)
        return f'"zsync|{remote_url}"'
    else:
        abs_path = local_path.absolute()
        logger.warning("Falling back to local zsync for %s: %s",version,abs_path,)
        logger.warning("The generated AppImage will not autoupdate and will not be signed")
        zsync_in_check=input("Would you like to continue?\n(Y)es or (N)o\n")
        
        # So the logger catches this interaction
        logger.info("Would you like to continue?")
        logger.info("(Y)es or (N)o")
        logger.info(f"User: {zsync_in_check}")
        
        if zsync_in_check.lower() == "n":
            logger.info("Aborting")
            sys.exit(0)
        elif zsync_in_check.lower() == "y":
            pass
        else:
            logger.info(f"Unknow option: {zsync_in_check}")
            logger.info("Aborting")
            sys.exit(1)
            
        return f'"zsync|file://{abs_path}"'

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

    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    return logger

def fetch_runtime(logger:logging.Logger)->Path:
    """
    The x86_64 AppImage Runtime was not being properly downloaded
    inside the container, so its download was moved to before the
    container starts then mount bind it to the container
    """
    RUNTIME_URL ="https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64"

    CACHE.mkdir(parents=True, exist_ok=True)

    curl_cmd:str="curl" if sys.platform != "win32" else "curl.exe" 
    # 'curl' on windows is a wrapper to a Microsoft tool;
    #  curl is  actually 'curl.exe'
    try: 
        subprocess.run(
            [
                curl_cmd,
                "-fL",
                "--retry", "5",
                "--retry-delay", "2",
                "-o", str(RUNTIME),
                RUNTIME_URL,
            ],
            check=True,)
        return CACHE
    except subprocess.SubprocessError as err:
        logger.info(f"Failed to download logger due to: \"{err}\"!\nThis file is required to build the AppImage\nAborting!") 
        sys.exit()

def cleanup(logger:logging.Logger)->None:
    """
    Cleanup build Artifacts
    """
    logger.info("-----------------------------")
    logger.info("Starting to Build QC AppImage")
    logger.info("--------------------------------")
    logger.info("Starting to Build QC AppImage")
    logger.info("Cleaning up cache")
    RUNTIME.unlink(missing_ok=True)
    if len(list(CACHE.iterdir())) > 0:
        CACHE.rmdir() 
    logger.info("-----------------------------")
    logger.info("Cleanup Done")
    logger.info("--------------------------------")

# ============================
# Container
# ============================

def docker_container_run():
    """
    Run the AppImage Build Container with docker
    """
    
    args=argument_parser()
    
    log_dir=ROOT/"log"
    log_dir.mkdir(exist_ok=True)

    date_time=datetime.now().strftime("%Y-%m-%d.%H.%M.%S")
    log_path=log_dir/f'appimage-{date_time}.log'
    logger=setup_logger("qc-appimage-builder",log_path)
    
    logger.info("-----------------------------")
    logger.info("Starting to Build QC AppImage")
    logger.info("--------------------------------")
    logger.info("Determining Python version")
    logger.info("--------------------------------")
    # Checks the earliest maintained python version from 3.12
    py_ver=check_python_version(logger)
    logger.info(f"Python Version: {py_ver}")
    logger.info("--------------------------------")
    logger.info("Fetching x86_64 AppImage runtime")
    logger.info("--------------------------------")
    CACHE=fetch_runtime(logger)

    dist=ROOT/"dist"
    dist_AppImage=dist/"AppImage"
    dist_AppImage.mkdir(exist_ok=True,parents=True)

    volumes_list: dict[str, dict[str, str]]={
        f"{ROOT}":{"bind":"/src","mode":"ro"},
        f"{dist_AppImage}":{"bind":"/out","mode":"rw"},
        f"{CACHE}":{"bind":"/runtime","mode":"ro"},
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

    version:str|None=args.version
    container_PyBool:bool=args.container

    if version is not None:
        version_edit_xml(logger,version)

    if version is None:
        logger.warning("Version was not passed, passing \"lattest\" to the build script")
        version="lattest" # just a dummy version label so the file is renamed at the end

    logger.info(f"Version: {version}")

    if container_PyBool is False:
        container="false"
    
    if container_PyBool is True:
        container="true"

    # Nuclear fallback option
    if sys.platform != 'linux' and container_PyBool is False:
        logger.warning("Host system is not a Linux machine, using the container option")
        container="true"

    logger.info(f"Container: {container}")

    zsync_str=resolve_update_info(version,logger)
    bash_script_callup=f"bash /tmp/build_appimage.sh {version} {container} {zsync_str}"
    command=["bash","-c",
    f"'cp src/dev/qualcoder-appimage/container-script/build_appimage.sh /tmp/ && {bash_script_callup}'"
    ]
    """
    the command to run the script
    """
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
                tmpfs={"/work": "rw,exec,mode=0755,size=5g"},
                volumes=volumes_list,
                #mounts=mounts,
                detach=True,
                command=command,
            )
            for chunk in container.logs(stream=True, follow=True, stdout=True, stderr=True):
                line = chunk.decode(errors="replace").rstrip("\n")
                if line:
                    logger.info(line)

            exit_code = container.wait()["StatusCode"]  
            logger.info(f"Container Exit Code: {exit_code}")
            if exit_code != 0:
                logger.info(f"AppImage Build failed! Check {(ROOT/'appimage.log')} for more info")
                sys.exit(1)
        except DOCKER_ERR:
            logger.exception("Please install docker an verify it is running before trying agains")
            sys.exit(1)
    else:
        local_cmd=["bash", f"{SCRIPT}", f"{version}", f"{container}", f"{zsync_str}"]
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
    logger.info("Finished: %s (returncode=%d)", local_cmd, proc.returncode)
    
    cleanup(logger)
    logger.info("Build Done!")
    sys.exit(0)

def main():
    docker_container_run()

if __name__ == "__main__":
    main()
