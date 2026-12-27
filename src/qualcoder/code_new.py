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

import html
import logging
import re
from random import randint
from types import SimpleNamespace

import qtawesome as qta  # see: https://pictogrammers.com/library/mdi/
from PyQt6 import QtCore, QtGui, QtWidgets

from .color_selector import DialogColorSelect, colors, COLS
from .helpers import MarkdownHighlighter, Message
from .memo import MARKDOWN_FORMAT_BUTTONS, setup_markdown_format_buttons, text_without_broken_characters
from .themes import palette_is_dark
from .GUI.ui_dialog_code_new import Ui_Dialog_code_new

logger = logging.getLogger(__name__)

QUICK_COLORS_SETTING = 'new_code_color_swatches'
DEFAULT_QUICK_COLORS = ["#F5A9A9", "#F7BE81", "#F4FA58", "#81F781", "#81F7F3",
                        "#81BEF7", "#BE81F7", "#F781F3", "#D8866D", "#C8C8C8"]
MAX_QUICK_COLORS = 10
MAX_VISIBLE_NAMES = 12
EXCERPT_CHARS = 1000  # Enough for one line and its tooltip, longer text is slow to measure
MEMO_EXTRA_HEIGHT = 130  # Room to write when a memo opens, less on small screens


def load_quick_colors(app) -> list[str]:
    """ Quick list of new-code colors saved in config.ini, or the defaults. """

    saved = [c.strip().upper() for c in str(app.settings.get(QUICK_COLORS_SETTING, "") or "").split(",")]
    saved = [c for c in dict.fromkeys(saved) if re.fullmatch("#[0-9A-F]{6}", c)]
    return saved[:MAX_QUICK_COLORS] or list(DEFAULT_QUICK_COLORS)


def save_quick_colors(app, quick_colors: list[str]):
    app.settings[QUICK_COLORS_SETTING] = ",".join(quick_colors)
    try:
        app.write_config_ini(app.settings, app.ai_models)
    except OSError as err:
        logger.warning(f"Could not save quick colors: {err}")


def one_line_name(name: str) -> str:
    """ Name that can be stored and listed: pasted text can have line breaks, tabs or broken characters. """

    return text_without_broken_characters(re.sub(r"\s*[\x00-\x1f\x7f\u2028\u2029]+\s*", " ", name)).strip()


def wrapped_tooltip(text: str) -> str:
    """ Tooltip with the text as written, in several lines when it is long. """

    return f"<p>{html.escape(text)}</p>" if text else ""


def color_square_icon(color: str, size: int = 14) -> QtGui.QIcon:
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtGui.QColor(color))
    painter = QtGui.QPainter(pixmap)
    painter.setPen(QtGui.QColor("#808080"))
    painter.drawRect(0, 0, size - 1, size - 1)
    painter.end()
    return QtGui.QIcon(pixmap)


class DialogQuickColors(DialogColorSelect):
    """ Colour selector where several colours are ticked to form the quick list of the new code dialog. """

    def __init__(self, app, quick_colors: list[str], parent=None):
        self.chosen = [c.upper() for c in quick_colors]
        super().__init__(app, {'name': "", 'color': None}, parent)
        self._show_count_in_title()
        self.ui.label_colour_old.hide()
        self.ui.label_colour_new.hide()
        self.ui.tableWidget.setToolTip(_("Click a color to add it to the quick list or remove it."))

    def fill_table(self, color_range="normal"):
        super().fill_table(color_range)
        table = self.ui.tableWidget
        table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        # The parent connects cellClicked on every fill; a second connection would toggle a color twice
        table.cellClicked.disconnect()
        table.cellClicked.connect(self.color_selected)
        self._mark_chosen()

    def _mark_chosen(self):
        """ Tick the chosen colours, keeping the '*' of colours already used by codes. """

        table = self.ui.tableWidget
        used = {c[0] for c in self.used_colors}
        for row in range(table.rowCount()):
            for col in range(table.columnCount()):
                item = table.item(row, col)
                color = colors[row * COLS + col]
                text = ("✔" if color.upper() in getattr(self, 'chosen', []) else "") + ("*" if color in used else "")
                item.setText(text)

    def _show_count_in_title(self):
        self.setWindowTitle(_("Quick colors") + f" ({len(self.chosen)}/{MAX_QUICK_COLORS})")

    def color_selected(self, row: int = -1, col: int = -1):
        """ Toggle the clicked colour in the quick list. A full list accepts no more colours. """

        if row < 0 or col < 0:
            return
        color = colors[row * COLS + col].upper()
        if color in self.chosen:
            self.chosen.remove(color)
        elif len(self.chosen) >= MAX_QUICK_COLORS:
            QtWidgets.QApplication.beep()
            QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), _("The quick list is full") + f" ({MAX_QUICK_COLORS}). "
                                        + _("Remove a color to add another."), self.ui.tableWidget)
            return
        else:
            self.chosen.append(color)
        self._mark_chosen()
        self._show_count_in_title()

    def accept(self):
        if len(self.chosen) == 0:
            Message(self.app, _("Quick colors"), _("Choose at least one color.")).exec()
            return
        super().accept()

    def get_colors(self) -> list[str]:
        return list(self.chosen)


class DialogNewCode(QtWidgets.QDialog):
    """ New code: name with suggestions from existing codes, color from a quick list, and memo.
    Choosing an existing code lets its color and memo be changed; with allow_existing it is also applied.
    With block_existing, existing names are refused instead, as in Code organiser and the merge of reports.
    With edit_code the same dialog edits name, color and memo of that code, without the list of codes.
    With segment_text a second memo is offered for the selected text that will be coded.
    Memos open folded, each with a + button that unfolds it and folds the other one.
    DialogNewCategory uses the same dialog for categories, without colors. """

    kind = "code"

    def __init__(self, app, codes: list, initial_color: str = "", destination: str = "",
                 allow_existing: bool = False, edit_code: dict | None = None, segment_text: str = "",
                 block_existing: bool = False, taken_names=None, initial_name: str = "", initial_memo: str = "",
                 parent=None):
        """ Args:
            app : App class
            codes : list of code dictionaries with 'name', 'cid', 'color' and 'memo' (categories: 'catid')
            initial_color : hex color preselected for the new code
            destination : category or parent code name shown in the title, or blank
            allow_existing : True when an existing code will be applied (coding a selection)
            edit_code : code dictionary to edit instead of creating a new code
            segment_text : selected text that will be coded, or blank
            block_existing : True to refuse the names of existing codes
            taken_names : other names that cannot be used, e.g. categories in Code organiser
            initial_name : name typed in advance, can be changed
            initial_memo : memo written in advance, can be changed
        """

        super().__init__(parent)
        self.app = app
        self.is_category = self.kind == "category"
        self.id_key = 'catid' if self.is_category else 'cid'
        self.allow_existing = allow_existing
        self.block_existing = block_existing
        self.edit_code = edit_code
        self.codes_by_name = {one_line_name(c['name']): c for c in codes}
        self.taken_names = {one_line_name(n) for n in (taken_names or [])}
        self.edited_name = one_line_name(edit_code['name']) if edit_code is not None else None
        if edit_code is not None:
            self.codes_by_name.pop(self.edited_name, None)
            self.taken_names.discard(self.edited_name)
            initial_color = edit_code.get('color') or initial_color
        self.color = (initial_color or colors[randint(0, len(colors) - 1)]).upper()
        self.quick_colors = load_quick_colors(app)
        self.new_code_color = self.color  # Kept while an existing item is shown
        self.written_memo = ""  # Text the user wrote, without the stored memo of an existing item
        self.shown_id = None  # Existing item whose color and memo are shown, None for the new item
        self.shown_color = self.color  # Color and memo of the shown item before any change
        self.shown_memo = self.initial_memo = initial_memo
        self.swatch_buttons = []
        self.result_data = None
        self.ui = Ui_Dialog_code_new()
        self.ui.setupUi(self)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint)
        self.setStyleSheet(f"* {{font-size:{app.settings['fontsize']}pt}} ")
        self.ensurePolished()  # Labels are measured with this font size
        self.ok_button = self.ui.buttonBox.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)

        self.color_action = QtGui.QAction(self)  # Color square inside the name field
        name_field = self.ui.comboBox_name.lineEdit() if edit_code is None else self.ui.lineEdit_name
        if edit_code is None:
            title = _("New category") if self.is_category else _("New code")
            if destination:
                title = (_("New category in: ") if self.is_category else _("New code in: ")) + destination
            self.setWindowTitle(title)
            self.ui.lineEdit_name.hide()
            self._prepare_name_list()
            self.ui.textEdit_memo.setPlainText(initial_memo)
            self.ui.comboBox_name.setEditText(initial_name)
        else:
            title = _("Edit category") if self.is_category else _("Edit code")
            self.setWindowTitle(title + f": {self.edited_name}")
            self.ui.comboBox_name.hide()
            self.ui.label_name.setBuddy(self.ui.lineEdit_name)
            self.ui.lineEdit_name.setText(self.edited_name)
            self.ui.lineEdit_name.textChanged.connect(self._update_state)
            self.ui.textEdit_memo.setPlainText(edit_code.get('memo') or "")
        if self.is_category:
            for widget in (self.ui.label_color, self.ui.pushButton_random_color, self.ui.pushButton_more_colors):
                widget.hide()
            for widget in (self.ui.comboBox_name, self.ui.lineEdit_name):
                widget.setToolTip("")  # The tooltips are about codes
            self.ui.label_memo.setText(_("Category memo"))
            color_row = self.ui.horizontalLayout_color
            for i in range(color_row.count()):
                if color_row.itemAt(i).spacerItem() is not None:
                    color_row.itemAt(i).spacerItem().changeSize(0, 0)
            color_row.invalidate()
        else:
            name_field.addAction(self.color_action, QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        self._prepare_memos(segment_text)

        self.ui.pushButton_random_color.setIcon(qta.icon('mdi6.dice-5-outline', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_random_color.clicked.connect(self._use_random_color)
        self.ui.pushButton_more_colors.setIcon(qta.icon('mdi6.palette', options=[{'scale_factor': 1.3}]))
        self.ui.pushButton_more_colors.clicked.connect(self._choose_quick_colors)

        if not self.is_category:
            self._build_swatches()
        self._update_state()
        name_field.setFocus()
        self.resize(self.width(), self.minimumSizeHint().height())

    # --- names ---

    def _prepare_name_list(self):
        """ Editable list of existing codes with color icons. Suggestions while typing use the same items,
        and both lists scroll instead of growing. """

        combo = self.ui.comboBox_name
        combo.setStyleSheet("QComboBox { combobox-popup: 0; }")  # Styles like Fusion otherwise show every item
        icons = {color: color_square_icon(color) if color else QtGui.QIcon()
                 for color in {c.get('color') for c in self.codes_by_name.values()}}
        for index, name in enumerate(sorted(self.codes_by_name, key=str.lower)):
            combo.addItem(icons[self.codes_by_name[name].get('color')], name)
            combo.setItemData(index, wrapped_tooltip(name), QtCore.Qt.ItemDataRole.ToolTipRole)
        if self.block_existing:
            combo.lineEdit().setPlaceholderText(_("Type a new name"))
        elif self.is_category:
            combo.lineEdit().setPlaceholderText(_("Type a name or choose an existing category"))
        else:
            combo.lineEdit().setPlaceholderText(_("Type a name or choose an existing code"))
        combo.setMaxVisibleItems(MAX_VISIBLE_NAMES)
        completer = QtWidgets.QCompleter(combo.model(), self)
        completer.setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QtWidgets.QCompleter.CompletionMode.PopupCompletion)
        completer.setMaxVisibleItems(MAX_VISIBLE_NAMES)
        # Driven from here, not installed with setCompleter: the combo would then replace a typed name
        # with an existing name that differs only in upper or lower case
        combo.setCompleter(None)
        completer.setWidget(combo.lineEdit())
        completer.activated[str].connect(self._set_name_only)
        combo.lineEdit().textEdited.connect(self._suggest_existing_names)
        self.name_completer = completer
        combo.installEventFilter(self)
        for view in (combo.view(), completer.popup()):  # Long names end in '...' instead of scrolling sideways
            view.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
            view.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        combo.setCurrentIndex(-1)
        combo.currentIndexChanged.connect(self._clear_current_item_keeping_name)
        combo.editTextChanged.connect(self._update_state)

    def eventFilter(self, watched, event):
        """ Name list: arrow keys open the list instead of replacing the typed name. """

        if watched is self.ui.comboBox_name and event.type() == QtCore.QEvent.Type.KeyPress and event.key() in (
                QtCore.Qt.Key.Key_Down, QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_PageDown,
                QtCore.Qt.Key.Key_PageUp) and watched.count() > 0:
            watched.showPopup()
            return True
        return super().eventFilter(watched, event)

    def _suggest_existing_names(self, text: str):
        """ Show the existing names that contain the typed text. """

        self.name_completer.setCompletionPrefix(text.strip())
        if text.strip() == "" or self.name_completer.completionCount() == 0:
            self.name_completer.popup().hide()
            return
        self.name_completer.complete()

    def _current_name(self) -> str:
        if self.edit_code is not None:
            return one_line_name(self.ui.lineEdit_name.text())
        return one_line_name(self.ui.comboBox_name.currentText())

    def _clear_current_item_keeping_name(self, index: int):
        """ The color square in the name field shows the color, so the item icon is not drawn a second time. """

        if index < 0:
            return
        QtCore.QTimer.singleShot(0, lambda name=self.ui.comboBox_name.itemText(index): self._set_name_only(name))

    def _set_name_only(self, name: str):
        combo = self.ui.comboBox_name
        combo.blockSignals(True)
        combo.setCurrentIndex(-1)
        combo.setEditText(name)
        combo.blockSignals(False)
        self._update_state()

    def _existing_code(self):
        if self.edit_code is not None or self.block_existing:
            return None
        return self.codes_by_name.get(self._current_name())

    def _name_in_use(self, name: str) -> bool:
        if self.edit_code is not None and name == self.edited_name:
            return False
        if name in self.taken_names:
            return True
        return (self.edit_code is not None or self.block_existing) and name in self.codes_by_name

    def _show_details_of(self, code_):
        """ Show color and memo of the existing item with the current name, or those of the new item.
        What the user wrote stays in the memo, below the stored memo of an existing item.
        A color chosen for an existing item stays when the name becomes a new one. """

        item_id = code_[self.id_key] if code_ is not None else None
        if item_id == self.shown_id:
            return
        if self.shown_id is None or self.color != self.shown_color:
            self.new_code_color = self.color
        memo_edit = self.ui.textEdit_memo
        if memo_edit.document().isModified():
            stored_part = self.shown_memo + "\n" if self.shown_memo else ""
            self.written_memo = memo_edit.toPlainText().removeprefix(stored_part).strip()
        self.shown_id = item_id
        self.color, stored_memo = self.new_code_color, self.initial_memo
        if code_ is not None:
            self.color = (code_.get('color') or self.new_code_color).upper()
            stored_memo = code_.get('memo') or ""
        self.shown_color = self.color
        memo_edit.setPlainText(stored_memo)
        self.shown_memo = memo_edit.toPlainText()  # As the editor returns it, to compare with
        if self.written_memo:
            if self.written_memo.startswith(self.shown_memo.strip()):  # Written after the stored memo, already in it
                memo_edit.setPlainText(self.written_memo)
            else:
                memo_edit.setPlainText(self.shown_memo + "\n\n" + self.written_memo)
            memo_edit.document().setModified(True)
        self._paint_swatches()

    def _set_name_label(self, hint: str = "", warning: bool = False):
        label = _("Category name") if self.is_category else _("Code name")
        self.ui.label_name.setText(label + (f" ({hint})" if hint else ""))
        red = "#FF6B6B" if palette_is_dark() else "#C62828"
        self.ui.label_name.setStyleSheet(f"QLabel {{ color: {red}; }}" if warning else "")
        # A long notice needs more room with a large font or in other languages
        self.setMinimumWidth(max(self.minimumWidth(), self.ui.label_name.sizeHint().width() + 24))

    def _update_state(self, *_args):
        """ Refresh label, color, memo and OK button after the name or color changes. """

        name = self._current_name()
        existing = self._existing_code()
        name_in_use = self._name_in_use(name)
        if name_in_use:
            self._set_name_label(_("already used by another code or category"), warning=True)
        elif existing is not None and self.allow_existing:
            self._set_name_label(_("existing code, it will be applied"))
        elif existing is not None and self.is_category:
            self._set_name_label(_("existing category, its memo can be changed"))
        elif existing is not None:
            self._set_name_label(_("existing code, its color and memo can be changed"))
        else:
            self._set_name_label()
        self._show_details_of(existing)
        self.ok_button.setEnabled(name != "" and not name_in_use)
        self.color_action.setIcon(color_square_icon(self.color))
        self.color_action.setToolTip(self.color)

    # --- memos ---

    def _prepare_memos(self, segment_text: str):
        """ Folded memos with the formatting buttons of the other memo editors.
        The coded segment memo is only offered when a text selection will be coded. """

        self.segment_text = " ".join(segment_text.split())[:EXCERPT_CHARS]
        if not self.segment_text:
            for widget in (self.ui.label_segment_memo, self.ui.pushButton_show_segment_memo,
                           self.ui.label_segment_memo_excerpt):
                widget.hide()
        for label in (self.ui.label_memo_excerpt, self.ui.label_segment_memo_excerpt):
            label.setForegroundRole(QtGui.QPalette.ColorRole.PlaceholderText)  # Grey of the current theme
        setup_markdown_format_buttons(self.ui.textEdit_memo, self.ui)
        setup_markdown_format_buttons(self.ui.textEdit_segment_memo, SimpleNamespace(
            **{name: getattr(self.ui, name.replace("_", "_segment_", 1)) for name in MARKDOWN_FORMAT_BUTTONS}))
        self.memo_boxes = {
            self.ui.pushButton_show_memo: (self.ui.frame_memo, self.ui.textEdit_memo),
            self.ui.pushButton_show_segment_memo: (self.ui.frame_segment_memo, self.ui.textEdit_segment_memo)}
        self.extra_height = MEMO_EXTRA_HEIGHT
        for button, (frame, text_edit) in self.memo_boxes.items():
            frame.hide()
            button.setIcon(qta.icon('mdi6.plus', options=[{'scale_factor': 1.3}]))
            button.toggled.connect(self._unfold_or_fold_memo)
            MarkdownHighlighter(text_edit, None)
            text_edit.textChanged.connect(self._show_memo_excerpts)

    def _unfold_or_fold_memo(self, unfolded: bool):
        """ Show or hide the memo of the pressed button, and fit the window to it. Only one memo is open at a time.
        The extra height to write goes away when no memo is open, and returns with the next one. """

        pressed_button = self.sender()
        extra_height = self.height() - self.minimumSizeHint().height()
        any_open = any(not frame.isHidden() for frame, _text_edit in self.memo_boxes.values())
        self.extra_height = extra_height if any_open else max(extra_height, self.extra_height)
        for button, (frame, _text_edit) in self.memo_boxes.items():
            is_open = unfolded and button is pressed_button
            button.blockSignals(True)
            button.setChecked(is_open)
            button.blockSignals(False)
            button.setIcon(qta.icon('mdi6.minus' if is_open else 'mdi6.plus', options=[{'scale_factor': 1.3}]))
            frame.setVisible(is_open)
        self.layout().activate()
        screen = self.screen().availableGeometry()
        height = self.minimumSizeHint().height()
        if unfolded:
            title_bar_height = self.frameGeometry().height() - self.height()
            height += max(0, min(self.extra_height, screen.height() - title_bar_height - height))
        self.resize(self.width(), height)
        hidden_height = self.frameGeometry().bottom() - screen.bottom()
        if hidden_height > 0:  # Move up so the OK button stays on the screen
            self.move(self.x(), max(screen.top(), self.y() - hidden_height))
        self._show_memo_excerpts()
        if unfolded:
            self.memo_boxes[pressed_button][1].setFocus()

    def _show_memo_excerpts(self):
        """ First words of each folded memo beside its button, or the selected text for the coded segment memo. """

        for button, label, coded_text in (
                (self.ui.pushButton_show_memo, self.ui.label_memo_excerpt, ""),
                (self.ui.pushButton_show_segment_memo, self.ui.label_segment_memo_excerpt, self.segment_text)):
            memo = ""
            if not button.isChecked():
                memo = " ".join(self.memo_boxes[button][1].toPlainText()[:EXCERPT_CHARS].split())
            quote = '"' if coded_text and not memo else ""
            metrics = label.fontMetrics()
            width = label.width() - metrics.horizontalAdvance(quote * 2)
            excerpt = metrics.elidedText(memo or coded_text, QtCore.Qt.TextElideMode.ElideRight, width)
            label.setText(quote + excerpt + quote)
            label.setToolTip(wrapped_tooltip(memo or coded_text))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._show_memo_excerpts()

    # --- colors ---

    def _build_swatches(self):
        """ One button per quick color. """

        layout = self.ui.horizontalLayout_swatches
        for button in self.swatch_buttons:
            layout.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.swatch_buttons = []
        for color in self.quick_colors:
            button = QtWidgets.QPushButton(self)
            button.setFixedSize(28, 28)
            button.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
            button.setToolTip(color + "\n" + _("Right click to remove it from the quick list."))
            button.setAccessibleName(color)
            button.setProperty('color', color)
            # Bound methods: a lambda with self would keep the closed dialog alive
            button.clicked.connect(self._use_swatch_color)
            button.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(self._swatch_menu)
            layout.addWidget(button)
            self.swatch_buttons.append(button)
        previous = self.ui.label_name.buddy()
        for button in self.swatch_buttons + [self.ui.pushButton_random_color]:
            self.setTabOrder(previous, button)
            previous = button
        self._paint_swatches()

    def _paint_swatches(self):
        """ Swatch matching the current color gets a thick border. """

        for button, color in zip(self.swatch_buttons, self.quick_colors):
            border = "3px solid palette(highlight)" if color.upper() == self.color else "1px solid #808080"
            button.setStyleSheet(f"QPushButton {{background-color: {color}; border: {border}; border-radius: 3px;}}")

    def _use_color(self, color: str):
        self.color = color.upper()
        self._paint_swatches()
        self._update_state()

    def _use_swatch_color(self):
        self._use_color(self.sender().property('color'))

    def _use_random_color(self):
        self._use_color(colors[randint(0, len(colors) - 1)])

    def _set_quick_colors(self, quick_colors: list[str]):
        self.quick_colors = quick_colors
        save_quick_colors(self.app, quick_colors)
        self._build_swatches()
        self._update_state()

    def _choose_quick_colors(self):
        """ Tick several colors for the quick list. A newly added color becomes the current color. """

        ui = DialogQuickColors(self.app, self.quick_colors)
        if not ui.exec():
            return
        chosen = ui.get_colors()
        added = [c for c in chosen if c not in self.quick_colors]
        if added:
            self.color = added[0]
        self._set_quick_colors(chosen)

    def _swatch_menu(self, _position):
        color = self.sender().property('color')
        menu = QtWidgets.QMenu(self)
        action_remove = menu.addAction(_("Remove from the quick list"))
        action_remove.setEnabled(len(self.quick_colors) > 1)
        action_restore = menu.addAction(_("Restore default colors"))
        action = menu.exec(QtGui.QCursor.pos())
        if action == action_remove:
            self._set_quick_colors([c for c in self.quick_colors if c != color])
        elif action == action_restore:
            self._set_quick_colors(list(DEFAULT_QUICK_COLORS))

    # --- result ---

    def accept(self):
        name = self._current_name()
        if name == "" or self._name_in_use(name):
            return
        existing = self._existing_code()
        segment_memo = self.ui.textEdit_segment_memo.toPlainText() if self.segment_text else ""
        self.result_data = {'name': name, 'color': None if self.is_category else self.color,
                            'memo': text_without_broken_characters(self.ui.textEdit_memo.toPlainText()),
                            'existing_id': existing[self.id_key] if existing is not None else None,
                            'segment_memo': text_without_broken_characters(segment_memo)}
        self.result_data['changes'] = self._changed_values(existing or self.edit_code)
        super().accept()

    def _changed_values(self, shown: dict | None) -> dict:
        """ Name, color and memo that the user changed in an existing code or category. """

        if shown is None:
            return {}
        changes = {}
        if self.result_data['name'] != one_line_name(shown['name']):
            changes['name'] = self.result_data['name']
        if not self.is_category and self.color != (shown.get('color') or "").upper():
            changes['color'] = self.color
        if self.ui.textEdit_memo.document().isModified() and self.result_data['memo'] != (shown.get('memo') or ""):
            changes['memo'] = self.result_data['memo']
        return changes

    def get_result(self) -> dict | None:
        """ {'name', 'color', 'memo', 'existing_id', 'segment_memo', 'changes'} after OK, otherwise None.
        existing_id is the cid, or the catid for categories, of an existing item chosen in the list.
        changes has only what was changed in an existing or edited item, to leave its other values as stored. """

        return self.result_data


class DialogNewCategory(DialogNewCode):
    """ New category, or edit_category, with name suggestions and memo but no colors. """

    kind = "category"

    def __init__(self, app, categories: list, destination: str = "", edit_category: dict | None = None,
                 block_existing: bool = False, taken_names=None, parent=None):
        super().__init__(app, categories, "", destination, edit_code=edit_category, block_existing=block_existing,
                         taken_names=taken_names, parent=parent)
