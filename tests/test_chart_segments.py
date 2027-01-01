"""Tests for the coded segments shown when a mark of the Charts report is clicked."""

import ast
import base64
import builtins
from itertools import chain, product
import json
import math
import os
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import DEFAULT, patch
import zipfile

builtins._ = getattr(builtins, '_', lambda value: value)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import openpyxl
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtTest import QTest

import qualcoder
from qualcoder.app import App, ProjectEventBus
from qualcoder.chart_preview import matplotlib_figure
from qualcoder.chart_segments import SegmentPairSource
from qualcoder.code_in_all_files import DialogCodeInAllFiles
from qualcoder.exclude_list import EXCLUDED, ExcludeList, HIDDEN, read_words_file
from qualcoder.GUI.base64_droidsansmono_helper import DroidSansMono
from qualcoder.simple_wordcloud import Wordcloud
from qualcoder.view_charts import ViewCharts

MEASURES = ("freq", "chars", "area", "av")
CHARTS = ([(chart, data) for chart in ("bar", "pie", "sunburst", "treemap", "icicle", "sankey") for data in MEASURES]
          + [("radar", "freq"), ("stacked", "files_by_codes"), ("stacked", "codes_by_files"),
             ("stacked", "cases_by_codes"), ("stacked", "codes_by_cases"), ("heatmap", "File"), ("heatmap", "Case"),
             ("heatmap", "Cooccurrence"), ("matrix", "mx_file"), ("matrix", "mx_case"), ("matrix", "mx_relations"),
             ("sankey", "cooccur"), ("sankey", "code_file"), ("sankey", "code_case")])


def project_schema():
    """Create table statements of a new project, read from __main__.py."""

    tree = ast.parse((Path(qualcoder.__file__).parent / "__main__.py").read_text(encoding="utf-8"))
    tables = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("CREATE TABLE "):
            tables.setdefault(node.value.split()[2], node.value)
    return [tables[name] for name in ("source", "code_name", "code_cat", "code_text", "code_image", "code_av", "cases",
                                      "case_text", "attribute_type", "attribute", "annotation", "journal")]


def insert(conn, table, **values):
    names = ",".join(values)
    conn.execute(f"insert into {table} ({names}) values ({','.join('?' * len(values))})", list(values.values()))


def sample_project():
    """Text, image and A/V codings of two coders. One text file is shared by two cases, and some portions
    of a file are assigned twice to the same case."""

    conn = sqlite3.connect(":memory:")
    for statement in project_schema():
        conn.execute(statement)
    rng = random.Random(4)
    text = "Home is where the garden grows. " * 20
    files = [(1, "Ana.txt", text, None), (2, "Group.txt", text, None), (3, "yard.png", None, "/images/yard.png"),
             (4, "talk.mp3", None, "/audio/talk.mp3")]
    for id_, name, fulltext, mediapath in files:
        insert(conn, "source", id=id_, name=name, fulltext=fulltext, mediapath=mediapath, memo="", owner="Ana", date="")
    for catid, name, supercatid in ((1, "All", None), (2, "Emotions", 1)):
        insert(conn, "code_cat", catid=catid, name=name, owner="Ana", date="", memo="", supercatid=supercatid)
    for cid, name, catid, supercid in ((1, "Joy", 2, None), (2, "Fear & <b>doubt</b>", 2, None), (3, "Home 1", 1, None),
                                       (4, "Garden", None, 3)):
        insert(conn, "code_name", cid=cid, name=name, memo=f"Garden memo of {name}", owner="Ana",
               date=f"2026-01-0{cid}", color="#F2A200", catid=catid, supercid=supercid)
    for caseid, name in ((1, "Case A"), (2, "Case B")):
        insert(conn, "cases", caseid=caseid, name=name, memo="", owner="Ana", date="")
    for caseid, fid, pos0, pos1 in ((1, 1, 0, len(text)), (1, 1, 100, 400), (1, 2, 0, 300), (2, 2, 300, len(text)),
                                    (2, 2, 350, 500), (2, 3, 0, 0), (2, 3, 0, 0), (2, 4, 0, 0), (2, 4, 0, 0)):
        insert(conn, "case_text", caseid=caseid, fid=fid, pos0=pos0, pos1=pos1, owner="Ana", date="", memo="")
    for number in range(60):
        pos0 = number * 9
        pos1 = pos0 + rng.randint(3, 60)
        insert(conn, "code_text", cid=rng.randint(1, 4), fid=rng.randint(1, 2), seltext=text[pos0:pos1], pos0=pos0,
               pos1=pos1, owner=rng.choice(("Ana", "Luis")), date=f"2026-02-{number % 27 + 1:02d} 10:{number:02d}:00",
               memo="Check the garden" if number % 5 == 0 else "")
    for number in range(12):
        insert(conn, "code_image", id=3, cid=rng.randint(1, 4), x1=number, y1=number, width=10 + number, height=20,
               owner=rng.choice(("Ana", "Luis")), date=f"2026-03-{number + 1:02d} 09:00:00", memo="")
        insert(conn, "code_av", id=4, cid=rng.randint(1, 4), pos0=number * 1000, pos1=number * 1000 + 700,
               owner=rng.choice(("Ana", "Luis")), date=f"2026-03-{number + 1:02d} 09:00:00", memo="")
    for name, kind, valuetype in (("Region", "case", "character"), ("Age", "case", "numeric"),
                                  ("Place", "file", "character")):
        insert(conn, "attribute_type", name=name, date="", owner="Ana", memo="", caseOrFile=kind, valuetype=valuetype)
    for name, kind, id_, value in (("Region", "case", 1, "North"), ("Region", "case", 2, "North"),
                                   ("Age", "case", 1, "30"), ("Age", "case", 2, "41.5"),
                                   ("Place", "file", 1, "Home"), ("Place", "file", 2, "School"),
                                   ("Place", "file", 3, "Home")):
        insert(conn, "attribute", name=name, attr_type=kind, value=value, id=id_, date="", owner="Ana")
    insert(conn, "annotation", fid=1, pos0=0, pos1=5, memo="A garden annotation", owner="Ana", date="")
    insert(conn, "journal", name="Diary", jentry="Garden garden notes", date="", owner="Ana")
    return conn


def volume(segments, data):
    """What a chart adds up for its codings."""

    if data in ("chars", "av"):
        return sum(segment["pos1"] - segment["pos0"] for segment in segments)
    if data == "area":
        return sum(segment["width"] * segment["height"] for segment in segments)
    return len(segments)


def chart_values(figure, hierarchy=False):
    """{names of the mark: value} of a plotly figure, named as ChartFigure.names_at does."""

    trace = figure.data[0]
    if trace.type == "pie":
        return {(str(name), ""): value for name, value in zip(trace.labels, trace.values)}
    if trace.type == "scatterpolar":
        return {(name, ""): value for name, value in zip(trace.theta[:-1], trace.r[:-1])}
    if trace.type in ("sunburst", "treemap", "icicle"):
        return {(name, ""): value for name, value in zip(trace.labels, trace.values)}
    if trace.type == "sankey":
        values = {}
        sources = {trace.node.label[index] for index in trace.link.source}
        targets = {trace.node.label[index] for index in trace.link.target}
        for source, target, value in zip(trace.link.source, trace.link.target, trace.link.value):
            source_name, target_name = trace.node.label[source], trace.node.label[target]
            values[(source_name, target_name)] = value
            if not hierarchy:
                values[(source_name, "")] = values.get((source_name, ""), 0) + value
                values[("", target_name)] = values.get(("", target_name), 0) + value
                continue
            if source_name not in targets:  # The top of the hierarchy
                values[(source_name, "")] = values.get((source_name, ""), 0) + value
            if target_name in sources:
                values[(target_name, "")] = value
            else:
                values[("", target_name)] = value
        return values
    if trace.type == "heatmap":
        return {(row, column): trace.z[i][j] for i, row in enumerate(trace.y) for j, column in enumerate(trace.x)
                if trace.z[i][j]}
    if trace.type == "scatter":
        return dict(zip(zip(trace.y, trace.x), trace.marker.size))
    values = {}
    for one in figure.data:
        names, sizes = (one.y, one.x) if one.orientation == "h" else (one.x, one.y)
        values.update({(str(name), one.name or ""): size for name, size in zip(names, sizes)})
    return values


class TestChartSegments(TestCase):

    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.conn = sample_project()
        self.app = SimpleNamespace(conn=self.conn, project_events=None, project_path="",
                                   settings={"fontsize": 10, "docfontsize": 10, "font": "Noto Sans", "language": "en"})
        for name in ("get_codes_categories", "get_filenames", "get_casenames", "get_file_texts"):
            setattr(self.app, name, getattr(App, name).__get__(self.app))
        self.folder = TemporaryDirectory()
        home = Path(self.folder.name)
        (home / ".qualcoder").mkdir()
        (home / ".qualcoder" / "DroidSansMono.ttf").write_bytes(base64.decodebytes(DroidSansMono))
        environment = patch.dict(os.environ, {"HOME": self.folder.name, "USERPROFILE": self.folder.name})
        environment.start()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(environment.stop)
        self.app.confighome = str(home / ".qualcoder")
        self.app.project_name = "project.qda"
        self.app.project_path = self.folder.name
        self.charts = ViewCharts(self.app)
        self.charts.resize(1500, 900)
        self.charts.show()

    def tearDown(self):
        self.charts.close()
        self.charts.deleteLater()
        self.conn.close()

    def _shown_segments(self):
        panel = self.charts.segments_panel
        return panel.text_results + panel.image_results + panel.av_results

    def _click_first_mark(self):
        self._click(next(iter(self._mark_points().values())))
        self.qt_app.processEvents()
        self.charts.preview_canvas.draw()  # Narrower once the panel is open

    def _choose_in_menu(self, label, row):
        """Right click on the heading of a segment and choose an action."""

        panel = self.charts.segments_panel
        cursor = panel.te.textCursor()
        cursor.setPosition(row["textedit_start"] + 3)
        class AnsweredMenu(QtWidgets.QMenu):
            def exec(self, *_args):
                return next(action for action in self.actions() if action.text() == label)

        with patch("qualcoder.code_in_all_files.QtWidgets.QMenu", AnsweredMenu):
            panel.text_edit_menu(panel.te.cursorRect(cursor).center())

    def _answer_context_menu(self, widget, position, label):
        """Right click on a widget and choose the action that starts with a label.
        Returns: texts of the menu, None when there was no menu"""

        menus = []

        class AnsweredMenu(QtWidgets.QMenu):
            def exec(self, *_args):
                menus.append([action.text() for action in self.actions()])
                return next((action for action in self.actions() if label and action.text().startswith(label)), None)

        with patch("qualcoder.view_charts.QtWidgets.QMenu", AnsweredMenu):
            event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, position,
                                            widget.mapToGlobal(position))
            QtWidgets.QApplication.sendEvent(widget, event)
        self.qt_app.processEvents()
        return menus[0] if menus else None

    def _choose_attributes(self, choices, boolean="and", accept=True):
        """Press the Attributes button and answer its window: (attribute, operator, value) rows, then OK or Cancel.
        Returns: the mock of the message boxes of the Charts dialog"""

        def answered_exec(dialog):
            table = dialog.ui.tableWidget
            (dialog.ui.radioButton_or if boolean == "or" else dialog.ui.radioButton_and).setChecked(True)
            for name, operator, value in choices:
                row = next(row for row in range(table.rowCount()) if table.item(row, dialog.NAME_COLUMN).text() == name)
                table.cellWidget(row, dialog.OPERATOR_COLUMN).setCurrentText(operator)
                table.item(row, dialog.VALUE_LIST_COLUMN).setText(value)
            if accept:
                dialog.accept()
            else:
                dialog.reject()
            return dialog.result()

        with patch("qualcoder.view_charts.DialogSelectAttributeParameters.exec", answered_exec), \
                patch("qualcoder.view_charts.Message") as message:
            self.charts.select_attributes()
        return message

    def _word_menu(self, word, label):
        canvas = self.charts.preview_canvas
        canvas.draw()
        x, y = self._mark_points()[(word, "")]
        ratio = canvas.device_pixel_ratio
        position = QtCore.QPoint(round(x / ratio), round((canvas.figure.bbox.height - y) / ratio))
        return self._answer_context_menu(canvas, position, label)

    def _exclude_list_rows(self):
        table = self.charts.ui.tableWidget_exclude_list
        return [(table.item(row, 0).text(), table.item(row, 1).text()) for row in range(table.rowCount())]

    def _saved_exclude_list(self):
        path = Path(self.folder.name) / "exclude_list.json"
        return {entry["word"]: entry["status"] for entry in json.loads(path.read_text(encoding="utf-8"))}

    def _draw(self, chart, data, orientation="h"):
        ui = self.charts.ui
        ui.comboBox_chart_type.setCurrentIndex(ui.comboBox_chart_type.findData(chart))
        ui.comboBox_chart_data.setCurrentIndex(ui.comboBox_chart_data.findData(data))
        ui.comboBox_orientation.setCurrentIndex(ui.comboBox_orientation.findData(orientation))
        self.charts.refresh_preview()
        self.qt_app.processEvents()
        # Previous canvases are deleted here, as there is no event loop to do it
        self.qt_app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        if self.charts.preview_canvas is not None:
            self.charts.preview_canvas.draw()

    def _click(self, point):
        canvas = self.charts.preview_canvas
        ratio = canvas.device_pixel_ratio
        position = QtCore.QPoint(round(point[0] / ratio), round((canvas.figure.bbox.height - point[1]) / ratio))
        QTest.mouseClick(canvas, QtCore.Qt.MouseButton.LeftButton, pos=position)

    def _mark_points(self):
        """{names: pixel inside the mark} of the chart in the preview."""

        figure = self.charts.preview_canvas.figure
        to_pixels = figure.chart_axes.transData.transform
        if figure.cells:
            return {names: to_pixels((column, row)) for (row, column), names in figure.cells.items()}
        if figure.spokes:
            return {names: to_pixels((2 * math.pi * index / len(figure.spokes), 1))
                    for index, names in enumerate(figure.spokes)}
        points = {}
        rng = random.Random(1)
        # Away from the edges when there is room, as a click lands on a whole pixel
        edge_x, edge_y = np.ptp(figure.chart_axes.transData.inverted().transform([(0, 0), (2, 2)]), axis=0)
        for x0, x1, y0, y1, path, names in figure.marks:
            candidates = chain([((x0 + x1) / 2, (y0 + y1) / 2)],
                               ((rng.uniform(x0, x1), rng.uniform(y0, y1)) for _try in range(800)))
            inside = (point for point in candidates if figure._mark_names_at(*point) == names)
            first = next(inside)
            roomy = (point for point in chain([first], inside) if all(
                figure._mark_names_at(point[0] + side_x * edge_x, point[1] + side_y * edge_y) == names
                for side_x, side_y in product((-1, 1), repeat=2)))
            points[names] = to_pixels(next(roomy, first))
        return points

    def _value_shown(self, data):
        """What the segments in the panel add up to, in the unit of the chart."""

        if isinstance(self.charts.segment_source, SegmentPairSource):
            return len(self.charts.segments_panel.shown_rows) / 2
        return volume(self._shown_segments(), data)

    def test_each_mark_shows_the_segments_it_counts(self):
        ui = self.charts.ui
        filters = {"none": {}, "coder": {"comboBox_coders": "Luis"}, "file": {"comboBox_file": "Group.txt"},
                   "case": {"comboBox_case": "Case B"}, "coder and case": {"comboBox_coders": "Ana",
                                                                          "comboBox_case": "Case A"}}
        checked = 0
        for (chart, data), (label, choices) in product(CHARTS, filters.items()):
            for orientation in ("h", "v") if chart in ("bar", "stacked") else ("h",):
                with self.subTest(chart=chart, data=data, filter=label, orientation=orientation):
                    for combo in (ui.comboBox_coders, ui.comboBox_file, ui.comboBox_case):
                        combo.setCurrentIndex(0)
                    for name, text in choices.items():
                        getattr(ui, name).setCurrentText(text)
                    self._draw(chart, data, orientation)
                    if self.charts.current_fig is None:
                        continue
                    values = chart_values(self.charts.current_fig, data in MEASURES)
                    self.charts.set_side_pane_visible(False)
                    self.qt_app.processEvents()
                    self.charts.preview_canvas.draw()
                    points = self._mark_points()
                    self.assertEqual(set(values), set(points))
                    for index, (names, value) in enumerate(values.items()):
                        self._click(points[names])
                        self.assertEqual(names, self.charts.segments_panel.names)
                        self.assertEqual(value, self._value_shown(data))
                        self.assertFalse(ui.widget_chart_segments.isHidden())
                        if index == 0:
                            # The first click opened the pane, the chart is narrower for the next ones
                            self.qt_app.processEvents()
                            self.charts.preview_canvas.draw()
                            points = self._mark_points()
                        checked += 1
        self.assertGreater(checked, 600)

    def test_attribute_filter_is_kept(self):
        for chart, data in CHARTS:
            with self.subTest(chart=chart, data=data):
                self.charts.attribute_file_ids = [2, 3]
                self.charts.attributes_msg = "Region = North"
                self._draw(chart, data)
                if self.charts.current_fig is None:
                    continue
                for names, value in chart_values(self.charts.current_fig, data in MEASURES).items():
                    self.charts.segments_panel.show_segments_of_mark(self.charts.segment_source, names)
                    self.assertEqual(value, self._value_shown(data), names)

    def test_cancelled_attribute_window_keeps_the_selection(self):
        self._choose_attributes([("Place", "=", "Home")])
        self.assertEqual([1, 3], self.charts.attribute_file_ids)
        self._choose_attributes([("Place", "=", "School")], accept=False)
        self.assertEqual([1, 3], self.charts.attribute_file_ids)
        self.assertIn("Home", self.charts.ui.pushButton_attributes.toolTip())

    def test_attributes_without_a_matching_file_give_a_message_and_no_filter(self):
        self._choose_attributes([("Place", "=", "Home")])
        message = self._choose_attributes([("Place", "=", "Nowhere")])
        self.assertEqual("No matching files found", message.call_args.args[2])
        self.assertEqual([], self.charts.attribute_file_ids)
        self.assertEqual(self.charts.attributes_hint, self.charts.ui.pushButton_attributes.toolTip())
        # No case meets both, though the file they share meets each one through a different case
        message = self._choose_attributes([("case name", "=", "Case A"), ("Age", ">", "40")])
        message.assert_called_once()
        self.assertEqual([], self.charts.attribute_file_ids)
        # Nothing chosen takes the filter away, without a message
        self._choose_attributes([("Place", "=", "Home")])
        message = self._choose_attributes([])
        message.assert_not_called()
        self.assertEqual([], self.charts.attribute_file_ids)

    def test_attribute_with_an_apostrophe_selects_its_files(self):
        self.conn.execute("update attribute set value=? where name='Place' and id=2", ["O'Hara's"])
        self._choose_attributes([("Place", "=", "O'Hara's")])
        self.assertEqual([2], self.charts.attribute_file_ids)

    def test_case_attribute_keeps_the_charts_to_the_text_of_its_cases(self):
        charts = (("bar", "freq"), ("bar", "chars"), ("sunburst", "freq"), ("stacked", "cases_by_codes"),
                  ("matrix", "mx_case"), ("heatmap", "Case"), ("sankey", "cooccur"))
        self.charts.ui.comboBox_case.setCurrentText("Case B")
        totals_of_the_case = [self._total(chart, data) for chart, data in charts]
        self._choose_attributes([("Age", ">", "40")])  # Case B alone
        self.assertEqual("", self.charts.ui.comboBox_case.currentText())
        self.assertEqual(totals_of_the_case, [self._total(chart, data) for chart, data in charts])
        self._draw("stacked", "cases_by_codes")
        self.assertEqual({"Case B"}, {trace.name for trace in self.charts.current_fig.data})

    def test_file_and_case_attributes_are_joined_by_and_or_by_or(self):
        inside = ("exists (select 1 from case_text where caseid={} and case_text.fid=code_text.fid "
                  "and code_text.pos0 >= case_text.pos0 and code_text.pos1 <= case_text.pos1)")

        def count(table_and_condition):
            return self.conn.execute("select count(*) from " + table_and_condition).fetchone()[0]

        # The text of Case A in the file of the school
        self._choose_attributes([("Place", "=", "School"), ("Age", "<", "40")])
        self.assertEqual(count("code_text where fid=2 and " + inside.format(1)), self._total("bar", "freq"))
        # The files of home whole, with the text, the picture and the sound of Case B
        self._choose_attributes([("Place", "=", "Home"), ("Age", ">", "40")], boolean="or")
        expected = (count("code_text where fid=1 or (fid=2 and " + inside.format(2) + ")")
                    + count("code_image where id=3") + count("code_av where id=4"))
        self.assertEqual(expected, self._total("bar", "freq"))
        self.assertEqual(expected, self._total("matrix", "mx_file"))

    def test_marks_show_their_segments_with_attributes_of_cases(self):
        # A part of the text of Case B is also of Case A
        insert(self.conn, "case_text", caseid=1, fid=2, pos0=350, pos1=500, owner="Ana", date="", memo="")
        for choices, boolean in (([("Age", ">", "40")], "and"), ([("Place", "=", "Home"), ("Age", ">", "40")], "or")):
            self._choose_attributes(choices, boolean)
            for chart, data in CHARTS:
                with self.subTest(choices=choices, chart=chart, data=data):
                    self._draw(chart, data)
                    if self.charts.current_fig is None:
                        continue
                    for names, value in chart_values(self.charts.current_fig, data in MEASURES).items():
                        self.charts.segments_panel.show_segments_of_mark(self.charts.segment_source, names)
                        self.assertEqual(value, self._value_shown(data), names)

    def test_attribute_selection_follows_changes_made_elsewhere(self):
        self._choose_attributes([("Place", "=", "Home")])
        self.conn.execute("update attribute set value='Home' where name='Place' and id=2")
        self.charts._on_project_data_changed(["attribute"], None)
        self.assertEqual([1, 2, 3], self.charts.attribute_file_ids)
        # No file is left, the selection stays and the charts are empty
        self.conn.execute("update attribute set value='Park' where name='Place'")
        self.charts._on_project_data_changed(["attribute"], None)
        self._draw("bar", "freq")
        self.assertIsNone(self.charts.current_fig)
        self.assertIn("Home", self.charts.ui.pushButton_attributes.toolTip())
        # The attribute no longer exists
        self.conn.execute("delete from attribute_type where name='Place'")
        self.charts._on_project_data_changed(["attribute_type"], None)
        self.assertEqual([], self.charts.attribute_file_ids)
        self.assertEqual(self.charts.attributes_hint, self.charts.ui.pushButton_attributes.toolTip())

    def test_click_uses_the_filters_the_chart_was_drawn_with(self):
        self.charts.ui.comboBox_coders.setCurrentText("Ana")
        self._draw("bar", "freq")
        self.charts.ui.comboBox_coders.setCurrentText("Luis")
        self._click_first_mark()
        self.assertEqual({"Ana"}, {segment["owner"] for segment in self._shown_segments()})

    def test_click_outside_the_marks_does_nothing(self):
        self._draw("bar", "freq")
        self._click((2, 2))
        self.assertIsNone(self.charts.segments_panel.names)
        self.assertTrue(self.charts.ui.widget_chart_segments.isHidden())

    def test_very_thin_bar_can_be_clicked(self):
        self.conn.execute("delete from code_text where cid=3")
        self.conn.execute("delete from code_image where cid=3")
        self.conn.execute("delete from code_av")
        insert(self.conn, "code_av", id=4, cid=1, pos0=0, pos1=3600000, owner="Ana", date="", memo="")
        insert(self.conn, "code_av", id=4, cid=3, pos0=0, pos1=5, owner="Ana", date="", memo="")
        self._draw("bar", "av")
        point = self._mark_points()[("Home 1", "")]
        self._click((point[0] + 3, point[1]))
        self.assertEqual(("Home 1", ""), self.charts.segments_panel.names)

    def test_new_preview_empties_the_pane_and_leaves_it_open(self):
        ui = self.charts.ui
        self._draw("bar", "freq")
        self._click_first_mark()
        self.assertTrue(ui.pushButton_segments_excel.isEnabled())
        self._draw("pie", "freq")
        self.assertFalse(ui.widget_chart_segments.isHidden())
        self.assertEqual("", ui.textEdit_chart_segments.toPlainText())
        self.assertFalse(ui.pushButton_segments_excel.isEnabled())

    def test_another_chart_type_clears_the_preview_and_the_pane(self):
        ui = self.charts.ui
        self._draw("bar", "freq")
        self._click_first_mark()
        ui.comboBox_chart_type.setCurrentIndex(ui.comboBox_chart_type.findData("pie"))
        self.assertIs(ui.page_preview_message, ui.stackedWidget_preview.currentWidget())
        self.assertIsNone(self.charts.current_fig)
        self.assertIsNone(self.charts.segment_source)
        self.assertEqual("", ui.textEdit_chart_segments.toPlainText())
        self.assertFalse(ui.widget_chart_segments.isHidden())
        for button in (ui.pushButton_export_png, ui.pushButton_copy_image, ui.pushButton_segments_excel):
            self.assertFalse(button.isEnabled())
        self._draw("wordcloud", "coded_text")
        ui.comboBox_chart_data.setCurrentIndex(ui.comboBox_chart_data.findData("code_cloud"))
        self.assertIs(ui.page_preview_chart, ui.stackedWidget_preview.currentWidget())
        ui.comboBox_chart_type.setCurrentIndex(ui.comboBox_chart_type.findData("bar"))
        self.assertIs(ui.page_preview_message, ui.stackedWidget_preview.currentWidget())
        self.assertIsNone(self.charts.current_wordcloud_png)

    def _connect_project_events(self):
        self.app.project_events = ProjectEventBus()
        self.app.project_events.project_data_changed.connect(self.charts._on_project_data_changed)
        self.app.settings["codername"] = "coder"
        self.app.delete_backup = True

    def _bar_counts(self):
        bars = self.charts.current_fig.data[0]
        return dict(zip(bars.y, bars.x))

    def test_code_removed_in_the_pane_redraws_the_chart_and_keeps_its_mark(self):
        self._connect_project_events()
        self._draw("bar", "freq")
        self._click_first_mark()
        panel = self.charts.segments_panel
        names, code = panel.names, panel.source.mark_name(panel.names)
        counts, shown = self._bar_counts(), len(self._shown_segments())
        self._choose_in_menu("Remove code", panel.text_results[0])
        self.qt_app.processEvents()
        self.assertEqual(counts[code] - 1, self._bar_counts()[code])
        self.assertEqual(names, panel.names)
        self.assertEqual(shown - 1, len(self._shown_segments()))
        self.assertTrue(self.charts.ui.pushButton_segments_excel.isEnabled())

    def test_codes_added_in_the_pane_redraw_the_chart_and_keep_its_mark(self):
        self._connect_project_events()
        self._draw("bar", "freq")
        self._click_first_mark()
        panel = self.charts.segments_panel
        names, code = panel.names, panel.source.mark_name(panel.names)
        counts, shown = self._bar_counts(), len(self._shown_segments())
        other = next(one for one in panel.codes if one["name"] != code and one["name"] in counts)
        with patch("qualcoder.code_in_all_files.DialogSelectItems") as dialog:
            dialog.return_value.exec.return_value = True
            dialog.return_value.get_selected.return_value = [other]
            self._choose_in_menu("Apply more codes to this segment", panel.text_results[0])
        self.qt_app.processEvents()
        self.assertEqual(counts[other["name"]] + 1, self._bar_counts()[other["name"]])
        self.assertEqual(counts[code], self._bar_counts()[code])
        self.assertEqual(names, panel.names)
        self.assertEqual(shown, len(self._shown_segments()))

    def test_another_data_option_redraws_the_chart_once_its_type_has_a_preview(self):
        ui = self.charts.ui
        ui.comboBox_chart_type.setCurrentIndex(ui.comboBox_chart_type.findData("bar"))
        ui.comboBox_chart_data.setCurrentIndex(ui.comboBox_chart_data.findData("chars"))
        self.assertIs(ui.page_preview_message, ui.stackedWidget_preview.currentWidget())
        self.charts.refresh_preview()
        by_characters = self._bar_counts()
        ui.comboBox_chart_data.setCurrentIndex(ui.comboBox_chart_data.findData("freq"))
        self.assertIs(ui.page_preview_chart, ui.stackedWidget_preview.currentWidget())
        by_frequency = self._bar_counts()
        self.assertNotEqual(by_characters, by_frequency)
        codings_of_joy = sum(
            self.conn.execute(f"select count(*) from {table} join code_name using (cid) where name='Joy'").fetchone()[0]
            for table in ("code_text", "code_image", "code_av"))
        self.assertEqual(codings_of_joy, by_frequency["Joy"])
        self._click_first_mark()
        ui.comboBox_chart_data.setCurrentIndex(ui.comboBox_chart_data.findData("chars"))
        self.assertEqual(by_characters, self._bar_counts())
        self.assertEqual("", ui.textEdit_chart_segments.toPlainText())
        ui.comboBox_chart_type.setCurrentIndex(ui.comboBox_chart_type.findData("pie"))
        ui.comboBox_chart_data.setCurrentIndex(ui.comboBox_chart_data.findData("freq"))
        self.assertIs(ui.page_preview_message, ui.stackedWidget_preview.currentWidget())

    def test_side_pane_button_hides_the_pane_and_brings_it_back_as_it_was(self):
        ui = self.charts.ui
        self._draw("bar", "freq")
        self._click_first_mark()
        ui.splitter_preview.moveSplitter(700, 1)
        self.qt_app.processEvents()
        ui.textEdit_chart_segments.verticalScrollBar().setValue(150)
        before = (ui.textEdit_chart_segments.toPlainText(), ui.widget_chart_segments.width(),
                  ui.label_chart_segments.text())
        ui.pushButton_side_pane.click()
        self.qt_app.processEvents()
        self.assertTrue(ui.widget_chart_segments.isHidden())
        self.assertGreater(ui.stackedWidget_preview.width(), ui.splitter_preview.width() - 10)
        ui.pushButton_side_pane.click()
        self.qt_app.processEvents()
        self.assertEqual(before, (ui.textEdit_chart_segments.toPlainText(), ui.widget_chart_segments.width(),
                                  ui.label_chart_segments.text()))
        self.assertEqual(150, ui.textEdit_chart_segments.verticalScrollBar().value())

    def test_side_pane_opens_before_any_chart_and_a_click_opens_it_when_hidden(self):
        ui = self.charts.ui
        ui.pushButton_side_pane.click()
        self.assertTrue(ui.widget_chart_segments.isVisible())
        ui.pushButton_side_pane.click()
        self._draw("bar", "freq")
        self.assertTrue(ui.widget_chart_segments.isHidden())
        self._click_first_mark()
        self.assertTrue(ui.widget_chart_segments.isVisible())

    def test_side_pane_dragged_to_the_edge_is_hidden(self):
        ui = self.charts.ui
        ui.pushButton_side_pane.click()
        ui.splitter_preview.moveSplitter(ui.splitter_preview.width(), 1)
        self.assertTrue(ui.widget_chart_segments.isHidden())
        ui.pushButton_side_pane.click()
        self.qt_app.processEvents()
        self.assertGreater(ui.widget_chart_segments.width(), 200)

    def test_pair_shows_both_segments_in_context(self):
        self._draw("heatmap", "Cooccurrence")
        self._click_first_mark()
        panel = self.charts.segments_panel
        first, second = panel.text_results[:2]
        self.assertEqual((first["fid"], True), (second["fid"], first["pos0"] < second["pos1"] > 0))
        with patch("qualcoder.chart_segments.DialogCodeInText") as dialog:
            cursor = panel.te.textCursor()
            cursor.setPosition(second["textedit_start"] + 2)
            panel.te.setTextCursor(cursor)
        self.assertIs(second, dialog.call_args.args[1])
        dialog.return_value.add_coded_text.assert_called_once_with(first)

    def test_relation_filters_reach_the_pairs(self):
        ui = self.charts.ui
        for relation, gap in (("E", "0"), ("I", "0"), ("O", "0"), ("P", "20"), ("P", "0"), ("EIOP", "50")):
            with self.subTest(relation=relation, gap=gap):
                ui.comboBox_relation.setCurrentIndex(ui.comboBox_relation.findData(relation))
                ui.lineEdit_proximity.setText(gap)
                self._draw("matrix", "mx_relations")
                if self.charts.current_fig is None:
                    continue
                for names, value in chart_values(self.charts.current_fig).items():
                    blocks = self.charts.segment_source.load_blocks(self.app, names)
                    self.assertEqual(value, len(blocks))

    def test_history_point_shows_its_coding_or_the_codings_of_the_new_code(self):
        self._draw("timeline", "applications")
        figure = self.charts.preview_canvas.figure
        collection, names = figure.points[0]
        self._click(figure.chart_axes.transData.transform(collection.get_offsets()[0]))
        self.qt_app.processEvents()
        self.charts.preview_canvas.draw()
        for index in (0, len(names) - 1):
            self._click(figure.chart_axes.transData.transform(collection.get_offsets()[index]))
            shown = {f"{id_key}:{row[id_key]}" for row in self._shown_segments()
                     for id_key in ("ctid", "imid", "avid") if id_key in row}
            self.assertIn(names[index][2], shown)
            self.assertEqual(len(self.charts.segments_panel.names), len(shown))
        self.assertNotIn("Segment", self.charts.current_data_csv.splitlines()[0])
        self._draw("timeline", "creations")
        figure = self.charts.preview_canvas.figure
        collection, names = figure.points[0]
        self._click(figure.chart_axes.transData.transform(collection.get_offsets()[0]))
        self.assertEqual({names[0][0]}, {row["codename"] for row in self._shown_segments()})

    def test_attribute_value_shows_its_files_or_cases_with_their_segments(self):
        panel = self.charts.segments_panel
        self._draw("attr_char", "Place")
        self._click(self._mark_points()[("Home", "")])
        self.assertEqual("Files (2): Place | Home", self.charts.ui.label_chart_segments.text())
        self.assertEqual({"Ana.txt", "yard.png"}, {heading for heading, _row, _note in panel.shown_rows})
        self.assertEqual({1, 3}, {row["fid"] for row in self._shown_segments()})
        self.charts.ui.radioButton_case.click()
        self._draw("attr_char", "Region")
        self._click_first_mark()
        self.assertEqual("Cases (2): Region | North", self.charts.ui.label_chart_segments.text())
        self._draw("attr_num", "Age")
        self._click_first_mark()
        for names, point in self._mark_points().items():
            self._click(point)
            case = "Case A" if names[1][0] < 35 else "Case B"
            self.assertEqual({case}, {heading for heading, _row, _note in panel.shown_rows})

    def test_word_shows_every_text_it_was_counted_in(self):
        panel = self.charts.segments_panel
        for data in ("coded_text", "code_memos", "coded_memos", "all_memos"):
            for ngrams in ("1", "2") if data == "code_memos" else ("1",):
                with self.subTest(data=data, ngrams=ngrams):
                    self.charts.ui.comboBox_ngrams.setCurrentText(ngrams)
                    self._draw("wordcloud", data)
                    self._click_first_mark()
                    points = self._mark_points()
                    self.assertEqual(len(self.charts.current_wordcloud_words), len(points))
                    for word, count in self.charts.current_wordcloud_words:
                        self._click(points[(word, "")])
                        self.assertEqual((word, ""), panel.names)
                        found = 0
                        for _heading, row, note in panel.shown_rows:
                            text = note if row is None else row["text" if data == "coded_text" else "memo"]
                            found += Wordcloud.clean_text(text).split().count(word)
                        if ngrams == "1":
                            self.assertEqual(count, found, word)

    def test_coded_in_all_files_shows_each_segment_once_by_case(self):
        for table in ("code_text", "code_image", "code_av"):
            self.conn.execute(f"create view {table}_visible as select * from {table}")
        code = self.app.get_codes_categories()[0][-1]
        expected = []
        for table, key, column in (("code_text", "ctid", "fid"), ("code_image", "imid", "id"),
                                   ("code_av", "avid", "id")):
            inside = "and pos0 >= case_text.pos0 and pos1 <= case_text.pos1" if key == "ctid" else ""
            inside = inside.replace(" pos", f" {table}.pos")
            expected += self.conn.execute(
                f"select distinct '{key}', {key}, cases.name, source.name from {table} join case_text on "
                f"case_text.fid={table}.{column} {inside} join cases on cases.caseid=case_text.caseid "
                f"join source on source.id={table}.{column} where cid=?", [code["cid"]]).fetchall()
        with patch.object(DialogCodeInAllFiles, "exec"):
            dialog = DialogCodeInAllFiles(self.app, code, "Case")
        shown = [(key, row[key], row["file_or_casename"], row["source_name"])
                 for results, key in ((dialog.text_results, "ctid"), (dialog.image_results, "imid"),
                                      (dialog.av_results, "avid")) for row in results]
        self.assertCountEqual(expected, shown)
        self.assertEqual({"ctid", "imid", "avid"}, {key for key, *_rest in shown})
        self.assertIn("Case: Case B File: yard.png", dialog.te.toPlainText())
        self.assertTrue(all(row["owner"] in ("Ana", "Luis") and row["memo"] == "" for row in dialog.image_results))
        dialog.deleteLater()

    def test_code_cloud_shows_the_codings_of_the_code(self):
        self._draw("wordcloud", "code_cloud")
        self._click_first_mark()
        points = self._mark_points()
        for word, count in self.charts.current_wordcloud_words:
            self._click(points[(word, "")])
            self.assertEqual(count, len(self._shown_segments()))

    def test_segments_are_exported_to_a_spreadsheet(self):
        self._draw("matrix", "mx_case")
        self._click(self._mark_points()[("Joy", "Case B")])
        path = str(Path(self.folder.name) / "segments.xlsx")
        with patch("qualcoder.view_charts.select_file_to_save", return_value=path), \
                patch("qualcoder.view_charts.Message"):
            self.charts.ui.pushButton_segments_excel.click()
        workbook = openpyxl.load_workbook(path)
        rows = list(workbook["Data"].values)
        self.assertEqual(len(self._shown_segments()), len(rows) - 1)
        self.assertEqual(("Case", "File", "Code", "Coder", "Type", "Start", "End"), rows[0][:7])
        self.assertNotIn("Group", rows[0])
        self.assertEqual({"Case B"}, {row[0] for row in rows[1:]})
        self.assertEqual(self.charts.ui.label_chart_segments.text(), dict(workbook["Info"].values)["Content"])

    def test_text_that_looks_like_a_formula_is_exported_as_text(self):
        self.conn.execute("update code_text set seltext='=1+1'")
        self._draw("bar", "chars")
        self._click_first_mark()
        path = str(Path(self.folder.name) / "segments.xlsx")
        with patch("qualcoder.view_charts.select_file_to_save", return_value=path), \
                patch("qualcoder.view_charts.Message"):
            self.charts.ui.pushButton_segments_excel.click()
        sheet = openpyxl.load_workbook(path)["Data"]
        column = [cell.value for cell in sheet[1]].index("Text")
        self.assertEqual(("=1+1", "s"), (sheet[2][column].value, sheet[2][column].data_type))

    def test_segments_are_exported_to_odt(self):
        self._draw("bar", "freq")
        self._click_first_mark()
        path = str(Path(self.folder.name) / "segments.odt")
        with patch("qualcoder.chart_segments.select_file_to_save", return_value=path), \
                patch("qualcoder.chart_segments.Message"):
            self.charts.ui.pushButton_segments_odt.click()
        with zipfile.ZipFile(path) as odt:
            content = odt.read("content.xml").decode("utf-8")
        self.assertIn("Coded segments (", content)
        self.assertNotIn("Left click", content)
        self.assertIn("Left click", self.charts.segments_panel.te.toPlainText())

    def _total(self, chart, data):
        self._draw(chart, data)
        return sum(chart_values(self.charts.current_fig).values())

    def test_coder_filter_takes_the_exact_name(self):
        for number, owner in enumerate(("a_b", "axb", "A_B", "c[d]*")):
            self.conn.execute("update code_text set owner=? where ctid % 7 = ?", [owner, number])
        charts = ViewCharts(self.app)
        self.addCleanup(charts.deleteLater)
        self.charts.close()
        self.charts = charts
        combobox = charts.ui.comboBox_coders
        for owner in ("a_b", "axb", "A_B", "c[d]*", "Ana"):
            with self.subTest(owner=owner):
                exact = QtCore.Qt.MatchFlag.MatchExactly | QtCore.Qt.MatchFlag.MatchCaseSensitive
                combobox.setCurrentIndex(combobox.findText(owner, exact))
                expected = sum(self.conn.execute(f"select count(*) from {table} where owner=?", [owner]).fetchone()[0]
                               for table in ("code_text", "code_image", "code_av"))
                self.assertEqual(expected, self._total("bar", "freq"))
                self.assertEqual(expected, self._total("heatmap", "File"))

    def test_axis_titles_are_translated(self):
        with patch.object(builtins, "_", lambda text: text.upper()):
            charts = ViewCharts(self.app)
            self.addCleanup(charts.deleteLater)
            self.charts.close()
            self.charts = charts
            values = {"freq": "CODE COUNT", "chars": "TOTAL CHARACTERS", "area": "TOTAL PIXELS",
                      "av": "TOTAL MILLISECS"}
            for data, title in values.items():
                with self.subTest(data=data):
                    layout = charts.build_current_figure("bar", data).layout
                    self.assertEqual(("CODE NAMES", title), (layout.yaxis.title.text, layout.xaxis.title.text))
                    pie = charts.build_current_figure("pie", data).data[0]
                    self.assertEqual(f"CODE NAMES=%{{label}}<br>{title}=%{{value}}<extra></extra>", pie.hovertemplate)
            layout = charts.build_current_figure("heatmap", "File").layout
            self.assertEqual(("CODES", "FILE", "COUNT"), (layout.yaxis.title.text, layout.xaxis.title.text,
                                                           layout.coloraxis.colorbar.title.text))
            layout = charts.build_current_figure("attr_char", "Place").layout
            self.assertEqual(("VALUE", "COUNT"), (layout.yaxis.title.text, layout.xaxis.title.text))

    def test_count_limiter_is_the_highest_value_of_a_cell(self):
        self.conn.execute("update case_text set caseid=1")  # Several files in one case
        for data in ("File", "Case", "Cooccurrence"):
            with self.subTest(data=data):
                self.charts.ui.lineEdit_count_limiter.setText("2")
                self._draw("heatmap", data)
                self.assertEqual(2, max(chart_values(self.charts.current_fig).values()))

    def test_attribute_files_count_the_same_in_the_heatmap_and_the_matrix(self):
        self.charts.attribute_file_ids = [2, 3]
        self.charts.attributes_msg = "Region = North"
        self.assertEqual(self._total("matrix", "mx_case"), self._total("heatmap", "Case"))

    def test_heatmap_follows_the_selected_file_or_case(self):
        ui = self.charts.ui
        for combobox, name, files, cases in ((ui.comboBox_case, "Case B", ["Group.txt", "talk.mp3", "yard.png"],
                                              ["Case B"]),
                                             (ui.comboBox_file, "Group.txt", ["Group.txt"], ["Case A", "Case B"])):
            with self.subTest(name=name):
                combobox.setCurrentText(name)
                self.assertEqual(self._total("matrix", "mx_file"), self._total("heatmap", "File"))
                self.assertEqual(files, list(self.charts.current_fig.data[0].x))
                self.assertEqual(self._total("matrix", "mx_case"), self._total("heatmap", "Case"))
                self.assertEqual(cases, list(self.charts.current_fig.data[0].x))
                self._draw("sankey", "cooccur")
                pairs = sum(self.charts.current_fig.data[0].link.value)
                self.assertEqual(2 * pairs, self._total("heatmap", "Cooccurrence"))  # A pair fills two cells
                self.assertEqual(name, combobox.currentText())

    def test_heatmap_by_case_is_empty_when_the_attribute_files_belong_to_no_case(self):
        insert(self.conn, "source", id=5, name="Loose.txt", fulltext="Loose notes", mediapath=None, memo="",
               owner="Ana", date="")
        insert(self.conn, "code_text", cid=1, fid=5, seltext="Loose", pos0=0, pos1=5, owner="Ana",
               date="2026-02-01 10:00:00", memo="")
        insert(self.conn, "attribute", name="Place", attr_type="file", value="Park", id=5, date="", owner="Ana")
        self._choose_attributes([("Place", "=", "Park")])
        self.assertEqual(1, self._total("heatmap", "File"))
        self._draw("heatmap", "Case")
        self.assertIsNone(self.charts.current_fig)

    def test_history_shows_the_codes_created_by_the_selected_coder(self):
        self.conn.execute("update code_name set owner='Luis' where cid=2")
        for coder, created in (("", 4), ("Ana", 3), ("Luis", 1)):
            with self.subTest(coder=coder):
                self.charts.ui.comboBox_coders.setCurrentText(coder)
                self._draw("timeline", "creations")
                self.assertEqual(created, len(self.charts.current_fig.data[0].x))

    def test_memos_of_cases_and_annotations_follow_the_selection(self):
        self.conn.execute("update cases set memo = name || ' memo'")
        insert(self.conn, "annotation", fid=2, pos0=10, pos1=20, memo="Early note", owner="Ana", date="")
        insert(self.conn, "annotation", fid=2, pos0=400, pos1=420, memo="Late note", owner="Ana", date="")
        everything = {"Case A memo", "Case B memo", "Early note", "Late note", "A garden annotation"}
        ui = self.charts.ui
        case_a = {"Case A memo", "Early note", "A garden annotation"}
        for combobox, name, expected in ((ui.comboBox_case, "", everything), (ui.comboBox_case, "Case A", case_a),
                                         (ui.comboBox_case, "Case B", {"Case B memo", "Late note"}),
                                         (ui.comboBox_file, "Group.txt", everything - {"A garden annotation"})):
            with self.subTest(name=name):
                combobox.setCurrentText(name)
                self._draw("wordcloud", "all_memos")
                texts = self.charts._gather_wordcloud_text("all_memos")
                self.assertEqual(expected, {memo for memo in everything if memo in texts})
                # The texts of a clicked word are the same ones
                found = set()
                for _heading, texts_of_note in self.charts.segment_source.notes:
                    if isinstance(texts_of_note, str):
                        parameters = ["*"] * texts_of_note.count("?")
                        texts_of_note = self.conn.execute(texts_of_note, parameters).fetchall()
                    found.update(memo for _name, memo in texts_of_note)
                self.assertEqual(expected, found.intersection(everything))

    def test_text_filter_of_a_list_ignores_case_and_keeps_the_blank_item(self):
        combobox = self.charts.ui.comboBox_file

        def shown_after_typing(typed):
            with patch("qualcoder.view_charts.QtWidgets.QInputDialog.getText", return_value=(typed, True)):
                self._answer_context_menu(combobox, QtCore.QPoint(5, 5), "Text filter")
            return [combobox.itemText(row) for row in range(combobox.count()) if not combobox.view().isRowHidden(row)]

        self.assertEqual(["", "Group.txt"], shown_after_typing("GROUP"))
        self.assertIn("GROUP", combobox.toolTip())
        # The list is filled again with its filter
        self.conn.execute("update source set name='Group 2.txt' where id=2")
        self.charts._on_project_data_changed(["source"], None)
        self.assertEqual(["", "Group 2.txt"], [combobox.itemText(row) for row in range(combobox.count())
                                               if not combobox.view().isRowHidden(row)])
        self.assertEqual(5, len(shown_after_typing("")))
        self.assertNotIn("GROUP", combobox.toolTip())

    def test_first_code_of_the_sankey_shows_its_own_codings(self):
        self.charts.ui.comboBox_parent_code.setCurrentText("Home 1")
        with_sub_codes = self._total("bar", "freq")
        own = sum(self.conn.execute(f"select count(*) from {table} where cid=3").fetchone()[0]
                  for table in ("code_text", "code_image", "code_av"))
        self._draw("sankey", "freq")
        values = chart_values(self.charts.current_fig, True)
        self.assertEqual(with_sub_codes, values[("Home 1", "")])
        self.assertEqual(own, values[("", "Home 1 ")])
        self.charts.segments_panel.show_segments_of_mark(self.charts.segment_source, ("", "Home 1 "))
        self.assertEqual(own, len(self._shown_segments()))
        self.assertEqual({"Home 1"}, {row["codename"] for row in self._shown_segments()})

    def test_code_of_the_sankey_by_case_lists_a_coding_with_each_of_its_cases(self):
        # A part of the text of Case B, its picture and its sound are also of Case A
        for fid, pos0, pos1 in ((2, 350, 500), (3, 0, 0), (4, 0, 0)):
            insert(self.conn, "case_text", caseid=1, fid=fid, pos0=pos0, pos1=pos1, owner="Ana", date="", memo="")
        self._draw("sankey", "code_case")
        panel = self.charts.segments_panel
        listed_twice = 0
        cases_of_the_picture = set()
        for names, value in chart_values(self.charts.current_fig).items():
            if names[1] != "":  # A case or a link, not a code
                continue
            panel.show_segments_of_mark(self.charts.segment_source, names)
            shown = self._shown_segments()
            self.assertEqual(value, len(shown), names)
            self.assertEqual(f"Coded segments ({value}): {names[0]}", self.charts.ui.label_chart_segments.text())
            codings = [(row["result_type"], row.get("ctid", row.get("imid", row.get("avid")))) for row in shown]
            with_case = {(coding, row["file_or_casename"]) for coding, row in zip(codings, shown)}
            self.assertEqual(len(shown), len(with_case))
            self.assertEqual({"Case"}, {row["file_or_case"] for row in shown})
            listed_twice += len(codings) - len(set(codings))
            cases_of_the_picture.update(row["file_or_casename"] for row in shown if row["source_name"] == "yard.png")
            for row in shown:
                self.assertIn(f"Case: {row['file_or_casename']} File: {row['source_name']}", panel.te.toPlainText())
        self.assertGreater(listed_twice, 0)
        self.assertEqual({"Case A", "Case B"}, cases_of_the_picture)

    def test_case_filter_keeps_only_the_text_of_the_case_in_every_chart(self):
        for case in ("Case A", "Case B"):
            with self.subTest(case=case):
                self.charts.ui.comboBox_case.setCurrentText(case)
                total = self._total("bar", "freq")
                for chart, data in (("pie", "freq"), ("radar", "freq"), ("stacked", "files_by_codes"),
                                    ("stacked", "codes_by_files"), ("matrix", "mx_file")):
                    self.assertEqual(total, self._total(chart, data), data)

    def test_case_filter_shows_only_the_selected_case_in_charts_by_case(self):
        # The second case shares text, picture and sound with the first one
        for fid in (1, 2, 3, 4):
            insert(self.conn, "case_text", caseid=1, fid=fid, pos0=0, pos1=640, owner="Ana", date="", memo="")
        for case in ("Case A", "Case B"):
            self.charts.ui.comboBox_case.setCurrentText(case)
            total = self._total("bar", "freq")
            for chart, data in (("stacked", "codes_by_cases"), ("stacked", "cases_by_codes"), ("matrix", "mx_case"),
                                ("sankey", "code_case")):
                with self.subTest(case=case, chart=chart, data=data):
                    self._draw(chart, data)
                    values = chart_values(self.charts.current_fig)
                    names = {name for pair in values for name in pair}
                    self.assertEqual({case}, names & {"Case A", "Case B"})
                    self.assertEqual(total, sum(value for names, value in values.items() if all(names)))

    def test_font_size_redraws_every_chart_and_keeps_the_pane(self):
        ui = self.charts.ui
        sizes = [ui.comboBox_font_size.itemText(index) for index in range(ui.comboBox_font_size.count())]
        self.assertEqual(["4", "6", "8", "10", "12", "14", "18"], sizes)
        self.assertEqual("8", ui.comboBox_font_size.currentText())
        for chart, data in CHARTS + [("timeline", "events"), ("attr_char", "Place")]:
            with self.subTest(chart=chart, data=data):
                ui.comboBox_font_size.setCurrentText("8")
                self._draw(chart, data)
                names = set(self._mark_points()) if chart != "timeline" else None
                title = self.charts.preview_canvas.figure._suptitle.get_fontsize()
                for size in sizes:
                    ui.comboBox_font_size.setCurrentText(size)
                    figure = self.charts.preview_canvas.figure
                    self.charts.preview_canvas.draw()
                    self.assertAlmostEqual(title * int(size) / 8, figure._suptitle.get_fontsize())
                    if names is not None:
                        self.assertEqual(names, set(self._mark_points()))
        self._draw("bar", "freq")
        self._click_first_mark()
        before = ui.textEdit_chart_segments.toPlainText()
        ui.comboBox_font_size.setCurrentText("14")
        self.assertEqual(before, ui.textEdit_chart_segments.toPlainText())
        self.assertEqual(14, self.charts.preview_canvas.figure.chart_axes.get_yticklabels()[0].get_fontsize())
        with patch("qualcoder.view_charts.select_file_to_save", return_value=str(Path(self.folder.name) / "bar.png")), \
                patch("qualcoder.view_charts.Message"), \
                patch("qualcoder.view_charts.matplotlib_figure", wraps=matplotlib_figure) as drawn:
            ui.pushButton_export_png.pressed.emit()
        self.assertEqual(14, drawn.call_args.args[3])
        self.assertTrue((Path(self.folder.name) / "bar.png").exists())
        self._draw("wordcloud", "coded_text")
        self.assertTrue(ui.comboBox_font_size.isHidden())

    def test_panel_opens_at_the_right_of_the_chart(self):
        self._draw("bar", "freq")
        self._click_first_mark()
        panel = self.charts.ui.widget_chart_segments
        self.assertGreaterEqual(panel.x(), self.charts.ui.stackedWidget_preview.geometry().right())
        self.assertGreater(panel.width(), 300)

    def test_panel_follows_changes_made_elsewhere(self):
        self._draw("bar", "freq")
        self._click_first_mark()
        before = len(self._shown_segments())
        self.conn.execute("delete from code_text where ctid=?", [self.charts.segments_panel.text_results[0]["ctid"]])
        self.charts._on_project_data_changed(["code_text"], None)
        self.assertEqual(before - 1, len(self._shown_segments()))

    def test_heading_opens_its_own_kind_of_context(self):
        self._draw("heatmap", "Case")
        self._click(self._mark_points()[("Joy", "Case B")])
        panel = self.charts.segments_panel
        names = {"text": "DialogCodeInText", "image": "DialogCodeInImage", "av": "DialogCodeInAV"}
        with patch.multiple("qualcoder.code_in_all_files", **{name: DEFAULT for name in names.values()}) as dialogs:
            for row in self._shown_segments():
                cursor = panel.te.textCursor()
                cursor.setPosition(row["textedit_start"] + 2)
                panel.te.setTextCursor(cursor)
                data = dialogs[names[row["result_type"]]].call_args.args[1]
                self.assertIs(row, data)
                self.assertEqual(("Case", "Case B"), (data["file_or_case"], data["file_or_casename"]))
            self.assertTrue(all(dialog.called for dialog in dialogs.values()))

    def test_copied_image_is_the_exported_one(self):
        button = self.charts.ui.pushButton_copy_image
        self.assertFalse(button.isEnabled())
        path = str(Path(self.folder.name) / "chart.png")
        for chart, data in (("bar", "freq"), ("heatmap", "File"), ("wordcloud", "coded_text")):
            with self.subTest(chart=chart):
                self._draw(chart, data)
                QtWidgets.QApplication.clipboard().clear()
                button.click()
                copied = QtWidgets.QApplication.clipboard().image()
                with patch("qualcoder.view_charts.select_file_to_save", return_value=path), \
                        patch("qualcoder.view_charts.Message"):
                    self.charts.export_png()
                exported = QtGui.QImage(path).convertToFormat(QtGui.QImage.Format.Format_RGB32)
                self.assertFalse(copied.isNull())
                self.assertEqual(exported, copied.convertToFormat(QtGui.QImage.Format.Format_RGB32))

    def test_zero_in_the_options_gives_a_chart_or_a_clear_message(self):
        ui = self.charts.ui
        ui.lineEdit_max_words.setText("0")
        self._draw("wordcloud", "coded_text")
        self.assertEqual(1, len(self.charts.current_wordcloud_words))
        ui.lineEdit_filter.setText("0")
        for table in ("code_text", "code_image", "code_av"):
            self.conn.execute(f"delete from {table}")
        for chart in ("pie", "sankey"):
            with self.subTest(chart=chart):
                self._draw(chart, "freq")
                self.assertEqual("No data to display for the current selection.", ui.label_preview_message.text())

    def test_code_with_a_colour_that_cannot_be_read_is_drawn_as_one_without_colour(self):
        ui = self.charts.ui
        for cid, stored in ((1, "#12"), (2, "red"), (3, None)):
            self.conn.execute("update code_name set color=? where cid=?", (stored, cid))
        for chart, data in CHARTS + [("timeline", "creations")]:
            with self.subTest(chart=chart, data=data):
                self.assertIsNotNone(self.charts.build_current_figure(chart, data))
        for chart, data in (("wordcloud", "code_cloud"), ("bar", "freq")):
            with self.subTest(chart=chart, data=data):
                self._draw(chart, data)
                self.assertIsNot(ui.page_preview_message, ui.stackedWidget_preview.currentWidget(),
                                 ui.label_preview_message.text())
        bars = self.charts.current_fig.data[0]
        colours = dict(zip(bars.y, bars.marker.color))
        self.assertEqual(colours["Home 1"], colours["Joy"])
        self.assertEqual(("#ff0000", "#F2A200"), (colours["Fear & <b>doubt</b>"], colours["Garden"]))

    def test_change_while_loading_starts_again_with_the_latest(self):
        self._draw("bar", "freq")
        panel, source = self.charts.segments_panel, self.charts.segment_source
        insert_segment = panel._insert_segment
        actions = {"another mark": lambda: panel.show_segments_of_mark(source, ("Home 1", "")),
                   "deleted elsewhere": lambda: (self.conn.execute("delete from code_text where cid=1"),
                                                 self.charts._on_project_data_changed(["code_text"], None)),
                   "emptied": panel.clear_segments}
        for label, action in actions.items():
            with self.subTest(action=label):
                pending = [action]

                def insert_and_interrupt(row):
                    insert_segment(row)
                    if pending and len(panel.shown_rows) == 3:
                        pending.pop()()

                with patch.object(panel, "_insert_segment", insert_and_interrupt):
                    panel.show_segments_of_mark(source, ("Joy", ""))
                self.assertEqual([], pending)
                self.assertFalse(panel._filling)
                title = self.charts.ui.label_chart_segments.text()
                if label == "emptied":
                    self.assertEqual(("Coded segments", ""), (title, panel.te.toPlainText()))
                    continue
                expected = source.load_segments(self.app, panel.names)
                self.assertEqual(len(expected), len(panel.shown_rows))
                self.assertEqual(f"Coded segments ({len(expected)}): {panel.names[0]}", title)
                self.assertEqual({panel.names[0]}, {row["codename"] for _heading, row, _note in panel.shown_rows})

    def test_segment_without_its_file_gives_a_message(self):
        self.conn.execute("delete from source where id=1")
        self._draw("bar", "chars")
        self._click_first_mark()
        panel = self.charts.segments_panel
        row = next(row for row in panel.text_results if row["fid"] == 1)
        with patch("qualcoder.chart_segments.Message") as message, \
                patch("qualcoder.code_in_all_files.DialogCodeInText") as dialog:
            cursor = panel.te.textCursor()
            cursor.setPosition(row["textedit_start"] + 2)
            panel.te.setTextCursor(cursor)
        message.assert_called_once()
        dialog.assert_not_called()

    def test_headings_keep_their_place_after_an_emoji(self):
        self.conn.execute("update code_text set seltext=? where cid=1", ["Home \U0001F3E0 garden"])
        self._draw("bar", "freq")
        self._click(self._mark_points()[("Joy", "")])
        document = self.charts.segments_panel.te.document()
        for row in self._shown_segments():
            cursor = QtGui.QTextCursor(document)
            cursor.setPosition(row["textedit_start"])
            cursor.setPosition(row["textedit_end"], QtGui.QTextCursor.MoveMode.KeepAnchor)
            self.assertIn(f"File: {row['file_or_casename']}", cursor.selectedText())
            self.assertNotIn("garden", cursor.selectedText())

    def test_menu_actions_update_the_panel_and_the_project(self):
        self.app.delete_backup = True
        self._draw("bar", "freq")
        self._click_first_mark()
        panel = self.charts.segments_panel
        for kind, id_key, table in (("text", "ctid", "code_text"), ("image", "imid", "code_image"),
                                    ("av", "avid", "code_av")):
            with self.subTest(table=table):
                row = getattr(panel, f"{kind}_results")[0]
                id_, before = row[id_key], len(self._shown_segments())
                self._choose_in_menu("Add important flag", row)
                important = self.conn.execute(f"select important from {table} where {id_key}=?", [id_]).fetchone()
                self.assertEqual((1,), important)
                row = next(row for row in self._shown_segments() if row.get(id_key) == id_)
                self._choose_in_menu("Remove code", row)
                self.assertIsNone(self.conn.execute(f"select 1 from {table} where {id_key}=?", [id_]).fetchone())
                self.assertEqual(before - 1, len(self._shown_segments()))

    def test_escape_does_not_hide_the_viewer(self):
        self._draw("bar", "freq")
        self._click_first_mark()
        QTest.keyClick(self.charts.segments_panel.te, QtCore.Qt.Key.Key_Escape)
        self.assertTrue(self.charts.ui.textEdit_chart_segments.isVisible())
        self.assertTrue(self.charts.isVisible())

    def test_exclude_and_hide_words_of_the_cloud(self):
        self._draw("wordcloud", "coded_text")
        counts, boxes = dict(self.charts.current_wordcloud_words), list(self.charts.current_word_boxes)
        self.assertEqual(["Exclude: garden", "Hide: garden"], self._word_menu("garden", None))
        self.assertEqual(counts, dict(self.charts.current_wordcloud_words))
        self.assertFalse((Path(self.folder.name) / "exclude_list.json").exists())

        self._word_menu("garden", "Hide")
        self.assertEqual({word: count for word, count in counts.items() if word != "garden"},
                         dict(self.charts.current_wordcloud_words))
        self.assertNotEqual([box for box in boxes if box[0] != "garden"], self.charts.current_word_boxes)
        self.assertFalse((Path(self.folder.name) / "exclude_list.json").exists())

        self._word_menu("grows", "Exclude")
        self.assertEqual({"grows": EXCLUDED}, self._saved_exclude_list())
        self.assertEqual([("garden", "Hidden"), ("grows", "Excluded")], self._exclude_list_rows())
        self.assertNotIn("grows", dict(self.charts.current_wordcloud_words))
        self.assertIn(["Excluded words", "grows"], self.charts.current_chart_info)
        self.assertIn(["Hidden words", "garden"], self.charts.current_chart_info)
        opened_again = ViewCharts(self.app)
        self.assertEqual({"grows": EXCLUDED}, opened_again.exclude_list.words())
        self.assertEqual(1, opened_again.ui.tableWidget_exclude_list.rowCount())

        table = self.charts.ui.tableWidget_exclude_list
        for word in ("garden", "grows"):
            row = next(row for row in range(table.rowCount()) if table.item(row, 0).text() == word)
            table.selectRow(row)
            position = table.visualItemRect(table.item(row, 0)).center()
            self.assertEqual(["Remove from list"], self._answer_context_menu(table.viewport(), position, "Remove"))
        self.assertEqual({}, self._saved_exclude_list())
        self.assertEqual(counts, dict(self.charts.current_wordcloud_words))
        self.assertEqual(boxes, self.charts.current_word_boxes)

    def test_another_word_replaces_an_excluded_one_but_not_a_hidden_one(self):
        text = "one one one two two three"
        shown = {}
        for option in ("excluded_words", "hidden_words"):
            path = str(Path(self.folder.name) / f"{option}.png")
            shown[option] = Wordcloud(self.app, text, max_words=2, save_filepath=path, open_in_browser=False,
                                      random_state=1, **{option: ["one"]}).shown_words
        self.assertEqual([("two", 2), ("three", 1)], shown["excluded_words"])
        self.assertEqual([("two", 2)], shown["hidden_words"])

    def test_exclude_list_is_only_for_single_words(self):
        ui = self.charts.ui
        self.charts.exclude_list.exclude(["garden"])
        self._draw("wordcloud", "coded_text")
        self.assertTrue(ui.tableWidget_exclude_list.isEnabled() and ui.pushButton_stopwords.isEnabled())
        self.assertNotIn("garden", dict(self.charts.current_wordcloud_words))
        ui.comboBox_ngrams.setCurrentText("2")
        self.assertFalse(ui.tableWidget_exclude_list.isEnabled() or ui.pushButton_stopwords.isEnabled())
        self._draw("wordcloud", "coded_text")
        phrases = dict(self.charts.current_wordcloud_words)
        self.assertTrue(any("garden" in phrase.split() for phrase in phrases))
        self.assertIsNone(self._word_menu(next(iter(phrases)), "Exclude"))
        ui.comboBox_ngrams.setCurrentText("1")
        self._draw("wordcloud", "code_cloud")
        self.assertFalse(ui.tableWidget_exclude_list.isEnabled())
        self.assertIn("Garden", dict(self.charts.current_wordcloud_words))
        self.assertIsNone(self._word_menu("Garden", "Exclude"))

    def test_preview_button_gives_another_arrangement(self):
        self._draw("wordcloud", "coded_text")
        seed = self.charts.wordcloud_arrangement
        self.charts.refresh_preview()
        self.assertEqual(seed, self.charts.wordcloud_arrangement)
        self.charts.ui.pushButton_preview.pressed.emit()
        self.assertNotEqual(seed, self.charts.wordcloud_arrangement)

    def test_all_words_excluded_or_hidden(self):
        self._draw("wordcloud", "coded_text")
        words = [word for word, _count in self.charts.current_wordcloud_words]
        for status in (HIDDEN, EXCLUDED):
            with self.subTest(status=status):
                if status == EXCLUDED:
                    self.charts.exclude_list.exclude(words)
                for word in words:
                    if status == HIDDEN:
                        self.charts.exclude_list.hide(word)
                self.assertEqual({status}, set(self.charts.exclude_list.words().values()))
                self._draw("wordcloud", "coded_text")
                self.assertEqual([], self.charts.current_word_boxes)
                self.assertIsNotNone(self.charts.current_wordcloud_png)

    def test_exclude_list_file_that_is_missing_damaged_or_locked(self):
        path = Path(self.folder.name) / "exclude_list.json"
        self.assertEqual({}, ExcludeList(self.folder.name).words())
        path.write_text('[{"word": " Árbol ", "status": "excluded"}, {"word": "mar", "status": "hidden"}, '
                        '{"word": 3}, 4, {"word": "x", "status": "y"}]', encoding="utf-8-sig")
        self.assertEqual({"árbol": EXCLUDED}, ExcludeList(self.folder.name).words())
        path.write_text('{"word": "x"}', encoding="utf-8")
        self.assertEqual({}, ExcludeList(self.folder.name).words())
        path.write_text('[{"word": "x"', encoding="utf-8")
        self.assertEqual({}, ExcludeList(self.folder.name).words())
        self.assertEqual('[{"word": "x"', path.with_suffix(".bak").read_text(encoding="utf-8"))
        self.charts.exclude_list.exclude(["home"])
        self._draw("wordcloud", "coded_text")
        for method in ("read_text", "write_text"):
            with patch.object(Path, method, side_effect=PermissionError("locked")), \
                    patch("qualcoder.view_charts.Message") as message:
                self._word_menu("garden", "Exclude")
            message.assert_called_once()
            self.assertEqual({"home": EXCLUDED}, self.charts.exclude_list.words())
            self.assertEqual({"home": EXCLUDED}, self._saved_exclude_list())

    def test_add_a_word_by_hand(self):
        button = self.charts.ui.pushButton_add_word
        self._draw("wordcloud", "coded_text")
        for text, ok, words, messages in (("garden", False, {}, 0), ("  ", True, {}, 0), ("the garden", True, {}, 1),
                                          ("12", True, {}, 1), (" Garden. ", True, {"garden": EXCLUDED}, 0)):
            with self.subTest(text=text), patch("qualcoder.view_charts.Message") as message, \
                    patch("qualcoder.view_charts.QtWidgets.QInputDialog.getText", return_value=(text, ok)):
                button.click()
                self.assertEqual(words, self.charts.exclude_list.words())
                self.assertEqual(messages, message.call_count)
        self.assertNotIn("garden", dict(self.charts.current_wordcloud_words))

    def test_import_and_export_the_exclude_list(self):
        ui = self.charts.ui
        folder = Path(self.folder.name)
        self._draw("wordcloud", "coded_text")
        self._word_menu("garden", "Hide")
        source, exported = folder / "words.txt", folder / "exported.txt"
        for encoding in ("utf-8", "utf-8-sig", "cp1252"):
            with self.subTest(encoding=encoding):
                source.write_bytes("Garden\r\nGROWS\r\n\r\nniño\r\nsin embargo\r\ngrows\r\n".encode(encoding))
                self.charts.exclude_list.remove(["garden", "grows", "niño"])
                self.charts.exclude_list.hide("garden")
                with patch("qualcoder.view_charts.select_file_to_open", return_value=str(source)), \
                        patch("qualcoder.view_charts.Message") as message:
                    ui.pushButton_stopwords.click()
                self.assertEqual(dict.fromkeys(("garden", "grows", "niño"), EXCLUDED), self._saved_exclude_list())
                self.assertEqual("Words added: 3\nLines skipped, not a single word: 1", message.call_args.args[2])
                self.assertNotIn("grows", dict(self.charts.current_wordcloud_words))
        self.assertEqual(set(), self.charts.exclude_list.hidden)
        self.charts.exclude_list.hide("where")
        with patch("qualcoder.view_charts.select_file_to_save", return_value=str(exported)), \
                patch("qualcoder.view_charts.Message"):
            ui.pushButton_export_exclude_list.click()
        self.assertEqual("garden\ngrows\nniño\n", exported.read_text(encoding="utf-8"))
        self.assertEqual((["garden", "grows", "niño"], 0), read_words_file(exported))

    def test_import_and_export_cancelled_or_not_possible(self):
        ui = self.charts.ui
        self._draw("wordcloud", "coded_text")
        missing = str(Path(self.folder.name) / "missing" / "words.txt")
        for path, messages in (("", 0), (missing, 1)):
            with self.subTest(path=path), patch("qualcoder.view_charts.select_file_to_open", return_value=path), \
                    patch("qualcoder.view_charts.Message") as message:
                ui.pushButton_stopwords.click()
                self.assertEqual(messages, message.call_count)
                self.assertEqual({}, self.charts.exclude_list.words())
        with patch("qualcoder.view_charts.select_file_to_save") as dialog, \
                patch("qualcoder.view_charts.Message") as message:
            ui.pushButton_export_exclude_list.click()
            dialog.assert_not_called()
            message.assert_called_once()
        self.charts.exclude_list.exclude(["garden"])
        for path, messages in (("", 0), (missing, 1)):
            with self.subTest(path=path), patch("qualcoder.view_charts.select_file_to_save", return_value=path), \
                    patch("qualcoder.view_charts.Message") as message:
                ui.pushButton_export_exclude_list.click()
                self.assertEqual(messages, message.call_count)

    def test_empty_line_between_a_segment_and_the_heading_of_the_next_one(self):
        document = self.charts.segments_panel.te.document()
        self._draw("bar", "freq")
        self._click_first_mark()
        rows = self._shown_segments()
        self.assertEqual({"text", "image", "av"}, {row["result_type"] for row in rows})
        self.assertTrue(any(row["memo"] for row in rows) and not all(row["memo"] for row in rows))
        for row in rows:
            before = document.findBlock(row["textedit_start"]).previous().text()
            self.assertIn(before, ("", "Coded text", "Coded images", "Coded audio / video"), row)
        self._draw("wordcloud", "all_memos")
        self._click(self._mark_points()[("garden", "")])
        paragraphs = self.charts.segments_panel.te.toPlainText().split("\n")
        for heading in ("Code: Joy", "Annotation: Ana.txt", "Journal: Diary", "Coded text"):
            self.assertEqual("", paragraphs[paragraphs.index(heading) - 1], heading)

    def test_chinese_words_are_counted_excluded_and_found_in_their_segments(self):
        ui = self.charts.ui
        sentence = "社区支持移民的家庭，移民的家庭需要支持。"
        self.conn.execute("delete from code_text")
        insert(self.conn, "source", id=5, name="访谈.txt", fulltext=sentence * 2, mediapath=None, memo="", owner="Ana",
               date="")
        for pos0 in (0, len(sentence)):
            insert(self.conn, "code_text", cid=1, fid=5, seltext=sentence, pos0=pos0, pos1=pos0 + len(sentence),
                   owner="Ana", date="2026-02-01 10:00:00", memo="")
        insert(self.conn, "code_text", cid=1, fid=1, seltext="Home", pos0=0, pos1=4, owner="Ana",
               date="2026-02-01 10:00:00", memo="")
        ui.comboBox_stopwords.setCurrentIndex(0)
        self._draw("wordcloud", "coded_text")
        self.assertEqual({"支持": 4, "移民": 4, "的": 4, "家庭": 4, "社区": 2, "需要": 2, "home": 1},
                         dict(self.charts.current_wordcloud_words))

        self._click(self._mark_points()[("家庭", "")])
        self.assertEqual([sentence, sentence], [segment["text"] for segment in self._shown_segments()])

        ui.comboBox_stopwords.setCurrentIndex(ui.comboBox_stopwords.findData("zh"))
        self._draw("wordcloud", "coded_text")
        self.assertEqual({"支持", "移民", "家庭", "社区", "home"}, set(dict(self.charts.current_wordcloud_words)))

        self._word_menu("移民", "Exclude")
        self.assertEqual({"移民": EXCLUDED}, self._saved_exclude_list())
        self.assertEqual([("移民", "Excluded")], self._exclude_list_rows())
        self.assertNotIn("移民", dict(self.charts.current_wordcloud_words))
        for typed, rows in (("移民 家庭", 1), ("社区", 2)):
            with self.subTest(typed=typed), patch("qualcoder.view_charts.Message") as message, \
                    patch("qualcoder.view_charts.QtWidgets.QInputDialog.getText", return_value=(typed, True)):
                ui.pushButton_add_word.click()
                self.assertEqual(2 - rows, message.call_count)
                self.assertEqual(rows, ui.tableWidget_exclude_list.rowCount())
        self.assertEqual({"支持", "家庭", "home"}, set(dict(self.charts.current_wordcloud_words)))
        exported = Path(self.folder.name) / "exported.txt"
        with patch("qualcoder.view_charts.select_file_to_save", return_value=str(exported)), \
                patch("qualcoder.view_charts.Message"):
            ui.pushButton_export_exclude_list.click()
        self.assertEqual((["社区", "移民"], 0), read_words_file(exported))
