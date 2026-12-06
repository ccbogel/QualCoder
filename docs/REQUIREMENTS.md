# Requirements: QualCoder-Fork mit Quellenvielfalt und Relationsebene

Dec 6, 2026 · @Volker Peter Strauß

## Zweck und Arbeitsweise

Der Fork erweitert QualCoder um vier Dinge: mehr Quellenarten wie in MAXQDA, eine zweite Codeebene mit benannten n:m-Relationen, die Übernahme von MAXQDA-Projekten über REFI-QDA und eine moderne Oberfläche. Er bleibt ein eigenständiges Desktop-Programm und läuft nicht im Browser. Dieses Dokument ist die Grundlage für die Umsetzung mit Claude Code; es liegt im Repo als `docs/REQUIREMENTS.md`, und `CLAUDE.md` verweist darauf.

Prioritäten: **MUSS** = ohne das ist der Meilenstein nicht fertig, **SOLL** = gehört dazu, darf aber nachrücken, **KANN** = später. Jede Anforderung hat eine ID (z. B. `REL-04`), die in Commits und PRs genannt wird.

**Arbeitsanweisungen für Claude Code**

1. Erst lesen, dann bauen. Vor dem ersten Meilenstein die betroffenen QualCoder-Module und das Datenbankschema lesen und in `docs/architecture-notes.md` festhalten, wo jede Anforderung im Code andockt. Widerspricht der Code diesem Dokument bei Fakten, gilt der Code; bei inhaltlichen Entscheidungen nachfragen.
2. Ein Meilenstein = ein Branch = ein PR mit kleinen, einzeln lauffähigen Commits.
3. Upstream-fähig bleiben: Neue Funktionen in neue Module (z. B. `relations/`, `importers/`), bestehende Dateien nur minimal anfassen, damit sich Updates von QualCoder weiter einmergen lassen.
4. Bestehende QualCoder-Tabellen nicht umbauen, sondern neue Tabellen ergänzen. Schemaänderungen nur über versionierte Migrationen; ältere Projekte werden beim Öffnen nach automatischem Backup hochgestuft.
5. Nichts Bestehendes brechen: Text-, Bild-, A/V- und PDF-Codierung, Berichte und der REFI-QDA-Export funktionieren nach jedem PR wie vorher.
6. Tests: `pytest` für Datenmodell und Datenbank, Round-Trip-Tests für Import/Export mit kleinen Beispieldateien unter `tests/fixtures/`, `pytest-qt` für Oberflächen-Smoke-Tests, wo es geht.
7. Neue Oberflächentexte übersetzbar anlegen (Deutsch und Englisch), wie die vorhandenen Texte in QualCoder.
8. Bei fachlichen Unklarheiten nicht raten, sondern die Frage im Abschnitt „Offene Fragen“ ergänzen und mich fragen.

## Ausgangslage: QualCoder 4.0

Basis ist [QualCoder](https://github.com/ccbogel/QualCoder) 4.0 (Branch `master`, Commit `8570cbe` vom 6. Dezember 2026): Python ab 3.12, PyQt6, eine SQLite-Datenbank pro Projekt, Datenbankversion v18, Lizenz LGPL-3.0. Wichtig für den Fork: QualCoder hat bereits eine einfache Form von Ebene 2, nämlich binäre, benannte Links zwischen codierten Segmenten.

| Bereich | Ist-Stand im Code | Bedeutung für den Fork |
| --- | --- | --- |
| Projekt | Ordner `<name>.qda` mit `data.qda` (SQLite) und Unterordnern für Dokumente, Bilder, Audio, Video | bleibt so |
| Migrationen | Inline in `__main__.py`: prüft Spalten/Tabellen per `try/except` und setzt `project.databaseversion` hoch (v1–v18) | eigene Migrationen sauber getrennt ergänzen (siehe Datenmodell) |
| Quellen | Tabelle `source` (`fulltext` für Text, `mediapath` für Medien und PDF, `av_text_id` verknüpft Transkript mit Medium) | erweitern, nicht ersetzen |
| Textformate | docx, odt, rtf, tex, txt, htm/html, epub, md | Basis für Web-Import |
| PDF | Import über PyMuPDF; Codierung als Text und als Fläche (`code_image.pdf_page`) | reicht weitgehend |
| Bilder | nur jpg, jpeg, png | erweitern |
| Audio/Video | flac, m4a, mp3, ogg, wav / mkv, mov, mp4, m4v, wmv, webm; Abspielen über `python-vlc` | erweitern um Transkription |
| Transkripte | txt, srt, vtt, an Medium gekoppelt | Basis für Zeitstempel-Sync |
| Umfragen | csv, xlsx (`import_survey.py`) | Fallbasis vorhanden |
| Literatur | RIS und Zotero (`ris.py`, `manage_references_import_zotero.py`) | vorhanden |
| Projektimport | REFI-QDA (`refi.py`), RQDA, Taguette, Sonal | REFI-Import prüfen und härten |
| Codes | `code_name` (mit `catid` und `supercid` für Untercodes), `code_cat` (Hierarchie über `supercatid`) | Ebene 1, bleibt |
| Codierungen | `code_text` (Zeichen-Offsets `pos0`/`pos1`), `code_image` (Rechteck, optional PDF-Seite), `code_av` (Millisekunden `pos0`/`pos1`) | Belege für Ebene 2 |
| Segment-Links | `coded_links` (seit v18): genau 1 Quelle → 1 Ziel zwischen Segmenten (`ctid`, `imid`, `avid`), Relation als Freitext `reltype`, Stärke, Memo; Oberfläche in `manage_segment_links.py`, `select_linked_coded.py` | Vorläufer von Ebene 2, wird migriert |
| Graph | `graph` und `gr_*`-Tabellen; Linien zwischen Codes mit Beschriftung (`gr_cdct_line_item.label`) | rein visuell, pro Graph, keine Daten-Relation |
| Relationen-Bericht | `report_relations.py` berechnet Überlappungen zwischen Codes im Text | Analyse, keine benannten Relationen |
| KI | LangChain, OpenAI/Blablador, lokale Embeddings | Datenschutz: standardmäßig aus |
| Tests | `tests/` mit `pytest` und `fixtures/` | dort weiter aufbauen |

Was fehlt für Ebene 2: ein verwalteter Katalog von Relationstypen, Relationen mit mehr als zwei Beteiligten (n:m), Codes und Kategorien als Beteiligte statt nur Segmente, Rollen der Beteiligten und Belege aus den Daten.

## Begriffe

Zwei Ebenen: Auf Ebene 1 hängen Konzeptcodes an Datenstellen, auf Ebene 2 verbinden benannte Relationen beliebig viele Codes, Kategorien oder Segmente miteinander. Diese Begriffe gelten im Code, in der Datenbank und in der Oberfläche.

| Begriff | Bedeutung | Beispiel |
| --- | --- | --- |
| Segment | Codierte Stelle in einer Quelle: Textbereich, Bildregion, PDF-Fläche oder Zeitbereich in Audio/Video | Interview 3, Zeichen 1204–1388 |
| Konzeptcode (Ebene 1) | Code im Codebaum, der an Segmenten hängt; entspricht dem Konzept im offenen Codieren der Grounded Theory | „Intransparente Entscheidungen“ |
| Kategorie | Gruppe von Konzeptcodes im Codebaum (QualCoder: `code_cat`) | „Führungskultur“ |
| Relationstyp | Benannte Art von Beziehung aus einem verwalteten Katalog, mit Definition, Richtung und Rollen | „verursacht“ (umgekehrt: „wird verursacht von“) |
| Rolle | Platz, den ein Beteiligter in einem Relationstyp einnimmt | bei „verursacht“: Ursache, Wirkung; beim Paradigma-Modell: Bedingung, Kontext, Strategie, Konsequenz |
| Relation (Ebene 2) | Konkrete Aussage, die Beteiligte über einen Relationstyp verbindet; hat Titel, Memo, Status | {Intransparenz, Zeitdruck} → verursacht → {Vertrauensverlust, Rückzug} |
| Beteiligter | Element in einer Rolle einer Relation: Konzeptcode, Kategorie, Segment oder (später) eine andere Relation | „Zeitdruck“ in der Rolle Ursache |
| Beleg | Segment, das eine Relation in den Daten begründet, ohne selbst Beteiligter zu sein | „Weil keiner was erklärt, vertrau ich denen nicht mehr“ |
| Relation codieren | Eine Datenstelle markieren und ihr eine Relation zuweisen; die Stelle wird zum Beleg | wie Codieren auf Ebene 1, nur mit einer Relation |

**n:m heißt hier zweierlei:** Eine Relation hat in jeder Rolle beliebig viele Beteiligte (nicht nur eins zu eins), und jedes Element kann in beliebig vielen Relationen vorkommen. Beteiligte dürfen aus verschiedenen Zweigen des Codebaums, verschiedenen Quellen und verschiedenen Medientypen stammen; genau das erlaubt es, über ein Thema hinaus zu codieren.

## Feature A: Quellenarten

QualCoder deckt Text, PDF, Bilder, Audio/Video, Transkripte, Umfragen und Literatur schon ab; der Fork ergänzt vor allem Webseiten, Zeitmarken-Transkripte, lokale Transkription, Fokusgruppen und mehr Formate, bis der Umfang von MAXQDA erreicht ist.

**Grundregeln für alle Quellen (MUSS)**

1. `QUE-01` Das Original bleibt unverändert im Projektordner; zusätzlich entsteht eine codierbare Fassung (Text, PDF oder Bild). Der SHA-256-Hash des Originals wird gespeichert.
2. `QUE-02` Jede Quelle bekommt Herkunftsdaten: Originalformat, Importdatum, Importweg und bei Webquellen URL und Abrufzeit.
3. `QUE-03` Neue Formate laufen über eine gemeinsame Importer-Schnittstelle in `importers/` (`can_import(path)`, `import_source(path, project)`); jeder registrierte Importer erscheint automatisch im Importdialog.
4. `QUE-04` Ein Import ist atomar: Bricht er ab, bleibt nichts Halbfertiges in Datenbank oder Projektordner.
5. `QUE-05` Codierungen auf neuen Quellarten nutzen die vorhandenen Tabellen `code_text`, `code_image` und `code_av`. So funktionieren Berichte, Suche und REFI-Export ohne Sonderfälle.

| ID | Quelle | Formate | Umsetzung | Priorität |
| --- | --- | --- | --- | --- |
| `QUE-10` | Webseiten | URL, gespeichertes HTML oder MHTML | Beim Import einfrieren: Lesefassung als Text (z. B. mit `trafilatura`) und Vollansicht als PDF (`PyQt6-WebEngine`, `printToPdf`). Webseiten werden nie live codiert. | MUSS |
| `QUE-11` | URL-Listen | csv oder xlsx mit einer URL pro Zeile | Stapelimport über `QUE-10`, mit Fortschrittsanzeige und Fehlerliste | SOLL |
| `QUE-12` | Weitere Bildformate | gif, bmp, tif/tiff, webp, svg | Original behalten, Anzeigekopie als PNG über Pillow (svg über QtSvg) | MUSS |
| `QUE-13` | Weitere A/V-Formate | avi, mpg, wma, aac | Wiedergabe über VLC; bei Problemen Umwandlung mit ffmpeg nach mp4 bzw. m4a | SOLL |
| `QUE-14` | Transkripte mit Zeitmarken | f4/f5 (`#00:01:23-4#`), `[hh:mm:ss]`, srt, vtt | Zeitmarken erkennen und mit dem Medium synchronisieren, Klick auf Text springt im Medium | MUSS |
| `QUE-15` | Lokale Transkription | alle Audio- und Videoformate | `faster-whisper` auf dem eigenen Rechner, kein Cloud-Dienst; Zeitstempel pro Satz; Ergebnis als gekoppeltes Transkript | SOLL |
| `QUE-16` | Fokusgruppen | Transkripte mit Sprecherzeilen (`Name:`) | Sprecher beim Import erkennen, als Fälle anlegen, Beiträge automatisch zuordnen; vorhandenes `speakers.py` prüfen | SOLL |
| `QUE-17` | Kommentare aus Word und PDF | docx-Kommentare, PDF-Annotationen und Markierungen | als Memos an der passenden Stelle übernehmen | SOLL |
| `QUE-18` | Texterkennung (OCR) | gescannte PDFs, Bilder mit Text | OCRmyPDF bzw. Tesseract lokal, als optionale Abhängigkeit | SOLL |
| `QUE-19` | Tabellen als Dokument | xlsx, csv, ods | jede Zelle codierbar; intern Text mit Zuordnung der Zellgrenzen | KANN |
| `QUE-20` | E-Mails | eml, mbox | Text plus Kopfzeilen als Attribute, Anhänge als eigene Quellen | KANN |
| `QUE-21` | Umfragen erweitern | ods, SPSS (.sav) | auf `import_survey.py` aufbauen; .sav über `pyreadstat` | KANN |
| `QUE-22` | Social Media und YouTube | Export-Dateien (JSON, CSV), Untertitel | Import aus Dateien, keine Plattform-Schnittstellen | KANN |

## Feature B: Ebene 1 – Konzeptcodes

Ebene 1 ist in QualCoder weitgehend fertig (Codebaum mit Kategorien und Untercodes, In-vivo-Codieren, Zusammenführen, Memos, Farben) und bleibt im Kern unverändert. Ergänzt wird nur, was die Grounded-Theory-Arbeit direkt stützt.

| ID | Anforderung | Priorität |
| --- | --- | --- |
| `KON-01` | Alle vorhandenen Code-Funktionen bleiben erhalten und verhalten sich wie in QualCoder 4.0. | MUSS |
| `KON-02` | Zusammenführen, Verschieben und Löschen von Codes und Kategorien führt die Ebene-2-Relationen mit: Beim Zusammenführen wandern Beteiligungen auf den Zielcode, beim Löschen fragt ein Dialog, was mit betroffenen Relationen passiert (siehe `REL-13`). | MUSS |
| `KON-03` | Code aufspalten: Segmente eines Codes auswählen und in einen neuen oder bestehenden Code verschieben. | SOLL |
| `KON-04` | Code-Memos mit Verlauf: Jede Änderung eines Memos wird mit Datum gespeichert, ältere Fassungen sind einsehbar. So bleibt nachvollziehbar, wie sich ein Konzept entwickelt hat. | SOLL |
| `KON-05` | Status pro Code: vorläufig, fokussiert, Kernkategorie. Filterbar im Codebaum und in Berichten. | SOLL |
| `KON-06` | Vergleichsansicht: zwei oder mehr Codes nebeneinander mit allen Segmenten aus allen Medientypen (Textausschnitt, Bildausschnitt, abspielbarer A/V-Clip). | SOLL |
| `KON-07` | Protokoll der Veränderungen am Codesystem (Umbenennen, Zusammenführen, Aufspalten) mit Datum; vorhandenes Aktionsprotokoll prüfen und nutzen. | KANN |

## Feature C: Ebene 2 – benannte n:m-Relationen

Eine Relation ist eine eigene, benannte Aussage darüber, wie Konzepte zusammenhängen: Sie verbindet in jeder Rolle beliebig viele Codes, Kategorien oder Segmente, auch aus ganz verschiedenen Themen und Quellen, und wird durch Belege in den Daten gestützt. Technisch ist jede Relation eine Hyperkante, gespeichert als eigener Knoten mit Rollen-Verbindungen zu ihren Beteiligten.

&#91;embedded content: Ebene 2 · eine Relation mit 2 Ursachen, 2 Wirkungen und 3 Belegen\]

Links und rechts stehen Konzeptcodes aus vier verschiedenen Kategorien (Ebene 1), in der Mitte die Relation als eigener Knoten (Ebene 2), unten ihre Belege aus drei Quellen und Medientypen.

### Relationstypen

| ID | Anforderung | Priorität |
| --- | --- | --- |
| `REL-01` | Katalog von Relationstypen verwalten: anlegen, umbenennen, zusammenführen, löschen, in Gruppen ordnen. Jeder Typ hat Name, Definition (Memo) und Farbe. | MUSS |
| `REL-02` | Richtung: gerichtete Typen haben Name und Umkehrname („verursacht“ / „wird verursacht von“), ungerichtete nur einen Namen („widerspricht“, „hängt zusammen mit“). | MUSS |
| `REL-03` | Rollen: Jeder Typ legt seine Rollen fest. Standard bei gerichteten Typen: zwei Rollen mit eigenen Namen (z. B. Ursache, Wirkung); bei ungerichteten: eine Rolle „Beteiligte“. Eigene Rollensätze sind möglich, optional mit Mindest- und Höchstzahl pro Rolle. | MUSS |
| `REL-04` | Mitgelieferte Vorlagen: ein allgemeines Startset (verursacht, ist Bedingung für, ist Teil von, verstärkt, schwächt ab, widerspricht, ist Beispiel für, hängt zusammen mit) und das Paradigma-Modell nach Strauss und Corbin (Bedingung, Kontext, intervenierende Bedingung, Strategie, Konsequenz). Vorlagen sind nur Vorschläge und frei änderbar. | SOLL |
| `REL-05` | Neue Relationstypen lassen sich mitten im Codieren anlegen, ohne den Dialog zu verlassen (Typen entstehen aus den Daten). | MUSS |

### Relationen anlegen und codieren

| ID | Anforderung | Priorität |
| --- | --- | --- |
| `REL-06` | Relation anlegen: Typ wählen, Beteiligte je Rolle hinzufügen (Konzeptcodes, Kategorien, Segmente, gemischt erlaubt), optional Titel, Memo und Status. | MUSS |
| `REL-07` | n:m: beliebig viele Beteiligte pro Rolle; jedes Element darf in beliebig vielen Relationen vorkommen; dasselbe Element nur einmal pro Rolle derselben Relation. | MUSS |
| `REL-08` | Keine Grenzen bei Beteiligten: Sie dürfen aus verschiedenen Zweigen des Codebaums, verschiedenen Quellen und verschiedenen Medientypen kommen. | MUSS |
| `REL-09` | Relation codieren: in Text, PDF, Bild oder Audio/Video eine Stelle markieren, per Kontextmenü oder Tastenkürzel eine bestehende Relation zuweisen oder eine neue anlegen; die Stelle wird Beleg. Trägt die Stelle schon Codes, werden diese als Beteiligte vorgeschlagen. | SOLL |
| `REL-10` | Belege: beliebig viele pro Relation, jeder mit kurzem Kommentar; ein Segment kann Beleg für mehrere Relationen sein. | MUSS |
| `REL-11` | Status pro Relation: Hypothese, gestützt, verworfen; daneben die Zahl der Belege und der Quellen, aus denen sie stammen. | SOLL |
| `REL-12` | Metarelationen: eine Relation als Beteiligte einer anderen („Relation A verstärkt Relation B“). Das Datenmodell erlaubt das von Anfang an; Oberfläche später. | KANN |
| `REL-13` | Integrität: Wird ein Code, eine Kategorie oder ein Segment gelöscht, verschwindet nur die Beteiligung bzw. der Beleg. Relationen, denen dadurch eine Pflichtrolle fehlt, werden als „unvollständig“ markiert und nie stillschweigend gelöscht. Beim Zusammenführen von Codes werden Beteiligungen umgehängt und Doppelungen zusammengefasst. | MUSS |
| `REL-14` | Übernahme von `coded_links`: Beim ersten Öffnen wird jede Zeile einmalig zu einer Relation mit zwei Segment-Beteiligten; der Freitext `reltype` wird zum gerichteten Relationstyp mit den Rollen Quelle und Ziel, Memo und Datum werden übernommen. Die alte Tabelle bleibt unverändert bestehen. | MUSS |
| `REL-15` | Optionales Gewicht pro Relation (0 bis 1), damit die Stärke aus `coded_links.relstrength` erhalten bleibt. | SOLL |

### Auswerten

| ID | Anforderung | Priorität |
| --- | --- | --- |
| `REL-20` | Relationsübersicht: Tabelle aller Relationen mit Filtern nach Typ, Beteiligtem, Status und Quelle der Belege; Export nach xlsx. | MUSS |
| `REL-21` | Code-Steckbrief: für einen Code oder eine Kategorie alle Relationen, in denen er vorkommt, mit Rolle und Belegen. | MUSS |
| `REL-22` | Netzwerkansicht: Codes als Knoten, jede Relation als kleiner eigener Knoten mit beschrifteten Linien zu ihren Beteiligten (so bleiben n:m-Relationen lesbar). Filter nach Typ und Status, Klick öffnet die Belege, Layout mit `networkx` (schon Abhängigkeit). | SOLL |
| `REL-23` | Themenübergreifende Abfrage: Welche Relationen verbinden Kategorie X mit Kategorie Y? Welche Pfade führen von Code A zu Code D über höchstens n Schritte? | SOLL |
| `REL-24` | Bericht pro Relationstyp oder Relation mit allen Belegstellen, als docx oder html, als Grundlage fürs Schreiben der Theorie. | SOLL |

## Datenmodell und Migration

Ebene 2 kommt in fünf neue Tabellen plus eine Versionstabelle; keine bestehende QualCoder-Tabelle wird verändert. Ein Fork-Projekt lässt sich dadurch weiter im normalen QualCoder öffnen (die Relationen sind dort nur unsichtbar), und Updates von QualCoder kollidieren nicht mit dem Schema.

```sql
-- Katalog der Relationstypen
CREATE TABLE rel_type (
  rtid          INTEGER PRIMARY KEY,
  name          TEXT NOT NULL UNIQUE,
  inverse_name  TEXT,                       -- NULL bei ungerichteten Typen
  directed      INTEGER NOT NULL DEFAULT 1,
  groupname     TEXT,
  color         TEXT,
  memo          TEXT,                       -- Definition
  owner TEXT, date TEXT
);

CREATE TABLE rel_role (
  roleid     INTEGER PRIMARY KEY,
  rtid       INTEGER NOT NULL,              -- -> rel_type
  name       TEXT NOT NULL,
  sortorder  INTEGER NOT NULL DEFAULT 0,
  min_count  INTEGER NOT NULL DEFAULT 1,
  max_count  INTEGER,                       -- NULL = unbegrenzt
  UNIQUE (rtid, name)
);

-- Relationen = Hyperkanten
CREATE TABLE relation (
  relid       INTEGER PRIMARY KEY,
  rtid        INTEGER NOT NULL,             -- -> rel_type
  title       TEXT,
  memo        TEXT,
  status      TEXT NOT NULL DEFAULT 'hypothesis',  -- hypothesis | supported | rejected
  weight      REAL,                         -- 0..1, optional
  incomplete  INTEGER NOT NULL DEFAULT 0,
  owner TEXT, date TEXT
);

-- Beteiligte: beliebig viele pro Rolle (n:m)
CREATE TABLE relation_member (
  rmid       INTEGER PRIMARY KEY,
  relid      INTEGER NOT NULL,              -- -> relation
  roleid     INTEGER NOT NULL,              -- -> rel_role
  item_type  TEXT NOT NULL,                 -- code | category | ctid | imid | avid | relation
  item_id    INTEGER NOT NULL,
  owner TEXT, date TEXT,
  UNIQUE (relid, roleid, item_type, item_id)
);
CREATE INDEX idx_relation_member_item ON relation_member (item_type, item_id);

-- Belege: eigene Fundstelle, unabhängig von Ebene-1-Codierungen
CREATE TABLE relation_evidence (
  reid      INTEGER PRIMARY KEY,
  relid     INTEGER NOT NULL,               -- -> relation
  fid       INTEGER NOT NULL,               -- -> source
  kind      TEXT NOT NULL,                  -- text | image | av
  pos0 INTEGER, pos1 INTEGER,               -- text: Zeichen, av: Millisekunden
  x1 INTEGER, y1 INTEGER, width INTEGER, height INTEGER, pdf_page INTEGER,
  seltext   TEXT,
  comment   TEXT,
  owner TEXT, date TEXT
);
CREATE INDEX idx_relation_evidence_fid ON relation_evidence (fid);

-- Eigene Versionsführung des Forks
CREATE TABLE fork_meta (key TEXT PRIMARY KEY, value TEXT);
```

**Regeln fürs Datenmodell**

1. `DAT-01` Belege speichern ihre Fundstelle selbst (wie `code_text`, `code_image`, `code_av`), damit eine Stelle Beleg sein kann, ohne vorher auf Ebene 1 codiert zu sein.
2. `DAT-02` Referenzen auf Codes, Kategorien, Segmente und Quellen werden per SQLite-Trigger sauber gehalten (`AFTER DELETE` auf `code_name`, `code_cat`, `code_text`, `code_image`, `code_av`, `source`), nicht über `PRAGMA foreign_keys`. So bleibt die Datenbank auch dann konsistent, wenn unveränderter QualCoder-Code löscht. Nach dem Entfernen einer Beteiligung prüft die Anwendung die Pflichtrollen und setzt `incomplete`.
3. `DAT-03` Zusammenführen von Codes hängt `relation_member` um, bevor der alte Code gelöscht wird (sonst entfernt der Trigger die Beteiligung). Die Merge-Funktionen in `code_tree.py` dafür gezielt erweitern.
4. `DAT-04` Wird ein Text in `edit_textfile.py` bearbeitet, werden die Positionen in `relation_evidence` genauso nachgeführt wie die in `code_text`.
5. `DAT-05` Migrationen des Forks liegen in einem eigenen Modul (z. B. `fork_migrations.py`) als geordnete Liste, laufen nach den QualCoder-eigenen Upgrades und führen ihre Version in `fork_meta`, nie in `project.databaseversion`.
6. `DAT-06` Vor jeder Migration wird `data.qda` mit Zeitstempel gesichert; jede Migration läuft in einer Transaktion.
7. `DAT-07` Zugriff auf die neuen Tabellen nur über eine kleine Datenschicht (z. B. `relations/model.py`) mit Unit-Tests, nicht verstreut in Dialogen.

## Oberfläche und Arbeitsabläufe

Der wichtigste Ablauf ist das Verbinden über Dokumente und Themen hinweg: eine Stelle in Quelle A markieren, zu Quelle B wechseln, dort weitere Stellen oder Codes dazunehmen und erst dann die Relation benennen. Dafür gibt es eine Ablage („Relation in Arbeit“), die beim Wechseln zwischen Quellen offen bleibt.

| ID | Anforderung | Priorität |
| --- | --- | --- |
| `UI-01` | Relationssystem als eigenes Fenster neben dem Codebaum: Gruppen → Relationstypen → Relationen als Baum, Anzahl der Belege in Klammern, Drag-and-drop zum Umordnen. | MUSS |
| `UI-02` | Relationsdialog: Typ mit Suchfeld wählen, Rollen als nebeneinanderliegende Felder, Beteiligte per Drag-and-drop aus Codebaum oder Segmentliste oder per Suche hinzufügen; Titel, Memo, Status. | MUSS |
| `UI-03` | In allen Codieransichten (Text, PDF, Bild, Audio/Video) gibt es „Relation codieren …“ im Kontextmenü und als Tastenkürzel. Belege sind als eigene Markierung sichtbar (gestrichelt in der Farbe des Relationstyps) und klar von Codes unterscheidbar; Mauszeiger darüber zeigt die Relation. | MUSS |
| `UI-04` | Ablage „Relation in Arbeit“: ein Seitenfeld, in das man Segmente, Codes und Kategorien aus beliebigen Quellen sammelt; daraus mit einem Klick eine Relation anlegen und die Elemente den Rollen zuordnen. | MUSS |
| `UI-05` | Rechtsklick auf einen Code oder eine Kategorie öffnet den Code-Steckbrief (`REL-21`). | MUSS |
| `UI-06` | Netzwerkansicht (`REL-22`) als eigener Reiter; vorhandene Graph-Bausteine aus `view_graph.py` wiederverwenden, wo es passt. | SOLL |
| `UI-07` | Ebene 2 lässt sich in den Einstellungen ausblenden, damit die Oberfläche schlank bleibt, wenn man nur offen codiert. | SOLL |

Neue Tastenkürzel dürfen keine vorhandenen QualCoder-Kürzel überschreiben; Claude Code prüft die bestehende Belegung vorher und schlägt freie Kürzel vor.

## Design und Auslieferung

Der Fork bleibt ein eigenständiges Desktop-Programm auf Basis von PyQt6, mit eigenem Fenster und eigenem Installer, ohne Bedienung im Browser und ohne lokalen Webserver. Modern heißt hier: eine ruhige, klare Oberfläche aus einem einheitlichen Design-System, hell und dunkel, mit weniger verschachtelten Dialogen.

Ist-Stand in QualCoder 4.0: Die Oberflächen kommen aus Qt-Designer-Dateien (`GUI/`, `rebuild_ui.py`), das Aussehen aus dem Fusion-Stil mit drei Farbpaletten (System, hell, dunkel) in `themes.py`, und viele Funktionen öffnen eigene Dialogfenster. Installer-Bausteine gibt es schon: `qualcoder.spec` (PyInstaller), `mac_build-dmg.sh`, `debian_build-deb.sh`. Außerdem kann QualCoder einen lokalen MCP-Server für KI-Werkzeuge starten (`ai_mcp_server.py` mit uvicorn).

### Eigenständiges Programm

| ID | Anforderung | Priorität |
| --- | --- | --- |
| `APP-01` | Natives Desktop-Programm mit PyQt6: eigenes Fenster, Menüs und Tastenkürzel nach den Gewohnheiten des Betriebssystems. Keine Oberfläche im Browser, kein Electron, kein lokaler Webserver für die Bedienung. | MUSS |
| `APP-02` | Installer für Windows (.exe), macOS (.dmg, Apple Silicon und Intel) und Linux (AppImage oder .deb), gebaut mit den vorhandenen PyInstaller-Skripten in GitHub Actions bei jedem Versions-Tag; Installation ohne Python-Kenntnisse. | MUSS |
| `APP-03` | Der lokale MCP-Server und alle KI-Dienste sind standardmäßig aus; ohne ausdrückliches Einschalten öffnet das Programm keinen Netzwerk-Port. | MUSS |
| `APP-04` | Eingebettete Web-Technik (`PyQt6-WebEngine`) nur intern, etwa für den Webseiten-Import (`QUE-10`), nie als Grundlage der Oberfläche. | MUSS |
| `APP-05` | Eigener Name, eigenes Icon und eigener Einstellungsordner, damit der Fork neben einem normalen QualCoder installiert sein kann. | SOLL |
| `APP-06` | Start in unter 5 Sekunden auf einem aktuellen Laptop (Zielwert); schwere Bibliotheken wie KI-Modelle oder Whisper werden erst bei Bedarf geladen. | SOLL |

### Modernes Design

| ID | Anforderung | Priorität |
| --- | --- | --- |
| `DES-01` | Design-System an einer Stelle: Farben, Schriftgrößen, Abstände und Eckenradien als Tokens in einer Datei (z. B. `design/tokens.py`), daraus erzeugt ein Qt-Stylesheet (QSS) und die Palette. Neue Ansichten enthalten keine fest eingetragenen Farben. | MUSS |
| `DES-02` | Hell und dunkel, standardmäßig nach Systemeinstellung, umschaltbar; ein ruhiger Akzentton; Code- und Relationsfarben bleiben in beiden Modi gut lesbar. | MUSS |
| `DES-03` | Eine moderne Schrift wird mitgeliefert (z. B. Inter, freie OFL-Lizenz) mit System-Fallback; klare Abstufung von Titel, Text und Hilfstext; die Schriftgröße bleibt einstellbar. | MUSS |
| `DES-04` | Einheitliche Linien-Icons über das schon eingebundene `qtawesome` (Material Design Icons), keine gemischten Icon-Stile. | MUSS |
| `DES-05` | Hauptfenster in drei Bereichen: links Navigation (Quellen, Codes, Relationen), in der Mitte die Arbeitsfläche mit Reitern, rechts ein Detailbereich (Memo, Code-Steckbrief, Belege). Neue Funktionen kommen als andockbare Bereiche statt als modale Dialoge, wo es geht. | MUSS |
| `DES-06` | Ein Vorschaufenster (`tools/design_preview.py`) zeigt alle Bausteine des Design-Systems hell und dunkel; ich gebe es frei, bevor bestehende Ansichten umgestellt werden. | MUSS |
| `DES-07` | Scharfe Darstellung auf hochauflösenden Bildschirmen und bei 100 bis 200 % Skalierung. | MUSS |
| `DES-08` | Befehlspalette mit Strg+K bzw. Cmd+K: Codes, Quellen, Relationen und Befehle durch Tippen finden und ausführen. | SOLL |
| `DES-09` | Bestehende QualCoder-Ansichten schrittweise umstellen, zuerst Text codieren, Codebaum und Quellenverwaltung. Die Umstellung läuft über Stylesheet und Palette statt über einen Umbau der .ui-Dateien, damit Updates von QualCoder einmergebar bleiben. | SOLL |
| `DES-10` | Barrierearm: Kontrast mindestens WCAG AA, vollständig per Tastatur bedienbar, sichtbarer Fokus. | SOLL |

## REFI-QDA und Übernahme aus MAXQDA

MAXQDA-Projekte kommen über das offene Format REFI-QDA (.qdpx) herein, das `refi.py` schon liest; der Fork härtet diesen Import mit echten MAXQDA-24-Exporten und schließt die bekannten Lücken durch Nachimporte.

Laut [MAXQDA-Handbuch](https://www.maxqda.com/help-mx24/reports/export-and-import-refi-qda-projects) enthält der Export Dokumente, Dokumentgruppen, Codes, codierte Segmente mit Kommentaren, Memos, interne Links und Dokumentvariablen. Es fehlen: Text-Codierungen auf PDFs, mit Medien verknüpfte Transkripte, Formatierung (Texte kommen als Plain Text), Fokusgruppen-Sprecher, Paraphrasen, Summaries, Dokumentsets sowie Code- und Sprechervariablen. Die Spezifikation steht in [REFI-QDA 1.5](https://openqda.github.io/refi-tools/docs/standard/REFI-QDA-1-5.pdf).

| ID | Anforderung | Priorität |
| --- | --- | --- |
| `RFI-01` | Import einer MAXQDA-24-.qdpx mit `refi.py` an echten Testprojekten prüfen (Text, PDF mit Flächen, Bild, Audio, Video, Memos, Variablen); Abweichungen in `docs/refi-maxqda.md` festhalten und beheben. Testdateien als Fixtures ablegen. | MUSS |
| `RFI-02` | Interne Links aus MAXQDA (im .qdpx als `Link`-Elemente) als Ebene-2-Relationen übernehmen: Typ „MAXQDA-Link“, zwei Segment-Beteiligte. Bisher liest `refi.py` Links nur für NVivo-Anmerkungen. | MUSS |
| `RFI-03` | Nachimport von PDF-Codierungen: die aus MAXQDA als Excel exportierte Liste codierter Segmente (Dokument, Code, Segmenttext) einlesen, den Segmenttext im Text des PDFs suchen (Leerraum normalisiert, unscharfe Suche mit dem schon eingebundenen `diff-match-patch`) und als Codierung anlegen. Nicht eindeutige Treffer kommen in eine Prüfliste. | SOLL |
| `RFI-04` | Transkripte nachträglich koppeln: aus MAXQDA exportierte Transkripte mit Zeitmarken über `QUE-14` einlesen und dem bereits importierten Medium zuordnen. | SOLL |
| `RFI-05` | Export von Ebene 2 in .qdpx: jede Relation als binäre `Link`-Elemente zwischen ihren Beteiligten (Name = Relationstyp), damit andere Programme zumindest die Verbindungen sehen. Das ist verlustbehaftet und wird beim Export so angezeigt. | SOLL |
| `RFI-06` | Verlustfreier Austausch von Ebene 2 als eigene JSON-Datei (Typen, Rollen, Relationen, Beteiligte, Belege) mit Import und Export; ein Round-Trip-Test zeigt identische Daten. | MUSS |

## Nicht-funktionale Anforderungen

Alles läuft lokal, und keine Forschungsdaten verlassen den Rechner, ohne dass ich es ausdrücklich auslöse. Alle Punkte sind MUSS.

1. `NFR-01` Offline-fähig: Alle Funktionen außer dem Webseiten-Import arbeiten ohne Internet. Netzzugriff gibt es nur nach ausdrücklichem Auslösen.
2. `NFR-02` Datenschutz: Transkription und OCR laufen lokal. Die vorhandenen KI-Funktionen (OpenAI, Blablador) sind im Fork standardmäßig ausgeschaltet und als externe Dienste gekennzeichnet.
3. `NFR-03` Leistung, Zielwerte für ein Projekt mit 200 Quellen, 20.000 Segmenten und 2.000 Relationen: Relationsübersicht und Code-Steckbrief öffnen in unter 1 Sekunde, Markierungen in Codieransichten bleiben flüssig. Ein Testskript erzeugt ein solches Projekt.
4. `NFR-04` Plattformen: Windows, macOS und Linux wie QualCoder, jeweils als installierbares Desktop-Programm (siehe APP-02).
5. `NFR-05` Kompatibilität in beide Richtungen: Fork-Projekte öffnen sich im normalen QualCoder 4.0 (Relationen werden ignoriert), normale QualCoder-Projekte öffnen sich im Fork (Migration mit Backup).
6. `NFR-06` Schwere Abhängigkeiten (`faster-whisper`, OCRmyPDF, `PyQt6-WebEngine`, `trafilatura`) sind optional. Ohne sie startet die Anwendung normal, und die betroffenen Funktionen zeigen einen Installationshinweis.
7. `NFR-07` Tests und CI: `pytest` läuft bei jedem PR in GitHub Actions; die Datenschicht `relations/model.py` ist zu mindestens 80 % durch Tests abgedeckt.
8. `NFR-08` Lizenz: Der Fork bleibt LGPL-3.0. Neue Dateien tragen denselben Lizenzkopf wie die vorhandenen; Lizenzen neuer Abhängigkeiten stehen in `docs/dependencies.md`.
9. `NFR-09` Fehler und Protokoll über den vorhandenen `logging`-Mechanismus; Fehlermeldungen in der Oberfläche sind verständlich und nennen, was zu tun ist.

## Meilensteine und Akzeptanzkriterien

Zuerst kommt das Datenmodell für Ebene 2, dann die Kernoberfläche, danach die MAXQDA-Übernahme, damit ich mit echten Projekten wechseln kann; die neuen Quellenarten folgen. Jeder Meilenstein ist ein PR und erst fertig, wenn seine Akzeptanzkriterien als Tests oder als dokumentierter Handtest erfüllt sind.

1. **M0 Bestandsaufnahme**
   - Inhalt: Entwicklungsumgebung, `docs/architecture-notes.md` mit Andockpunkten für jede Anforderung, CI mit den vorhandenen Tests und Installer-Builds für alle drei Systeme (`APP-02`, `APP-03`).
   - Fertig, wenn: die Notizen existieren, die bestehenden Tests in CI grün laufen, für Windows, macOS und Linux je ein startfähiger Installer entsteht und offene Punkte in „Offene Fragen“ stehen.
2. **M1 Datenmodell Ebene 2**
   - Inhalt: `DAT-01` bis `DAT-07`, `REL-14`, `REL-15`, `RFI-06`, `relations/model.py`.
   - Fertig, wenn: Tests zeigen, dass eine Relation mit je 3 Beteiligten in 2 Rollen gespeichert und gelesen wird; das Löschen eines Codes entfernt nur seine Beteiligung und setzt `incomplete`; das Zusammenführen zweier Codes hängt Beteiligungen um; `coded_links` werden übernommen; der JSON-Round-Trip ist verlustfrei; ein Fork-Projekt öffnet sich im normalen QualCoder 4.0.
3. **M2 Kernoberfläche Ebene 2 (Text und PDF)**
   - Inhalt: `REL-01` bis `REL-11`, `REL-13`, `REL-20`, `REL-21`, `UI-01` bis `UI-05`, `KON-02`; vorher `DES-01` bis `DES-07` mit dem Vorschaufenster zur Freigabe, alle neuen Ansichten bauen darauf auf.
   - Fertig, wenn: dieser Ablauf ohne Fehler geht: Typ „verursacht“ anlegen, aus zwei Kategorien je einen Code als Ursache und aus zwei anderen je einen Code als Wirkung zuordnen, Belege aus zwei verschiedenen Dokumenten codieren, die Relation erscheint im Code-Steckbrief aller vier Codes und in der Übersicht. Das Vorschaufenster des Design-Systems ist von mir freigegeben, und alle neuen Ansichten folgen ihm in hell und dunkel.
4. **M3 MAXQDA-Übernahme**
   - Inhalt: `RFI-01` bis `RFI-04`.
   - Fertig, wenn: ein echtes MAXQDA-24-Testprojekt mit Text, PDF, Bild, Audio und Video importiert ist, interne Links als Relationen vorliegen, PDF-Codierungen nachimportiert sind und eine Liste der verbliebenen Verluste in `docs/refi-maxqda.md` steht.
5. **M4 Quellen, Kern**
   - Inhalt: `QUE-01` bis `QUE-05`, `QUE-10`, `QUE-12`, `QUE-14`, `APP-04`.
   - Fertig, wenn: eine Webseite per URL als Text und PDF importiert und codiert werden kann, gif/tif/webp/svg sich codieren lassen und ein f4-Transkript mit Zeitmarken synchron zum Medium läuft.
6. **M5 Ebene 2 vollständig**
   - Inhalt: Relation codieren in Bild und Audio/Video, `REL-22` bis `REL-24`, `RFI-05`, `UI-06`, `UI-07`, `KON-03` bis `KON-06`, `DES-08`, `APP-05`, `APP-06`.
   - Fertig, wenn: Belege in allen vier Medientypen funktionieren, die Netzwerkansicht n:m-Relationen als eigene Knoten zeigt und der Bericht pro Relationstyp als docx exportiert.
7. **M6 Quellen, erweitert**
   - Inhalt: `QUE-11`, `QUE-13`, `QUE-15` bis `QUE-18`, `DES-09`, `DES-10`.
   - Fertig, wenn: eine Audiodatei lokal transkribiert und gekoppelt wird, eine Fokusgruppe mit Sprechern importiert wird und ein gescanntes PDF nach OCR codierbar ist.
8. **M7 Optional**
   - Inhalt: alle KANN-Punkte (`QUE-19` bis `QUE-22`, `REL-12`, `KON-07`), in der Reihenfolge, die ich dann festlege.

## Offene Fragen

Bis zu meiner Antwort arbeitet Claude Code mit der jeweils genannten Annahme weiter; neue Fragen kommen unten dazu.

| Nr. | Frage | Annahme bis zur Antwort |
| --- | --- | --- |
| 1 | Sollen auch ganze Quellen oder Fälle Beteiligte sein können („Interview 3 widerspricht Interview 7“)? | Nein; das Datenmodell lässt es über neue `item_type`-Werte offen. |
| 2 | Welche Grounded-Theory-Richtung soll die Vorlagen prägen: Paradigma-Modell nach Strauss und Corbin, Glasers Kodierfamilien oder Charmaz? | Allgemeines Startset plus Paradigma-Modell (`REL-04`). |
| 3 | Passen die Statuswerte Hypothese, gestützt, verworfen, oder brauche ich eigene? | Die drei Werte, später erweiterbar. |
| 4 | Arbeite ich allein oder mit weiteren Codierenden, deren Relationen verglichen werden sollen? | Allein; `owner` wird trotzdem gespeichert. |
| 5 | Soll die alte QualCoder-Oberfläche für Segment-Links im Fork bleiben? | Ausgeblendet, Daten werden über `REL-14` übernommen. |
| 6 | Webseiten beim Import immer als Text und PDF speichern oder pro Import wählen? | Beides, abwählbar im Importdialog. |
| 7 | Wie oft sollen Updates von QualCoder eingemergt werden? | Bei jedem QualCoder-Release, als eigener PR. |
| 8 | Gibt es ein MAXQDA-24-Testprojekt, das ich als .qdpx und als Excel-Liste der codierten Segmente exportiere? | Ohne Testdatei bleibt `M3` offen. |
| 9 | Wie sollen Programm und Icon des Forks heißen? | Ein Arbeitstitel bis zur Entscheidung; Einstellungsordner getrennt von QualCoder (APP-05). |
| 10 | Welche Stilrichtung: schlicht und ruhig wie moderne Schreib- und Notizprogramme, oder farbiger? | Schlicht: neutrale Grautöne, ein Akzentton, Farbe vor allem für Codes und Relationen. |
