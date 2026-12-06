# Architektur-Notizen des Forks

Stand: 6.12.2026, geprüft gegen QualCoder `8570cbe` (upstream `master`, 4.1 in Entwicklung, Datenbank v18). Zeilennummern beziehen sich auf diesen Commit und verschieben sich mit jedem Upstream-Merge; maßgeblich ist der Funktionsname. Pfade ohne Präfix liegen in `src/qualcoder/`.

## 1. Grundsätze

- **Neuer Code in neuen Modulen**, alle innerhalb des Pakets `qualcoder`, damit PyInstaller sie ohne Zusatzangaben mitnimmt:
  - `relations/` – Ebene 2: `schema.py` (DDL, Trigger), `model.py` (Datenschicht, `DAT-07`), `hooks.py` (Einstiegspunkte für QualCoder-Code), `exchange.py` (JSON, `RFI-06`), später Oberflächen.
  - `fork_migrations.py` – Migrationen des Forks (`DAT-05`, `DAT-06`).
  - `importers/` – Importer-Schnittstelle und neue Quellarten (ab M4).
  - `design/` – Tokens, Palette, QSS (ab M2).
  - `fork_i18n.py` – eigene gettext-Domäne `qualcoder_fork` (ab M2), damit `qualcoder.pot` von Upstream nie kollidiert.
- **Upstream-Dateien nur über einzeilige Haken** der Form

  ```python
  relations.hooks.before_code_merge(self.app.conn, old_cid, new_cid)  # FORK-HOOK(DAT-03)
  ```

  Jeder Haken steht in Abschnitt 4. Nach jedem Upstream-Merge: `git grep -n "FORK-HOOK"` muss genau diese Liste ergeben.
- **Keine Strukturänderung an QualCoder-Tabellen.** Nur neue Tabellen und Trigger (siehe `docs/REQUIREMENTS.md`, „Datenmodell und Migration“).
- **Tests des Forks** in `tests/fork/` (pytest, pytest-qt). Die QualCoder-Tests bleiben unverändert.

## 2. Ablauf beim Öffnen eines Projekts

`MainWindow.open_project()` (`__main__.py:3455`) ruft `_open_project_steps()` (`__main__.py:3514`) auf. Auch ein neues Projekt läuft hier durch: `new_project()` (`__main__.py:3184`) legt das Schema in v18 an und ruft dann `open_project(…, "yes")`.

| Schritt | Ort | Bedeutung für den Fork |
| --- | --- | --- |
| Prüfung, ob `project.about` „QualCoder“ enthält; Schreibprobe | `__main__.py:201-256` | `App.version` muss mit „QualCoder “ beginnen (`app.py:120`), sonst lehnt der normale QualCoder Fork-Projekte ab (`APP-05`, `NFR-05`) |
| Verbindung, Fenstertitel | bis `__main__.py:3589` | – |
| **Haken 1:** Sicherung vor QualCoder-Upgrades | vor `__main__.py:3591` („Check avid column …“) | `fork_migrations.backup_if_upstream_upgrade()`: sichert `data.qda`, wenn `databaseversion` älter als v18 ist (`DAT-06`) |
| QualCoder-Upgrades v2–v18 | `__main__.py:3591-3891` | nicht transaktional, Sondenprinzip per `try/except` |
| **Haken 2:** Fork-Migrationen | nach `__main__.py:3891` (Ende v18-Block) | `fork_migrations.run()`: Migrationen, Trigger, `coded_links`-Abgleich, Fundstellen neu verankern, verwaiste Einträge entfernen |
| Aufräumen verwaister Codierungen, Hierarchie-Reparatur | `__main__.py:3893-3984` | löscht `code_text`-Zeilen → Trigger halten Ebene 2 sauber |
| `vacuum` | `__main__.py:3986` | kann `rowid` von Tabellen ohne `INTEGER PRIMARY KEY` neu nummerieren (z. B. `coded_links`) |
| Sicherung von QualCoder (nur wenn `backup_on_open`) | `__main__.py:4006-4016`, `App.save_backup()` `app.py:1515` | entsteht **nach** den Upgrades |

## 3. Andockpunkte je Anforderung

Art: **neu** = nur neue Module, **Haken** = einzeiliger Aufruf in Upstream-Code, **Signal** = vorhandener Erweiterungspunkt ohne Änderung, **Änderung** = größerer Eingriff in Upstream-Code.

### Datenmodell und Migration (M1)

| ID | QualCoder-Code | Fork | Art |
| --- | --- | --- | --- |
| `DAT-01`, `DAT-02` | Löschungen in `code_tree.py`, `code_organiser.py`, `manage_files.py` (`delete` 3948, `delete_button_multiple_files` 3805), `ai_llm.py`, `ai_mcp_server.py`, Aufräumen in `__main__.py:3893` | `relations/schema.py`: Trigger auf `code_name`, `code_cat`, `code_text`, `code_image`, `code_av`, `source`, `rel_passage`, `relation`, `relation_member` | neu |
| `DAT-03` | `code_tree.merge_codes` 1551 (löscht doppelte Codierungen bei `IntegrityError`; nur `code_text` hat einen Unique-Constraint), `code_tree.merge_category` 1430, `code_organiser.apply_model_changes` 1527 / `update_merged_coded_segments` 1728. `ai_llm.py` und `ai_mcp_server.py` löschen nur (keine Zusammenführung), das decken die Trigger | `relations/hooks.before_code_merge()`, `before_category_merge()` | Haken (4 Stellen) |
| `DAT-04` | `source.fulltext` wird geschrieben in `edit_textfile.accept` 596, `code_text.py` 6079 / 6246 (Bearbeitungsmodus), `code_pdf.py` 6514, `view_av.py` 739 / 1987, `manage_files.py` 2502 / 2619, `text_file_replacement.load_file_text`; `special_functions` 215/261 ändert nur Codierungsgrenzen | Trigger `fork_source_text_update` → `rel_text_pending`; `relations/text_anchor.py` (`apply_pending` vor dem Lesen von Fundstellen und beim Öffnen, `reanchor_all` als Netz) | neu, kein Haken |
| `DAT-05`, `DAT-06` | `_open_project_steps` | `fork_migrations.py` | Haken (2 Stellen, Abschnitt 2) |
| `DAT-07` | – | `relations/model.py` | neu |
| `DAT-08` | `merge_projects.py`: Ablauf in einer Transaktion, nach `insert_attributes()` (Z. 270) | `relations/hooks.merge_projects(merger)` über `relations/exchange.py` | Haken |
| `REL-14`, `REL-15` | `coded_links` (DDL `__main__.py:3887`), Stärke −1…+1 (`GUI_UIs/ui_link_coded.ui`) | `relations/coded_links.sync()`, bei jedem Öffnen in `fork_migrations.maintain()` | neu |
| `RFI-06` | – | `relations/exchange.py` | neu |

### Ebene 2: Oberfläche (M2, M5)

| ID | QualCoder-Code | Fork | Art |
| --- | --- | --- | --- |
| `REL-04` | Vorlagen in `view_graph_relations.py:43-242` (u. a. Strauss und Corbin) | Vorlagen daraus übernehmen | neu |
| `UI-01`, `UI-04`, `DES-05` | `MainWindow.init_ui` 898-1033; es gibt bisher **keine** `QDockWidget` | Docks am Ende von `init_ui` anlegen | Haken |
| `UI-03` (Text) | `code_text.text_edit_menu` 2234, enthält schon „Start link / End link“ (`link_coded_segment` 2465); Tasten in `keyPressEvent` 3142 | Menüeintrag „Relation codieren …“, Strg+Umschalt+R | Haken |
| `UI-03` (PDF) | `code_pdf.view_menu` 4426, Tasten `handle_key` 4265 | wie Text | Haken |
| `UI-03` (Bild) | `view_image.scene_context_menu` 1990 → `_coded_areas_menu` 2042; neue Flächen werden sofort codiert (`create_code_area` 2452) | Menüeintrag | Haken (M5) |
| `UI-03` (A/V) | `code_av.textedit_menu` 3965, `seekbar_context_menu` 2388 | Menüeintrag | Haken (M5) |
| `UI-05`, `REL-21` | `code_tree.CodeTreeController.tree_menu` 316 sendet `menu_requested(menu, selected)` (396) vor dem Anzeigen | Steckbrief-Eintrag über das Signal | Signal |
| `KON-02`, `REL-13` | `code_tree.delete_code` 876 (löscht ganzen Untercode-Zweig), `delete_category_branch` 978 | Dialog „betroffene Relationen“ vor dem Löschen | Haken |
| `UI-07`, offene Frage 5 | Menüaktion für Segment-Links (`__main__.py`, Fenster ab 2303), `manage_segment_links.py` | Aktion ausblenden | Haken |
| `UI-06`, `REL-22` | `view_graph.py` (Szenen-Bausteine), `networkx` vorhanden | neue Ansicht | neu |
| `DES-08` | Strg+K ist nirgends belegt | Befehlspalette | neu + Haken |

### Quellen (M4, M6)

| ID | QualCoder-Code | Fork | Art |
| --- | --- | --- | --- |
| `QUE-01`–`QUE-05` | `manage_files.import_files` 3005 (if/elif nach Endung, „Not supported file type“ 3178), `load_file_text` 3349, `load_media_reference` 3253; nicht atomar | `importers/` mit Registry; Aufruf vor dem „Not supported“-Zweig; Tabelle `source_meta` | Haken + neu |
| `QUE-10`, `QUE-11` | `html_parser.py` (nur lokale Dateien) | `importers/web.py`, `PyQt6-WebEngine` und `trafilatura` optional | neu |
| `QUE-12` | Bildendungen `manage_files.py:3135` | Anzeigekopie als PNG | Haken |
| `QUE-13` | Wiedergabe VLC oder `media_player_qt.py` (Einstellung `av_player`) | ffmpeg nur als letzter Ausweg | neu |
| `QUE-14`, `RFI-04` | Zeitmarken-Parser dreifach: `view_av.get_timestamps_from_transcription` 1597, `code_av.get_timestamps_from_transcription` 1846, `refi.get_transcript_timepoints` 3069 | zentraler Parser (f4/f5, VTT, `[hh:mm:ss]`), Klick überall im Text | Haken (3 Stellen) |
| `QUE-15` | keine Spracherkennung | `importers/transcribe.py` mit `faster-whisper` | neu |
| `QUE-16` | `speakers.py` legt Codes an, keine Fälle | Fälle ergänzen | Haken |
| `QUE-17` | PDF: `pdf_utils.py:211,269` (Notizen ins Memo, Markierungen als Codierungen); docx-Kommentare fehlen (`docx.py`) | docx-Kommentare | neu |
| `QUE-18` | keine OCR | System-Tesseract/OCRmyPDF, nicht gebündelt | neu |
| `QUE-21` | `manage_files.import_survey` 2733 liest schon csv, tsv, ods, xls, xlsx | nur `.sav` fehlt | neu |

### REFI-QDA und MAXQDA (M3, M5)

| ID | QualCoder-Code | Fork | Art |
| --- | --- | --- | --- |
| `RFI-01` | `refi.import_project` 269, MAXQDA-Sonderfälle (z. B. Zeilen 83, 508, 779, 1588) | Fixtures und `docs/refi-maxqda.md` | Prüfung |
| `RFI-02` | `refi.parse_links` 454 (nur NVivo-Notizen) | GUID-Zuordnung nach dem Import auslesen, Links → Relationen | Haken |
| `RFI-03` | `diff-match-patch` vorhanden (`code_text.py`, `edit_textfile.py`, `view_av.py`) | Excel-Nachimport mit Prüfliste | neu |
| `RFI-05` | `refi.project_xml` 2266 schreibt keine Links | exportierte .qdpx nachbearbeiten | neu |

### Programm, Design, Betrieb

| ID | QualCoder-Code | Fork | Art |
| --- | --- | --- | --- |
| `APP-02` | `qualcoder.spec`, `qualcoder_onefile.spec`, `mac_build-dmg.sh`, `debian_build-deb.sh`; kein Windows-Installer, keine CI-Builds | `.github/workflows/release.yml` baut mit dem unveränderten `qualcoder.spec`; `installer/` benennt das Ergebnis um (Name und Kennungen in `installer/identity.env`): Inno Setup (Windows), `hdiutil` mit Ad-hoc-Signatur (macOS, nur Apple Silicon, offene Frage 19), AppImage (Linux, offene Frage 20); `tools/smoke_start.py` startet jeden Build einmal; vorerst wird nur macOS gebaut (offene Frage 21) | neu |
| `APP-03`, `NFR-02` | `external_mcp.py` (uvicorn, `127.0.0.1:47363`) nur bei `mcp_external_enabled`; `ai_enable` standardmäßig aus; Abfrage beim ersten Start (`ai_first_startup`) | Regressionstest; Abfrage in M5 abschalten | neu |
| `APP-05` | `~/.qualcoder` fest eingetragen: `__main__.py:130`, `app.py:58`, `ai_help_index.py:69`, `refi.py:2117`, `report_code_summary.py:508`, `report_file_summary.py:610`, `simple_wordcloud.py:110/113/193`, `view_graph_relations.py:525`; macOS-Bundle-ID `org.ccbogel.qualcoder`; MCP-Port 47363 | ein zentraler Ordnername | Änderung (M5) |
| `APP-06`, `NFR-06` | torch, transformers, langchain sind feste Abhängigkeiten; KI wird erst bei Bedarf geladen (`ai_runtime.py:28-35`) | Entscheidung in M5 (offene Frage 15) | – |
| `DES-01`, `DES-02`, `DES-09` | Fusion in `__main__.gui()` 4365ff., Paletten in `themes.py`, `tests/test_themes.py` (drei Namen, Akzent `#f89407`, kein QSS auf Standard-Bedienelementen) | `design/`; QSS nur für Fork-Bausteine | neu |
| `DES-03` | Noto Sans eingebettet (`GUI/base64_notosans_helper.py`), Einstellungen `font`, `fontsize` (`app.py:1174-1177`) | Inter zusätzlich | neu |
| `DES-04` | `qtawesome` mit `mdi6` (rund 510 Aufrufe) | gleiche Icons | – |
| i18n (Arbeitsanweisung 7) | gettext `_()` mit `qualcoder.pot`, Qt `.ts` für .ui-Dateien, `rebuild_lang.py` | eigene Domäne `qualcoder_fork` | neu |
| `NFR-09` | Logging nach `~/.qualcoder/QualCoder.log` (`__main__.py:130-157`), Modul-Logger `getLogger(__name__)` | gleiche Logger | – |

## 4. Geplante FORK-HOOKs

| Meilenstein | Datei | Stelle | Aufruf |
| --- | --- | --- | --- |
| M1 | `__main__.py` | Import (Z. 114) | `from qualcoder import fork_migrations` |
| M1 | `__main__.py` | `_open_project_steps`, vor den Upgrades (Z. 3591) | `fork_migrations.before_upstream_upgrades` |
| M1 | `__main__.py` | `_open_project_steps`, nach dem v18-Block (Z. 3894) | `fork_migrations.on_project_open` |
| M1 | `code_tree.py` | Import (Z. 41); `merge_category` vor `delete from code_cat` (Z. 1480); `merge_codes` vor dem Umhängen der Codierungen (Z. 1598) | `relations.hooks.before_category_merge`, `before_code_merge` |
| M1 | `code_organiser.py` | Import (Z. 44); `apply_model_changes` vor `delete from code_cat` (Z. 1592); `update_merged_coded_segments` (Z. 1734) | `relations.hooks.before_category_merge`, `before_code_merge` |
| M1 | `merge_projects.py` | Import (Z. 34); nach `insert_attributes()` (Z. 271) | `relations.hooks.merge_projects` |
| M2 | `__main__.py` | Ende von `init_ui` | Docks des Forks |
| M2 | `code_text.py`, `code_pdf.py` | Kontextmenü, Tasten | „Relation codieren …“ |
| M2 | `code_tree.py` | `delete_code`, `delete_category_branch` | Dialog betroffene Relationen |

## 5. Upstream-Merge

1. `git fetch upstream` und Branch `upstream-merge-<version>` von `master` anlegen.
2. `git merge upstream/master`; Konflikte betreffen fast nur die FORK-HOOK-Zeilen.
3. `git grep -n "FORK-HOOK"` gegen Abschnitt 4 prüfen; Zeilennummern in diesem Dokument nachziehen.
4. Neue Datenbankversion upstream (v19 …)? Dann die Konstante in `fork_migrations` anpassen und den Fixture-Projektordner neu erzeugen (`tools/make_fixture_project.py`).
5. Alle Tests lokal und in CI grün, dann PR.

## 6. Eigenheiten, die man kennen muss

- **IDs werden wiederverwendet:** QualCoder-Tabellen nutzen `INTEGER PRIMARY KEY` ohne `AUTOINCREMENT`. Ein vergessener Verweis kann später an einer neuen Codierung hängen. Deshalb halten Trigger die Fork-Tabellen sauber, und die Fork-Tabellen selbst nutzen `AUTOINCREMENT`.
- **`coded_links` hat keinen Primärschlüssel**, und `vacuum` beim Öffnen kann die `rowid` ändern. Übernommene Links werden deshalb über den natürlichen Schlüssel erkannt.
- **Aufräumen von `coded_links` ist in QualCoder lückenhaft** (fehlt u. a. in `code_av.py`, `report_codes.py`, `code_tree.py`, `manage_files.py`). Verwaiste Links werden bei der Übernahme übersprungen.
- **Codieransichten** werden einzeln in den Reiter „Codieren“ eingebettet (`tab_layout_helper`, `__main__.py:2895`); nur eine ist gleichzeitig offen.
- **Zwei Übersetzungssysteme:** gettext für Python-Texte, Qt `.ts` für .ui-Dateien.
- **Tests von QualCoder** sind `unittest`-Klassen; viele bauen das Schema per SQL im `setUp` nach. `tests/test_rebuild_lang.py` braucht `polib`, das nicht in den Abhängigkeiten steht.
- **Upstream-Tests sind teils veraltet:** Einige Tests prüfen Methoden oder Spalten, die es im Code nicht mehr gibt (z. B. in `test_qualcoder.py`, `test_irastats_report_html.py`), und einige Qt-Tests lassen den Interpreter auf macOS beim Beenden abstürzen. `tools/run_upstream_tests.py` startet deshalb jede Testdatei in einem eigenen Prozess und schlägt nur bei Fehlern fehl, die nicht in `tests/upstream_known_failures.txt` stehen.
- **Kein Intel-macOS-Build:** PyTorch hat ab 2.3 keine Pakete für Intel-Macs mehr, und torch ist bei QualCoder eine feste Abhängigkeit (offene Frage 19).
- **Trigger liegen in der Datenbank:** Sie wirken auch im normalen QualCoder und in SQL-Werkzeugen. Deshalb dürfen sie nie mit Fehler abbrechen, außer beim Löschen eines Relationstyps oder einer Rolle, die noch verwendet werden. `fork_migrations.maintain()` legt fehlende Trigger bei jedem Öffnen neu an; ändert sich ein Trigger, `TRIGGER_VERSION` in `relations/schema.py` erhöhen.
- **Hooks committen nie:** Funktionen in `relations/hooks.py` laufen in der Transaktion der aufrufenden QualCoder-Funktion (`RelationsModel(autocommit=False)`); rollt QualCoder zurück, rollt auch der Fork zurück.
- **Fork-Texte** stehen in einem eigenen gettext-Katalog (`src/qualcoder/i18n/fork/de.po`, Domäne `qualcoder_fork`), werden mit `tr()` aus `fork_i18n.py` übersetzt und mit `tools/build_fork_i18n.py` erzeugt. Die Sprache ist modulweiter Zustand und wird beim Öffnen eines Projekts aus den Einstellungen gesetzt.
- **Vanilla-Prüfung:** `tools/check_vanilla_compat.py` öffnet ein Fork-Projekt mit dem unveränderten Upstream-Stand (git worktree, Standard `8570cbe`) und prüft danach im Fork die Ebene 2. Nach jedem Upstream-Merge mit `--base <neuer Stand>` laufen lassen; in CI läuft sie mit.
