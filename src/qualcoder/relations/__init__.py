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

"""Level 2 of the fork: named n:m relations between codes, categories, codings and passages.

schema.py      tables and triggers (DAT-01, DAT-02)
model.py       the only way the rest of the program reads and writes them (DAT-07)
hooks.py       one-line calls from upstream code (DAT-03, DAT-08)
text_anchor.py keeps passage positions in step with text edits (DAT-04)
coded_links.py takes over QualCoder's coded_links (REL-14)
exchange.py    lossless JSON import and export (RFI-06)
"""
