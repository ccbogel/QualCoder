# QualCoder release procedure

**Artifact naming:** `QualCoder_<VERSION>_<OS>_<TYPE>.<ext>`

Examples:
- `QualCoder_4.1_WIN_INSTALLER.exe`
- `QualCoder_4.1_MACOS_DMG.dmg`
- `QualCoder_4.1_LINUX_DEB_amd64.deb`

Use consistent version numbers, OS labels, and artifact names. Add the architecture only when relevant.

1. **Prepare**  
   The release manager confirms the version and date. Merge planned changes, update the version in `pyproject.toml` and `src/qualcoder/app.py`, complete `Release_notes.md`, and ensure CI passes.

2. **Freeze development**  
   Announce the freeze. Afterwards, only approved bug fixes, translation updates, and documentation changes are accepted.

3. **Update translations**  
   Run `rebuild_lang.py`. Give translators a deadline, integrate their updates, and freeze user-visible strings.

4. **Validate and tag**  
   Build a release candidate from one commit. Smoke-test startup, version display, project creation/opening, coding, and translations on each OS. Resolve blockers, then tag the exact validated commit.

5. **Build and test artifacts**  
   Colin builds Windows, Kai builds macOS, and Justin builds Linux. Use the naming convention, test the final artifacts, and generate SHA-256 checksums.

6. **Publish and close**  
   Create a draft GitHub release with the notes, artifacts, and checksums. Verify downloads and distribution mirrors, obtain final approval, publish, and announce the release. Then lift the freeze and monitor user feedback.
