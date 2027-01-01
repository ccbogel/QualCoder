"""Resolve Linux env-var overrides.
Priority for each setting:
  1. explicit env-var (non-empty) -> respect, do not persist
  2. persisted setting in INI     -> apply verbatim (user owns it)
  3. hardware auto-detection      -> persist + apply, ONLY on first
                                     run / when the key was just added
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

Author: Alberto Antonio Rebonatto Neto
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder-org.github.io
https://qualcoder.org/
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING, Any

from qualcoder.linux import is_var_on_environ, xcb_active

if TYPE_CHECKING:
    from .linux_device import LinuxDevice

LINUX_SETTING_DEFAULTS: dict[str, str] = {
    "linux_force_xcb": "False",
    "linux_force_glx": "False",
    "linux_disable_ffmpeg_hwdecoding": "False",
    "linux_disable_vlc": "False",
}

def setup_linux_settings_inside_ini(
    settings_data: dict[str, Any],
    settings_updated: bool,
    device: LinuxDevice,
) -> tuple[dict[str, Any], bool]:
    """Resolve Linux env-var overrides.

    Priority for each setting:
      1. explicit env-var (non-empty) -> respect, do not persist
      2. persisted setting in INI     -> apply verbatim (user owns it)
      3. hardware auto-detection      -> persist + apply, ONLY on first
                                         run / when the key was just added
    """

    # Track which keys were just created this run so auto-detection only
    # runs once. On later runs the INI value is authoritative.
    newly_added: set[str] = set()
    for k, v in LINUX_SETTING_DEFAULTS.items():
        if k not in settings_data:
            settings_data[k] = v
            newly_added.add(k)
            settings_updated = True

    # X11 / xcb
    # Needs to be this way because in many cases the system already 
    # sets this variable to something. So if any of those three values
    # is passed (xcb, "" or "None") or the user has set it up manually
    # or is not set (Qt will decide).
    if is_var_on_environ("QT_QPA_PLATFORM") and \
    os.environ.get("QT_QPA_PLATFORM") != "wayland":
    # On some systems/distros this var QT_QPA_PLATFORM
    # Needs to be/is set to wayland by default so I need
    # to make it ignore it
        pass
    elif "linux_force_xcb" in newly_added and device.needs_x11():
        settings_data["linux_force_xcb"] = "True"
        device.apply_xcb(device.reason_for_x11())
        settings_updated = True
    elif settings_data["linux_force_xcb"] == "True":
        device.apply_xcb("persisted setting")

    # FFmpeg HW decoding
    # No QT_FFMPEG_DECODING_HW_DEVICE_TYPES, not QC's problemm
    # Qt or FFmpeg will choose
    if os.environ.get("QT_FFMPEG_DECODING_HW_DEVICE_TYPES","None") != "None":
        pass                                                  # user explicit
    elif "linux_disable_ffmpeg_hwdecoding" in newly_added and device.needs_no_hw_decode():
        settings_data["linux_disable_ffmpeg_hwdecoding"] = "True"
        device.apply_no_hw_decode(device.reason_for_no_hw_decode())
        settings_updated = True
    elif settings_data["linux_disable_ffmpeg_hwdecoding"] == "True":
        device.apply_no_hw_decode("persisted setting")

    # GLX (only meaningful on xcb + NVIDIA)
    if os.environ.get("QT_XCB_GL_INTEGRATION","None") != "None":
        pass                                                  # user explicit
    elif ("linux_force_glx" in newly_added
          #and xcb_active(settings_data) glx is harmless on wayland
          and device.gpu_vendor == "NVIDIA"):
        settings_data["linux_force_glx"] = "True"
        device.apply_glx("xcb + NVIDIA")
        settings_updated = True
    elif settings_data["linux_force_glx"] == "True":
        if xcb_active(settings_data):
            device.apply_glx("persisted setting")
        else:
            logging.getLogger("linux_force_glx").info(
                "linux_force_glx=True ignored: not using xcb"
            )

    # 4. VLC
    # QC_DISABLE_VLC is a boolean-ish env var. 
    # If it is set to the true values (1 or true in any case)
    env_no_vlc = os.environ.get("QC_DISABLE_VLC", "").lower() in ["1", "true"]
    if env_no_vlc is True:
        pass
    elif xcb_active(settings_data) is True:
        # Qt on Fedora is a mess, so its better to disable all Qt stuff on Wayland 
        if device.distro == 'fedora':
            print("fedora must have vlc")
    elif "linux_disable_vlc" in newly_added and device.needs_no_vlc():
        print("main check no vlc")
        settings_data["linux_disable_vlc"] = "True"
        settings_updated = True

    device.printer()
    device.logger()
    return settings_data, settings_updated