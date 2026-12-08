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



import html
import logging
from PyQt6 import QtCore, QtGui, QtWidgets

from .code_text_coding_margin import CodingMargin, LABEL_STEP
from .color_selector import TextColor
from .helpers import coding_is_shown, draw_margin_label, margin_label_width, segment_symbols, \
    segment_symbols_html, single_line_text, symbols_that_fit
from .select_linked_coded import SegmentLinkDrag

logger = logging.getLogger(__name__)

DEFAULT_IMAGE_CODING_MARGIN_WIDTH = 170
MINIMUM_IMAGE_CODING_MARGIN_WIDTH = 30


class ImageCodingMargin(QtWidgets.QWidget):
    """ Code stripes margin beside the image view, counterpart of the margins of code_text and code_pdf.
    Each coded area has a stripe over its vertical extent. Areas that overlap vertically, for example
    side by side, take separate lanes. Code names have their own column, so a name never crosses a stripe.
    Hovering a name or stripe highlights its area in the image, and the other way round.

    The 'side' parameter controls the visual layout:
    - 'left':  lanes stack right-to-left (lane 0 nearest the image), names at the far left.
    - 'right': lanes stack left-to-right (lane 0 nearest the image), names after the lanes.
    """

    BAR_WIDTH = 3
    MAXIMUM_LANE_STEP = 10
    MINIMUM_LANE_STEP = 5
    MINIMUM_NAMES_WIDTH = 110

    def __init__(self, view, dialog, side='left'):
        """ Args:
            view : QGraphicsView showing the image
            dialog : DialogCodeImage
            side : 'left' or 'right'
        """

        super().__init__()
        self.view = view
        self.dialog = dialog
        self.side = side
        self._hovered_imid = None
        self._highlighted_imids = set()
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._emit_context_menu_to_dialog)
        self.setMouseTracking(True)
        self.setMinimumWidth(MINIMUM_IMAGE_CODING_MARGIN_WIDTH)
        # Drag one coded area onto another to link them
        self.link_drag = SegmentLinkDrag(self, dialog.app, view.verticalScrollBar(), self._area_at_position,
                                         self._stripe_top)

    def _emit_context_menu_to_dialog(self, position):
        self.dialog.coding_margin_context_menu(position, self)

    def _stripe_top(self, area):
        """ y of the top of the stripe of a coded area, or None when it is not shown. """

        for shown_area, stripe_rect, _label, _symbols, _text, _color in self._margin_geometry(
                QtGui.QFontMetrics(self._label_font())):
            if shown_area['imid'] == area.get('imid'):
                return stripe_rect.top()
        return None

    def areas_redrawn(self):
        """ Called by the dialog each time it draws the coded areas: repaint, and keep the hover
        highlight only while its area is still shown. """

        if self._hovered_imid is not None:
            hovered = next((area for _top, _bottom, _left, area in self._shown_areas_with_extent()
                            if area['imid'] == self._hovered_imid), None)
            if hovered is None:
                self._hovered_imid = None
                QtWidgets.QToolTip.hideText()
            self.dialog.highlight_coded_area(hovered)
        self.update()

    def _name_and_color(self, area):
        """ Current name and color of the area's code. The area keeps those it was loaded with. """

        for code in self.dialog.codes:
            if code['cid'] == area['cid']:
                return code['name'], code['color']
        return area['name'], area['color']

    def set_highlighted_areas(self, imids):
        """ Mark the names and stripes of the areas under the pointer in the image. """

        imids = set(imids)
        if imids != self._highlighted_imids:
            self._highlighted_imids = imids
            self.update()

    def _label_font(self):
        return QtGui.QFont(self.dialog.app.settings['font'], 9)

    def _shown_areas_with_extent(self):
        """ [(top, bottom, left, area)] for the coded areas drawn on the image.
        top and bottom are in margin coordinates, left is the scene x used to order areas side by side. """

        dialog = self.dialog
        if dialog.file_ is None or dialog.pixmap is None:
            return []
        viewport = self.view.viewport()
        extents = []
        for area in dialog.code_areas:
            if area['id'] != dialog.file_['id']:
                continue
            if dialog.pdf_page is not None and area['pdf_page'] != dialog.pdf_page:
                continue
            if not coding_is_shown(dialog, area):
                continue
            rect = dialog.coded_area_scene_rect(area)
            top = self.mapFromGlobal(viewport.mapToGlobal(self.view.mapFromScene(rect.topLeft()))).y()
            bottom = self.mapFromGlobal(viewport.mapToGlobal(self.view.mapFromScene(rect.bottomLeft()))).y()
            extents.append((top, max(top + 2, bottom), rect.left(), area))
        extents.sort(key=lambda extent: (extent[0], extent[2], extent[3]['imid']))
        return extents

    def _margin_geometry(self, font_metrics):
        """ What the margin shows now, shared by painting and hit tests.
        Returns [(area, stripe QRect, name QRect, symbols, name text, code color)], ordered top to bottom. """

        extents = self._shown_areas_with_extent()
        if not extents:
            return []
        # Lanes by vertical overlap
        lane_bottoms = []
        lanes = []
        for top, bottom, _left, _area in extents:
            for lane, lane_bottom in enumerate(lane_bottoms):
                if lane_bottom <= top:
                    lane_bottoms[lane] = bottom
                    break
            else:
                lane_bottoms.append(bottom)
                lane = len(lane_bottoms) - 1
            lanes.append(lane)
        # Lanes get closer together before they take the room of the names
        lane_count = len(lane_bottoms)
        room_for_lanes = self.width() - 15 - self.MINIMUM_NAMES_WIDTH
        lane_step = max(self.MINIMUM_LANE_STEP, min(self.MAXIMUM_LANE_STEP, room_for_lanes // lane_count))
        if lane_count > 1:  # A very narrow margin: keep every stripe inside it
            lane_step = max(1, min(lane_step, (self.width() - 17) // (lane_count - 1)))
        if self.side == 'right':
            names_left = 12 + (lane_count - 1) * lane_step + self.BAR_WIDTH + 5
            names_width = self.width() - 5 - names_left
        else:
            names_left = 5
            names_width = self.width() - 15 - (lane_count - 1) * lane_step - 5 - names_left
        linked_keys = self.dialog.linked_segment_keys
        codes = {code['cid']: (code['name'], code['color']) for code in self.dialog.codes}
        label_height = font_metrics.height()
        label_step = max(LABEL_STEP, label_height - 2)
        geometry = []
        next_free_top = None
        for (top, bottom, _left, area), lane in zip(extents, lanes):
            if self.side == 'right':
                stripe_x = 12 + lane * lane_step
            else:
                stripe_x = self.width() - 15 - lane * lane_step
            stripe_x = max(0, min(stripe_x, self.width() - self.BAR_WIDTH))
            stripe_rect = QtCore.QRect(stripe_x, top, self.BAR_WIDTH, bottom - top)
            # Names go top to bottom, each one below the previous when they would overlap
            label_top = top if next_free_top is None else max(top, next_free_top)
            next_free_top = label_top + label_step
            name, color = codes.get(area['cid'], (area['name'], area['color']))
            symbols = symbols_that_fit(font_metrics, segment_symbols(area, linked_keys), max(0, names_width))
            name_width = max(0, names_width - margin_label_width(font_metrics, symbols))
            text = font_metrics.elidedText(single_line_text(name), QtCore.Qt.TextElideMode.ElideRight, name_width)
            label_rect = QtCore.QRect(names_left, label_top, max(0, names_width), label_height)
            if names_width < font_metrics.averageCharWidth() * 2:
                label_rect, symbols, text = QtCore.QRect(), "", ""
            geometry.append((area, stripe_rect, label_rect, symbols, text, color))
        return geometry

    def paintEvent(self, event):
        try:
            painter = QtGui.QPainter(self)
            background_color = self.view.viewport().palette().color(QtGui.QPalette.ColorRole.Base)
            painter.fillRect(event.rect(), background_color)
            painter.setFont(self._label_font())
            font_metrics = painter.fontMetrics()
            marked = self._highlighted_imids  # Areas under the pointer in the image
            for area, stripe_rect, label_rect, symbols, text, color_name in self._margin_geometry(font_metrics):
                color = QtGui.QColor(color_name)
                is_marked = area['imid'] in marked
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawRect(stripe_rect.adjusted(-2, 0, 2, 0) if is_marked else stripe_rect)
                if not (symbols or text):
                    continue
                if is_marked:
                    tint = QtGui.QColor(color)
                    tint.setAlpha(70)
                    painter.setBrush(tint)
                    painter.drawRect(label_rect.adjusted(-3, 0, 0, 0))
                painter.setPen(CodingMargin._label_color_for_background(color, background_color))
                draw_margin_label(painter, label_rect.left(), label_rect.top(), symbols, text)
            self.link_drag.paint(painter)
        except Exception as err:
            logger.debug(f"ImageCodingMargin paintEvent: {err}")

    def _area_at_position(self, pos):
        """ Coded area whose stripe or name is under the given QPoint, or None. """

        font_metrics = QtGui.QFontMetrics(self._label_font())
        stripe_hit = None
        label_hit = None
        for area, stripe_rect, label_rect, symbols, text, _color in self._margin_geometry(font_metrics):
            if stripe_rect.adjusted(-1, 0, 1, 0).contains(pos):
                stripe_hit = area
            name_rect = QtCore.QRect(label_rect)
            name_rect.setWidth(min(label_rect.width(), margin_label_width(font_metrics, symbols, text)))
            if (symbols or text) and name_rect.contains(pos):
                label_hit = area
        return stripe_hit if stripe_hit is not None else label_hit

    def _tooltip_html(self, area):
        """ Tooltip of a coded area, in the colors of its code. """

        name, color = self._name_and_color(area)
        text_ = f'<p style="background-color:{color}; color:{TextColor(color).recommendation}"><em>'
        text_ += segment_symbols_html(area, self.dialog.linked_segment_keys, with_memo=False)
        text_ += html.escape(name) + "</em>"
        if self.dialog.app.settings['showids']:
            text_ += f" [imid:{area['imid']}]"
        text_ += " (" + html.escape(str(area['owner'])) + ")"
        if area['memo']:
            memo = area['memo'] if len(area['memo']) <= 150 else area['memo'][:150] + "..."
            text_ += "<br /><em>" + _("MEMO: ") + html.escape(memo) + "</em>"
        if area['important'] == 1:
            text_ += "<br /><em>" + _("IMPORTANT") + "</em>"
        return text_ + "</p>"

    def _set_hovered_area(self, area, global_pos=None):
        """ Highlight in the image the area whose name or stripe is hovered, and show its tooltip. """

        imid = None if area is None else area['imid']
        if imid == self._hovered_imid:
            return
        self._hovered_imid = imid
        self.dialog.highlight_coded_area(area)
        if area is None:
            QtWidgets.QToolTip.hideText()
            self.setStyleSheet("")
        else:
            color = self._name_and_color(area)[1]
            self.setStyleSheet(f"QToolTip {{ background-color: {color}; color: {TextColor(color).recommendation}; "
                               f"border: 1px solid {color}; }}")
            QtWidgets.QToolTip.showText(global_pos, self._tooltip_html(area), self)
        self.update()

    def mouseMoveEvent(self, event):
        """ Hover over a name or stripe -> highlight its area; with the button down -> drag to link. """

        if event.buttons() & QtCore.Qt.MouseButton.LeftButton and self.link_drag.move(event.pos()):
            event.accept()
            return
        try:
            area = self._area_at_position(event.pos())
        except Exception as err:
            logger.debug(f"ImageCodingMargin hit-test: {err}")
            area = None
        self._set_hovered_area(area, event.globalPosition().toPoint())
        self.setCursor(QtCore.Qt.CursorShape.ArrowCursor if area is None else QtCore.Qt.CursorShape.PointingHandCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        """ Left press on a name or stripe: start of a click or of a drag to link coded areas. """

        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            try:
                area = self.link_drag.press(event.pos())
            except Exception as err:
                logger.debug(f"ImageCodingMargin click: {err}")
                area = None
            if area is not None:
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        """ Released without dragging: bring that coded area into view. """

        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            area = self.link_drag.release(event.pos())
            if area is not None:
                self.dialog.show_coded_area(area)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        """ Forward mouse-wheel scrolling to the image view. """

        QtWidgets.QApplication.sendEvent(self.view.viewport(), event)
        if not event.isAccepted():
            super().wheelEvent(event)

    def enterEvent(self, event):
        self.set_highlighted_areas([])  # The pointer is no longer over the image
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._set_hovered_area(None)
        self.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
        super().leaveEvent(event)
