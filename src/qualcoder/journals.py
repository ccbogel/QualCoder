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

from PyQt6 import QtCore, QtWidgets, QtGui
import datetime
from pathlib import Path
import re
import logging
import sqlite3
# from spellchecker import SpellChecker
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
from odf.opendocument import OpenDocumentText  # For ODT export
from odf.text import P as OdfParagraph  # For ODT export
import webbrowser
from .add_item_name import DialogAddItemName
from .add_attribute import DialogAddAttribute
from .confirm_delete import DialogConfirmDelete
from .GUI.ui_dialog_journals import Ui_Dialog_journals
from .context_help import open_module_help
from .helpers import Message, ExportDirectoryPathDialog, MarkdownHighlighter
from .memo import DialogMemo, DialogSelectQuote, DialogSelectReference, SegmentLinksInEditor, go_to_segment_link, \
    setup_markdown_format_buttons, text_without_broken_characters

logger = logging.getLogger(__name__)

NAME_COLUMN = 0
DATE_COLUMN = 1
OWNER_COLUMN = 2
JID_COLUMN = 3
ATTRIBUTE_START_COLUMN = 4


class DialogJournals(QtWidgets.QDialog):
    """  View, create, export, rename and delete journals. """


    def __init__(self, app, parent_text_edit, parent=None):

        super(DialogJournals, self).__init__(parent)
        self.app = app
        self.parent_text_edit = parent_text_edit
        self.jid = None  # journal database jid
        self.timer_msecs = 1500
        self.qtimer = QtCore.QTimer()
        self.qtimer.timeout.connect(self.update_database_text)
        self.keypress_timer = datetime.datetime.now()  # Timer to reduce overly sensitive key events
        self.text_changed_flag = False
        self._notify_on_close = True
        self.rows_hidden = False
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_journals()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        doc_font = f'font: {self.app.settings["docfontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.textEdit.setStyleSheet(doc_font)
        self.ui.textEdit.setAcceptRichText(False)
        self.ui.tableWidget.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        try:
            s0 = int(self.app.settings['dialogjournals_splitter0'])
            s1 = int(self.app.settings['dialogjournals_splitter1'])
            if s0 > 10 and s1 > 10:
                self.ui.splitter.setSizes([s0, s1])
        except KeyError:
            pass
        self.journals = []
        self.current_jid = None
        self.search_indices = []  # A list of tuples of (journal name, match.start, match length)
        self.search_index = 0
        self.attribute_labels_ordered = []
        self.header_labels = []
        self.header_value_type = []  # variable value type of header column
        self.load_journals()
        self.ui.tableWidget.itemChanged.connect(self.cell_modified)
        self.ui.tableWidget.itemSelectionChanged.connect(self.table_selection_changed)
        self.ui.pushButton_create.setIcon(qta.icon('mdi6.pencil-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_create.clicked.connect(self.create_journal)
        self.ui.pushButton_export.setIcon(qta.icon('mdi6.export', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_export.clicked.connect(self.export)
        self.ui.pushButton_delete.setIcon(qta.icon('mdi6.delete-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_delete.clicked.connect(self.delete_journal)
        self.ui.pushButton_export_all.setIcon(qta.icon('mdi6.export-variant', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_export_all.clicked.connect(self.export_all_journals_as_one_file)
        self.ui.pushButton_help.setIcon(qta.icon('mdi6.help'))
        self.ui.pushButton_help.pressed.connect(self.help)
        self.ui.pushButton_add_attribute.setIcon(qta.icon('mdi6.variable', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_add_attribute.clicked.connect(self.add_attribute)
        # Editor toolbar: project-wide inserts, not scoped to one entity
        self.ui.pushButton_insert_datetime.setIcon(qta.icon('mdi6.clock-outline', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_insert_datetime.clicked.connect(self.insert_date)
        self.ui.pushButton_insert_coded_segment.setIcon(
            qta.icon('mdi6.format-quote-close', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_insert_coded_segment.clicked.connect(self.insert_quote)
        self.ui.pushButton_insert_reference.setIcon(
            qta.icon('mdi6.book-open-variant', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_insert_reference.clicked.connect(self.insert_reference)
        setup_markdown_format_buttons(self.ui.textEdit, self.ui)
        SegmentLinksInEditor(self.ui.textEdit, lambda kind, values: go_to_segment_link(self.app, kind, values),
                             self.app)

        # Search text in journals
        self.ui.label_search_regex.setPixmap(qta.icon('mdi6.text-search').pixmap(22, 22))
        self.ui.label_search_all_journals.setPixmap(qta.icon('mdi6.text-box-multiple-outline').pixmap(22, 22))
        self.ui.pushButton_previous.setIcon(qta.icon('mdi6.arrow-left', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_previous.setEnabled(False)
        self.ui.pushButton_previous.pressed.connect(self.move_to_previous_search_text)
        self.ui.pushButton_next.setIcon(qta.icon('mdi6.arrow-right', options=[{'scale_factor': 1.4}]))
        self.ui.pushButton_next.setEnabled(False)
        self.ui.pushButton_next.pressed.connect(self.move_to_next_search_text)
        self.ui.lineEdit_search.textEdited.connect(self.search_for_text)
        self.ui.checkBox_search_all_journals.stateChanged.connect(self.search_for_text)
        self.ui.textEdit.textChanged.connect(self.text_changed)
        #self.ui.textEdit.installEventFilter(self)
        self.ui.textEdit.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.textEdit.customContextMenuRequested.connect(self.text_edit_menu)
        self.ui.textEdit.setTabChangesFocus(True)
        # spell = SpellChecker()  # Was testing this out Dont use
        highlighter = MarkdownHighlighter(self.ui.textEdit, self.app)
        self.ui.tableWidget.setTabKeyNavigation(False)
        self.ui.tableWidget.setShowGrid(False)
        self.ui.tableWidget.setAlternatingRowColors(True)
        self.ui.tableWidget.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget.customContextMenuRequested.connect(self.table_menu)
        self.ui.tableWidget.horizontalHeader().setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.tableWidget.horizontalHeader().customContextMenuRequested.connect(self.table_header_menu)

        self.ui.widget_editor.hide()
        self.attribute_names = []  # For AddAttribute dialog

    def _emit_project_table_changes(self, tables):
        """Notify other open dialogs about changed project tables."""

        if getattr(self.app, "project_events", None) is not None:
            self.app.project_events.emit_table_changes(tables, source=self)

    def load_journals(self, order="name asc"):
        """ Load journals.
        Order by Name asc/desc date asc/desc.
        param: order: String for name, modified; or attributename + '| asc' or '|desc' suffix.
        """

        # Check for attribute ordering
        att_ordering = None
        att_name = None
        if order[-5] == "|":
            att_ordering = " " + order[-4:]
            att_name = order[:-5]
        self.check_attribute_placeholders()
        self.journals = []
        cur = self.app.conn.cursor()
        if not att_ordering:
            sql = "select name, date, jentry, owner, jid from journal order by "
            sql += order
            cur.execute(sql)
            result = cur.fetchall()
            for row in result:
                self.journals.append({'name': row[0], 'date': row[1], 'jentry': row[2], 'owner': row[3], 'jid': row[4],
                                      'attributes': []})
        else:
            # Get attribute value type
            cur.execute("select valuetype from attribute_type where name=?", [att_name])
            res = cur.fetchone()
            valuetype = res[0]
            sql = "select journal.name, journal.date, jentry, journal.owner, journal.jid from journal "
            sql += "join attribute on attribute.id=journal.jid where attribute.attr_type='journal' "
            sql += f"and attribute.name='{att_name}'"
            if valuetype == "numeric":
                sql += f" order by cast(attribute.value as real) {att_ordering}"
            else:
                sql += f" order by attribute.value {att_ordering}"
            cur.execute(sql)
            result = cur.fetchall()
            for row in result:
                self.journals.append({'name': row[0], 'date': row[1], 'jentry': row[2], 'owner': row[3], 'jid': row[4],
                                      'attributes': []})
        # Attributes and attributes in table header labels
        self.header_labels = [_("Name"), _("Modified"), _("Coder"), _("jid")]
        self.header_value_type = ["character", "character", "character", "numeric"]

        sql = "select name, valuetype from attribute_type where caseOrFile='journal' order by upper(name)"
        cur.execute(sql)
        attribute_names_res = cur.fetchall()
        self.attribute_names = []  # For AddAttribute dialog
        self.attribute_labels_ordered = []  # Help filling table more quickly
        for att_name in attribute_names_res:
            self.attribute_names.append({"name": att_name[0]})
            self.header_labels.append(att_name[0])
            self.header_value_type.append(att_name[1])
            self.attribute_labels_ordered.append(att_name[0])
        # Add list of attribute values to files, order matches header columns
        sql = "select ifnull(value, '') from attribute where attr_type='journal' and attribute.name=? and id=?"
        for j in self.journals:
            for att_name in self.attribute_labels_ordered:
                cur.execute(sql, [att_name, j['jid']])
                res = cur.fetchone()
                if res:
                    j['attributes'].append(res[0])
        self.fill_table()
        # To prevent text entry errors, after re-ordering, clear journal area
        self.ui.label_jname.setText(_("Journal: "))
        self.jid = None
        self.ui.textEdit.clear()
        self.ui.widget_editor.hide()

    def add_attribute(self):
        """ When add button pressed, opens the AddAtribute dialog to get new attribute text.
        Then get the attribute type through a dialog.
        AddAttribute dialog checks for duplicate attribute name.
        New attribute is added to the model and database.
        Reserved attribute words - used for imported references:
        Ref_Type (Type of Reference) – character variable
        Ref_Author (authors list) – character
        Ref_Title – character
        Ref_Year (of publication) – numeric
        """

        ui = DialogAddAttribute(self.app)
        ok = ui.exec()
        if not ok:
            return
        name = ui.new_name
        value_type = ui.value_type
        if name == "":
            return

        self.attribute_names.append({'name': name})
        # Update attribute_type list and database
        now_date = str(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        cur = self.app.conn.cursor()
        cur.execute("insert into attribute_type (name,date,owner,memo,caseOrFile, valuetype) values(?,?,?,?,?,?)",
                    (name, now_date, self.app.settings['codername'], "", 'journal', value_type))
        self.app.conn.commit()
        self.app.delete_backup = False
        sql = "select jid from journal"
        cur.execute(sql)
        jids = cur.fetchall()
        for jid_ in jids:
            sql = "insert into attribute (name, value, id, attr_type, date, owner) values (?,?,?,?,?,?)"
            cur.execute(sql, (name, "", jid_[0], 'journal', now_date, self.app.settings['codername']))
        self.app.conn.commit()
        self.load_journals()
        self.fill_table()
        self.parent_text_edit.append(f'{_("Attribute added to journals:")} {name}, {_("type")}: {value_type}')
        self._emit_project_table_changes(['attribute_type', 'attribute'])

    def check_attribute_placeholders(self):
        """ Journals can be added after attributes are in the project.
         Need to add placeholder attribute values for these, if missing.
         Also,if a journal is deleted, check and remove any isolated attribute values. """

        cur = self.app.conn.cursor()
        changed = False
        sql = "select jid from journal "
        cur.execute(sql)
        journal_jids_res = cur.fetchall()
        sql = 'select name from attribute_type where caseOrFile ="journal"'
        cur.execute(sql)
        attr_types = cur.fetchall()
        insert_sql = "insert into attribute (name, attr_type, value, id, date, owner) values(?,'journal','',?,?,?)"
        for jid in journal_jids_res:
            for attribute in attr_types:
                sql = "select value from attribute where id=? and name=?"
                cur.execute(sql, (jid[0], attribute[0]))
                res = cur.fetchone()
                if res is None:
                    placeholders = [attribute[0], jid[0], datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                    self.app.settings['codername']]
                    cur.execute(insert_sql, placeholders)
                    changed = True
        self.app.conn.commit()

        # Check and delete attribute values where journal has been deleted
        attribute_to_del_sql = "SELECT distinct attribute.id FROM attribute where \
        attribute.id not in (select journal.jid from journal) order by attribute.id asc"
        cur.execute(attribute_to_del_sql)
        res = cur.fetchall()
        for r in res:
            cur.execute("delete from attribute where attr_type='journal' and id=?", [r[0], ])
            self.app.conn.commit()
            changed = True
        if changed:
            self._emit_project_table_changes(['attribute'])

    def insert_date(self):
        """ Insert current date and time at the cursor position. """

        if self.jid is None:
            return
        now = f'**{datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")}**'
        cursor = self.ui.textEdit.textCursor()
        if cursor.positionInBlock() > 0:
            cursor.insertText("\n")
        cursor.insertText(now + "\n")
        self.ui.textEdit.setFocus()

    def insert_quote(self):
        """ Select coded segments from the whole project and insert them at the cursor. """

        if self.jid is None:
            return
        ui = DialogSelectQuote(self.app, "project")
        if not ui.quotes:
            Message(self.app, _("Insert quotes"), _("No coded segments found in this project.")).exec()
            return
        if ui.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self.insert_lines(ui.get_selected())

    def insert_reference(self):
        """ Select bibliographic references from the whole project and insert them at the cursor. """

        if self.jid is None:
            return
        ui = DialogSelectReference(self.app, "project")
        if not ui.all_refs:
            Message(self.app, _("Insert reference"), _("No references found in this project.")).exec()
            return
        if ui.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self.insert_lines(ui.get_selected())

    def insert_lines(self, selected):
        """ Insert lines at the cursor: own line, blank line between items,
        cursor left on the next line. """

        if not selected:
            return
        cursor = self.ui.textEdit.textCursor()
        if cursor.positionInBlock() > 0:
            cursor.insertText("\n")
        cursor.insertText("\n\n".join(selected) + "\n")
        self.ui.textEdit.setFocus()

    def help(self):
        """ Open help in browser. """
        open_module_help(self.app, self)

    def keyPressEvent(self, event):
        """ Used to activate buttons. """
        key = event.key()
        mods = QtWidgets.QApplication.keyboardModifiers()

        # Ctrl + F jump to search box
        if key == QtCore.Qt.Key.Key_F and mods == QtCore.Qt.KeyboardModifier.ControlModifier:
            self.ui.lineEdit_search.setFocus()
            return
        # Ctrl 0 to 4
        if mods & QtCore.Qt.KeyboardModifier.ControlModifier:
            if key == QtCore.Qt.Key.Key_1:
                self.create_journal()
                return
            if key == QtCore.Qt.Key.Key_2:
                self.export()
                return
            if key == QtCore.Qt.Key.Key_3:
                self.export_all_journals_as_one_file()
                return
            if key == QtCore.Qt.Key.Key_4:
                self.delete_journal()
                return
            if key == QtCore.Qt.Key.Key_0:
                self.help()
                return

    def text_edit_menu(self, position):
        """ Context menu for textEdit. """

        if self.ui.textEdit.toPlainText() == "":
            return
        cursor = self.ui.textEdit.cursorForPosition(position)
        url = self.check_if_url(cursor.position())
        if not url:
            return
        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"font-size:{self.app.settings['fontsize']}pt")
        action_url = QtGui.QAction(_("Open URL"))
        menu.addAction(action_url)
        action = menu.exec(self.ui.textEdit.mapToGlobal(position))
        if action is None:
            return
        if action == action_url:
            webbrowser.open(url)

    def check_if_url(self, pos):
            """ Check if the line is a url """
    
            # Regex HTTP HTTPS protocol
            regex_http = QtCore.QRegularExpression(r"https?:\/\/(?:www\.)?[-a-zA-Z0-9@:%._\+~#=]{1,256}\.[a-zA-Z0-9()]{1,63}\b(?:[-a-zA-Z0-9()@:%_\+.~#?&\/=]*)")
            # Regex Protocol optional
            regex_no_protocol = QtCore.QRegularExpression(r"www\.[a-zA-Z0-9()]{1,63}\b(?:[-a-zA-Z0-9()@:%_\+.~#?&\/=]*)")
            matches = []
            all_matches = []
            text = self.ui.textEdit.toPlainText()
            iterator = regex_http.globalMatch(text)
            while iterator.hasNext():
                matches.append(iterator.next())
            iterator = regex_no_protocol.globalMatch(text)
            while iterator.hasNext():
                matches.append(iterator.next())
            for m in matches:
                if m.capturedStart() <= pos <= m.capturedEnd():
                    return m.captured(0)
            return None


    def fill_table(self):
        """ Fill journals table. Update journal count label. """

        self.ui.tableWidget.blockSignals(True)
        self.ui.tableWidget.setColumnCount(len(self.header_labels))
        self.ui.tableWidget.setHorizontalHeaderLabels(self.header_labels)
        self.ui.tableWidget.horizontalHeader().setStretchLastSection(False)
        rows = self.ui.tableWidget.rowCount()
        for r in range(0, rows):
            self.ui.tableWidget.removeRow(0)
        for row, data in enumerate(self.journals):
            self.ui.tableWidget.insertRow(row)
            self.ui.tableWidget.setItem(row, NAME_COLUMN, QtWidgets.QTableWidgetItem(data['name']))
            item = QtWidgets.QTableWidgetItem(data['date'])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(row, DATE_COLUMN, item)
            item = QtWidgets.QTableWidgetItem(data['owner'])
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(row, OWNER_COLUMN, item)
            item = QtWidgets.QTableWidgetItem(str(data['jid']))
            item.setFlags(item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable)
            self.ui.tableWidget.setItem(row, JID_COLUMN, item)
            # Add attributes
            for offset, attribute in enumerate(data['attributes']):
                item = QtWidgets.QTableWidgetItem(attribute)
                self.ui.tableWidget.setItem(row, ATTRIBUTE_START_COLUMN + offset, item)

        self.ui.tableWidget.verticalHeader().setVisible(False)
        if self.app.settings['showids']:
            self.ui.tableWidget.showColumn(JID_COLUMN)
        else:
            self.ui.tableWidget.hideColumn(JID_COLUMN)
        self.ui.tableWidget.resizeColumnsToContents()
        self.ui.tableWidget.resizeRowsToContents()
        self.jid = None
        self.ui.tableWidget.clearSelection()
        self.ui.tableWidget.blockSignals(False)
        self.ui.textEdit.setText("")
        self.ui.label_jcount.setText(_("Journals: ") + str(len(self.journals)))

    def table_header_menu(self, position):

        if not self.journals:
            return
        index_at = self.ui.tableWidget.indexAt(position)
        col = int(index_at.column())
        menu = QtWidgets.QMenu(self)
        action_name_asc = None
        action_name_desc = None
        if col == NAME_COLUMN:
            action_name_asc = menu.addAction(_("Ascending"))
            action_name_desc = menu.addAction(_("Descending"))
        action_modified_date_asc = None
        action_modified_date_desc = None
        if col == DATE_COLUMN:
            action_modified_date_asc = menu.addAction(_("Ascending"))
            action_modified_date_desc = menu.addAction(_("Descending"))
        action_attribute_ascending = None
        action_attribute_descending = None
        if col >= ATTRIBUTE_START_COLUMN:
            action_attribute_ascending = menu.addAction(_("Ascending"))
            action_attribute_descending = menu.addAction(_("Descending"))

        action = menu.exec(self.ui.tableWidget.mapToGlobal(position))
        if action is None:  # Dismissed menu: None matches unbuilt actions
            return
        if action == action_modified_date_asc:
            self.load_journals("date asc")
            return
        if action == action_modified_date_desc:
            self.load_journals("date desc")
            return
        if action == action_name_asc:
            self.load_journals("name asc")
            return
        if action == action_name_desc:
            self.load_journals("name desc")
            return
        if action == action_attribute_ascending:
            attribute_name = self.header_labels[col]
            self.load_journals(f"{attribute_name}| asc")
            return
        if action == action_attribute_descending:
            attribute_name = self.header_labels[col]
            self.load_journals(f"{attribute_name}|desc")
            return

    def table_menu(self, position):
        """ Context menu for displaying table rows in differing order,
            Showing specific rows, adding dates to Character Attributes that contain 'date' in the name.
        """

        row = self.ui.tableWidget.currentRow()
        col = self.ui.tableWidget.currentColumn()
        item = self.ui.tableWidget.item(row, col)
        item_text = ""
        if item is not None:
            item_text = item.text()
        menu = QtWidgets.QMenu()
        menu.setStyleSheet("QMenu {font-size:" + str(self.app.settings['fontsize']) + "pt} ")
        action_name_asc = None
        action_name_desc = None
        action_show_name_like = None
        if col == NAME_COLUMN:
            action_name_asc = menu.addAction(_("Ascending"))
            action_name_desc = menu.addAction(_("Descending"))
            action_show_name_like = menu.addAction(_("Show name like"))
        action_modified_date_asc = None
        action_modified_date_desc = None
        if col == DATE_COLUMN:
            action_modified_date_asc = menu.addAction(_("Ascending"))
            action_modified_date_desc = menu.addAction(_("Descending"))
        action_show_this_coder = None
        coder_names = []
        for j in self.journals:
            coder_names.append(j['owner'])
        coder_name_set = set(coder_names)
        if len(coder_name_set) > 1 and col == OWNER_COLUMN:
            action_show_this_coder = menu.addAction(_("Show this coder"))
        action_show_values_like = None
        action_date_picker = None
        action_attribute_ascending = None
        action_attribute_descending = None
        if col >= ATTRIBUTE_START_COLUMN:
            action_show_values_like = menu.addAction(_("Show values like"))
            if self.header_value_type[col] == "character" and "date" in self.header_labels[col].lower():
                action_date_picker = menu.addAction(_("Enter date"))
            action_attribute_ascending = menu.addAction(_("Ascending"))
            action_attribute_descending = menu.addAction(_("Descending"))
        action_show_all = None
        if self.rows_hidden:
            action_show_all = menu.addAction(_("Show all rows Ctrl A"))
        # Convert journal to source file <- L    
        action_convert_to_source = None
        if row != -1:
            action_convert_to_source = menu.addAction(_("Convert journal to source file"))

        action = menu.exec(self.ui.tableWidget.mapToGlobal(position))
        if action is None:  # Dismissed menu: None matches unbuilt actions
            return
        if action == action_modified_date_asc:
            self.load_journals("date asc")
            return
        if action == action_modified_date_desc:
            self.load_journals("date desc")
            return
        if action == action_name_asc:
            self.load_journals("name asc")
            return
        if action == action_name_desc:
            self.load_journals("name desc")
            return
        if action == action_attribute_ascending:
            attribute_name = self.header_labels[col]
            self.load_journals(f"{attribute_name}| asc")
            return
        if action == action_attribute_descending:
            attribute_name = self.header_labels[col]

            self.load_journals(f"{attribute_name}|desc")
            return
        if action == action_show_all:
            for r in range(0, self.ui.tableWidget.rowCount()):
                self.ui.tableWidget.setRowHidden(r, False)
            self.rows_hidden = False
            return
        if action == action_show_name_like:
            text_value, ok = QtWidgets.QInputDialog.getText(self, _("Text filter"), _("Show names like:"),
                                                            QtWidgets.QLineEdit.EchoMode.Normal, item_text)
            if ok and text_value != '':
                if ok and text_value != '':
                    for r in range(0, self.ui.tableWidget.rowCount()):
                        if self.ui.tableWidget.item(r, NAME_COLUMN).text().find(text_value) == -1:
                            self.ui.tableWidget.setRowHidden(r, True)
                    self.rows_hidden = True
            # To prevent text entry errors clear journal area
            self.ui.label_jname.setText(_("Journal: "))
            self.jid = None
            self.ui.textEdit.clear()
            self.ui.widget_editor.hide()
            return
        if action == action_show_values_like:
            text_value, ok = QtWidgets.QInputDialog.getText(self, _("Text filter"), _("Show values like:"),
                                                            QtWidgets.QLineEdit.EchoMode.Normal, item_text)
            if ok and text_value != '':
                if ok and text_value != '':
                    for r in range(0, self.ui.tableWidget.rowCount()):
                        if self.ui.tableWidget.item(r, col).text().find(text_value) == -1:
                            self.ui.tableWidget.setRowHidden(r, True)
                    self.rows_hidden = True
            # To prevent text entry errors clear journal area
            self.ui.label_jname.setText(_("Journal: "))
            self.jid = None
            self.ui.textEdit.clear()
            self.ui.widget_editor.hide()
            return
        if action == action_date_picker:
            ui = DialogMemo(self.app, "Date selector", "", "hide")
            ui.ui.textEdit.hide()
            calendar = QtWidgets.QCalendarWidget()
            ui.ui.gridLayout.addWidget(calendar, 0, 0, 1, 1)
            ok = ui.exec()
            if ok:
                selected_date = calendar.selectedDate().toString("yyyy-MM-dd")
                self.ui.tableWidget.setItem(row, col, QtWidgets.QTableWidgetItem(selected_date))
            return
        if action == action_show_this_coder:
            coder_selected = self.ui.tableWidget.item(row, OWNER_COLUMN).text()
            for r in range(0, self.ui.tableWidget.rowCount()):
                coder_name = self.ui.tableWidget.item(r, OWNER_COLUMN).text()
                if coder_selected != coder_name:
                    self.ui.tableWidget.setRowHidden(r, True)
            self.rows_hidden = True
            # To prevent text entry errors clear journal area
            self.ui.label_jname.setText(_("Journal: "))
            self.jid = None
            self.ui.textEdit.clear()
            self.ui.widget_editor.hide()
            return
        # convert journal to source <- L
        if action == action_convert_to_source:
            self.convert_journal_to_source()
            return          

    def export_all_journals_as_one_file(self):
        """ Export a collation of all journals as one ODT file.
            TODO consider applying markdown formatting to the export
        """

        filename = "Collated_journals.odt"
        exp_directory = ExportDirectoryPathDialog(self.app, filename)
        filepath = exp_directory.filepath
        if filepath is None:
            return
        doc = OpenDocumentText()
        for j in self.journals:
            header_line = _("Journal: ") + j['name']
            # TODO use Header format
            p_header = OdfParagraph(text=header_line)
            doc.text.addElement(p_header)
            for line in j['jentry'].split('\n'):
                p = OdfParagraph(text=line)
                doc.text.addElement(p)
            separator = OdfParagraph(text="========")
            doc.text.addElement(separator)
            blank = OdfParagraph(text="")
            doc.text.addElement(blank)
        doc.save(filepath)
        msg = _("Collated journals exported: ") + filepath
        self.parent_text_edit.append(msg)
        Message(self.app, _("Collated journals exported"), msg).exec()

    def view(self):
        """ View and edit journal contents in the textEdit """

        row = self.ui.tableWidget.currentRow()
        if row == -1:
            self.jid = None
            self.ui.textEdit.setPlainText("")
            return
        self.jid = int(self.ui.tableWidget.item(row, JID_COLUMN).text())
        self.ui.textEdit.blockSignals(True)
        self.ui.textEdit.setPlainText(self.journals[row]['jentry'])
        self.ui.textEdit.blockSignals(False)
        self.qtimer.start(self.timer_msecs)

    def update_database_text(self, notify=True):
        """ Journals list entry and database is updated from changes to text edit.
        The signal is switched off when a different journal is loaded.
        Called via qtimer every 2 seconds.
        Args:
            notify : tell the other open windows about the change
        """

        if self.jid is None:
            return
        if not self.text_changed_flag:
            return
        self.text_changed_flag = False
        self.journals[self.ui.tableWidget.currentRow()]['jentry'] = text_without_broken_characters(
            self.ui.textEdit.toPlainText())
        # Update database as text is edited
        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.app.conn.cursor()
        cur.execute("update journal set jentry=?, date=? where jid=?",
                    (self.journals[self.ui.tableWidget.currentRow()]['jentry'], now_date, self.jid))
        self.app.conn.commit()
        self.app.delete_backup = False
        if notify:
            self._emit_project_table_changes(['journal'])

    def text_changed(self):
        """ Used in combination with timer to update database entry. """

        self.text_changed_flag = True

    def close_with_project(self):
        """ Close because the project closes: pending text is saved, but the other windows, which close too,
        are not told, as the notice would reach them after the database is closed. """

        self._notify_on_close = False
        self.close()

    def closeEvent(self, event):
        """ Save pending text and splitter dimensions. """

        self.qtimer.stop()  # Nothing may run after the project connection closes
        try:
            self.update_database_text(notify=self._notify_on_close)
        except (sqlite3.Error, AttributeError) as err:
            logger.debug(f"Journals close: {err}")
        sizes = self.ui.splitter.sizes()
        self.app.settings['dialogjournals_splitter0'] = sizes[0]
        self.app.settings['dialogjournals_splitter1'] = sizes[1]

    def create_journal(self):
        """ Create a new journal by entering text into the dialog. """

        self.jid = None
        self.ui.textEdit.setPlainText("")
        self.ui.tableWidget.clearSelection()
        reg_exp = QtCore.QRegularExpression(r"^[\ \w-]+$")
        ui = DialogAddItemName(self.app, self.journals, _('New Journal'), _('Journal name'), reg_exp)
        ui.exec()
        name = ui.get_new_name()
        if name is None:
            return
        # Update database
        journal = {'name': name, 'jentry': '', 'owner': self.app.settings['codername'],
                   'date': datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"), 'jid': None}
        cur = self.app.conn.cursor()
        cur.execute("insert into journal(name,jentry,owner,date) values(?,?,?,?)",
                    (journal['name'], journal['jentry'], journal['owner'], journal['date']))
        self.app.conn.commit()
        self._emit_project_table_changes(['journal'])
        cur.execute("select last_insert_rowid()")
        jid = cur.fetchone()[0]
        journal['jid'] = jid

        sql = 'select count(name) from attribute_type where caseOrFile ="journal"'
        cur.execute(sql)
        attribute_count = cur.fetchone()[0]
        journal['attributes'] = [''] * attribute_count
        self.check_attribute_placeholders()
        self.parent_text_edit.append(_("Journal created: ") + journal['name'])
        self.journals.append(journal)
        self.fill_table()
        newest = len(self.journals) - 1
        if newest < 0:
            return
        self.ui.tableWidget.setCurrentCell(newest, 0)
        self.jid = jid
        self.ui.textEdit.setFocus()
        self.qtimer.start(self.timer_msecs)
        self.app.delete_backup = False

    def export(self):
        """ Export journal to an ODT file, filename will have .odt ending.
        TODO consider applying markdown formatting to the export
        """

        row = self.ui.tableWidget.currentRow()
        if row == -1:
            return
        filename = f"{self.journals[row]['name']}.odt"
        export_dlg = ExportDirectoryPathDialog(self.app, filename)
        filepath = export_dlg.filepath
        if filepath is None:
            return
        data = self.journals[row]['jentry']
        doc = OpenDocumentText()
        for line in data.split('\n'):
            p = OdfParagraph(text=line)
            doc.text.addElement(p)
        doc.save(filepath)
        msg = f'{_("Journal exported to:")} {filepath}'
        Message(self.app, _("Journal export"), msg, "information").exec()
        self.parent_text_edit.append(msg)

    def delete_journal(self):
        """ Delete journal from database and update model and widget. """

        row = self.ui.tableWidget.currentRow()
        if row == -1:
            return
        journal_name = self.journals[row]['name']
        ui = DialogConfirmDelete(self.app, self.journals[row]['name'])
        ok = ui.exec()
        if ok:
            cur = self.app.conn.cursor()
            cur.execute("delete from journal where name = ?", [journal_name])
            self.app.conn.commit()
            for item in self.journals:
                if item['name'] == journal_name:
                    self.journals.remove(item)
            self.fill_table()
            self.parent_text_edit.append(_("Journal deleted: ") + journal_name)
            self._emit_project_table_changes(['journal'])
        self.check_attribute_placeholders()
        self.app.delete_backup = False

    def table_selection_changed(self):
        """ Present the journal text for the current selection.
        Reload journal entry from database to reflect external changes. """

        row = self.ui.tableWidget.currentRow()
        if row == -1:
            return
        jid = int(self.ui.tableWidget.item(row, JID_COLUMN).text())
        # Re-read jentry from database to catch external updates (e.g. from code_text.py)
        cur = self.app.conn.cursor()
        cur.execute("select jentry, date from journal where jid=?", [jid])
        result = cur.fetchone()
        if result is not None:
            self.journals[row]['jentry'] = result[0]
            self.journals[row]['date'] = result[1]
            # Update date cell in table
            date_item = self.ui.tableWidget.item(row, DATE_COLUMN)
            if date_item is not None:
                self.ui.tableWidget.blockSignals(True)
                date_item.setText(result[1])
                self.ui.tableWidget.blockSignals(False)
        self.ui.label_jname.setText(_("Journal: ") + self.journals[row]['name'])
        self.jid = jid
        self.ui.widget_editor.show()
        self.view()

    def cell_modified(self):
        """ If the journal name has been changed in the table widget update the database
        """

        row = self.ui.tableWidget.currentRow()
        y = self.ui.tableWidget.currentColumn()
        self.jid = int(self.ui.tableWidget.item(row, JID_COLUMN).text())
        if y == NAME_COLUMN:
            new_name = self.ui.tableWidget.item(row, y).text().strip()
            # Check that no other journal has this name and it is not empty
            update = True
            if new_name == "":
                Message(self.app, _('Warning'), _("No name was entered"), "warning").exec()
                update = False
            for c in self.journals:
                if c['name'] == new_name:
                    Message(self.app, _('Warning'), _("Journal name in use"), "warning").exec()
                    update = False
            # Check for unusual characters in filename that would affect exporting
            valid = re.match(r'^[\ \w-]+$', new_name) is not None
            if not valid:
                Message(self.app, _('Warning - invalid characters'),
                        _("In the journal name use only: a-z, A-z 0-9 - space"), "warning").exec()
                update = False
            if update:
                # Update journals list and database
                cur = self.app.conn.cursor()
                cur.execute("update journal set name=? where name=?",
                            (new_name, self.journals[row]['name']))
                self.app.conn.commit()
                self.parent_text_edit.append(
                    _("Journal name changed from: ") + f"{self.journals[row]['name']} -> {new_name}")
                self.journals[row]['name'] = new_name
                self.ui.label_jname.setText(_("Journal: ") + self.journals[row]['name'])
                self._emit_project_table_changes(['journal'])
            else:  # Put the original text in the cell
                self.ui.tableWidget.item(row, y).setText(self.journals[row]['name'])

        # Update attribute value
        if y >= ATTRIBUTE_START_COLUMN:
            value = str(self.ui.tableWidget.item(row, y).text()).strip()
            attribute_name = self.header_labels[y]
            cur = self.app.conn.cursor()

            # Check numeric for numeric attributes, clear "" if it cannot be cast
            cur.execute("select valuetype from attribute_type where caseOrFile='journal' and name=?",
                        (attribute_name,))
            result = cur.fetchone()
            if result is None:
                return
            if result[0] == "numeric":
                try:
                    float(value)
                except ValueError:
                    self.ui.tableWidget.item(row, y).setText("")
                    value = ""
                    msg = _("This attribute is numeric")
                    Message(self.app, _("Warning"), msg, "warning").exec()

            cur.execute("update attribute set value=? where id=? and name=? and attr_type='journal'",
                        (value, self.journals[row]['jid'], attribute_name))
            self.app.conn.commit()
            self._emit_project_table_changes(['attribute'])

            # Update self.journals[attributes]
            # Add list of attribute values to journals, order matches header columns
            sql = "select ifnull(value, '') from attribute where attr_type='journal' and attribute.name=? and id=?"
            self.journals[row]['attributes'] = []
            for att_name in self.attribute_labels_ordered:
                cur.execute(sql, [att_name, self.journals[row]['jid']])
                res = cur.fetchone()
                if res:
                    self.journals[row]['attributes'].append(res[0])

        self.app.delete_backup = False
        self.ui.tableWidget.resizeColumnsToContents()

    # Functions to search though the journal(s) text
    def search_for_text(self):
        """ On text changed in lineEdit_search, find indices of matching text.
        Only where text is three or more characters long.
        Resets current search_index.
        If all files is checked then searches for all matching text across all text files
        and displays the file text and current position to user.
        NOT IMPLEMENTED If case-sensitive is checked then text searched is matched for case sensitivity.
        """

        if self.jid is None and not (self.ui.checkBox_search_all_journals.isChecked()):
            return
        if not self.search_indices:
            self.ui.pushButton_next.setEnabled(False)
            self.ui.pushButton_previous.setEnabled(False)
        self.search_indices = []
        self.search_index = -1
        search_term = self.ui.lineEdit_search.text()
        self.ui.label_search_totals.setText("0 / 0")
        if len(search_term) < 3:
            return
        pattern = None
        flags = 0
        try:
            pattern = re.compile(search_term, flags)
        except re.error:
            logger.warning('Bad escape')
        if pattern is None:
            return
        self.search_indices = []
        if self.ui.checkBox_search_all_journals.isChecked():
            """ Search for this text across all journals. """
            for jdata in self.app.get_journal_texts():
                try:
                    text_ = jdata['jentry']
                    for match in pattern.finditer(text_):
                        self.search_indices.append((jdata, match.start(), len(match.group(0))))
                except Exception as e:
                    print(e)
                    logger.exception('Failed searching text %s for %s', jdata['name'], search_term)
        else:  # Current journal only
            row = self.ui.tableWidget.currentRow()
            try:
                for match in pattern.finditer(self.journals[row]['jentry']):
                    # Get result as first dictionary item
                    j_name = self.app.get_journal_texts([self.jid, ])[0]
                    self.search_indices.append((j_name, match.start(), len(match.group(0))))
            except Exception as e:
                print(e)
                logger.exception('Failed searching current journal for %s', search_term)
        if len(self.search_indices) > 0:
            self.ui.pushButton_next.setEnabled(True)
            self.ui.pushButton_previous.setEnabled(True)
        self.ui.label_search_totals.setText("0 / " + str(len(self.search_indices)))
    
    def convert_journal_to_source(self):
        """ Convert the selected journal into a text source file within the project.
        The journal content is saved as a .txt file in the project's documents folder
        and saved in the 'source' table so it appears in Manage Files.
        If a source with the same name exists, a numeric suffix is appended.
        Journal attributes are also copied as file attributes. """

        row = self.ui.tableWidget.currentRow()
        if row == -1:
            Message(self.app, _("Warning"), _("No journal selected"), "warning").exec()
            return
        journal = self.journals[row]
        journal_name = journal['name']
        journal_text = journal['jentry']
        if not journal_text.strip():
            Message(self.app, _("Warning"), _("Journal is empty. Nothing to convert."), "warning").exec()
            return

        # Auto-suffix if a source with the same name already exists <- L
        cur = self.app.conn.cursor()
        source_name = journal_name
        cur.execute("select id from source where name=?", [source_name])
        if cur.fetchone() is not None:
            suffix = 1
            while True:
                candidate = f"{journal_name}_{suffix}"
                cur.execute("select id from source where name=?", [candidate])
                if cur.fetchone() is None:
                    source_name = candidate
                    break
                suffix += 1

        # Determine the project documents directory
        docs_dir = Path(self.app.project_path) / "documents"
        if not Path(docs_dir).is_dir():
            Path(docs_dir).mkdir(exist_ok=True)

        # Write journal content using the resolved source_name
        source_filename = source_name + ".txt"
        source_filepath = Path(docs_dir) / source_filename
        with open(source_filepath, 'w', encoding='utf-8-sig') as f:
            f.write(journal_text)

        # Insert into the source table using resolved source_name
        now_date = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        mediapath = '/docs/' + source_name
        cur.execute(
            "insert into source (name, fulltext, mediapath, memo, owner, date) values(?,?,?,?,?,?)",
            (source_name, journal_text, mediapath, _("Converted from journal: ") + journal_name,
             self.app.settings['codername'], now_date)
        )
        self.app.conn.commit()
        cur.execute("select last_insert_rowid()")
        new_source_id = cur.fetchone()[0]
        self.app.delete_backup = False

        # Copy journal attributes as file attributes
        cur.execute("select name, valuetype from attribute_type where caseOrFile='journal'")
        journal_attr_types = cur.fetchall()
        for attr_type in journal_attr_types:
            attr_name = attr_type[0]
            attr_valuetype = attr_type[1]
            # Check if attribute_type exists specifically for 'file'
            cur.execute("select name, valuetype from attribute_type where name=? and caseOrFile='file'",
                        [attr_name])
            existing = cur.fetchone()
            if existing is None:
                # Create a new attribute_type for 'file' with a prefixed name to avoid UNIQUE conflict
                file_attr_name = f"j_{attr_name}"  # prefix to avoid UNIQUE constraint on name
                # Also check that the prefixed name doesn't already exist <- L
                cur.execute("select name from attribute_type where name=?", [file_attr_name])
                if cur.fetchone() is None:
                    cur.execute(
                        "insert into attribute_type (name, date, owner, memo, caseOrFile, valuetype) values(?,?,?,?,?,?)",
                        (file_attr_name, now_date, self.app.settings['codername'], "", 'file', attr_valuetype)
                    )
            else:
                file_attr_name = attr_name  # attribute_type already exists for 'file', use it
                # Verify valuetype compatibility: numeric journal attr should not go into character file attr
                if attr_valuetype == "numeric" and existing[1] != "numeric":
                    file_attr_name = f"j_{attr_name}"  # create separate to preserve type
                    cur.execute("select name from attribute_type where name=?", [file_attr_name])
                    if cur.fetchone() is None:
                        cur.execute(
                            "insert into attribute_type (name, date, owner, memo, caseOrFile, valuetype) values(?,?,?,?,?,?)",
                            (file_attr_name, now_date, self.app.settings['codername'], "", 'file', attr_valuetype)
                        )
            # Get the journal attribute value
            cur.execute(
                "select value from attribute where attr_type='journal' and name=? and id=?",
                [attr_name, journal['jid']]
            )
            attr_res = cur.fetchone()
            attr_value = attr_res[0] if attr_res else ""
            # Skip empty values to keep file attributes clean
            if attr_value == "":
                continue
            # Validate numeric values before inserting
            if attr_valuetype == "numeric" and attr_value != "":
                try:
                    float(attr_value)
                except ValueError:
                    logger.warning(_("Skipping non-numeric value for attribute "), attr_value, attr_name)
                    continue
            # Insert the attribute value for the new source file
            try:
                cur.execute(
                    "insert into attribute (name, value, id, attr_type, date, owner) values(?,?,?,?,?,?)",
                    (file_attr_name, attr_value, new_source_id, 'file', now_date, self.app.settings['codername'])
                )
            except Exception as e:
                logger.warning(_("Could not insert attribute: "), file_attr_name, str(e))
        self.app.conn.commit()
        self._emit_project_table_changes(['source', 'attribute_type', 'attribute'])

        self.app.vectorstore_import_document(new_source_id, source_name, journal_text)

        msg = _("Journal converted to source document: ") + source_name
        self.parent_text_edit.append(msg)
        Message(self.app, _("Journal converted to source document"), msg, "information").exec()

    def move_to_previous_search_text(self):
        """ Push button pressed to move to previous search text position. """

        if not self.search_indices:
            return
        self.search_index -= 1
        if self.search_index < 0:
            self.search_index = len(self.search_indices) - 1
        cursor = self.ui.textEdit.textCursor()
        prev_result = self.search_indices[self.search_index]
        # prev_result is a tuple containing a dictionary of
        # {name, jid, jentry, owner, date} and char position and search string length
        if self.jid is None or self.jid != prev_result[0]['jid']:
            self.jid = prev_result[0]['jid']
            for row in range(0, self.ui.tableWidget.rowCount()):
                if int(self.ui.tableWidget.item(row, JID_COLUMN).text()) == self.jid:
                    self.ui.tableWidget.setCurrentCell(row, NAME_COLUMN)
                    # This will also load the jentry into the textEdit
                    break
        cursor.setPosition(prev_result[1])
        cursor.setPosition(cursor.position() + prev_result[2], QtGui.QTextCursor.MoveMode.KeepAnchor)
        self.ui.textEdit.setTextCursor(cursor)
        self.ui.label_search_totals.setText(f"{self.search_index + 1} / {len(self.search_indices)}")
        self.scroll_text_into_view()

    def move_to_next_search_text(self):
        """ Push button pressed to move to next search text position. """

        if not self.search_indices:
            return
        self.search_index += 1
        if self.search_index == len(self.search_indices):
            self.search_index = 0
        cursor = self.ui.textEdit.textCursor()
        next_result = self.search_indices[self.search_index]
        # next_result is a tuple containing a dictionary of
        # {name, jid, jentry, owner, date} and char position and search string length
        if self.jid is None or self.jid != next_result[0]['jid']:
            self.jid = next_result[0]['jid']
            for row in range(0, self.ui.tableWidget.rowCount()):
                if int(self.ui.tableWidget.item(row, JID_COLUMN).text()) == self.jid:
                    self.ui.tableWidget.setCurrentCell(row, NAME_COLUMN)
                    # This will also load the jentry into the textEdit
                    break
        cursor.setPosition(next_result[1])
        cursor.setPosition(cursor.position() + next_result[2], QtGui.QTextCursor.MoveMode.KeepAnchor)
        self.ui.textEdit.setTextCursor(cursor)
        self.ui.label_search_totals.setText(f"{self.search_index + 1} / {len(self.search_indices)}")
        self.scroll_text_into_view()

    def scroll_text_into_view(self):
        """ Scroll so the selection is in the middle of the screen. """

        cursor = self.ui.textEdit.textCursor()
        if cursor.hasSelection():
            cursor_rect = self.ui.textEdit.cursorRect(cursor)
            vertical_center = cursor_rect.center().y()
            vertical_scrollbar = self.ui.textEdit.verticalScrollBar()
            current_scroll_pos = vertical_scrollbar.value()
            desired_scroll_pos = current_scroll_pos + (vertical_center - self.ui.textEdit.viewport().height() // 2)
            vertical_scrollbar.setValue(desired_scroll_pos)
