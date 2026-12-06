# Licences: additions of the fork

`docs/DEPENDENCY_LICENSES.md` lists QualCoder's own dependencies and is maintained
upstream; it is not edited in the fork, so upstream updates merge cleanly. This file lists
what the fork adds, and the licence situation of the installers.

## Licence of the fork

The source code stays under the GNU Lesser General Public License 3.0 or later, like
QualCoder (`LICENSE.txt`; the file headers say "version 3 … or (at your option) any later
version"). New files carry the same header.

The installers bundle components under stronger copyleft licences, among them:

| Component | Licence | Why it matters |
| --- | --- | --- |
| PyQt6 | GPL-3.0-only | Qt bindings used by the whole UI |
| PyMuPDF (`pymupdf`) | AGPL-3.0 or Artifex commercial | PDF import and display |
| EbookLib | AGPL-3.0-or-later | epub import |

A distributed installer therefore has to meet the GPL/AGPL terms of these components
(for example: source code available, licence texts included). The installer notes say so.
This is a summary, not legal advice.

## Dependencies added by the fork

| Name | Used for | Licence | Shipped in installers |
| --- | --- | --- | --- |
| pytest-qt | tests | MIT | no |
| pytest-cov | tests | MIT | no |
| polib | upstream test `test_rebuild_lang.py` | MIT | no |
| psutil | network check in tests (already installed as a dependency of QualCoder's packages) | BSD-3-Clause | yes, via QualCoder's dependencies |

## Build tools (not shipped)

| Tool | Used for | Licence |
| --- | --- | --- |
| Inno Setup | Windows installer | Inno Setup License (free, also commercially) |
| appimagetool | Linux AppImage | MIT |
| hdiutil, codesign | macOS disk image, ad-hoc signature | part of macOS |
