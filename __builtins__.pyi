"""A development stub for QualCoder's custom classes, types and aliases (like gettext)
for static type checkers - like ty and Pyright. It holds some type informations
for Classes, Functions, and other objects whose types are not infered automatically
by static typecheckers 

At runtime, QualCoder provides a fallback for _ on import and installs the active
translator at application startup. And the code is throughtlly checked for any 
insconsistency 
--------------------------------------------------------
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

def _(message: str, /) -> str: ...
"""
A definition for gettext.gettext()
"""