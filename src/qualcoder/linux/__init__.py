"""
A small module to better organize some specific linux
behaviour, GUI, logic and checks thorught attributes and
methods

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
import os
from typing import Any


def is_var_on_environ(var)->bool:
    """
    Cheks weather var is on os.environ
    """
    return var in os.environ

def xcb_active(settings_data: dict[str, Any]) -> bool:
    """Checks Wetaher xcb is active either via the env var or
    The setting"""
    value:bool=(os.environ.get("QT_QPA_PLATFORM","None") == "xcb"
            or settings_data.get("linux_force_xcb", "None") == "True")
    return value