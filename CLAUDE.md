# CLAUDE.md – QualCoder fork

This repository is a fork of [QualCoder](https://github.com/ccbogel/QualCoder) that adds a second coding level (named n:m relations), more source types, MAXQDA migration via REFI-QDA and a modern native PyQt6 UI.

## Read first
- `docs/REQUIREMENTS.md` – the requirements (German). Every requirement has an ID such as `REL-04`. The work instructions in section "Zweck und Arbeitsweise" apply.
- `docs/architecture-notes.md` – where each requirement docks into the QualCoder code, the list of FORK-HOOKs, and the upstream merge procedure.
- When the code contradicts the requirements on facts, the code wins: correct the document. For decisions about content, ask Volker and add the question to "Offene Fragen" with a working assumption.

## Rules
- One milestone = one branch = one PR, with small commits that each run. Name the requirement ID in commit messages and PRs (`REL-14: migrate coded_links`).
- New functionality goes into new modules inside the package: `src/qualcoder/relations/`, `importers/`, `design/`, `fork_migrations.py`, `fork_i18n.py`.
- Upstream files are touched only with one-line calls marked `# FORK-HOOK(<ID>)`. Add every new hook to section 4 of `docs/architecture-notes.md`. Never refactor upstream code for style.
- Never change the structure of existing QualCoder tables. New tables and triggers only, through versioned migrations in `fork_migrations.py`. The fork's version lives in `fork_meta`, never in `project.databaseversion`.
- `App.version` must keep starting with "QualCoder ", or vanilla QualCoder refuses to open fork projects.
- New UI strings are translatable (German and English). Fork strings use the fork's own gettext domain, not `qualcoder.pot`.
- New source files carry the LGPL header used by upstream files (see the top of `src/qualcoder/code_tree.py`).
- Check keyboard shortcuts against the list in `docs/architecture-notes.md` before adding one.
- Never weaken privacy defaults: AI, the external MCP server and any network access stay off until the user switches them on.

## Commands
```bash
uv sync --group dev --python 3.13              # environment (.venv)
uv pip install -r dev/fork/requirements-dev.txt  # fork test tools (pytest-qt, pytest-cov, polib)
uv run qualcoder                                # start the app from source
uv run pytest tests/fork                        # fork tests
uv run pytest tests                             # all tests, including upstream's unittest tests
uv run python tools/run_upstream_tests.py       # upstream tests against tests/upstream_known_failures.txt
uv run python tools/check_vanilla_compat.py     # vanilla QualCoder (upstream base commit) opens a fork project
uv run python tools/build_fork_i18n.py          # extract fork strings, update i18n/fork/de.po, compile .mo
uv run python tools/make_perf_project.py        # NFR-03 timings with 200 sources, 20,000 segments, 2,000 relations
```
`tests/conftest.py` sets `QT_QPA_PLATFORM=offscreen` and points `HOME` at a temporary folder, so tests never touch `~/.qualcoder`.

## Tests
- Fork tests live in `tests/fork/` (pytest, pytest-qt). Upstream tests stay unchanged and must stay green.
- Use the `qda_project` fixture for a fresh project; it copies the empty v18 project in `tests/fixtures/empty_v18.qda/`, created from upstream code by `tools/make_fixture_project.py`.
- `relations/model.py` needs at least 80 % test coverage (CI fails below 80 % for `qualcoder.relations`).
- Fixtures in `tests/fork/conftest.py`: `rel_project` (filled project with the fork schema: path, conn, ids), `model` (a `RelationsModel` on it), `headless_main_window`.

## Level 2 in code
- Read and write relation tables only through `relations/model.py` (`RelationsModel`), never with SQL in dialogs.
- Fork strings use `tr()` from `fork_i18n.py`; run `tools/build_fork_i18n.py` and add the German text to `i18n/fork/de.po` (a test fails on untranslated strings).

## Remotes
- `origin` = github.com/v-strauss/QualCoder (the fork), `upstream` = github.com/ccbogel/QualCoder.
- Merge upstream once per QualCoder release, in its own PR (see `docs/architecture-notes.md`, section 5).
