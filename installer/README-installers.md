# QualCoder Relations – installation notes

QualCoder Relations is a fork of QualCoder (https://github.com/ccbogel/QualCoder) with a
relation level. "QualCoder Relations" is a working title.

## First start: the installers are not signed

The installers are not signed with a paid developer certificate, so your system warns
on the first start. This is expected.

- **macOS:** open the app once. When macOS refuses, open System Settings > Privacy &
  Security, scroll down and click "Open Anyway" next to the message about the app, then
  confirm. Alternatively, in Terminal:
  `xattr -dr com.apple.quarantine "/Applications/QualCoder-Relations.app"`
  Only Apple Silicon Macs are supported for now (no Intel build, see the project's open
  question 19).
- **Windows:** when SmartScreen shows "Windows protected your PC", click "More info",
  then "Run anyway".
- **Linux:** make the AppImage executable (`chmod +x QualCoder-Relations-*.AppImage`) and
  start it. If it complains about FUSE, start it with `--appimage-extract-and-run`.

## Side by side with QualCoder

The fork installs under its own name and does not replace an installed QualCoder.
Until milestone M5 it still shares the settings folder `~/.qualcoder` with QualCoder.
Projects stay compatible in both directions: the fork only adds tables, which QualCoder
ignores.

## Licences

The fork's source code is licensed like QualCoder: GNU LGPL 3.0 or later. The installers
bundle third-party components under other licences, among them PyQt6 (GPL 3.0) and
PyMuPDF and EbookLib (AGPL 3.0). The full lists are in `docs/DEPENDENCY_LICENSES.md` and
`docs/DEPENDENCY_LICENSES-fork.md` in the source repository.
