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

Author: Colin Curtain (ccbogel)
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

from copy import deepcopy
import logging
import os
import PIL
from PIL import Image
import pymupdf
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt
import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
import re

from .code_in_all_files import DialogCodeInAllFiles
from .color_selector import TextColor
from .GUI.ui_dialog_report_code_summary import Ui_Dialog_code_summary
from .helpers import doc_end_position, init_persistent_tree_header, restore_persistent_tree_widths, setup_search_shortcuts
from .ribbon_bar import RibbonBar
from .stopwords import *
from .text_positions import TextPositionMap

# If VLC not installed, it will not crash
vlc = None
try:
    import vlc
except Exception as e:
    print(e)


path = os.path.abspath(os.path.dirname(__file__))
logger = logging.getLogger(__name__)


class DialogReportCodeSummary(QtWidgets.QDialog):
    """ Provide a summary report for selected code. """

    def __init__(self, app, parent_textedit):
        self.app = app
        self.parent_textEdit = parent_textedit
        QtWidgets.QDialog.__init__(self)
        self.ui = Ui_Dialog_code_summary()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        font = f'font: {self.app.settings["fontsize"]}pt "{self.app.settings["font"]}";'
        self.setStyleSheet(font)
        docfont = f'font: {self.app.settings["docfontsize"]}pt "{self.app.settings["font"]}";'
        self.ui.textEdit.setStyleSheet(docfont)
        treefont = f'font: {self.app.settings["treefontsize"]}pt "{self.app.settings["font"]}";'
        try:
            s0 = int(self.app.settings['dialogreport_code_summary_splitter0'])
            s1 = int(self.app.settings['dialogreport_code_summary_splitter1'])
            self.ui.splitter.setSizes([s0, s1])
        except KeyError:
            pass
        self.ui.splitter.splitterMoved.connect(self.splitter_sizes)
        self.ui.pushButton_search_next.setIcon(qta.icon('mdi6.arrow-right'))
        self.ui.lineEdit_search_results.setPlaceholderText(_("Search results"))
        self.ui.pushButton_search_next.pressed.connect(self.search_results_next)
        self.ui.label_search_case_sensitive.setPixmap(qta.icon('mdi6.format-letter-case').pixmap(22, 22))
        self.ui.lineEdit_search_results.returnPressed.connect(self.search_results_next)
        self.ribbon = RibbonBar(self.ui.groupBox)
        setup_search_shortcuts(
            self.ui.lineEdit_search_results,
            next_callback=self.search_results_next,
            prev_callback=None,
            parent_widget=self
        )
        self.ui.treeWidget.setStyleSheet(treefont)
        self.ui.treeWidget.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.ui.treeWidget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ui.treeWidget.customContextMenuRequested.connect(self.tree_menu)
        init_persistent_tree_header(self.ui.treeWidget, self.app, 'dialogreport_code_summary_tree_widths')
        # Tree variables
        self.contains_long_names = False
        self.truncated_code_names = True

        languages = ["  ", "Deutsch de", "English en", "Español es", "Français fr", "Italiano it", "Português pt"]
        for lang in languages:
            self.ui.comboBox_stopwords.addItem(lang)
        self.categories = []
        self.codes = []
        self.fill_tree()
        # These signals after the tree is filled the first time
        self.ui.treeWidget.itemCollapsed.connect(self.get_collapsed)
        self.ui.treeWidget.itemExpanded.connect(self.get_collapsed)
        self.ui.treeWidget.itemClicked.connect(self.fill_text_edit)
        self.ui.textEdit.setTabChangesFocus(True)
        self.ui.comboBox_stopwords.currentTextChanged.connect(self.fill_text_edit)
        self.app.project_events.project_data_changed.connect(self._on_project_data_changed)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        """Keep unhandled Escape presses from closing the workspace."""

        if event.key() == QtCore.Qt.Key.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def splitter_sizes(self):
        """ Detect size changes in splitter and store in app.settings variable. """

        sizes = self.ui.splitter.sizes()
        self.app.settings['dialogreport_code_summary_splitter0'] = sizes[0]
        self.app.settings['dialogreport_code_summary_splitter1'] = sizes[1]

    def get_codes_and_categories(self):
        """ Called from init, delete category/code.
        Also called on other coding dialogs in the dialog_list. """

        self.codes, self.categories = self.app.get_codes_categories()

    def _on_project_data_changed(self, tables, source):
        """Handle project change events from other dialogs.

        Args:
            tables: Changed database table names.
            source: Event emitter, ignored when it is this dialog.
        """

        if source is self or not isinstance(tables, list):
            return
        tables = set(tables)
        if "code_cat" not in tables and "code_name" not in tables:
            return
        self.fill_tree()

    def get_collapsed(self, item):
        """ On category collapse or expansion signal, find the collapsed parent category items.
        This will fill the self.app.collapsed_categories and is the expanded/collapsed tree is then replicated across
        other areas of the app. """

        if item.text(1)[:3] == "cid":
            return
        if not item.isExpanded() and item.text(1) not in self.app.collapsed_categories:
            self.app.collapsed_categories.append(item.text(1))
        if item.isExpanded() and item.text(1) in self.app.collapsed_categories:
            self.app.collapsed_categories.remove(item.text(1))

    def _nest_subcodes_in_tree(self):
        """ Re-parent code tree items so sub-codes (supercid) nest under their parent
        code. Runs after fill_tree has placed every code. Preserves item flags,
        checkboxes, colour and count because the existing item is moved, not rebuilt.
        No-op for projects without sub-codes. """
        tree = getattr(getattr(self, 'ui', None), 'treeWidget', None) or getattr(self, 'tree', None)
        if tree is None:
            return
        code_list = getattr(self, 'code_names', None)
        if code_list is None:
            code_list = getattr(self, 'codes', [])
        supercid_of = {c['cid']: c.get('supercid') for c in code_list}
        if not any(supercid_of.values()):
            return
        guard = 0
        moved = True
        while moved and guard < 10000:
            moved = False
            guard += 1
            cid_item = {}
            it = QtWidgets.QTreeWidgetItemIterator(tree)
            while it.value():
                node = it.value()
                t = node.text(1)
                if t.startswith('cid:'):
                    try:
                        cid_item[int(t[4:])] = node
                    except ValueError:
                        pass
                it += 1
            for cid_, node in cid_item.items():
                sup = supercid_of.get(cid_)
                if sup is None:
                    continue
                parent_node = cid_item.get(sup)
                if parent_node is None or node.parent() is parent_node:
                    continue
                cur_parent = node.parent()
                if cur_parent is None:
                    idx = tree.indexOfTopLevelItem(node)
                    taken = tree.takeTopLevelItem(idx)
                else:
                    taken = cur_parent.takeChild(cur_parent.indexOfChild(node))
                parent_node.addChild(taken)
                parent_node.setExpanded(True)  # show the nested sub-code from the start <- L
                taken.setExpanded(True)
                moved = True
                break

    def fill_tree(self):
        """ Fill tree widget, top level items are main categories and unlinked codes.
        The Count column counts the number of times that code has been used by selected coder in selected file. """

        self.get_codes_and_categories()
        cats = deepcopy(self.categories)
        codes = deepcopy(self.codes)
        self.ui.treeWidget.clear()
        self.ui.treeWidget.setColumnCount(4)
        self.ui.treeWidget.setHeaderLabels([_("Name"), _("Id"), _("Memo"), _("Count")])
        if not self.app.settings['showids']:
            self.ui.treeWidget.setColumnHidden(1, True)
        else:
            self.ui.treeWidget.setColumnHidden(1, False)
        # Add top level categories
        remove_list = []
        for c in cats:
            if c['supercatid'] is None:
                memo = ""
                if c['memo'] != "":
                    memo = _("Memo")
                cat_name = c['name']
                if self.truncated_code_names:
                    if len(c['name']) > 62:  # Keep category name short
                        cat_name = f"{c['name'][:30]}..{c['name'][-30:]}"
                        self.contains_long_names = True
                top_item = QtWidgets.QTreeWidgetItem([cat_name, f'catid:{c["catid"]}', memo])
                top_item.setToolTip(0, c['name'])
                top_item.setToolTip(2, c['memo'])
                self.ui.treeWidget.addTopLevelItem(top_item)
                if f"catid:{c['catid']}" in self.app.collapsed_categories:
                    top_item.setExpanded(False)
                else:
                    top_item.setExpanded(True)
                remove_list.append(c)
        for item in remove_list:
            cats.remove(item)
        ''' Add child categories. look at each unmatched category, iterate through tree
         to add as child, then remove matched categories from the list '''
        count = 0
        while len(cats) > 0 and count < 10000:
            remove_list = []
            for c in cats:
                iterator = QtWidgets.QTreeWidgetItemIterator(self.ui.treeWidget)
                item = iterator.value()
                count2 = 0
                while item and count2 < 10000:  # while there is an item in the list
                    if item.text(1) == f'catid:{c["supercatid"]}':
                        memo = ""
                        if c['memo'] != "":
                            memo = _("Memo")
                        cat_name = c['name']
                        if self.truncated_code_names:
                            if len(c['name']) > 62:  # Keep category name short
                                cat_name = f"{c['name'][:30]}..{c['name'][-30:]}"
                                self.contains_long_names = True
                        child = QtWidgets.QTreeWidgetItem([cat_name, f'catid:{c["catid"]}', memo])
                        child.setToolTip(0, c['name'])
                        child.setToolTip(2, c['memo'])
                        item.addChild(child)
                        if f"catid:{c['catid']}" in self.app.collapsed_categories:
                            child.setExpanded(False)
                        else:
                            child.setExpanded(True)
                        remove_list.append(c)
                    iterator += 1
                    item = iterator.value()
                    count2 += 1
            for item in remove_list:
                cats.remove(item)
            count += 1

        # Add unlinked codes as top level items
        remove_items = []
        for c in codes:
            if c['catid'] is None:
                memo = ""
                if c['memo'] != "":
                    memo = _("Memo")
                code_name = c['name']
                if self.truncated_code_names:
                    if len(c['name']) > 62:  # Keep category name short
                        code_name = f"{c['name'][:30]}..{c['name'][-30:]}"
                        self.contains_long_names = True
                top_item = QtWidgets.QTreeWidgetItem([code_name, f'cid:{c["cid"]}', memo])
                top_item.setToolTip(0, c['name'])
                top_item.setToolTip(2, c['memo'])
                top_item.setIcon(0, qta.icon('mdi6.square-rounded', color=c['color']))
                '''top_item.setBackground(0, QtGui.QBrush(QtGui.QColor(c['color']), Qt.BrushStyle.SolidPattern))
                color = TextColor(c['color']).recommendation
                top_item.setForeground(0, QtGui.QBrush(QtGui.QColor(color)))'''
                top_item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable |
                                  Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsDragEnabled)
                self.ui.treeWidget.addTopLevelItem(top_item)
                remove_items.append(c)
        for item in remove_items:
            codes.remove(item)

        # Add codes as children
        for c in codes:
            iterator = QtWidgets.QTreeWidgetItemIterator(self.ui.treeWidget)
            item = iterator.value()
            count = 0
            while item and count < 10000:
                if item.text(1) == f'catid:{c["catid"]}':
                    memo = ""
                    if c['memo'] != "":
                        memo = _("Memo")
                    code_name = c['name']
                    if self.truncated_code_names:
                        if len(c['name']) > 62:  # Keep category name short
                            code_name = f"{c['name'][:30]}..{c['name'][-30:]}"
                            self.contains_long_names = True
                    child = QtWidgets.QTreeWidgetItem([code_name, f'cid:{c["cid"]}', memo])
                    child.setIcon(0, qta.icon('mdi6.square-rounded', color=c['color']))
                    '''child.setBackground(0, QtGui.QBrush(QtGui.QColor(c['color']), Qt.BrushStyle.SolidPattern))
                    color = TextColor(c['color']).recommendation
                    child.setForeground(0, QtGui.QBrush(QtGui.QColor(color)))'''
                    child.setToolTip(0, c['name'])
                    child.setToolTip(2, c['memo'])
                    child.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable |
                                   Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsDragEnabled)
                    item.addChild(child)
                    c['catid'] = -1  # Make unmatchable
                iterator += 1
                item = iterator.value()
                count += 1
        self._nest_subcodes_in_tree()
        self.ui.treeWidget.sortByColumn(0, QtCore.Qt.SortOrder.AscendingOrder)
        self.fill_code_counts_in_tree()
        restore_persistent_tree_widths(
            self.ui.treeWidget,
            default_width_factors={0: 0.70, 2: 0.15, 3: 0.15}
        )

    def fill_code_counts_in_tree(self):
        """ Count instances of each code.
        Called by: fill_tree """

        cur = self.app.conn.cursor()
        sql_text = "select count(cid) from code_text where cid=?"
        sql_img = "select count(cid) from code_image where cid=?"
        sql_av = "select count(cid) from code_av where cid=?"
        iterator = QtWidgets.QTreeWidgetItemIterator(self.ui.treeWidget)
        item = iterator.value()
        count = 0
        while item and count < 10000:
            if item.text(1)[0:4] == "cid:":
                cid = int(item.text(1)[4:])
                coding_count = 0
                cur.execute(sql_text, [cid])
                res_text = cur.fetchone()
                if res_text:
                    coding_count = res_text[0]
                cur.execute(sql_img, [cid])
                res_img = cur.fetchone()
                if res_img:
                    coding_count += res_img[0]
                cur.execute(sql_av, [cid])
                res_av = cur.fetchone()
                if res_av:
                    coding_count += res_av[0]
                if coding_count > 0:
                    item.setText(3, str(coding_count))
                else:
                    item.setText(3, "")
            iterator += 1
            item = iterator.value()
            count += 1

    def tree_menu(self, position):
        menu = QtWidgets.QMenu()
        menu.setStyleSheet(f"QMenu {{font-size:{self.app.settings['fontsize']}pt}} ")
        selected = self.ui.treeWidget.currentItem()
        action_show_coded_media = None
        if selected is not None and selected.text(1)[0:3] == 'cid':
            action_show_coded_media = menu.addAction(_("Show coded files"))
        action_cat_show_coded_files = None
        if selected is not None and selected.text(1)[0:3] == 'cat':
            action_cat_show_coded_files = menu.addAction(_("Show coded files"))
        action_expand_names = None
        if self.contains_long_names:
            action_expand_names = menu.addAction(_("Expand names"))
        action_truncate_names = None
        if self.contains_long_names and self.truncated_code_names is False:
            action_truncate_names = menu.addAction(_("Truncate names"))
        action = menu.exec(self.ui.treeWidget.mapToGlobal(position))
        if action is None:
            return
        if action == action_show_coded_media:
            found_code = None
            tofind = int(selected.text(1)[4:])
            for code in self.codes:
                if code['cid'] == tofind:
                    found_code = code
                    break
            if found_code:
                DialogCodeInAllFiles(self.app, found_code)
            return
        if action == action_cat_show_coded_files:
            branch_codes = self.recursive_get_branch_codes(selected, [])
            DialogCodeInAllFiles(self.app, branch_codes, "File", selected.text(0))
            return
        if action == action_expand_names:
            self.truncated_code_names = False
            self.fill_tree()
        if action == action_truncate_names:
            self.truncated_code_names = True
            self.fill_tree()

    def recursive_get_branch_codes(self, item, branch_codes):
        """ Set all children of this item to be expanded or collapsed.
        Recurse through all child categories. """

        child_count = item.childCount()
        for i in range(child_count):
            if item.child(i).text(1)[0:3] == "cid":
                cid = int(item.child(i).text(1)[4:])
                for code_ in self.codes:
                    if cid == code_['cid']:
                        branch_codes.append(code_)
                        break
            if item.child(i).text(1)[0:3] == "cat":
                self.recursive_get_branch_codes(item.child(i), branch_codes)
        return branch_codes

    def fill_text_edit(self):
        """ Get data about file and fill text edit. """

        current = self.ui.treeWidget.currentItem()
        if not current:
            return
        if current.text(1)[0:3] != 'cid':
            self.ui.textEdit.setText("")
            return
        code_ = None
        for c in self.codes:
            if c['cid'] == int(current.text(1)[4:]):
                code_ = c
        if code_ is None:
            return
        cur = self.app.conn.cursor()
        text = _("CODE: ") + f"{code_['name']}  {current.text(1)}  "
        text += _("COLOUR: ") + f"{code_['color']}  " + _("CREATED BY: ") + f"{code_['owner']}\n\n"
        text += _("MEMO: ") + f"\n{code_['memo']}\n"

        # Coding statistics
        coders = []
        sources = []
        text_sql = "select fid, seltext, pos0, pos1, owner, ifnull(memo,''), avid from code_text where cid=?"
        cur.execute(text_sql, [code_['cid']])
        text_res = cur.fetchall()
        for r in text_res:
            coders.append(r[4])
            sources.append(r[0])
        img_sql = "select id, x1, y1, width, height, owner, ifnull(memo,''), pdf_page from code_image where cid=?"
        cur.execute(img_sql, [code_['cid']])
        img_res = cur.fetchall()
        for r in img_res:
            coders.append(r[5])
            sources.append(r[0])
        av_sql = "select id, pos0, pos1, owner, ifnull(memo,'') from code_av where cid=?"
        cur.execute(av_sql, [code_['cid']])
        av_res = cur.fetchall()
        for r in av_res:
            coders.append(r[3])
            sources.append(r[0])

        # Coders total and names
        coders = list(set(coders))
        text += _("CODERS: ") + f" {len(coders)}"
        for c in coders:
            text += f" | {c}"
        text += "\n\n"

        # Sources total and names
        sources = list(set(sources))
        text += _("FILES: ") + f" {len(sources)}"
        for s in sources:
            cur.execute("select name from source where id=?", [s])
            sourcename = cur.fetchone()
            if sourcename is None:
                sourcename = [""]
                msg_ = _("Report code summary. Code_text, code_image or code_av had a coding to a deleted file")
                self.ui.textEdit.append(msg_)
            text += f" | {sourcename[0]}"
        text += "\n"
        text += self.text_statistics(text_res)
        text += self.image_statistics(img_res)
        text += self.av_statistics(av_res)
        self.ui.textEdit.setText(text)

    def text_statistics(self, text_res):
        """ Get the average segment length, total characters, word counts for the text results for the code.
        param:
            text_res: list of fid, seltext, pos0, pos1, owner, memo, avid
        """

        text = "\n" + _("TEXT CODINGS: ") + f"{len(text_res)}\n"
        if not text_res:
            return text
        total_chars = 0
        fulltext = ""
        for t in text_res:
            total_chars += len(t[1])
            fulltext += f"{t[1]} "
        avg_chars = total_chars / len(text_res)
        text += _("Total characters: ") + f"{total_chars:,d}"
        text += "  " + _("Average characters: ") + f"{int(avg_chars)}\n"

        # Get stopwords from user created list or
        stopwords_file_path = os.path.join(os.path.expanduser('~'), ".qualcoder", "stopwords.txt")
        user_created_stopwords = []
        stopwords = []
        try:
            # Can get UnicodeDecode Error on Windows so using error handler
            with open(stopwords_file_path, "r", encoding="utf-8-sig", errors="backslashreplace") as stopwords_file:
                while 1:
                    stopword = stopwords_file.readline()
                    if stopword[0:6] == "\ufeff":  # Associated with notepad files
                        stopword = stopword[6:]
                    if not stopword:
                        break
                    user_created_stopwords.append(stopword.strip())  # Remove line ending
            stopwords = user_created_stopwords
        except FileNotFoundError:
            pass
        if not user_created_stopwords:
            stopwords = []
            language = self.ui.comboBox_stopwords.currentText()
            if language.endswith("de"):
                stopwords = de.splitlines()
            if language.endswith("en"):
                stopwords = en.splitlines()
            if language.endswith("es"):
                stopwords = es.splitlines()
            if language.endswith("fr"):
                stopwords = fr.splitlines()
            if language.endswith("pt"):
                stopwords = pt.splitlines()

        # Remove punctuation. Convert to lower case
        chars = ""
        for c in range(0, len(fulltext)):
            if fulltext[c].isalpha() or fulltext[c] == "'":
                chars += fulltext[c]
            else:
                chars += " "
        chars = chars.lower()
        word_list_with_stopwords = chars.split()
        word_list = []
        for word in word_list_with_stopwords:
            if word not in stopwords:
                word_list.append(word)
        msg = _(
            "Word calculations: Words use alphabet characters and include the apostrophe. "
            "All other characters are word separators.")
        text += f"{msg}\n"
        text += _("Words: ") + f"{len(word_list):,d}\n"

        # Word frequency
        d = {}
        for word in word_list:
            d[word] = d.get(word, 0) + 1  # get(key, value if not present)
        word_freq = []
        for key, value in d.items():
            word_freq.append((value, key))
        word_freq.sort(reverse=True)

        text += _("Unique words: ") + f"{len(word_freq)}\n"
        # Top 100 or maximum of less than 100
        max_count = len(word_freq)
        if max_count > 100:
            max_count = 100
        text += _("Top 100 words") + ". "
        if self.ui.comboBox_stopwords.currentText() != "  " and not user_created_stopwords:
            text += _("Applying stopwords: ") + self.ui.comboBox_stopwords.currentText()
        if user_created_stopwords:
            text += _("Applying stopwords from: .qualcoder/stopwords.txt")
        text += "\n"
        for i in range(0, max_count):
            text += f"{word_freq[i][1]}   {word_freq[i][0]} | "
        text += "\n"
        return text

    def image_statistics(self, img_res):
        """ Get image statistics (code count, image size, average coded area) for code results.
        param:
            img_res: list of id, x1, y1, width, height, owner, memo, pdf_page
        """

        text = "\n" + _("IMAGE CODINGS: ") + f"{len(img_res)}\n"
        if not img_res:
            return text
        cur = self.app.conn.cursor()
        sql = "select id, mediapath from source where "\
              "(mediapath like '/images%' or mediapath like 'images:%' or lower(mediapath) like '%.pdf') "
        cur.execute(sql)
        res = cur.fetchall()
        images = []
        for r in res:
            image = {"id": r[0], "mediapath": r[1]}
            abs_path = ""
            if 'images:' == r[1][0:7]:
                abs_path = r[1][7:]
            else:
                abs_path = self.app.project_path + r[1]

            # Pdf images
            pdf_width = 0
            pdf_height = 0
            pdf_path = ""
            if r[1][:6] == "/docs/":
                pdf_path = f"{self.app.project_path}/documents/{r[1][6:]}"
            if r[1][:5] == "docs:":
                pdf_path = r[1][5:]
            if pdf_path != "":
                # Always close the document: this runs in a loop over every pdf source,
                # so the previous code leaked one file handle PER PDF per report run
                # (blocked PDF deletion on Windows while the report stayed open).
                try:
                    pymu_pdf = pymupdf.open(pdf_path)
                    try:
                        if len(pymu_pdf) > 0:
                            page = pymu_pdf[0]  # Use first page and assume the remainder are the same size
                            pixmap = page.get_pixmap()
                            pdf_width = pixmap.width
                            pdf_height = pixmap.height
                    finally:
                        pymu_pdf.close()
                except Exception as err:
                    logger.warning(f"Pdf statistics: {pdf_path} {err}")

            # Image size and area
            if pdf_path == "":
                image['abspath'] = abs_path
                w, h = 1, 1
                try:
                    img = Image.open(abs_path)
                    w, h = img.size
                except (FileNotFoundError, PIL.UnidentifiedImageError, Image.DecompressionBombError) as err:
                    logger.warning(str(err))
                image['area'] = w * h
            else:
                image['abspath'] = pdf_path
                # Never zero: 'area' divides percent_of_image below.
                image['area'] = max(1, pdf_height * pdf_width)
            images.append(image)
            total_area = 0
            count = 0
            avg_area = 0
            for i in img_res:
                if i[0] == r[0]:
                    total_area += int(i[3] * i[4])
                    count += 1
            try:
                avg_area = int(total_area / count)
            except ZeroDivisionError:
                pass
            percent_of_image = round(avg_area / image['area'] * 100, 3)
            if count > 0:
                text += _("Image: ") + abs_path.split("/")[-1] + "  "
                text += _("Count: ") + f"{count}   " + _("Average coded area: ") + f"{avg_area:,d}" + _(" pixels")
                text += "  " + _("Average area of image: ") + f"{percent_of_image}%\n"
        return text

    def av_statistics(self, av_results):
        """ Get video statistics for image file
        param:
            av_results: List of id, pos0, pos1, owner, memo
        """

        text_ = "\n" + _("A/V CODINGS: ") + f"{len(av_results)}\n"
        cur = self.app.conn.cursor()
        sql = "select id, mediapath from source where (mediapath like '/video%' or mediapath like 'video:%' or " \
              "mediapath like '/audio%' or mediapath like 'audio:%') "
        cur.execute(sql)
        res = cur.fetchall()
        for r in res:
            abs_path = ""
            if r[1][0:6] in ('video:', 'audio:'):
                abs_path = r[1][6:]
            else:
                abs_path = self.app.project_path + r[1]
            # Media duration
            media_secs = None
            if vlc:
                try:
                    instance = vlc.Instance()
                except NameError as name_err:
                    logger.error(f"vlc.Instance: {name_err}")
                    instance = None
                if instance:
                    mediaplayer = instance.media_player_new()
                    media = instance.media_new(abs_path)
                    media.parse()
                    mediaplayer.play()
                    mediaplayer.pause()
                    msecs = media.get_duration()
                    media_secs = int(msecs / 1000)
            total_coded_secs = 0
            count = 0
            avg_coded_secs = 0
            for a in av_results:
                if a[0] == r[0]:
                    total_coded_secs += int((a[2] - a[1]) / 1000)
                    count += 1
            try:
                avg_coded_secs = int(total_coded_secs / count)
            except ZeroDivisionError:
                pass
            if count > 0:
                text_ += _("Media: ") + abs_path.split("/")[-1] + "  "
                text_ += _("Count: ") + f"{count}   "
                text_ += _("Average coded duration: ") + f"{avg_coded_secs:,d}" + _(" secs") + " "
                if media_secs:
                    text_ += _("Average percent of media: ") + f"{round(avg_coded_secs / media_secs * 100, 3)}%\n"
        return text_

    def search_results_next(self):
        """ Search textedit for text """

        search_text = self.ui.lineEdit_search_results.text()
        if search_text == "":
            return
        if self.ui.textEdit.toPlainText() == "":
            return
        if self.ui.textEdit.textCursor().position() >= doc_end_position(self.ui.textEdit):
            cursor = self.ui.textEdit.textCursor()
            cursor.setPosition(0, QtGui.QTextCursor.MoveMode.MoveAnchor)
            self.ui.textEdit.setTextCursor(cursor)
        te_text = self.ui.textEdit.toPlainText()
        pattern = None
        flags = 0
        if not self.ui.checkBox_search_case.isChecked():
            flags |= re.IGNORECASE
        try:
            pattern = re.compile(search_text, flags)
        except re.error as e_:
            logger.warning(f"re error Bad escape {e_}")
        if pattern is None:
            return
        text_positions = TextPositionMap(te_text)
        for match in pattern.finditer(te_text):
            match_start = text_positions.to_qt(match.start())
            if match_start > self.ui.textEdit.textCursor().position():
                cursor = self.ui.textEdit.textCursor()
                cursor.setPosition(match_start, QtGui.QTextCursor.MoveMode.MoveAnchor)
                cursor.setPosition(text_positions.to_qt(match.start() + len(search_text)),
                                   QtGui.QTextCursor.MoveMode.KeepAnchor)
                self.ui.textEdit.setTextCursor(cursor)
                break
