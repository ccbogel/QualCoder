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

Authors: Colin Curtain C, Kai Dröge, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder-org.github.io
https://qualcoder.org/
"""

# Imports references from a local Zotero install (7 or newer) through its local HTTP API
# (read-only, no authentication). One dialog lists libraries and collections on the left and
# their references on the right; attachments are looked up only for the chosen references.

import http.client
import json
import logging
import os
import queue
import re
import sqlite3
import threading
from urllib.parse import urlsplit
from urllib.request import url2pathname

from PyQt6 import QtWidgets, QtCore
import qtawesome as qta

from rispy import TAG_KEY_MAPPING

from .helpers import Message
from .manage_references_import import ATTACHMENT_EXTENSIONS, DialogImportReferences, SNAPSHOT_EXTENSIONS, \
    file_names_for_log, has_document, import_progress_dialog, reference_signature, without_redundant_snapshots
from .ris import create_reference_file_attributes

logger = logging.getLogger(__name__)

# Zotero listens on 127.0.0.1; "localhost" can resolve to IPv6 first and delay every request.
ZOTERO_HOST = "127.0.0.1"
ZOTERO_PORT = 23119
CONNECT_TIMEOUT = 2
READ_TIMEOUT = 60
STATUS_TIMEOUT = 10
LIST_TIMEOUT = 300  # A whole library comes in one reply, sent only once Zotero has built it
USER_LIBRARY = "users/0"

# Content types of attachments QualCoder can import, used when the file name has no extension.
ATTACHMENT_CONTENT_TYPES = {
    "application/pdf": ".pdf", "application/epub+zip": ".epub",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/rtf": ".rtf", "text/rtf": ".rtf", "text/plain": ".txt", "text/markdown": ".md",
    "text/html": ".html", "image/jpeg": ".jpg", "image/png": ".png",
}

# Zotero itemType -> RIS TY code, as in Zotero's own RIS export
TYPE_MAP = {
    "artwork": "ART", "audioRecording": "SOUND", "bill": "BILL", "blogPost": "BLOG", "book": "BOOK",
    "bookSection": "CHAP", "case": "CASE", "computerProgram": "COMP", "conferencePaper": "CONF",
    "dataset": "DATA", "dictionaryEntry": "DICT", "document": "GEN", "email": "ICOMM",
    "encyclopediaArticle": "ENCYC", "film": "MPCT", "forumPost": "ICOMM", "hearing": "HEAR",
    "instantMessage": "ICOMM", "interview": "PCOMM", "journalArticle": "JOUR", "letter": "PCOMM",
    "magazineArticle": "MGZN", "manuscript": "MANSCPT", "map": "MAP", "newspaperArticle": "NEWS",
    "patent": "PAT", "podcast": "SOUND", "preprint": "JOUR", "presentation": "SLIDE",
    "radioBroadcast": "SOUND", "report": "RPRT", "standard": "STAND", "statute": "STAT", "thesis": "THES",
    "tvBroadcast": "MPCT", "videoRecording": "VIDEO", "webpage": "ELEC",
}

# Zotero stores some fields under a different name per item type (base fields of its schema).
TITLE_FIELDS = ("title", "caseName", "nameOfAct", "subject", "filename")
DATE_FIELDS = ("date", "dateDecided", "dateEnacted", "issueDate")
CONTAINER_TITLE_FIELDS = ("bookTitle", "proceedingsTitle", "encyclopediaTitle", "dictionaryTitle", "websiteTitle",
                          "blogTitle", "forumTitle", "programTitle", "sessionTitle")
PUBLISHER_FIELDS = ("publisher", "university", "institution", "repository", "company", "distributor", "label",
                    "network", "studio")
VOLUME_FIELDS = ("volume", "reporterVolume", "codeVolume")
PAGES_FIELDS = ("pages", "firstPage", "codePages")

# Creator tag -> (role for any other item type, {role: item types}), as in Zotero's RIS export
CREATOR_ROLES_BY_TAG = {
    "AU": ("author", {"artist": ("artwork",), "cartographer": ("map",), "composer": ("audioRecording",),
                      "director": ("film", "radioBroadcast", "tvBroadcast", "videoRecording"),
                      "interviewee": ("interview",), "inventor": ("patent",), "podcaster": ("podcast",),
                      "programmer": ("computerProgram",)}),
    "A2": (None, {"sponsor": ("bill",), "performer": ("audioRecording",), "presenter": ("presentation",),
                  "interviewer": ("interview",),
                  "editor": ("journalArticle", "bookSection", "conferencePaper", "dictionaryEntry", "document",
                             "encyclopediaArticle"),
                  "seriesEditor": ("book", "report"), "recipient": ("email", "instantMessage", "letter")}),
    "A3": (None, {"contributor": ("thesis",), "cosponsor": ("bill",),
                  "producer": ("film", "tvBroadcast", "videoRecording", "radioBroadcast"), "editor": ("book",),
                  "seriesEditor": ("bookSection", "conferencePaper", "dictionaryEntry", "encyclopediaArticle", "map")}),
    "A4": ("translator", {"counsel": ("case",), "contributor": ("conferencePaper", "film", "dataset")}),
}

# Item types listed at the top level that are not references.
NOT_REFERENCE_TYPES = ("note", "annotation")


class ZoteroApiError(Exception):
    """ Zotero answered, but not with the expected data. """


class ZoteroLocalApi:
    """ Read-only client for the Zotero local API. Holds no state, so it is thread safe. """

    def get(self, path, read_timeout=READ_TIMEOUT):
        """ One GET to Zotero on this computer.
        Args:
            path: String, starting with /api/
            read_timeout: seconds to wait for the reply
        Returns:
            (status Integer, headers, body String)
        Raises:
            OSError when nothing answers on the Zotero port
        """

        conn = http.client.HTTPConnection(ZOTERO_HOST, ZOTERO_PORT, timeout=CONNECT_TIMEOUT)
        try:
            conn.connect()
            conn.sock.settimeout(read_timeout)
            conn.request("GET", path, headers={"Zotero-API-Version": "3", "Accept": "application/json",
                                               "Zotero-Allowed-Request": "1", "Connection": "close"})
            response = conn.getresponse()
            body = response.read().decode("utf-8", errors="replace")
            return response.status, response.headers, body
        finally:
            conn.close()

    def connection_status(self):
        """ Whether Zotero is open and lets other applications read its library.
        Returns:
            "ready", "not_running", "disabled" or "too_old"
        """

        try:
            status, _headers, body = self.get("/api/", STATUS_TIMEOUT)
        except (OSError, http.client.HTTPException):
            return "not_running"
        if status == 200:
            return "ready"
        if status == 403 or "not enabled" in body.lower():
            return "disabled"
        return "too_old"

    def get_list(self, path):
        """ Every result of a list request, in one reply: Zotero re-runs the search for each page,
        so no page size is asked for. Asks again only if the reply is shorter than Total-Results.
        """

        results = []
        while True:
            page_path = path
            if results:
                page_path += ("&" if "?" in path else "?") + f"start={len(results)}"
            status, headers, body = self.get(page_path, LIST_TIMEOUT)
            if status != 200:
                raise ZoteroApiError(body.strip() or f"Zotero answered {status}")
            page = json.loads(body)
            if not isinstance(page, list):
                raise ZoteroApiError("Zotero did not send a list")
            results.extend(page)
            try:
                total = int(headers.get("Total-Results", len(results)))
            except ValueError:
                total = len(results)
            if not page or len(results) >= total:
                return results

    def list_libraries(self):
        """ The user library and the group libraries.
        Returns:
            List of dicts with keys path ("users/0" or "groups/<id>") and name (None for the
            user library).
        """

        libraries = [{"path": USER_LIBRARY, "name": None}]
        try:
            groups = self.get_list(f"/api/{USER_LIBRARY}/groups")
        except (ZoteroApiError, ValueError) as err:
            logger.warning(f"Zotero groups not listed: {err}")
            groups = []
        for group in groups:
            data = group.get("data") or {}
            group_id = group.get("id") or data.get("id")
            if group_id is None:
                continue
            name = data.get("name") or str(group_id)
            libraries.append({"path": f"groups/{group_id}", "name": name})
        return libraries

    def list_collections(self, library_path):
        """ Collections of a library.
        Returns:
            List of dicts with keys key, name and parent (parent collection key or None).
        """

        collections = []
        for collection in self.get_list(f"/api/{library_path}/collections"):
            data = collection.get("data") or {}
            key = collection.get("key") or data.get("key")
            if not key:
                continue
            collections.append({"key": key, "name": data.get("name") or "",
                                "parent": data.get("parentCollection") or None})
        return collections

    def list_item_type_names(self):
        """ Zotero's names for its item types, in Zotero's language. Empty dict on failure. """

        try:
            status, _headers, body = self.get("/api/itemTypes")
            if status != 200:
                return {}
            return {t.get("itemType"): t.get("localized") for t in json.loads(body)}
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as err:
            logger.debug(f"Zotero item type names not read: {err}")
            return {}

    def list_top_items(self, library_path, collection_key=None):
        """ Top-level references of a library, or of one collection. """

        if collection_key:
            path = f"/api/{library_path}/collections/{collection_key}/items/top"
        else:
            path = f"/api/{library_path}/items/top"
        return [item for item in self.get_list(path)
                if (item.get("data") or {}).get("itemType") not in NOT_REFERENCE_TYPES]

    def list_file_attachments(self, library_path, item):
        """ Attachments of a reference that QualCoder can import, as Zotero item dicts. A standalone
        attachment is its own file. Asks Zotero only when the reference has children.
        """

        data = item.get("data") or {}
        if data.get("itemType") == "attachment":
            children = [item]
        elif (item.get("meta") or {}).get("numChildren", 1):
            children = self.get_list(f"/api/{library_path}/items/{item.get('key')}/children")
        else:
            children = []
        return [child for child in children if attachment_extension(child.get("data") or {})]

    def list_annotations(self, library_path, attachment):
        """ Annotations made in Zotero on an attachment. Zotero keeps them in its database, not
        in the file.
        Returns:
            Dict with markups, the highlights and underlines: List of dicts with page (from 0),
            rects ([x0, y0, x1, y1] in PDF coordinates), color, kind ("highlight" or "underline")
            and memo (the comment); and notes, the comments of the other annotations in reading
            order: List of dicts with page (from 1), type and content.
        """

        annotations = {"markups": [], "notes": []}
        key = attachment.get("key") or (attachment.get("data") or {}).get("key")
        if not key or not (attachment.get("meta") or {}).get("numChildren", 1):
            return annotations
        children = [child for child in self.get_list(f"/api/{library_path}/items/{key}/children")
                    if (child.get("data") or {}).get("itemType") == "annotation"]
        children.sort(key=lambda child: str(child["data"].get("annotationSortIndex") or ""))
        for child in children:
            data = child["data"]
            kind = data.get("annotationType")
            comment = str(data.get("annotationComment") or "").strip()
            try:
                position = data.get("annotationPosition") or {}
                if isinstance(position, str):
                    position = json.loads(position)
                page = int(position["pageIndex"])
                rects = [[float(value) for value in rect[:4]] for rect in position.get("rects") or []
                         if len(rect) >= 4]
            except (ValueError, KeyError, TypeError) as err:
                logger.debug(f"Zotero annotation position not read: {child.get('key')} : {err}")
                continue
            if kind not in ("highlight", "underline"):
                if comment:  # Sticky note, text, or the comment of an image area or a drawing
                    annotations["notes"].append({"page": page + 1, "type": str(kind), "content": comment})
                continue
            color = str(data.get("annotationColor") or "")
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
                color = "#FFD400"  # Zotero yellow
            if rects:
                annotations["markups"].append({"page": page, "rects": rects, "color": color.upper(), "kind": kind,
                                               "memo": comment})
        return annotations

    def attachment_file_path(self, library_path, attachment):
        """ Path of an attachment file on this computer, or None. Zotero reports where the file
        is, so it is read in place instead of being downloaded.
        """

        data = attachment.get("data") or {}
        path = file_url_to_path(((attachment.get("links") or {}).get("enclosure") or {}).get("href"))
        if path and os.path.isfile(path):
            return path
        key = attachment.get("key") or data.get("key")
        if key:
            try:
                status, _headers, body = self.get(f"/api/{library_path}/items/{key}/file/view/url")
                path = file_url_to_path(body.strip()) if status == 200 else None
                if path and os.path.isfile(path):
                    return path
            except (OSError, http.client.HTTPException) as err:
                logger.warning(f"Zotero attachment location not read: {key} : {err}")
        # Linked file outside the Zotero storage folder
        if data.get("linkMode") == "linked_file" and data.get("path") and os.path.isfile(data["path"]):
            return data["path"]
        # Last resort: default Zotero storage folder
        if key and data.get("filename"):
            guess = os.path.join(os.path.expanduser("~"), "Zotero", "storage", key, data["filename"])
            if os.path.isfile(guess):
                return guess
        return None


def file_url_to_path(url):
    """ A file:// URL as a local path, or None. """

    url = str(url or "").strip()
    if not url.lower().startswith("file:"):
        return None
    parsed = urlsplit(url)
    path = parsed.path
    if path.startswith("//"):  # Network share written as file:////server/share or file://///server/share
        path = "//" + path.lstrip("/")
    path = url2pathname(path)
    if parsed.netloc and parsed.netloc.lower() != "localhost":
        path = f"//{parsed.netloc}{path}"  # Network share written as file://server/share
    return path


def attachment_extension(data):
    """ File extension of an attachment QualCoder can import (".pdf", ".docx" ...), else "". The
    file name decides; the content type only when the name has no extension.
    """

    if data.get("itemType") != "attachment" or data.get("linkMode") == "linked_url":
        return ""
    extension = os.path.splitext(data.get("filename") or data.get("path") or "")[1].lower()
    if extension:
        return extension if extension in ATTACHMENT_EXTENSIONS else ""
    return ATTACHMENT_CONTENT_TYPES.get((data.get("contentType") or "").lower(), "")


# --- Zotero item to RIS ---

def first_text(data, fields):
    """ First non-empty value among the given fields of a Zotero item data dict, as text. """

    for field in fields:
        value = str(data.get(field) or "").strip()
        if value:
            return value
    return ""


def item_title(data):
    """ Title of a Zotero item; legal cases, statutes and emails name it differently. """

    return first_text(data, TITLE_FIELDS)


def item_year(item):
    """ Four digit year of a Zotero item, or "". """

    parsed = (item.get("meta") or {}).get("parsedDate") or first_text(item.get("data") or {}, DATE_FIELDS)
    match = re.search(r"\d{4}", str(parsed))
    return match.group(0) if match else ""


def creators_to_ris_tags(creators, item_type=""):
    """ Creators as RIS tags, each joined with "; ", as Zotero's RIS export writes them. Roles that
    export leaves out for the item type are left out too.
    """

    tags = []
    for tag, (default_role, roles) in CREATOR_ROLES_BY_TAG.items():
        role = next((listed for listed, item_types in roles.items() if item_type in item_types), default_role)
        if role is None:
            continue
        names = []
        for c in creators or []:
            if not isinstance(c, dict) or (c.get("creatorType") or "author") != role:
                continue
            if c.get("lastName") or c.get("firstName"):
                name = str(c.get("lastName") or "")  # the key may exist holding None
                if c.get("firstName"):
                    name = f"{name}, {c.get('firstName')}".strip(", ")
            else:
                name = str(c.get("name") or "")
            if name:
                names.append(name)
        if names:
            tags.append((tag, "; ".join(names)))
    return tags


def item_to_ris_tags(item):
    """ Converts a Zotero item into RIS (tag, value) pairs. """

    data = item.get("data") or {}
    tags = [("TY", TYPE_MAP.get(str(data.get("itemType") or ""), "GEN"))]
    title = item_title(data)
    if title:
        tags.append(("TI", title))
    short_title = first_text(data, ("shortTitle",))
    if short_title:
        tags.append(("ST", short_title))
    tags.extend(creators_to_ris_tags(data.get("creators"), str(data.get("itemType") or "")))
    # Year as Zotero parsed it, and the date as written
    year = item_year(item)
    if year:
        tags.append(("PY", year))
    date_ = first_text(data, DATE_FIELDS)
    if date_:
        tags.append(("DA", date_))
    # Journal, or secondary title (book, proceedings, website)
    for tag, fields in (("JO", ("publicationTitle",)), ("T2", CONTAINER_TITLE_FIELDS), ("T3", ("series",)),
                        ("VL", VOLUME_FIELDS), ("IS", ("issue",))):
        value = first_text(data, fields)
        if value:
            tags.append((tag, value))
    # Pages: split start and end
    pages = first_text(data, PAGES_FIELDS)
    if pages:
        pages_norm = pages.replace("\u2013", "-").replace("\u2014", "-")
        pp = re.split(r"\s*-\s*", pages_norm, maxsplit=1)
        tags.append(("SP", pp[0].strip()))
        if len(pp) > 1 and pp[1].strip():
            tags.append(("EP", pp[1].strip()))
    for tag, fields in (("PB", PUBLISHER_FIELDS), ("CY", ("place",)), ("SN", ("ISBN", "ISSN")), ("DO", ("DOI",)),
                        ("UR", ("url",)), ("AB", ("abstractNote",)), ("LA", ("language",)), ("ET", ("edition",))):
        value = first_text(data, fields)
        if value:
            tags.append((tag, value))
    access_date = first_text(data, ("accessDate",))
    if access_date:  # As Zotero's .ris writes it: 2021/03/05/10:00:00
        parts = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}:\d{2}))?", access_date)
        tags.append(("Y2", f"{parts[1]}/{parts[2]}/{parts[3]}/{parts[4] or ''}" if parts else access_date))
    kw = [str(t["tag"]) for t in data.get("tags") or [] if isinstance(t, dict) and t.get("tag")]
    if kw:
        tags.append(("KW", "; ".join(kw)))
    return tags


# --- Dialog ---

class DialogZoteroImport(DialogImportReferences):
    """ Browse the Zotero libraries and collections and check the references to import.
    Requests to Zotero run in daemon threads, so the dialog stays responsive and nothing is left
    running when QualCoder closes; their results are picked up by a timer in the GUI thread.
    """

    def __init__(self, app, parent, api, existing_signatures):
        """
        Args:
            app: App class
            parent: parent widget
            api: ZoteroLocalApi
            existing_signatures: Set of signatures of the references already in the project
        """

        super().__init__(app, parent, existing_signatures)
        self.setWindowTitle(_("Zotero import"))
        self.api = api
        self.item_type_names = {}
        self.rows_by_node = {}  # (library path, collection key or None) -> reference rows
        self.loading_nodes = set()  # Nodes whose list has been asked for and not yet answered
        self.finished_requests = queue.Queue()  # (kind, node, result, error), filled by the threads
        self.pending_requests = 0
        self.poll_timer = QtCore.QTimer(self)
        self.poll_timer.setInterval(40)
        self.poll_timer.timeout.connect(self._deliver_finished_requests)
        self.ui.pushButton_retry.clicked.connect(self.connect_to_zotero)
        self.ui.treeWidget_sources.itemClicked.connect(self._on_node_clicked)
        self.connect_to_zotero()

    # --- Background requests ---

    def _run_in_background(self, kind, node, request):
        """ Runs request() in a daemon thread; its result is delivered by the poll timer. """

        finished_requests = self.finished_requests

        def worker():
            try:
                result, error = request(), ""
            except Exception as err:
                logger.warning(f"Zotero request failed ({kind}): {err}")
                result, error = None, str(err) or err.__class__.__name__
            finished_requests.put((kind, node, result, error))

        self.pending_requests += 1
        self.poll_timer.start()
        threading.Thread(target=worker, daemon=True, name="zotero-import").start()

    def _deliver_finished_requests(self):
        while True:
            try:
                kind, node, result, error = self.finished_requests.get_nowait()
            except queue.Empty:
                break
            self.pending_requests -= 1
            if kind == "connect":
                self._on_connected(result, error)
            elif kind == "items":
                self._on_items_loaded(node, result, error)
        if self.pending_requests <= 0:
            self.poll_timer.stop()

    def done(self, result):
        self.poll_timer.stop()
        super().done(result)

    # --- Connection ---

    def connect_to_zotero(self):
        """ Checks that Zotero answers, then loads the libraries and their collections. """

        self._show_message(_("Connecting to Zotero..."), can_retry=False)
        api = self.api

        def request():
            status = api.connection_status()
            if status != "ready":
                return {"status": status}
            libraries = api.list_libraries()
            for library in libraries:
                try:
                    library["collections"] = api.list_collections(library["path"])
                except (ZoteroApiError, ValueError) as err:
                    logger.warning(f"Zotero collections not listed: {library['path']} : {err}")
                    library["collections"] = []
            return {"status": status, "libraries": libraries,
                    "item_type_names": api.list_item_type_names()}

        self._run_in_background("connect", None, request)

    def _on_connected(self, result, error):
        if error or not result:
            self._show_message(_("Could not connect to the local Zotero API.") + "\n\n" + error, can_retry=True)
            return
        if result["status"] != "ready":
            msg = _("Could not connect to the local Zotero API.") + "\n\n" + _("Requirements:") + "\n"
            if result["status"] == "disabled":
                msg += _("- Enable the local API in Zotero: Settings, Advanced, General, and check "
                         "'Allow other applications on this computer to communicate with Zotero'.") + "\n"
                msg += _("- If you cannot find that option: Settings, Advanced, Config Editor, set "
                         "extensions.zotero.httpServer.enabled to true.") + "\n"
                msg += _("Then restart Zotero.")
            else:
                msg += _("- Zotero open and running (version 7 or newer).")
            self._show_message(msg, can_retry=True)
            return
        self.item_type_names = result["item_type_names"]
        self._fill_tree(result["libraries"])
        self.ui.stackedWidget.setCurrentWidget(self.ui.page_browser)
        self.ui.lineEdit_filter.setFocus()

    def _show_message(self, text, can_retry):
        self.ui.label_message.setText(text)
        self.ui.pushButton_retry.setVisible(can_retry)
        self.ui.stackedWidget.setCurrentWidget(self.ui.page_message)

    # --- Libraries and collections ---

    def _fill_tree(self, libraries):
        """ One top-level node per library, with its collections nested under it. """

        tree = self.ui.treeWidget_sources
        tree.blockSignals(True)
        tree.clear()
        library_icon = qta.icon('mdi6.book-open-variant')
        collection_icon = qta.icon('mdi6.folder-outline')
        first_node = None
        for library in libraries:
            library_node = self._add_tree_node(None, library["name"] or _("My Library"), (library["path"], None),
                                               library_icon, bold=True)
            if first_node is None:
                first_node = library_node
            # Parents before children; a collection whose parent is missing hangs from the library
            collections = sorted(library.get("collections", []), key=lambda c: c["name"].lower())
            known_keys = {c["key"] for c in collections}
            detached = set()  # Collections taken out of a loop of parents
            nodes = {}
            pending = collections
            while pending:
                waiting = []
                for collection in pending:
                    parent = collection["parent"]
                    if parent not in known_keys or collection["key"] in detached:
                        parent = None
                    if parent is not None and parent not in nodes:
                        waiting.append(collection)
                        continue
                    nodes[collection["key"]] = self._add_tree_node(
                        nodes[parent] if parent is not None else library_node, collection["name"],
                        (library["path"], collection["key"]), collection_icon)
                if len(waiting) == len(pending):  # Parents point at each other: free one
                    detached.add(waiting[0]["key"])
                pending = waiting
            library_node.setExpanded(True)
        tree.blockSignals(False)
        if first_node is not None:
            tree.setCurrentItem(first_node)

    def rows_of_node(self, node):
        """ The references of a library or collection; asked to Zotero the first time. """

        if node in self.rows_by_node:
            return self.rows_by_node[node]
        if node not in self.loading_nodes:
            self.loading_nodes.add(node)
            api = self.api
            self._run_in_background("items", node, lambda: api.list_top_items(node[0], node[1]))
        return None

    def _on_node_clicked(self, clicked, _column=0):
        """ Clicking the shown node again retries a list that failed to load. """

        node = clicked.data(0, self.NODE_ROLE)
        if node == self.shown_node and node not in self.rows_by_node and node not in self.loading_nodes:
            self._on_node_selected(clicked)

    def _on_items_loaded(self, node, items, error):
        self.loading_nodes.discard(node)
        if not error:
            self.rows_by_node[node] = [self._item_to_row(node[0], item) for item in items]
        if node != self.shown_node:
            return
        if error:
            self.ui.label_list_status.setText(_("Could not connect to the local Zotero API.") + " " + error)
            return
        self._show_rows(self.rows_by_node[node])

    def _item_to_row(self, library_path, item):
        """ Reference row of a Zotero item, for the table. """

        data = item.get("data") or {}
        item_type = str(data.get("itemType") or "")
        return {"id": (library_path, item.get("key")), "title": item_title(data) or _("(untitled)"),
                "creator": str((item.get("meta") or {}).get("creatorSummary") or ""), "year": item_year(item),
                "type": self.item_type_names.get(item_type) or item_type,
                "attachment": self._attachment_label(item),
                "signature": reference_signature(item_to_ris_tags(item)),
                "library": library_path, "item": item}

    def _attachment_label(self, item):
        """ Type of the file Zotero considers the main one ("PDF", "DOCX" ...), else "". """

        data = item.get("data") or {}
        if data.get("itemType") == "attachment":
            return attachment_extension(data)[1:].upper()
        content_type = ((item.get("links") or {}).get("attachment") or {}).get("attachmentType") or ""
        return ATTACHMENT_CONTENT_TYPES.get(content_type.lower(), "")[1:].upper()

    # --- Results ---

    def chosen_references(self):
        """ The checked references, from every library and collection visited.
        Returns:
            List of (library path, Zotero item)
        """

        return [(row["library"], row["item"]) for row in self.chosen_rows()]


# --- Import ---

class ZoteroImport:
    """ Imports references, and optionally their attached files, from the local Zotero. """

    def __init__(self, app, parent_text_edit, refs_dialog):
        """
        Args:
            app: App class
            parent_text_edit: main window log
            refs_dialog: the DialogReferenceManager instance, reused to import and link files
        """

        self.app = app
        self.parent_text_edit = parent_text_edit
        self.refs_dialog = refs_dialog
        self.api = ZoteroLocalApi()

    def _emit_project_table_changes(self, tables):
        """Notify other open dialogs about changed project tables."""

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def run(self):
        """ Opens the Zotero dialog, then inserts the chosen references and links their files. """

        dialog = DialogZoteroImport(self.app, self.refs_dialog, self.api,
                                    self.refs_dialog._existing_reference_signatures())
        accepted = dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted
        chosen = dialog.chosen_references()
        want_attachments = dialog.import_attachments()
        dialog.deleteLater()  # One per import, not kept.
        if not accepted or not chosen:
            return

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        insert_error = ""
        try:
            imported = self._insert_references(chosen)
        except sqlite3.Error as err:
            logger.warning(f"Zotero references import failed: {err}")
            insert_error = str(err) or err.__class__.__name__
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if insert_error:
            Message(self.app, _("Zotero import"), _("References not imported: ") + insert_error, "warning").exec()
            return
        self.refs_dialog.get_data()

        linked = 0
        not_retrieved = []
        if want_attachments:
            linked, not_retrieved = self._import_attachments(imported)
            self.refs_dialog.get_data()

        msg = _("References imported: ") + f"{len(imported)}"
        if want_attachments:
            msg += "\n" + _("Attachments linked: ") + f"{linked}"
            if not_retrieved:
                msg += "\n" + _("Attachments not retrieved: ") + f"{len(not_retrieved)}"
        # The log also names the files that were left out
        self.parent_text_edit.append(_("Zotero import") + "\n" + msg + file_names_for_log(not_retrieved) + "\n========")
        Message(self.app, _("Zotero import"), msg, "Information").exec()

    def _ensure_ref_attributes(self):
        """ Creates the Ref_* attribute types if missing, and their empty value on every file that
        lacks it (as the .ris import does): linking a file only updates values that exist.
        """

        changed_tables = create_reference_file_attributes(self.app)
        self.app.delete_backup = False
        if changed_tables:
            self._emit_project_table_changes(changed_tables)

    def _insert_references(self, chosen):
        """ Inserts the ris rows of the chosen references, with one commit and one event.
        Args:
            chosen: List of (library path, Zotero item)
        Returns:
            List of (risid, library path, Zotero item)
        """

        self._ensure_ref_attributes()
        cur = self.app.conn.cursor()
        cur.execute("select coalesce(max(risid), 0) from ris")
        risid = cur.fetchone()[0]
        imported = []
        ris_rows = []
        for library_path, item in chosen:
            risid += 1
            for tag, value in item_to_ris_tags(item):
                if value is None or str(value) == "":
                    continue
                ris_rows.append((risid, tag, TAG_KEY_MAPPING.get(tag, tag.lower()), str(value)))
            imported.append((risid, library_path, item))
        try:
            cur.executemany("insert into ris (risid, tag, longtag, value) values (?,?,?,?)", ris_rows)
            self.app.conn.commit()
        except Exception:
            self.app.conn.rollback()  # All or nothing
            raise
        self._emit_project_table_changes(['ris'])
        return imported

    def _database_annotations(self, library_path, attachment):
        """ Annotations of an attachment in the Zotero database, None if they cannot be listed. """

        try:
            return self.api.list_annotations(library_path, attachment)
        except (OSError, http.client.HTTPException, ZoteroApiError, ValueError) as err:
            logger.warning(f"Zotero annotations not listed: {attachment.get('key')} : {err}")
            return None

    def _import_attachments(self, imported):
        """ Imports and links the attached files of the imported references. Zotero is asked only
        about these references; repeated file names become numbered copies, and a web page
        snapshot is left out when the reference has another document.
        Args:
            imported: List of (risid, library path, Zotero item)
        Returns:
            (files linked Integer, names of the files not retrieved List)
        """

        with_files = [entry for entry in imported
                      if (entry[2].get("meta") or {}).get("numChildren", 1)
                      or (entry[2].get("data") or {}).get("itemType") == "attachment"]
        if not with_files:
            return 0, []
        linked = 0
        not_retrieved = []
        progress = import_progress_dialog(self.refs_dialog, len(with_files),
                                          item_title(with_files[0][2].get("data") or {}))
        try:
            for done, (risid, library_path, item) in enumerate(with_files, start=1):
                QtWidgets.QApplication.processEvents()
                progress.setValue(done)
                try:
                    attachments = self.api.list_file_attachments(library_path, item)
                except (OSError, http.client.HTTPException, ZoteroApiError, ValueError) as err:
                    logger.warning(f"Zotero attachments not listed: {item.get('key')} : {err}")
                    not_retrieved.append(item_title(item.get("data") or {}) or str(item.get("key")))
                    continue
                paths = []
                annotations_by_path = {}  # Annotations of each PDF, kept in the Zotero database
                missing = []  # (file name, extension) of the files Zotero does not have on this computer
                for attachment in attachments:
                    path_ = self.api.attachment_file_path(library_path, attachment)
                    if path_:
                        paths.append(path_)
                        if path_.lower().endswith(".pdf"):
                            annotations_by_path[path_] = self._database_annotations(library_path, attachment)
                    else:
                        data = attachment.get("data") or {}
                        name = data.get("filename") or data.get("path") or data.get("title") or attachment.get("key")
                        missing.append((str(name), attachment_extension(data)))
                # A missing snapshot that would have been left out anyway is not reported
                snapshots_left_out = has_document(paths)
                not_retrieved.extend(name for name, extension in missing
                                     if not (snapshots_left_out and extension in SNAPSHOT_EXTENSIONS))
                for path_ in without_redundant_snapshots(paths):
                    progress.setLabelText(os.path.basename(path_.replace("\\", "/")))
                    try:
                        fid = self.refs_dialog._import_attachment_file(
                            path_, progress, notify=False, database_annotations=annotations_by_path.get(path_))
                        if fid is not None:
                            # No event and no table reload per file: once after the batch
                            self.refs_dialog.link_reference_to_files(risid, fid, notify=False, refresh=False)
                    except Exception as err:  # One file must not stop the batch
                        logger.warning(f"Attachment not imported: {path_} : {err}")
                        self.app.conn.rollback()
                        fid = None
                    if fid is None:
                        not_retrieved.append(path_)
                    else:
                        linked += 1
        finally:
            # In a finally: a failure midway must not leave the bar stuck
            progress.close()
            progress.deleteLater()
        if linked > 0 and getattr(self.app, "project_events", None) is not None:
            # One event for the whole attachment batch, not one per file
            self.app.project_events.emit_table_changes(['source', 'attribute'], source=None)
        return linked, not_retrieved
