# -*- coding: utf-8 -*-

"""
This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Author: Volker Peter Strauß (fork with relation level)
https://github.com/v-strauss/QualCoder
https://github.com/ccbogel/QualCoder
"""

"""APP-03, NFR-01, NFR-02: privacy defaults.

QualCoder must start with AI and the external MCP server switched off and must not open
any network socket until the user switches something on.
"""

import psutil

from qualcoder.app import App


def test_default_settings_keep_ai_and_mcp_off(test_home):
    config = test_home / ".qualcoder" / "config.ini"
    config.parent.mkdir(exist_ok=True)  # normally created when qualcoder.__main__ is imported
    if config.exists():
        config.unlink()
    settings = App().settings
    assert settings["ai_enable"] == "False"
    assert settings["mcp_external_enabled"] == "False"
    assert settings["external_mcp_notice_acknowledged"] == "False"


def test_startup_opens_no_network_socket(headless_main_window, qtbot):
    window = headless_main_window
    qtbot.wait(1500)  # let the deferred start-up timers (MCP sync, AI loading) run
    assert not window.external_mcp.is_running
    sockets = [c for c in psutil.Process().net_connections(kind="inet")]
    listening = [c for c in sockets if c.status == psutil.CONN_LISTEN]
    assert listening == [], f"listening sockets after start-up: {listening}"
    assert sockets == [], f"network sockets after start-up: {sockets}"
