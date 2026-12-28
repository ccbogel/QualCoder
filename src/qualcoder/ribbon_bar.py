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

import functools
import tempfile
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets

REFERENCE_POINT_SIZE = 12  # Font size the .ui is drawn for
CAPTION_PREFIX = "label_group_"  # objectName prefix of the group title labels
CAPTION_FONT_RATIO = 0.8
RIGHT_MARGIN = 6
ROW_HEIGHT = 24  # Height of one row of small widgets in the .ui
ATTACHED_GAP = 3  # A label at most this far from the widget on its right belongs to it
TITLE_ROLE = "status_title"  # Value of the dynamic property "role" of a status label shown as the title
TITLE_MAX_FONT_RATIO = 1.6
CHECK_BOX_RATIO = 1.15  # Size in pixels of a check box per point of the font
STATUS_GAP = 14
PANEL_PADDING = 6
FULL, COMPACT, COLLAPSED = "full", "compact", "collapsed"


def _blend(front, back, ratio):
    """Colour between two colours, as a style sheet value."""

    red, green, blue = (round(ratio * f + (1 - ratio) * b) for f, b in (
        (front.red(), back.red()), (front.green(), back.green()), (front.blue(), back.blue())))
    return f"rgb({red}, {green}, {blue})"


def _theme_colours():
    """Text, window and card colours of the theme in use. Cards take the lighter of base and window."""

    palette = QtWidgets.QApplication.palette()
    text = palette.color(QtGui.QPalette.ColorRole.WindowText)
    window = palette.color(QtGui.QPalette.ColorRole.Window)
    base = palette.color(QtGui.QPalette.ColorRole.Base)
    return text, window, base if base.lightness() >= window.lightness() else window


def card_colours():
    """Style sheet colours shared by the ribbon and the dialogs drawn with cards.

    Returns:
        dict of colour values: text, window, card, border, muted (secondary text), hover and pressed.
    """

    text, window, card = _theme_colours()
    return {"text": text.name(), "window": window.name(), "card": card.name(),
            "border": _blend(text, card, 0.25), "muted": _blend(text, card, 0.65),
            "hover": _blend(text, window, 0.1), "pressed": _blend(text, window, 0.2)}


def card_rules(point_size):
    """Style sheet rules of the cards and their titles, for the font size of the dialog."""

    colours = card_colours()
    text, window, card = _theme_colours()
    return (f"QFrame[card=\"true\"] {{background: {colours['card']}; border: 1px solid {colours['border']};"
            " border-radius: 6px;}"
            f"QLabel[role=\"card_title\"] {{font-size: {point_size + 1}pt; font-weight: 600;}}"
            ) + _field_rules("QFrame[card=\"true\"]", text, card, point_size)


def _button_rules(parent_selector, text, background):
    """Style of the flat buttons of a bar, for the colours of the theme."""

    button = f"{parent_selector} > QToolButton"
    return (
        f"{button} {{border: 1px solid transparent; border-radius: 4px; padding: 1px; background: transparent;}}"
        f"{button}:hover {{background: {_blend(text, background, 0.1)};}}"
        f"{button}:pressed, {button}:checked {{background: {_blend(text, background, 0.2)};}}"
        f"{button}:focus {{border-color: {_blend(text, background, 0.3)};}}"
    )


@functools.lru_cache(maxsize=None)
def _check_mark_folder():
    """Folder for the check mark images of this run, removed when QualCoder closes."""

    return tempfile.TemporaryDirectory(prefix="qualcoder_", ignore_cleanup_errors=True)


@functools.lru_cache(maxsize=None)
def _check_mark_file(colour):
    """Path of a check mark image in the given colour, with a sharper copy for high resolution screens."""

    folder = Path(_check_mark_folder().name)
    for scale, suffix in ((1, ""), (2, "@2x")):
        size = 16 * scale
        image = QtGui.QImage(size, size, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(image)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        pen = QtGui.QPen(QtGui.QColor(colour), 2 * scale, QtCore.Qt.PenStyle.SolidLine,
                         QtCore.Qt.PenCapStyle.RoundCap, QtCore.Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(3.5 * scale, 8.5 * scale),
                                              QtCore.QPointF(6.5 * scale, 11.5 * scale),
                                              QtCore.QPointF(12.5 * scale, 4.5 * scale)]))
        painter.end()
        image.save(str(folder / f"check_{colour.lstrip('#')}{suffix}.png"))
    return (folder / f"check_{colour.lstrip('#')}.png").as_posix()


def _field_rules(parent_selector, text, background, point_size):
    """Soft rounded border for the text fields and rounded check boxes under a selector, for the theme colours."""

    palette = QtWidgets.QApplication.palette()
    base = palette.color(QtGui.QPalette.ColorRole.Base).name()
    highlight = palette.color(QtGui.QPalette.ColorRole.Highlight).name()
    check_mark = _check_mark_file(palette.color(QtGui.QPalette.ColorRole.HighlightedText).name())
    disabled_mark = _check_mark_file(base)
    field = f"{parent_selector} QLineEdit"
    box = f"{parent_selector} QCheckBox::indicator"
    size = max(12, round(point_size * CHECK_BOX_RATIO))
    return (f"{field} {{border: 1px solid {_blend(text, background, 0.22)}; border-radius: 4px; padding: 1px 3px;"
            f" background: {base};}}"
            f"{field}:focus {{border-color: {_blend(text, background, 0.55)};}}"
            # The field inside an editable list keeps the look of the list
            f"{parent_selector} QComboBox QLineEdit {{border: none; padding: 0px; background: transparent;}}"
            f"{box} {{width: {size}px; height: {size}px; border: 1px solid {_blend(text, background, 0.4)};"
            f" border-radius: 4px; background: {base};}}"
            f"{box}:hover {{border-color: {_blend(text, background, 0.7)};}}"
            # Double quotes, as the path can have an apostrophe
            f'{box}:checked {{background: {highlight}; border-color: {highlight}; image: url("{check_mark}");}}'
            f"{box}:disabled {{background: {_blend(text, background, 0.06)};"
            f" border-color: {_blend(text, background, 0.2)};}}"
            f"{box}:checked:disabled {{background: {_blend(text, background, 0.3)}; border-color: transparent;"
            f' image: url("{disabled_mark}");}}')


def _frame_and_button_rules(frame_selector, text, background, point_size):
    """Style of the bar or of a drop-down panel, its flat buttons and its fields, for the colours of the theme."""

    return (
        f"{frame_selector} {{background: {background.name()}; border: 1px solid {_blend(text, background, 0.25)};"
        " border-radius: 6px;}"
    ) + _button_rules(frame_selector, text, background) + _field_rules(frame_selector, text, background, point_size)


def _kind_of(widget):
    """Classify a widget of the bar by how it is sized."""

    if isinstance(widget, QtWidgets.QToolButton):
        under_icon = widget.toolButtonStyle() == QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        return "large" if under_icon else "small"
    if isinstance(widget, (QtWidgets.QCheckBox, QtWidgets.QRadioButton)):
        return "check"
    if isinstance(widget, QtWidgets.QLabel):
        return "caption" if widget.objectName().startswith(CAPTION_PREFIX) else "text"
    if isinstance(widget, QtWidgets.QFrame) and widget.frameShape() == QtWidgets.QFrame.Shape.VLine:
        return "separator"
    return "field"


def _share_rows(item, other):
    """True when two items of the .ui overlap vertically."""

    return other.rect.top() <= item.rect.bottom() and item.rect.top() <= other.rect.bottom()


def _two_line_text(text):
    """Break a label into two balanced lines, unless it already has a line break."""

    if "\n" in text or " " not in text:
        return text
    words = text.split(" ")
    splits = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
    first, second = min(splits, key=lambda pair: max(len(pair[0]), len(pair[1])))
    return f"{first}\n{second}"


class _Item:
    """Designer geometry and current state of one widget of the bar."""

    def __init__(self, widget):
        self.widget = widget
        self.rect = QtCore.QRect(widget.geometry())
        self.kind = _kind_of(widget)
        is_button = self.kind in ("large", "small")
        self.label = widget.text() if is_button else ""
        self.icon_size = QtCore.QSize(widget.iconSize()) if is_button else None
        self.module_hidden = False
        self.hidden_by_ribbon = False
        self.named_by_ribbon = False

    def set_visible(self, visible):
        """Show or hide a widget the ribbon decides about."""

        self.hidden_by_ribbon = not visible
        self.widget.setVisible(visible)


class _Group:
    """Widgets between two separators, with their title label."""

    def __init__(self):
        self.items = []
        self.caption = None
        self.state = FULL
        self.button = None
        self.panel = None

    def visible_items(self):
        return [item for item in self.items if not item.module_hidden]

    def designer_left(self):
        return min(item.rect.x() for item in self.items)

    def designer_right(self):
        return max(item.rect.x() + item.rect.width() for item in self.items)

    def is_status(self):
        """Labels without a title, shown in the space left after the last group."""

        return self.caption is None and all(item.kind in ("text", "icon") for item in self.items)

    def can_compact(self):
        return any(item.kind == "small" and item.label for item in self.visible_items())

    def can_collapse(self):
        return self.caption is not None and len(self.visible_items()) > 1

    def shows_state(self):
        """A text field or a toggle button, better kept in sight."""

        return any(isinstance(item.widget, QtWidgets.QLineEdit)
                   or (item.kind in ("large", "small") and item.widget.isCheckable()) for item in self.visible_items())


class _GroupButton(QtWidgets.QToolButton):
    """Button that stands for a collapsed group, with a drop-down arrow."""

    def paintEvent(self, event):
        super().paintEvent(event)
        side = max(10, round(self.fontMetrics().height() * 0.6))
        option = QtWidgets.QStyleOption()
        option.initFrom(self)
        option.rect = QtCore.QRect((self.width() - side) // 2, self.height() - side - 4, side, side)
        painter = QtGui.QPainter(self)
        self.style().drawPrimitive(QtWidgets.QStyle.PrimitiveElement.PE_IndicatorArrowDown, option, painter, self)
        painter.end()


class _GroupPanel(QtWidgets.QFrame):
    """Drop-down that holds the widgets of a collapsed group."""

    def __init__(self, bar):
        super().__init__(bar, QtCore.Qt.WindowType.Popup)
        self.setObjectName("ribbon_group_panel")

    def open_below(self, button):
        """Show the panel under the button of its group."""

        position = button.mapToGlobal(QtCore.QPoint(0, button.height() + 2))
        screen = button.screen().availableGeometry() if button.screen() else None
        if screen is not None:
            position.setX(max(screen.left(), min(position.x(), screen.right() - self.width())))
        self.move(position)
        self.show()
        self.setFocus()

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        """Close the panel before a button of the panel runs its action."""

        event_type = event.type()
        left_mouse = event_type in (QtCore.QEvent.Type.MouseButtonPress, QtCore.QEvent.Type.MouseButtonRelease,
                                    QtCore.QEvent.Type.MouseButtonDblClick) \
            and event.button() == QtCore.Qt.MouseButton.LeftButton
        activation_key = event_type in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease) \
            and event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter, QtCore.Qt.Key.Key_Space)
        if not (left_mouse or activation_key):
            return False
        run = event_type == QtCore.QEvent.Type.KeyPress or (
            event_type == QtCore.QEvent.Type.MouseButtonRelease and watched.rect().contains(event.position().toPoint()))
        if run and watched.isEnabled():
            self.hide()
            QtCore.QTimer.singleShot(0, watched.click)
        return True


class RibbonBar(QtCore.QObject):
    """Ribbon on a group box whose widgets have fixed positions in the .ui.

    The .ui holds the whole ribbon, drawn for a 12pt font:
    - QToolButton with text under the icon: large button, as tall as three rows.
    - QToolButton with text beside the icon, check boxes, radio buttons, fields and labels: small items, stacked
      in rows.
    - QPushButton: placed like a field, its text is left to the module.
    - Vertical Line: separates two groups.
    - QLabel named label_group_*: title of the group above it.
    - QLabel without title after the last separator: status text, shown in the space left over.
      With the dynamic property role = "status_title" it is the title of the dialog, in a larger font
      that fills the height drawn for it.
    This class moves and sizes those widgets for the font in use. When the ribbon does not fit, groups lose the
    text of their small buttons from right to left, then collapse into one button that opens the group below it.
    Groups with a text field or a toggle button are the last ones to collapse.

    Args:
        bar: QGroupBox without layout that holds the ribbon.
        icon_bars: other containers of the dialog whose icon buttons get the flat look of the ribbon.
    """

    def __init__(self, bar, icon_bars=()):
        super().__init__(bar)
        self.bar = bar
        self.icon_bars = tuple(icon_bars)
        self.bar_height = bar.maximumHeight() if bar.maximumHeight() < 10000 else bar.height()
        self.groups = []
        self.separators = []
        self._scale = 1.0
        self._caption_font = QtGui.QFont()
        self._caption_style = ""
        self._title_styles = {}
        self._bar_style = ""
        self._panel_style = ""
        self._busy = False
        self._last_width = -1
        self._refit_timer = QtCore.QTimer(self)
        self._refit_timer.setSingleShot(True)
        self._refit_timer.timeout.connect(self.fit)
        self._collect_groups()
        bar.installEventFilter(self)
        for icon_bar in self.icon_bars:
            icon_bar.installEventFilter(self)
        if bar.isVisible():
            self.fit()

    # --- structure read from the .ui ---

    def _collect_groups(self):
        """Split the direct children of the bar into groups, by the vertical lines between them."""

        children = self.bar.findChildren(QtWidgets.QWidget, options=QtCore.Qt.FindChildOption.FindDirectChildrenOnly)
        items = [_Item(child) for child in children if child.geometry().top() < self.bar_height]
        items.sort(key=lambda item: (item.rect.x(), item.rect.y()))
        self.separators = [item for item in items if item.kind == "separator"]
        self.groups = [_Group() for _ in range(len(self.separators) + 1)]
        for item in items:
            if item.kind == "separator":
                continue
            group = self.groups[sum(1 for separator in self.separators if separator.rect.x() < item.rect.x())]
            if item.kind == "caption":
                group.caption = item
            else:
                group.items.append(item)
            item.widget.installEventFilter(self)
        self.groups = [group for group in self.groups if group.items]
        row_items = [item for group in self.groups if not group.is_status() for item in group.items]
        self._rows_top = min((item.rect.y() for item in row_items), default=0)
        self._rows_bottom = max((item.rect.y() + item.rect.height() for item in row_items), default=self.bar_height)
        self._left_margin = self.groups[0].designer_left() if self.groups else 0

    def _separator_before(self, group):
        """Vertical line that sits just before a group in the .ui."""

        before = [separator for separator in self.separators if separator.rect.x() < group.designer_left()]
        return before[-1] if before else None

    # --- measuring ---

    def _measure(self):
        """Scale factors for the font in use, and styles for the colours of the theme."""

        font = self.bar.font()
        reference_font = QtGui.QFont(font)
        reference_font.setPointSize(REFERENCE_POINT_SIZE)
        reference_height = max(1, QtGui.QFontMetrics(reference_font).height())
        self._scale = max(1.0, self.bar.fontMetrics().height() / reference_height)
        caption_points = max(7, round(font.pointSizeF() * CAPTION_FONT_RATIO)) if font.pointSizeF() > 0 else 9
        self._caption_font = QtGui.QFont(font)
        self._caption_font.setPointSize(caption_points)
        text, window, background = _theme_colours()
        point_size = font.pointSizeF() if font.pointSizeF() > 0 else REFERENCE_POINT_SIZE
        bar_style = _frame_and_button_rules(f"QGroupBox#{self.bar.objectName()}", text, background, point_size)
        if bar_style != self._bar_style:
            self._bar_style = bar_style
            self.bar.setStyleSheet(bar_style)
        self._panel_style = _frame_and_button_rules("QFrame#ribbon_group_panel", text, background, point_size)
        for icon_bar in self.icon_bars:
            icon_bar_style = _button_rules(f"#{icon_bar.objectName()}", text, window)
            if icon_bar.styleSheet() != icon_bar_style:
                icon_bar.setStyleSheet(icon_bar_style)
        caption_style = f"font-size: {caption_points}pt; color: {_blend(text, background, 0.65)};"
        self._style_titles(font)
        if caption_style != self._caption_style:
            self._caption_style = caption_style
            for group in self.groups:
                if group.caption is not None:
                    group.caption.widget.setStyleSheet(caption_style)

    def _style_titles(self, font):
        """Largest font, up to TITLE_MAX_FONT_RATIO times the bar font, whose line fits the height of each title."""

        base_points = font.pointSizeF() if font.pointSizeF() > 0 else REFERENCE_POINT_SIZE
        for group in self.groups:
            for item in group.items:
                if item.kind != "text" or item.widget.property("role") != TITLE_ROLE:
                    continue
                height = self._scaled(item.rect.height())
                title_font = QtGui.QFont(font)
                title_font.setWeight(QtGui.QFont.Weight.DemiBold)
                points = base_points * TITLE_MAX_FONT_RATIO
                while points > base_points:
                    title_font.setPointSizeF(points)
                    if QtGui.QFontMetrics(title_font).height() <= height:
                        break
                    points -= 0.5
                style = f"font-size: {max(points, base_points):.1f}pt; font-weight: 600;"
                if self._title_styles.get(item) != style:
                    self._title_styles[item] = style
                    item.widget.setStyleSheet(style)
                    item.widget.ensurePolished()

    def _scaled(self, value):
        return round(value * self._scale)

    def _natural_width(self, item, compact):
        """Width an item needs with the font in use."""

        metrics = self.bar.fontMetrics()
        if item.kind == "large":
            text_width = max(metrics.horizontalAdvance(line) for line in _two_line_text(item.label).split("\n"))
            return max(text_width + 14, self._scaled(item.icon_size.width()) + 20)
        if item.kind == "small":
            side = self._scaled(item.rect.height())
            if item.label and not compact:
                return side + metrics.horizontalAdvance(" " + item.label) + 8
            return side
        if item.kind == "check" and item.widget.text():
            return metrics.horizontalAdvance(item.widget.text()) + self._scaled(26)
        if item.kind in ("text", "field"):
            width = round(item.rect.width() * (1 + (self._scale - 1) / 2))
            if item.kind == "text" and not item.widget.wordWrap():
                # A label in one line is never narrower than its text, in its own font
                label_metrics = item.widget.fontMetrics()
                width = max(width, max(label_metrics.horizontalAdvance(line)
                                       for line in item.widget.text().split("\n")) + 2)
            return width
        return item.rect.width()

    def _caption_width(self, group):
        if group.caption is None:
            return 0
        return QtGui.QFontMetrics(self._caption_font).horizontalAdvance(group.caption.widget.text()) + 8

    def _group_button_width(self, group):
        lines = _two_line_text(group.caption.widget.text()).split("\n")
        text_width = max(self.bar.fontMetrics().horizontalAdvance(line) for line in lines)
        return max(text_width + 16, self._scaled(56))

    def _solve_items(self, items, compact):
        """Place items from left to right, keeping the rows and columns drawn in the .ui.

        Returns the rectangles relative to the left of the group, and the width used.
        """

        if not items:
            return {}, 0
        widths = {item: self._natural_width(item, compact) for item in items}
        columns = {}
        for item in items:
            columns.setdefault(item.rect.x(), []).append(item)
        column_right = {x: max(item.rect.x() + item.rect.width() for item in column) for x, column in columns.items()}
        lefts = {}
        for designer_x in sorted(columns):
            column = columns[designer_x]
            left = 0
            for other_x in sorted(columns):
                if other_x >= designer_x:
                    break
                neighbours = [other for other in columns[other_x] if any(_share_rows(item, other) for item in column)]
                if not neighbours:
                    continue
                if column_right[other_x] <= designer_x:
                    # A whole column on the left: stay after its widest item
                    widest = max(widths[other] for other in columns[other_x])
                    left = max(left, lefts[neighbours[0]] + widest + designer_x - column_right[other_x])
                    continue
                for other in neighbours:
                    other_right = other.rect.x() + other.rect.width()
                    if other_right <= designer_x:
                        left = max(left, lefts[other] + widths[other] + designer_x - other_right)
            for item in column:
                lefts[item] = left
        tops = self._packed_tops(items)
        rects = {}
        for item in items:
            height = min(self._scaled(item.rect.height()), item.widget.maximumHeight())
            top = self._scaled(tops[item])
            if item.kind == "icon":
                height = item.rect.height()
            top += (self._scaled(item.rect.height()) - height) // 2
            rects[item] = QtCore.QRect(lefts[item], top, widths[item], height)
        return rects, max(lefts[item] + widths[item] for item in items)

    def _packed_tops(self, items):
        """Designer top of each item, moved up into the rows that hidden widgets of its column leave empty.

        A label and the widget right next to it move together, or both keep their row.
        """

        tops = {item: item.rect.y() for item in items}
        group = next((group for group in self.groups if items[0] in group.items), None)
        if group is None:
            return tops
        columns = {}
        for item in group.items:
            columns.setdefault(item.rect.x(), []).append(item)
        for column in columns.values():
            if any(item.rect.height() > ROW_HEIGHT for item in column):
                continue
            slots = sorted(item.rect.y() for item in column)
            shown = sorted((item for item in column if item in tops), key=lambda item: item.rect.y())
            for slot, item in zip(slots, shown):
                tops[item] = slot
        changed = True
        while changed:
            changed = False
            for item in items:
                for other in items:
                    attached = (other.rect.y() == item.rect.y()
                                and 0 <= other.rect.x() - (item.rect.x() + item.rect.width()) <= ATTACHED_GAP)
                    if attached and tops[item] - item.rect.y() != tops[other] - other.rect.y():
                        for column_item in columns[item.rect.x()] + columns[other.rect.x()]:
                            if column_item in tops:
                                tops[column_item] = column_item.rect.y()
                        changed = True
        return tops

    def _group_width(self, group):
        if group.state == COLLAPSED:
            return self._group_button_width(group)
        content_width = self._solve_items(group.visible_items(), group.state == COMPACT)[1]
        return max(content_width, self._caption_width(group))

    def _gaps_around(self, separator, group):
        """Designer gaps before and after the separator that precedes a group."""

        before_groups = [other for other in self.groups if other.designer_right() <= separator.rect.x()]
        gap_before = separator.rect.x() - before_groups[-1].designer_right() if before_groups else 4
        gap_after = group.designer_left() - (separator.rect.x() + separator.rect.width())
        return max(2, gap_before), max(2, gap_after)

    def _needed_width(self, active):
        width = self._left_margin
        for index, group in enumerate(active):
            separator = self._separator_before(group)
            if index and separator is not None:
                width += sum(self._gaps_around(separator, group)) + separator.rect.width()
            width += self._group_width(group)
        return width

    def _shrink_steps(self, active):
        """Order in which groups give up space."""

        from_right = list(reversed(active))
        steps = [(group, COMPACT) for group in from_right if group.can_compact()]
        can_collapse = [group for group in from_right if group.can_collapse()]
        steps += [(group, COLLAPSED) for group in can_collapse if not group.shows_state()]
        return steps + [(group, COLLAPSED) for group in can_collapse if group.shows_state()]

    # --- placing ---

    def fit(self):
        """Place the ribbon for the current width and font."""

        if self._busy:
            return
        self._busy = True
        bar_width = self.bar.width()
        try:
            self.bar.ensurePolished()
            self._measure()
            self.bar.setFixedHeight(self._scaled(self.bar_height))
            for group in self.groups:
                group.state = FULL
                for item in group.items:
                    item.module_hidden = item.widget.isHidden() and not item.hidden_by_ribbon
                    if item.kind in ("text", "icon"):
                        item.kind = "text" if item.widget.pixmap().isNull() else "icon"
            active = [group for group in self.groups if not group.is_status() and group.visible_items()]
            available = bar_width - RIGHT_MARGIN
            taken = []
            for group, state in self._shrink_steps(active):
                if self._needed_width(active) <= available:
                    break
                width_before = self._group_width(group)
                previous_state = group.state
                group.state = state
                if self._group_width(group) >= width_before:
                    group.state = previous_state
                else:
                    taken.append((group, previous_state, state))
            self._give_back_space(active, available, taken[:-1])
            self._place_groups(active, available)
            self._last_width = bar_width
        finally:
            self._busy = False
        if self.bar.width() != bar_width:
            self._refit_timer.start(0)

    def _give_back_space(self, active, available, steps):
        """Undo the earlier steps that a later, larger saving made unnecessary."""

        for group, previous_state, state in steps:
            if group.state != state:
                continue
            group.state = previous_state
            if self._needed_width(active) > available:
                group.state = state

    def _place_groups(self, active, available):
        x = self._left_margin
        used_separators = []
        for index, group in enumerate(active):
            separator = self._separator_before(group)
            if index and separator is not None:
                gap_before, gap_after = self._gaps_around(separator, group)
                x += gap_before
                separator.widget.setGeometry(x, self._scaled(separator.rect.y()), separator.rect.width(),
                                             self._scaled(separator.rect.height()))
                separator.set_visible(True)
                used_separators.append(separator)
                x += separator.rect.width() + gap_after
            width = self._group_width(group)
            if group.state == COLLAPSED:
                self._place_collapsed_group(group, x, width)
            else:
                self._place_open_group(group, x, width)
            x += width
        for separator in self.separators:
            if separator not in used_separators:
                separator.set_visible(False)
        for group in self.groups:
            if group in active:
                continue
            if group.caption is not None:
                group.caption.set_visible(False)
            if group.button is not None:
                group.button.hide()
            if group.is_status():
                self._place_status_labels(group, x, available)

    def _place_open_group(self, group, x, width):
        rects, content_width = self._solve_items(group.visible_items(), group.state == COMPACT)
        offset = x + (width - content_width) // 2
        for item in group.items:
            if item.widget.parent() is not self.bar:
                item.widget.removeEventFilter(group.panel)
                item.widget.setParent(self.bar)
                item.widget.setVisible(not item.module_hidden)
            if item in rects:
                self._place_item(item, rects[item].translated(offset, 0), group.state == COMPACT)
        if group.button is not None:
            group.button.hide()
        if group.caption is not None:
            caption = group.caption
            caption.widget.setGeometry(x, self._scaled(caption.rect.y()), width, self._scaled(caption.rect.height()))
            caption.set_visible(True)

    def _place_collapsed_group(self, group, x, width):
        if group.panel is None:
            group.panel = _GroupPanel(self.bar)
            group.button = _GroupButton(self.bar)
            group.button.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            group.button.clicked.connect(lambda: group.panel.open_below(group.button))
        group.panel.setFont(self.bar.font())
        if group.panel.styleSheet() != self._panel_style:
            group.panel.setStyleSheet(self._panel_style)
        rects, content_width = self._solve_items(group.visible_items(), False)
        for item in group.items:
            if item.widget.parent() is not group.panel:
                item.widget.setParent(group.panel)
                if item.kind in ("large", "small"):
                    item.widget.installEventFilter(group.panel)
                item.widget.setVisible(not item.module_hidden)
            if item in rects:
                top_offset = PANEL_PADDING - self._scaled(self._rows_top)
                self._place_item(item, rects[item].translated(PANEL_PADDING, top_offset), False)
        panel_height = self._scaled(self._rows_bottom - self._rows_top) + 2 * PANEL_PADDING
        group.panel.setFixedSize(content_width + 2 * PANEL_PADDING, panel_height)
        buttons = [item for item in group.items if item.kind in ("large", "small") and not item.widget.icon().isNull()]
        button = group.button
        text = _two_line_text(group.caption.widget.text())
        # A title in two lines leaves no room for the icon above the arrow
        show_icon = bool(buttons) and "\n" not in text
        button.setIcon(buttons[0].widget.icon() if show_icon else QtGui.QIcon())
        button.setIconSize(QtCore.QSize(self._scaled(24), self._scaled(24)))
        button.setText(text)
        button.setGeometry(x, self._scaled(self._rows_top), width, self._scaled(self._rows_bottom - self._rows_top))
        button.setStyleSheet(f"padding-bottom: {max(10, self.bar.fontMetrics().height() // 2 + 4)}px;")
        button.show()
        group.caption.set_visible(False)

    def _place_item(self, item, rect, compact):
        widget = item.widget
        if item.kind in ("large", "small"):
            if item.kind == "large":
                text = _two_line_text(item.label)
            else:
                text = "" if compact else " " + item.label
            if widget.text() != text:
                widget.setText(text)
            if item.label and not text:
                if not widget.toolTip():
                    widget.setToolTip(item.label)
                if not widget.accessibleName():
                    widget.setAccessibleName(item.label)
                    item.named_by_ribbon = True
            elif item.named_by_ribbon:
                widget.setAccessibleName("")
                item.named_by_ribbon = False
            widget.setIconSize(QtCore.QSize(self._scaled(item.icon_size.width()),
                                            self._scaled(item.icon_size.height())))
        widget.setGeometry(rect)

    def _place_status_labels(self, group, x, available):
        """Status texts take the width left after the last group, or hide."""

        separator = self._separator_before(group)
        gap_before, gap_after = self._gaps_around(separator, group) if separator is not None else (STATUS_GAP, 0)
        separator_width = separator.rect.width() if separator is not None else 0
        rects = self._solve_items(group.visible_items(), False)[0]
        texts_start = x + gap_before + separator_width + gap_after
        places = {}
        for item, rect in rects.items():
            left = texts_start + rect.x()
            places[item] = QtCore.QRect(left, rect.y(), min(rect.width(), available - left), rect.height())
        fits = {item: place.width() >= min(rects[item].width(), 90) and self._wrapped_text_fits(item, place)
                and self._title_fits(item, place) for item, place in places.items()}
        any_text_fits = any(fits[item] for item in rects if item.kind == "text")
        for item, place in places.items():
            item.set_visible(fits[item] and (item.kind == "text" or any_text_fits))
            if not item.hidden_by_ribbon:
                item.widget.setGeometry(place)
        if separator is not None and any(not item.hidden_by_ribbon for item in rects):
            separator.widget.setGeometry(x + gap_before, self._scaled(separator.rect.y()), separator_width,
                                         self._scaled(separator.rect.height()))
            separator.set_visible(True)

    @staticmethod
    def _wrapped_text_fits(item, place):
        """A status text that wraps also needs room for all of its lines."""

        label = item.widget
        if item.kind != "text" or not label.wordWrap():
            return True
        return label.heightForWidth(place.width()) <= place.height()

    @staticmethod
    def _title_fits(item, place):
        """A status title is shown whole or not at all."""

        label = item.widget
        if item.kind != "text" or label.property("role") != TITLE_ROLE:
            return True
        return max(label.fontMetrics().horizontalAdvance(line) for line in label.text().split("\n")) <= place.width()

    @staticmethod
    def _press_focused_button(container, event):
        """Enter presses the tool button with the focus, as it does with a push button.

        A QToolButton leaves the key to its container, where this picks it up. True when the key was used.
        """

        button = container.focusWidget()
        plain = event.modifiers() in (QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.KeyboardModifier.KeypadModifier)
        if not isinstance(button, QtWidgets.QToolButton) or button.parent() is not container or not plain \
                or event.key() not in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            return False
        if not event.isAutoRepeat():
            button.click()
        return True

    def _release_pressed_buttons(self):
        """Let go of a button that opened a dialog from its pressed signal.

        The dialog takes the mouse release. A QPushButton is let go when it loses the focus, a QToolButton does not
        take the focus on a click and would stay drawn as pressed.
        """

        for container in (self.bar,) + self.icon_bars:
            for button in container.findChildren(QtWidgets.QAbstractButton):
                if button.isDown():
                    button.setDown(False)

    def eventFilter(self, watched, event):
        """Refit when the bar is resized or restyled, or when a module shows or hides one of its widgets."""

        event_type = event.type()
        if event_type == QtCore.QEvent.Type.KeyPress:
            return self._press_focused_button(watched, event)
        if watched in self.icon_bars:
            return False
        if watched is self.bar:
            if event_type == QtCore.QEvent.Type.Resize and self.bar.width() != self._last_width:
                self.fit()
            elif event_type in (QtCore.QEvent.Type.Show, QtCore.QEvent.Type.FontChange,
                                QtCore.QEvent.Type.StyleChange, QtCore.QEvent.Type.PaletteChange):
                self._refit_timer.start(0)
            elif event_type == QtCore.QEvent.Type.WindowDeactivate:
                self._release_pressed_buttons()
        elif not self._busy and event_type in (QtCore.QEvent.Type.ShowToParent, QtCore.QEvent.Type.HideToParent):
            self._refit_timer.start(0)
        return False
