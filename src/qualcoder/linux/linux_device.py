import logging
import os
import re
import subprocess
from pathlib import Path
from sys import platform

TILING_WAYLAND_DESKTOPS: list[str] = [
    "sway",
    "hyprland",
    "hyprland",
    "river",
    "miracle-wm",
    "cagebreak",
    "velox",
    "mangowm",
    "mangowm",
    "niri",
    "wlroots",
    "dwl",
    "qtile",
]
"""
A list for the Tiling Wayland compositors for Linux and
A list for the Tiling Wayland compositors for Linux and
theirs' $XDG_SESSION_DESKTOP values added on helpers to be imported
if needed in more than 1 file
"""

LINUX_SETTING_DEFAULTS: dict[str, str] = {
    "linux_force_xcb": "False",
    "linux_force_glx": "False",
    "linux_disable_ffmpeg_hwdecoding": "False",
    "linux_disable_vlc": "False",
}

_GPU_LINE = re.compile(r"(?:VGA compatible controller|3D controller):\s+(?P<vendor>\S+)")

class LinuxDevice:
    """
    A class to better organize some specific linux
    behaviour thorught attributes and methods
    """

    def __init__(self):
        """
        A class to better organize some specific linux
        behaviour thorught attributes and methods
        """
        self.linux: bool = platform == 'linux'
        self.distro: str = self._distro()
        self.system_wayland: bool = self._runs_wayland()
        _res = self._tiling_wayland_compositor()
        self.compositor: str = _res[0]
        self.tiling_compositor: bool = _res[1]
        self.gpu_count: int = self._count_gpus()
        self.gpu_vendor: str = self._gpu_vendor_info()


    def am_i_GNOMEd(self)->bool:
        """Checks if the user is GNOMEd (aka, is running GNOME 
        - actually it checks for mutter because gnome-shell has
        two PIDs and mutter[GNOME's compositor] only one])"""
        mutter_pid: bytes = (subprocess.run(
            ["pgrep","mutter"],
            check=False,
            capture_output=True
        )).stdout
        return mutter_pid != b''

    def needs_x11(self) -> bool:
        return (not self.system_wayland) or self.distro == "fedora"


    def reason_for_x11(self) -> str:
        if self.distro == "fedora":
            print("distro is Fedora (Qt Wayland is unreliable there)")
            return "distro is Fedora (Qt Wayland is unreliable there)"
        return "session is not Wayland"


    def needs_no_hw_decode(self) -> bool:
        return self.gpu_vendor == "NVIDIA" or self.gpu_count >= 2


    def reason_for_no_hw_decode(self) -> str:
        if self.gpu_vendor == "NVIDIA" and self.gpu_count >= 2:
            return "NVIDIA on a hybrid GPU setup"
        if self.gpu_vendor == "NVIDIA":
            return "NVIDIA GPU (FFmpeg probes CUDA even when unused)"
        return "hybrid GPU setup"


    def needs_no_vlc(self) -> bool:
        return (self.tiling_compositor
                or os.environ.get("QT_QPA_PLATFORM", "") == "wayland")

    # apply_* : write the env var (win over Qt's defaults) 

    def apply_no_hw_decode(self, reason: str) -> None:
        """Sets **QT_FFMPEG_DECODING_HW_DEVICE_TYPES** to **""**"""
        os.environ['QT_FFMPEG_DECODING_HW_DEVICE_TYPES'] = ""
        logging.getLogger("FORCEffmpegNoHW_ACCEL").warning(
            f"HW Accel backend forcefully-selected for Qt because {reason} "
        )


    def apply_glx(self, reason: str) -> None:
        """Sets **QT_XCB_GL_INTEGRATION** to **glx**"""
        os.environ['QT_XCB_GL_INTEGRATION'] = 'glx'
        logging.getLogger("FORCEglxForQT_XCB_GL_INTEGRATION").warning(
            f"glx backend forcefully-selected for Qt because {reason}"
        )


    def apply_xcb(self, reason: str) -> None:
        """Sets **QT_QPA_PLATFORM** to **xcb**"""
        os.environ['QT_QPA_PLATFORM'] = "xcb"
        logging.getLogger("ForceX11").warning(
            f"xcb backend forcefully-selected for Qt because of {reason}"
        )


    @staticmethod
    def is_qt_running_wayland() -> bool:
        """True when Qt loaded the 'wayland' plugin (not xcb/XWayland).
        **This method is meant to be called AFTER the programm (QApp)
        already started**."""
        if platform != "linux":
            return False
        from PyQt6.QtGui import QGuiApplication
        return QGuiApplication.platformName() == "wayland"

    # diagnostics

    def printer(self) -> None:
        """
        Prints some system info
        """
        if not self.linux:
            return
        print("Device Info:")
        print("============")
        for k, v in vars(self).items():
            print(f"{k}: {v}")
        print("============")
        print("Effective env:")
        print("============")
        for name in ("QT_QPA_PLATFORM", "QT_XCB_GL_INTEGRATION",
                     "QT_FFMPEG_DECODING_HW_DEVICE_TYPES", "QC_DISABLE_VLC"):
            print(f"  {name}={os.environ.get(name)!r}")

    def logger(self) -> None:
        """
        Logs some system info
        """
        if not self.linux:
            return
        logging.getLogger("SysInfo").info("Device Info:")
        logging.getLogger("SysInfo").info("============")
        for k, v in vars(self).items():
            logging.getLogger("SysInfo").info(f"{k}: {v}")
        logging.getLogger("SysInfo").info("============")
        logging.getLogger("SysInfo").info("Effective env:")
        logging.getLogger("SysInfo").info("============")
        for name in (
            "QT_QPA_PLATFORM", "QT_XCB_GL_INTEGRATION",
            "QT_FFMPEG_DECODING_HW_DEVICE_TYPES", "QC_DISABLE_VLC"
        ):
            logging.getLogger("SysInfo").info(
                f"{name}={os.environ.get(name,"None")!r}"
            )

    # detection helpers
    def _distro(self) -> str:
        """Machine distro ID from /etc/os-release's ID= (e.g. 'fedora', 'cachyos')"""
        if not self.linux:
            return "Not Linux"
        for path in (Path("/etc/os-release"), Path("/usr/lib/os-release")):
            if path.exists():
                result = subprocess.run(
                    f". {path} && echo $ID",
                    check=False, shell=True, capture_output=True, text=True
                )
                
                return result.stdout.strip()
        logging.getLogger("LinuxDevice").warning(
            "Unable to identify user distro"
        )
        return "Unknown"

    def _count_gpus(self) -> int:
        """Counts system's gpus"""
        if not self.linux:
            return 0
        try:
            result = subprocess.run(
                'lspci | grep -i -E "vga|3d|display" | wc -l',
                check=False, shell=True, capture_output=True, text=True
            )
            return int(result.stdout.strip())
        except FileNotFoundError:
            print("lspci not found. Please install pciutils.")
            return 0
        except subprocess.CalledProcessError as e:
            print(f"Error running lspci: {e}")
            return 0

    def _runs_wayland(self) -> bool:
        if not self.linux:
            return False
        return os.environ.get("XDG_SESSION_TYPE", "").strip() == "wayland"

    def _tiling_wayland_compositor(self) -> tuple[str, bool]:
        if not self.linux or not self.system_wayland:
            return "", False
        elif self.am_i_GNOMEd() is True:
            return "mutter", False
        
        raw = os.environ.get("XDG_SESSION_DESKTOP", "").strip().lower()
        # "niri-wayland" -> "niri", "hyprland" -> "hyprland"
        names = {raw, raw.split("-", 1)[0]}
        known = {c.lower() for c in TILING_WAYLAND_DESKTOPS}
        return raw, bool(names & known)

    def _gpu_vendor_info(self) -> str:
        if not self.linux:
            return ""
        try:
            out = subprocess.check_output(["lspci"], text=True)
        except (FileNotFoundError, subprocess.CalledProcessError) as e:
            print(f"lspci unavailable: {e}")
            return ""
        vendors = [
            m.group("vendor")
            for line in out.splitlines()
            if (m := _GPU_LINE.search(line))
        ]
        if any("nvidia" in v.lower() for v in vendors):
            return "NVIDIA"
        return vendors[0] if vendors else ""