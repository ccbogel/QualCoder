"""
A script for orchestrating docker build for QualCoder"s AppImage
using Ubuntu eraliest LTS an Python oldest maintained version
"""
import logging
import subprocess
import sys
from pathlib import Path

import docker
import docker.errors
import docker.models.containers

from container_script.importables import (
    ROOT,
    check_python_version,
    define_ubuntu_version,
)

CACHE = ROOT/"cache"
RUNTIME = CACHE / "runtime-x86_64"
ERRORS:tuple=(
    docker.errors.ImageNotFound,
    docker.errors.BuildError,
    docker.errors.APIError,
    docker.errors.NotFound,
    TypeError,
    ValueError,
    ImportError,
    FileNotFoundError
)
"""
Exception tuple
"""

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

def fetch_runtime()->Path:
    """
    The x86_64 AppImage Runtime was not being properly downloaded
    inside the container, so its download was moved to before the
    container starts then mount bind it to the container
    """
    RUNTIME_URL = (
        "https://github.com/AppImage/type2-runtime/releases/download/"
        "continuous/runtime-x86_64"
    )

    CACHE.mkdir(parents=True, exist_ok=True)

    curl_cmd:str="curl" if sys.platform != "win32" else "curl.exe" 
    # 'curl' on windows is a wrapper to a Microsoft tool;
    #  curl is  actually 'curl.exe'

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
    
def docker_container_run():
    """
    Run the AppImage Build Container
    """
    logger=setup_logger(__name__,ROOT/'appimage.log')
    
    logger.info("-----------------------------")
    logger.info("Starting to Build QC AppImage")
    logger.info("--------------------------------")
    logger.info("Determining Python version")
    logger.info("--------------------------------")
    # Checks the earliest maintained python version from 3.12
    py_ver=check_python_version()
    logger.info(f"Python Version: {py_ver}")
    logger.info("--------------------------------")
    logger.info("Fetching x86_64 AppImage runtime")
    logger.info("--------------------------------")
    CACHE=fetch_runtime()

    dist=ROOT/"dist"
    dist_AppImage=dist/"AppImage"
    dist_AppImage.mkdir(exist_ok=True,parents=True)

    volumes_list: dict[str, dict[str, str]]={
        f"{ROOT}":{"bind":"/src","mode":"ro"},
        f"{dist_AppImage}":{"bind":"/out","mode":"rw"},
        f"{CACHE}":{"bind":"/runtime","mode":"ro"},
    }
    """
    Each Volume follow the following schema:

    ```python

    dict[str, dict[str, str]]]

    {"host/volume/path" : {"bind" : "container/volume/path","mode" : "mode"}}
    ```
    """
    
    command=[
        "bash",
        "-c",
        "cp src/dev/qualcoder-appimage/container-script/build_appimage.sh /tmp/ && bash /tmp/build_appimage.sh 4.0 True"
    ]
    """
    the command to run the script
    """

    # Container
    ubuntu_ver=define_ubuntu_version()
    logger.info("--------------------------------")
    logger.info(f"Starting Ubuntu {ubuntu_ver} Container")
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
    cleanup(logger)
    logger.info("Build Done!")
    sys.exit(0)

def main():
    docker_container_run()

if __name__ == "__main__":
    main()
