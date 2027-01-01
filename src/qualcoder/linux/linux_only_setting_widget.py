# -*- coding: utf-8 -*-
"""
Linux Only Settings Panel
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


from typing import Any

from PyQt6.QtWidgets import (
    QCheckBox,
    QVBoxLayout,
    QWidget,
)

from ..GUI.ui_linux_only_settings_widget import Ui_LinuxSettings


class LinuxOnlySettingWidget(QWidget):
    """
    Linux Only Settings Widget.
    Allow Users to check boxes for:

    - Enabling XWayland (xcb)
    - Enabling GLX (For NVIDIA GPUs on X11/XWayland)
    - Disable VLC (entirelly)
    - Disable FFmpeg Hardware decoding 
    """
    def __init__(self, settings: dict[str, Any], parent: QWidget | None = None):
        """
        Linux Only Settings Widget.
        Allow Users to check boxes for:

        - Enabling XWayland (xcb)
        - Enabling GLX (For NVIDIA GPUs on X11/XWayland)
        - Disable VLC (entirelly)
        - Disable FFmpeg Hardware decoding 
        """
        super().__init__(parent)
        self.settings: dict[str, Any] = settings
        self.ui = Ui_LinuxSettings()
        self.ui.setupUi(self)

        # ← THE FIX: Ui_LinuxSettings does not install a top-level layout,
        #   so self has sizeHint (-1,-1) and the grid row collapses to 0px.
        if self.layout() is None:
            lay = QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            for cb in (self.ui.xcb_checkbox,
                       self.ui.glx_checkbox,
                       self.ui.vlc_checkbox,
                       self.ui.ffmpeg_box):
                cb.setParent(self)
                lay.addWidget(cb)

        # Restore initial state from config
        self.set_initial_state_based_on_config(
            self.ui.xcb_checkbox, "linux_force_xcb", self.settings)
        self.set_initial_state_based_on_config(
            self.ui.glx_checkbox, "linux_force_glx", self.settings)
        self.set_initial_state_based_on_config(
            self.ui.vlc_checkbox, "linux_disable_vlc", self.settings)
        self.set_initial_state_based_on_config(
            self.ui.ffmpeg_box, "linux_disable_ffmpeg_hwdecoding", self.settings)

        # GLX and VLC depend on X11/XCB: lock them if XCB is off
        if not self.ui.xcb_checkbox.isChecked():
            self._toggle_enabled_status_x11_dependents(False)

        self.ui.xcb_checkbox.toggled.connect(self.xcb_box_state_changed)
        self.ui.glx_checkbox.toggled.connect(self.glx_box_state_changed)
        self.ui.vlc_checkbox.toggled.connect(self.vlc_box_state_changed)
        self.ui.ffmpeg_box.toggled.connect(self.ffmpeg_box_state_changed)

    @staticmethod
    def set_initial_state_based_on_config(
        checkbox: QCheckBox, key: str, settings: dict[str, Any]
    ) -> None:
        """
        Sets the defined state (checked or not) of the checkbox
        based on the setting it has.
        """
        if settings.get(key, "None") == "True":
            checkbox.setEnabled(True)
            checkbox.setChecked(True)

    def _set_checked_silently(self, checkbox: QCheckBox, value: bool) -> None:
        """Programmatic setChecked without re-firing the toggled handler."""
        checkbox.blockSignals(True)
        checkbox.setChecked(value)
        checkbox.blockSignals(False)

    def _toggle_enabled_status_x11_dependents(self, value:bool) -> None:
        """Visual only — no settings are modified."""
        self.ui.glx_checkbox.setEnabled(value)
        self.ui.vlc_checkbox.setEnabled(value)

    def xcb_box_state_changed(self, checked: bool) -> None:
        if not self._setting_is_not_None_str(self.settings, "linux_force_xcb"):
            self._set_checked_silently(self.ui.xcb_checkbox, False)
            self._toggle_enabled_status_x11_dependents(False)
            self.settings["linux_force_xcb"] = "False"
            return
        self.settings["linux_force_xcb"] = "True" if checked else "False"
        self._toggle_enabled_status_x11_dependents(checked)

    def glx_box_state_changed(self, checked: bool) -> None:
        if not self._setting_is_not_None_str(self.settings, "linux_force_glx"):
            self._set_checked_silently(self.ui.glx_checkbox, False)
            self.settings["linux_force_glx"] = "False"
            return
        self.settings["linux_force_glx"] = "True" if checked else "False"

    def vlc_box_state_changed(self, checked: bool) -> None:
        if not self._setting_is_not_None_str(self.settings, "linux_disable_vlc"):
            self._set_checked_silently(self.ui.vlc_checkbox, False)
            self.settings["linux_disable_vlc"] = "False"
            return
        self.settings["linux_disable_vlc"] = "True" if checked else "False"

    def ffmpeg_box_state_changed(self, checked: bool) -> None:
        if not self._setting_is_not_None_str(
            self.settings, "linux_disable_ffmpeg_hwdecoding"
        ):
            self._set_checked_silently(self.ui.ffmpeg_box, False)
            self.settings["linux_disable_ffmpeg_hwdecoding"] = "False"
            return
        self.settings["linux_disable_ffmpeg_hwdecoding"] = "True" if checked else "False"
    
    @staticmethod
    def _setting_is_not_None_str(settings:dict[str,Any],key) -> bool:
        return str(settings.get(key,"None")) != 'None'

    @staticmethod
    def _setting_is_true(value: Any) -> bool:
        """Return True when a stored setting value represents an enabled state."""
        # copied and adapted from src/qualcoder/app.py
        return str(value).lower() == 'true'

                
