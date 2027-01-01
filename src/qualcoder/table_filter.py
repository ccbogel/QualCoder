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

import weakref

from PyQt6 import QtCore, QtWidgets
import qtawesome as qta

from .helpers import setup_search_shortcuts


class FilterHeaderView(QtWidgets.QHeaderView):
    """
    Horizontal table header with filter funnel per column.
    Clicking the funnel emits filter_clicked with the column index.
    """

    filter_clicked = QtCore.pyqtSignal(int)
    ICON_SIZE = 15
    ICON_MARGIN = 4

    def __init__(self, parent=None):
        super().__init__(QtCore.Qt.Orientation.Horizontal, parent)
        self.filtered_sections = set()
        self._pressed_section = None
        self._icon_active = None  # Lazy: qtawesome needs a running QApplication
        self._icon_inactive = None
        self.setSectionsClickable(True)
        self.setHighlightSections(True)

    def set_filtered_sections(self, sections):
        """
        Columns with an active filter show a blue funnel.
        """

        self.filtered_sections = set(sections)
        self.viewport().update()

    def sectionSizeFromContents(self, logical_index):
        # Reserve room for the funnel so resizeColumnsToContents does not clip it
        size = super().sectionSizeFromContents(logical_index)
        return QtCore.QSize(size.width() + self.ICON_SIZE + self.ICON_MARGIN * 2, size.height())

    def _icon_rect(self, rect):
        return QtCore.QRect(rect.right() - self.ICON_SIZE - self.ICON_MARGIN,
                            rect.top() + (rect.height() - self.ICON_SIZE) // 2,
                            self.ICON_SIZE, self.ICON_SIZE)

    def paintSection(self, painter, rect, logical_index):
        painter.save()
        super().paintSection(painter, rect, logical_index)
        painter.restore()
        if rect.width() < self.ICON_SIZE * 2 + self.ICON_MARGIN * 2:
            return
        if self._icon_active is None:
            self._icon_active = qta.icon('mdi6.filter', color='#1e90ff')
            self._icon_inactive = qta.icon('mdi6.filter-outline', color='#909090')
        if logical_index in self.filtered_sections:
            self._icon_active.paint(painter, self._icon_rect(rect))
        else:
            self._icon_inactive.paint(painter, self._icon_rect(rect))

    def _section_rect(self, logical_index):
        return QtCore.QRect(self.sectionViewportPosition(logical_index), 0,
                            self.sectionSize(logical_index), self.height())

    def popup_position(self, logical_index, popup_width):
        """ Global top left corner for a popup under the funnel of a section, kept inside the screen. """

        left = self.sectionViewportPosition(logical_index)
        # The funnel is at the right end: a popup narrower than the section hangs from that end
        x = max(left, left + self.sectionSize(logical_index) - popup_width)
        position = self.viewport().mapToGlobal(QtCore.QPoint(x, self.height()))
        screen = self.screen().availableGeometry()
        position.setX(max(screen.left(), min(position.x(), screen.right() - popup_width)))
        return position

    def _icon_hit(self, pos):
        idx = self.logicalIndexAt(pos)
        if idx >= 0 and self._icon_rect(self._section_rect(idx)).contains(pos):
            return idx
        return None

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            idx = self._icon_hit(event.position().toPoint())
            if idx is not None:
                # Swallow so the click does not select the column
                self._pressed_section = idx
                return
        self._pressed_section = None
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self._pressed_section is not None:
            idx = self._icon_hit(event.position().toPoint())
            if idx == self._pressed_section:
                self._pressed_section = None
                self.filter_clicked.emit(idx)
                return
        self._pressed_section = None
        super().mouseReleaseEvent(event)


class HeaderFilterPopup(QtWidgets.QFrame):
    """
    Value picker for one table column: search box, select all
    and checkable values. Changes apply immediately via apply_callback(excluded_keys).
    """

    def __init__(self, parent, keys_labels, excluded, apply_callback):
        super().__init__(parent, QtCore.Qt.WindowType.Popup)
        self.apply_callback = apply_callback
        self._updating = False
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText(_("Search values"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.search_values)
        layout.addWidget(self.search)
        self.checkbox_select_all = QtWidgets.QCheckBox(_("(Select all)"))
        self.checkbox_select_all.clicked.connect(self.select_all_clicked)
        layout.addWidget(self.checkbox_select_all)
        self.list_widget = QtWidgets.QListWidget()
        for key, label in keys_labels:
            item = QtWidgets.QListWidgetItem(label)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, key)
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(QtCore.Qt.CheckState.Unchecked if key in excluded
                               else QtCore.Qt.CheckState.Checked)
            self.list_widget.addItem(item)
        self.list_widget.itemChanged.connect(self.item_changed)
        layout.addWidget(self.list_widget)
        self.update_select_all_state()
        self.resize(260, min(420, 92 + self.list_widget.count() * 24))

    def visible_items(self):
        return [self.list_widget.item(r) for r in range(self.list_widget.count())
                if not self.list_widget.item(r).isHidden()]

    def search_values(self, text):
        text = text.lower()
        for r in range(self.list_widget.count()):
            item = self.list_widget.item(r)
            item.setHidden(text != "" and text not in item.text().lower())
        self.update_select_all_state()

    def select_all_clicked(self, checked):
        # Applies to the values matching the popup search only
        state = QtCore.Qt.CheckState.Checked if checked else QtCore.Qt.CheckState.Unchecked
        self._updating = True
        for item in self.visible_items():
            item.setCheckState(state)
        self._updating = False
        self.apply_excluded()

    def item_changed(self, item):
        if self._updating:
            return
        self.apply_excluded()

    def update_select_all_state(self):
        items = self.visible_items()
        all_checked = bool(items) and all(
            item.checkState() == QtCore.Qt.CheckState.Checked for item in items)
        self.checkbox_select_all.blockSignals(True)
        self.checkbox_select_all.setChecked(all_checked)
        self.checkbox_select_all.blockSignals(False)

    def apply_excluded(self):
        self.update_select_all_state()
        excluded = {self.list_widget.item(r).data(QtCore.Qt.ItemDataRole.UserRole)
                    for r in range(self.list_widget.count())
                    if self.list_widget.item(r).checkState() != QtCore.Qt.CheckState.Checked}
        self.apply_callback(excluded)


class TableFilter(QtCore.QObject):
    """ Filter group of a table that is filtered by its cell texts: search box, case option, clear button and
    the header funnels of Manage files.

    Args:
        table: QTableWidget to filter.
        search_edit: QLineEdit with the search text.
        case_checkbox: QCheckBox, checked for a case sensitive search.
        clear_button: clears the search text and the column filters. Shown only while they are active.
        search_columns: columns the search text looks in.
        shortcut_parent: widget that owns Ctrl+F, the dialog or the panel of the table.
        empty_labels: column -> label of the empty value in the value picker, e.g. No memo.
        extra_hidden: method(row) -> True when another filter of the dialog hides the row.
        on_applied: method run after the rows are shown or hidden, e.g. to update a count label.
    """

    def __init__(self, table, search_edit, case_checkbox, clear_button, search_columns, shortcut_parent,
                 empty_labels=None, extra_hidden=None, on_applied=None):
        super().__init__(table)
        self.table = table
        self.search_edit = search_edit
        self.case_checkbox = case_checkbox
        self.clear_button = clear_button
        self.search_columns = tuple(search_columns)
        self.empty_labels = empty_labels or {}
        # Weak references: the filter must not keep its dialog alive
        self._extra_hidden = weakref.WeakMethod(extra_hidden) if extra_hidden is not None else None
        self._on_applied = weakref.WeakMethod(on_applied) if on_applied is not None else None
        self.column_filters = {}  # (header text, occurrence) -> set of excluded cell texts
        self.popup = None
        self.header = FilterHeaderView(table)
        table.setHorizontalHeader(self.header)
        self.header.setVisible(True)
        self.header.filter_clicked.connect(self._show_value_picker)
        search_edit.textChanged.connect(lambda: self.apply())
        case_checkbox.stateChanged.connect(lambda: self.apply())
        clear_button.clicked.connect(self.clear)
        setup_search_shortcuts(search_edit, parent_widget=shortcut_parent)
        self._update_clear_button()

    def _cell_text(self, row, col):
        item = self.table.item(row, col)
        return item.text() if item is not None else ""

    def _column_keys(self):
        """ Key per column: header text and its occurrence, as an attribute may be named as another column. """

        headers = []
        for col in range(self.table.columnCount()):
            item = self.table.horizontalHeaderItem(col)
            headers.append(item.text() if item is not None else "")
        return [(text_, headers[:col].count(text_)) for col, text_ in enumerate(headers)]

    def _filtered_columns(self):
        """ (column, excluded texts) of the column filters whose column is in the table. """

        keys = self._column_keys()
        return [(keys.index(key), excluded) for key, excluded in self.column_filters.items()
                if excluded and key in keys]

    def _row_passes(self, row, filtered_columns, skip_col=None):
        """ True when the search text, the column filters (except skip_col) and the other filters of the dialog
        keep the row. """

        needle = self.search_edit.text()
        if needle != "":
            case_sensitive = self.case_checkbox.isChecked()
            if not case_sensitive:
                needle = needle.lower()
            texts = [self._cell_text(row, col) for col in self.search_columns]
            if not any(needle in (text_ if case_sensitive else text_.lower()) for text_ in texts):
                return False
        for col, excluded in filtered_columns:
            if col != skip_col and self._cell_text(row, col) in excluded:
                return False
        extra_hidden = self._extra_hidden() if self._extra_hidden is not None else None
        return not (extra_hidden is not None and extra_hidden(row))

    def active(self):
        """ True when the search text or a column filter restricts the table. """

        return self.search_edit.text() != "" or any(self.column_filters.values())

    def apply(self):
        """ Show or hide every row. Call it after the table is filled or another filter of the dialog changes. """

        self._prune_column_filters()
        filtered_columns = self._filtered_columns()
        for row in range(self.table.rowCount()):
            self.table.setRowHidden(row, not self._row_passes(row, filtered_columns))
        self._deselect_hidden_rows()
        self.header.set_filtered_sections({col for col, _excluded in filtered_columns})
        self._update_clear_button()
        on_applied = self._on_applied() if self._on_applied is not None else None
        if on_applied is not None:
            on_applied()

    def _deselect_hidden_rows(self):
        """ Actions on the selection only act on visible rows. """

        selection_model = self.table.selectionModel()
        if selection_model is None:
            return
        rows = {row for selected in selection_model.selection()
                for row in range(selected.top(), selected.bottom() + 1)}
        deselect_row = QtCore.QItemSelectionModel.SelectionFlag.Deselect | QtCore.QItemSelectionModel.SelectionFlag.Rows
        for row in rows:
            if self.table.isRowHidden(row):
                selection_model.select(self.table.model().index(row, 0), deselect_row)

    def clear(self):
        """ Empty the search text and every column filter. The other filters of the dialog stay. """

        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self.column_filters = {}
        self.apply()

    def _update_clear_button(self):
        """ Blue clear filter button, shown only while a filter is active, as in Manage files. """

        active = self.active()
        self.clear_button.setVisible(active)
        self.clear_button.setStyleSheet("background-color: #1e90ff; color: white;" if active else "")

    def _prune_column_filters(self):
        """ Drop the filters of removed columns and of texts no longer in the table, so the funnels stay truthful. """

        keys = self._column_keys()
        pruned = {}
        for key, excluded in self.column_filters.items():
            if key not in keys:
                continue
            col = keys.index(key)
            keep = excluded & {self._cell_text(row, col) for row in range(self.table.rowCount())}
            if keep:
                pruned[key] = keep
        self.column_filters = pruned

    def _value_options(self, col):
        """ (key, label) options of one column: texts of the rows that pass every other filter. """

        filtered_columns = self._filtered_columns()
        values = {self._cell_text(row, col) for row in range(self.table.rowCount())
                  if self._row_passes(row, filtered_columns, skip_col=col)}
        texts = values - {""}
        try:  # Numbers in numeric order
            ordered = sorted(texts, key=float)
        except ValueError:
            ordered = sorted(texts, key=str.lower)
        options = []
        for value in ordered:
            label = value.replace("\n", "; ")
            options.append((value, label if len(label) <= 40 else label[:40] + "..."))
        if "" in values:
            options.append(("", self.empty_labels.get(col, _("(no value)"))))
        return options

    def _show_value_picker(self, col):
        """ Value picker under the funnel of the clicked column. """

        key = self._column_keys()[col]
        if self.popup is not None:  # One popup at a time, the previous one is freed
            try:
                self.popup.deleteLater()
            except RuntimeError:
                pass
        self.popup = HeaderFilterPopup(self.table, self._value_options(col), self.column_filters.get(key, set()),
                                       lambda excluded: self._set_column_filter(key, excluded))
        self.popup.move(self.header.popup_position(col, self.popup.width()))
        self.popup.show()

    def _set_column_filter(self, key, excluded):
        """ Store the excluded texts of one column and filter again. """

        if excluded:
            self.column_filters[key] = set(excluded)
        else:
            self.column_filters.pop(key, None)
        self.apply()
