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
https://qualcoder-org.github.io
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""


import logging
from PyQt6 import QtCore, QtGui, QtWidgets
import qtawesome as qta
from .color_selector import TextColor
from .helpers import annotations_tooltip_html, coding_is_shown, draw_margin_label, margin_label_width, \
    segment_symbols, single_line_text, symbols_that_fit
from .select_linked_coded import SegmentLinkDrag


logger = logging.getLogger(__name__)


DEFAULT_CODING_MARGIN_WIDTH = 100
MINIMUM_CODING_MARGIN_WIDTH = 30
MINIMUM_CODING_MARGIN_LABEL_WIDTH = 60
BAR_WIDTH = 3
LANE_STEP = 10
LABEL_STEP = 12  # Minimum vertical distance between two code names
LOOK_BACK_BLOCKS = 200
ANNOTATION_ICON = 'mdi6.pencil-outline'
ANNOTATION_ICON_SIZE = 14
STRIPES_GAP = ANNOTATION_ICON_SIZE + 1  # Space between the text and the first stripe, room for the annotation icon


def annotation_pixmap(color, device_pixel_ratio):
    """ Annotation icon of the coding margins. """

    size = QtCore.QSize(ANNOTATION_ICON_SIZE, ANNOTATION_ICON_SIZE)
    return qta.icon(ANNOTATION_ICON, color=color).pixmap(size, device_pixel_ratio)


class CodingMargin(QtWidgets.QWidget):
    """ Draws side bars adjacent to the text and code names.
    Uses a track-packing algorithm so that overlapping codes occupy distinct
    vertical lanes. Embedded in a container widget (widget_code_margin_left /
    widget_code_margin_right). Scroll synchronization
    with the editor is handled via signal-slot from the editor's vertical
    scrollbar.

    The 'side' parameter controls visual layout:
    - 'left':  lanes stack right-to-left (lane 0 nearest text), names at far left.
    - 'right': lanes stack left-to-right (lane 0 nearest text), names at far right.
    """

    def __init__(self, editor, dialog_code_text, side='left'):
        super().__init__()
        self.editor = editor
        self.dialog = dialog_code_text
        self.side = side  # 'left' or 'right'
        self._hovered_tooltip_code_key = None
        self._pressed_annotations = []
        self._annotation_pixmap_key = None
        self._annotation_pixmap_cached = None
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._emit_context_menu_to_dialog)
        self.setMouseTracking(True)
        self.setMinimumWidth(MINIMUM_CODING_MARGIN_WIDTH)
        # Drag one segment onto another to link them
        self.link_drag = SegmentLinkDrag(self, dialog_code_text.app, editor.verticalScrollBar(),
                                         self._code_at_position, self._stripe_top)

    def _emit_context_menu_to_dialog(self, position):
        if hasattr(self.dialog, 'coding_margin_context_menu'):
            self.dialog.coding_margin_context_menu(position, self)

    def _text_file(self):
        """ File of the text in the editor, as a dictionary with id and start. """

        return self.dialog.file_

    def _stripe_top(self, code):
        """ y of the top of the stripe of a coded segment, or None when none of it is in view. """

        stripes = self._margin_geometry(QtGui.QFontMetrics(self._label_font()))[0]
        tops = [rect.top() for rect, stripe_code in stripes if stripe_code.get('ctid') == code.get('ctid')]
        return min(tops) if tops else None

    def _set_tooltip_style_for_code(self, code):
        """Match the tooltip widget colors to the hovered code."""

        tooltip_color = code.get('color', '#cccccc')
        tooltip_text_color = TextColor(tooltip_color).recommendation
        self.setStyleSheet(
            "QToolTip {"
            f" background-color: {tooltip_color};"
            f" color: {tooltip_text_color};"
            f" border: 1px solid {tooltip_color};"
            "}"
        )

    def _clear_tooltip_style(self):
        """Restore the default tooltip styling when no code tooltip is active."""

        self.setStyleSheet("")

    @staticmethod
    def _tooltip_code_key(code):
        """Return a stable identifier for one hovered coded segment."""

        if code is None:
            return None
        ctid = code.get('ctid')
        if ctid is not None:
            return ('ctid', ctid)
        return ('range', code.get('fid'), code.get('pos0'), code.get('pos1'), code.get('cid'))

    def _compute_lane_layout(self):
        """ Track-packing algorithm. Returns (ctid_columns, sorted_codes,
        current_fid), or (None, [], None) if the layout cannot be computed. """

        file_ = self._text_file()
        if not file_ or not self.dialog.code_text:
            return None, [], None
        if getattr(self.dialog, 'ai_search_message_shown', False):
            # the editor holds a search message, not the file text
            return None, [], None

        current_fid = file_['id']

        sorted_codes = sorted(
            [c for c in self.dialog.code_text
             if c.get('fid') == current_fid and coding_is_shown(self.dialog, c)],
            key=lambda x: x.get('pos0', 0)
        )

        ctid_columns = {}
        tracks = []
        for code in sorted_codes:
            ctid = code.get('ctid')
            if ctid is None:
                continue
            placed = False
            for i, track_end in enumerate(tracks):
                if track_end <= code['pos0']:
                    tracks[i] = code['pos1']
                    ctid_columns[ctid] = i
                    placed = True
                    break
            if not placed:
                tracks.append(code['pos1'])
                ctid_columns[ctid] = len(tracks) - 1

        return ctid_columns, sorted_codes, current_fid

    @staticmethod
    def _relative_luminance(color: QtGui.QColor) -> float:
        """Return the WCAG relative luminance for one QColor."""

        def channel_luminance(value: int) -> float:
            normalized = value / 255.0
            if normalized <= 0.03928:
                return normalized / 12.92
            return ((normalized + 0.055) / 1.055) ** 2.4

        red = channel_luminance(color.red())
        green = channel_luminance(color.green())
        blue = channel_luminance(color.blue())
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    @classmethod
    def _contrast_ratio(cls, first: QtGui.QColor, second: QtGui.QColor) -> float:
        """Return the WCAG contrast ratio for two QColors."""

        first_luminance = cls._relative_luminance(first)
        second_luminance = cls._relative_luminance(second)
        lighter = max(first_luminance, second_luminance)
        darker = min(first_luminance, second_luminance)
        return (lighter + 0.05) / (darker + 0.05)

    @classmethod
    def _label_color_for_background(cls, base_color: QtGui.QColor,
                                    background_color: QtGui.QColor,
                                    minimum_ratio: float = 4.5) -> QtGui.QColor:
        """Return a hue-preserving label color that meets the target contrast."""

        if cls._contrast_ratio(base_color, background_color) >= minimum_ratio:
            return base_color

        hue, saturation, lightness, alpha = base_color.getHsl()
        if hue < 0:
            hue = 0
            saturation = 0

        light_candidate = None
        for new_lightness in range(lightness + 1, 256):
            candidate = QtGui.QColor.fromHsl(hue, saturation, new_lightness, alpha)
            if cls._contrast_ratio(candidate, background_color) >= minimum_ratio:
                light_candidate = candidate
                break

        dark_candidate = None
        for new_lightness in range(lightness - 1, -1, -1):
            candidate = QtGui.QColor.fromHsl(hue, saturation, new_lightness, alpha)
            if cls._contrast_ratio(candidate, background_color) >= minimum_ratio:
                dark_candidate = candidate
                break

        if light_candidate is None:
            return dark_candidate if dark_candidate is not None else base_color
        if dark_candidate is None:
            return light_candidate

        light_delta = abs(light_candidate.lightness() - lightness)
        dark_delta = abs(dark_candidate.lightness() - lightness)
        return light_candidate if light_delta <= dark_delta else dark_candidate

    def paintEvent(self, event):
        try:
            painter = QtGui.QPainter(self)
            background_color = self.editor.viewport().palette().color(QtGui.QPalette.ColorRole.Base)
            painter.fillRect(event.rect(), background_color)
            painter.setFont(self._label_font())
            font_metrics = painter.fontMetrics()
            stripes, labels, note_marks = self._margin_geometry(font_metrics)
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            for stripe_rect, code in stripes:
                painter.setBrush(QtGui.QColor(code.get('color', '#cccccc')))
                painter.drawRect(stripe_rect)
            for label_rect, symbols, text, code in labels:
                color = QtGui.QColor(code.get('color', '#cccccc'))
                painter.setPen(self._label_color_for_background(color, background_color))
                draw_margin_label(painter, label_rect.left(), label_rect.top(), symbols, text)
            for icon_rect, _notes in note_marks:
                painter.drawPixmap(icon_rect.topLeft(), self._annotation_pixmap(background_color))
            self.link_drag.paint(painter)
        except Exception as e:
            logger.debug(f"CodingMargin paintEvent error: {e}")

    def _label_font(self):
        return QtGui.QFont(self.dialog.app.settings['font'], 9)

    def _lane_x(self, col_index):
        """ Left edge of the stripe of a lane. """

        if self.side == 'right':
            return STRIPES_GAP + (col_index * LANE_STEP)
        return self.width() - STRIPES_GAP - BAR_WIDTH - (col_index * LANE_STEP)

    def _blocks_to_lay_out(self):
        """ (block, rect, on_screen) for the visible blocks, preceded by the blocks up to one viewport above.
        The blocks above keep code names pushed down by earlier names in place while scrolling. """

        first_block = self.editor.firstVisibleBlock()
        if not first_block.isValid():
            return []
        offset = self.editor.contentOffset()
        first_top = self.editor.blockBoundingGeometry(first_block).translated(offset).top()
        blocks = []
        block, top = first_block.previous(), first_top
        while block.isValid() and first_top - top < self.height() and len(blocks) < LOOK_BACK_BLOCKS:
            size = self.editor.blockBoundingRect(block)
            top -= size.height()
            blocks.insert(0, (block, QtCore.QRectF(0, top, size.width(), size.height()), False))
            block = block.previous()
        block = first_block
        while block.isValid():
            rect = self.editor.blockBoundingGeometry(block).translated(offset)
            if rect.top() > self.height():
                break
            blocks.append((block, rect, rect.bottom() >= 0))
            block = block.next()
        return blocks

    def _margin_geometry(self, font_metrics):
        """ What the margin shows now, shared by painting and hit tests.
        Returns (stripes, labels, note_marks):
        [(QRect, code)], [(QRect, text, code)], [(QRect, [annotation, ...])] """

        stripes, labels, note_marks = [], [], []
        file_ = self._text_file()
        if not file_ or getattr(self.dialog, 'ai_search_message_shown', False):
            return stripes, labels, note_marks
        ctid_columns, _sorted_codes, current_fid = self._compute_lane_layout()
        codes = []
        if current_fid is not None:
            codes = [c for c in self.dialog.code_text
                     if c.get('fid') == current_fid and c.get('ctid') is not None
                     and coding_is_shown(self.dialog, c)]
        file_start = file_.get('start', 0)
        positions = self.dialog.text_positions

        def editor_position(stored_position):
            # Qt position in the editor, plus the file start, to compare with the text blocks
            return positions.to_qt(int(stored_position) - file_start) + file_start

        # Same test as the bold marks in the text: annotations inside the loaded part of the file
        loaded_end = file_start + positions.from_qt(self.editor.document().characterCount() - 1)
        annotations = [n for n in getattr(self.dialog, 'annotations', None) or []
                       if n.get('fid') == file_.get('id') and n.get('pos0') is not None and n.get('pos1') is not None
                       and file_start <= int(n['pos0']) < int(n['pos1']) <= loaded_end]
        show_labels = self.width() >= MINIMUM_CODING_MARGIN_LABEL_WIDTH
        blocks = self._blocks_to_lay_out()
        if not blocks:
            return stripes, labels, note_marks
        # Only the codings that reach the laid out text, to keep long files fast
        laid_out_start = blocks[0][0].position() + file_start
        laid_out_end = blocks[-1][0].position() + blocks[-1][0].length() + file_start
        stored_start = positions.from_qt(laid_out_start - file_start) + file_start
        stored_end = positions.from_qt(laid_out_end - file_start) + file_start
        codes = [(editor_position(c['pos0']), editor_position(c['pos1']), c) for c in codes
                 if c['pos0'] < stored_end and c['pos1'] > stored_start]
        annotations = [(editor_position(n['pos0']), n) for n in annotations
                       if stored_start <= int(n['pos0']) < stored_end]
        pending_labels = []  # (wanted top, order in code_text, code, lane)
        for block, rect, on_screen in blocks:
            block_start = block.position() + file_start
            block_end = block_start + block.length()
            layout = block.layout()
            for order, (pos0, pos1, code) in enumerate(codes):
                if not (pos0 < block_end and pos1 > block_start):
                    continue
                col_index = ctid_columns.get(code['ctid'], 0)
                start_rel = max(pos0, block_start) - block_start
                end_rel = min(pos1, block_end) - block_start
                start_rel = max(0, min(start_rel, max(0, block.length() - 1)))
                end_rel = max(start_rel + 1, min(end_rel, block.length()))
                start_line = layout.lineForTextPosition(start_rel)
                end_line = layout.lineForTextPosition(max(start_rel, end_rel - 1))
                lines_valid = start_line.isValid() and end_line.isValid()
                if on_screen and lines_valid:
                    for line_number in range(start_line.lineNumber(), end_line.lineNumber() + 1):
                        line = layout.lineAt(line_number)
                        if line.isValid():
                            stripes.append((QtCore.QRect(self._lane_x(col_index), int(rect.top() + line.y()),
                                                         BAR_WIDTH, max(1, int(line.height()))), code))
                elif on_screen:
                    stripes.append((QtCore.QRect(self._lane_x(col_index), int(rect.top()),
                                                 BAR_WIDTH, int(rect.height())), code))
                if show_labels and pos0 >= block_start:  # The segment starts in this block
                    line_top = start_line.y() if start_line.isValid() else 0
                    pending_labels.append((int(rect.top() + line_top), order, code, col_index))
            if on_screen and annotations:
                note_marks.extend(self._annotation_marks_in_block(annotations, layout, rect, block_start, block_end))
        # Names go top to bottom, each one below the previous when they would overlap
        linked_keys = getattr(self.dialog, 'linked_segment_keys', ())
        label_height = font_metrics.height()
        label_step = max(LABEL_STEP, label_height - 2)
        next_free_top = None
        for wanted_top, _order, code, col_index in sorted(pending_labels, key=lambda label: label[:2]):
            top = wanted_top if next_free_top is None else max(wanted_top, next_free_top)
            next_free_top = top + label_step
            if top > self.height() or top + label_height < 0:
                continue
            symbols, text, x_pos = self._label_text_and_x(font_metrics, code, col_index, linked_keys)
            label_width = margin_label_width(font_metrics, symbols, text)
            labels.append((QtCore.QRect(x_pos, top, label_width, label_height), symbols, text, code))
        return stripes, labels, note_marks

    def _label_text_and_x(self, font_metrics, code, col_index, linked_keys):
        """ Link and memo symbols, the code name shortened to the free width, and the x position of the label. """

        margin_width = self.width()
        if self.side == 'right':
            available_width = margin_width - (STRIPES_GAP + (col_index + 1) * LANE_STEP) - 5
        else:  # 'left'
            available_width = margin_width - STRIPES_GAP - BAR_WIDTH - (col_index + 1) * LANE_STEP - 10
        available_width = max(0, available_width)
        symbols = symbols_that_fit(font_metrics, segment_symbols(code, linked_keys), available_width)
        available_width = max(0, available_width - margin_label_width(font_metrics, symbols))
        text = font_metrics.elidedText(single_line_text(code.get('name')),
                                       QtCore.Qt.TextElideMode.ElideRight, available_width)
        if self.side == 'right':
            minimum_x = STRIPES_GAP + BAR_WIDTH + 3
            return symbols, text, max(margin_width - margin_label_width(font_metrics, symbols, text) - 5, minimum_x)
        return symbols, text, 5

    def _annotation_marks_in_block(self, annotations, layout, rect, block_start, block_end):
        """ One icon per line where annotations start, in the gap between the text and the first stripe. """

        marks = {}
        x_pos = 0 if self.side == 'right' else self.width() - ANNOTATION_ICON_SIZE
        for pos0, note in annotations:
            if not block_start <= pos0 < block_end:
                continue
            line = layout.lineForTextPosition(pos0 - block_start)
            if not line.isValid():
                continue
            if line.lineNumber() not in marks:
                y_pos = int(rect.top() + line.y() + (line.height() - ANNOTATION_ICON_SIZE) / 2)
                icon_rect = QtCore.QRect(x_pos, y_pos, ANNOTATION_ICON_SIZE, ANNOTATION_ICON_SIZE)
                marks[line.lineNumber()] = (icon_rect, [])
            marks[line.lineNumber()][1].append(note)
        return list(marks.values())

    def _annotation_pixmap(self, background_color):
        """ Annotation icon in a color readable on the margin background. """

        text_color = self.editor.viewport().palette().color(QtGui.QPalette.ColorRole.Text)
        color = self._label_color_for_background(text_color, background_color)
        ratio = self.devicePixelRatioF()
        if self._annotation_pixmap_key != (color.name(), ratio):
            self._annotation_pixmap_key = (color.name(), ratio)
            self._annotation_pixmap_cached = annotation_pixmap(color, ratio)
        return self._annotation_pixmap_cached

    def _code_at_position(self, pos):
        """ Return the code_text item under the given QPoint, or None.
        Matches both the coloured stripe and the code name label"""

        stripes, labels, _note_marks = self._margin_geometry(QtGui.QFontMetrics(self._label_font()))
        stripe_hit = None
        for stripe_rect, code in stripes:
            if stripe_rect.contains(pos):
                stripe_hit = code
        if stripe_hit is not None:
            return stripe_hit
        label_hit = None
        for label_rect, _symbols, _text, code in labels:
            if label_rect.contains(pos):
                label_hit = code
        return label_hit

    def _annotations_at_position(self, pos):
        """ Annotations of the icon under the given QPoint, or an empty list. """

        _stripes, _labels, note_marks = self._margin_geometry(QtGui.QFontMetrics(self._label_font()))
        for icon_rect, notes in note_marks:
            if icon_rect.contains(pos):
                return notes
        return []

    def _show_annotation_tooltip(self, notes, global_pos):
        """ Tooltip with the annotations that start on the hovered line. """

        key = ('annotation',) + tuple(note.get('anid') for note in notes)
        if key == self._hovered_tooltip_code_key:
            return
        self._clear_tooltip_style()
        QtWidgets.QToolTip.showText(global_pos, annotations_tooltip_html(notes), self)
        self._hovered_tooltip_code_key = key

    def mouseMoveEvent(self, event):
        """ hover over a code or an annotation icon -> show tooltip; with the button down -> drag to link """

        if event.buttons() & QtCore.Qt.MouseButton.LeftButton and self.link_drag.move(event.pos()):
            event.accept()
            return
        try:
            code = self._code_at_position(event.pos())
            notes = [] if code is not None else self._annotations_at_position(event.pos())
        except Exception as e:
            logger.debug(f"CodingMargin hit-test error: {e}")
            code = None
            notes = []

        if notes:
            self._show_annotation_tooltip(notes, event.globalPosition().toPoint())
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            super().mouseMoveEvent(event)
            return

        if code is None:
            if self._hovered_tooltip_code_key is not None:
                QtWidgets.QToolTip.hideText()
                self._clear_tooltip_style()
                self._hovered_tooltip_code_key = None
            self.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
            super().mouseMoveEvent(event)
            return

        code_key = self._tooltip_code_key(code)
        if code_key == self._hovered_tooltip_code_key:
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            super().mouseMoveEvent(event)
            return

        try:
            tooltip_html = self.dialog._build_code_tooltip_html(code)
        except Exception as e:
            logger.debug(f"CodingMargin tooltip build error: {e}")
            tooltip_html = code.get('name', '')

        self._set_tooltip_style_for_code(code)
        QtWidgets.QToolTip.showText(event.globalPosition().toPoint(),
                                    tooltip_html,
                                    self)
        self._hovered_tooltip_code_key = code_key
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        super().mouseMoveEvent(event)

    def wheelEvent(self, event):
        """Forward mouse-wheel scrolling to the associated text editor."""

        QtWidgets.QApplication.sendEvent(self.editor.viewport(), event)
        if event.isAccepted():
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event):
        """ left press on stripe/label -> start of a click or of a drag to link segments. """

        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            try:
                code = self.link_drag.press(event.pos())
            except Exception as e:
                logger.debug(f"CodingMargin click hit-test error: {e}")
                code = None
            if code is not None:
                event.accept()
                return
            try:
                self._pressed_annotations = self._annotations_at_position(event.pos())
            except Exception as e:
                logger.debug(f"CodingMargin click hit-test error: {e}")
                self._pressed_annotations = []
            if self._pressed_annotations:
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        """ released without dragging -> select that exact coded segment, or the annotated text, in editor. """

        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            code = self.link_drag.release(event.pos())
            notes, self._pressed_annotations = self._pressed_annotations, []
            if code is not None and self._text_file() is not None:
                self._select_segment_in_editor(code)
            elif notes and self._text_file() is not None:
                self._select_segment_in_editor(notes[0])
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _select_segment_in_editor(self, code):
        """ Select the coded segment, or the annotated text, in the editor and show it. """

        file_start = self._text_file().get('start', 0)
        pos0 = code['pos0'] - file_start
        pos1 = code['pos1'] - file_start
        text_len = len(self.dialog.ui.plainTextEdit.toPlainText())
        pos0 = max(0, min(pos0, text_len))
        pos1 = max(0, min(pos1, text_len))
        cursor = self.dialog.ui.plainTextEdit.textCursor()
        cursor.setPosition(self.dialog.text_positions.to_qt(pos0), QtGui.QTextCursor.MoveMode.MoveAnchor)
        cursor.setPosition(self.dialog.text_positions.to_qt(pos1), QtGui.QTextCursor.MoveMode.KeepAnchor)
        self.dialog.ui.plainTextEdit.setTextCursor(cursor)
        self.dialog.ui.plainTextEdit.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)
        self.dialog.ui.plainTextEdit.ensureCursorVisible()

    def leaveEvent(self, event):
        QtWidgets.QToolTip.hideText()
        self._clear_tooltip_style()
        self._hovered_tooltip_code_key = None
        self.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
        super().leaveEvent(event)
