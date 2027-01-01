"""Tests for the Charts report: static drawing of the preview, export names and the relation rules of the matrix."""

import base64
import builtins
from itertools import product
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

builtins._ = getattr(builtins, '_', lambda value: value)

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.text import Text
import openpyxl
from PIL import Image
import plotly.express as px
import plotly.graph_objects as go
from PyQt6 import QtWidgets

from qualcoder.chart_preview import figure_tables, image_figure, matplotlib_figure, preferred_size
from qualcoder.GUI.base64_droidsansmono_helper import DroidSansMono
from qualcoder.report_relations import code_relation_type, DialogReportRelations
from qualcoder import simple_wordcloud
from qualcoder.simple_wordcloud import Wordcloud
from qualcoder.view_charts import ViewCharts

NAMES = ["Joy", "Fear", "Home"]
COUNTS = [5, 3, 2]
LONG_NAME = ("Joy of being back with the family at the end of a long way by train and on foot over the hills "
             "to the north")


def hierarchy_figure(trace_class, joy="Joy"):
    return go.Figure(trace_class(ids=["Emotions", "Emotions/Joy", "Emotions/Fear"], labels=["Emotions", joy, "Fear"],
                                 parents=["", "Emotions", "Emotions"], values=[8, 5, 3], branchvalues="total"))


def sample_figures(joy="Joy"):
    """One small plotly figure for each kind of chart of the report.

    Args:
        joy: name of the first code
    """

    names = [joy] + NAMES[1:]
    return {
        "bar": px.bar(x=COUNTS, y=names, orientation="h", title="Code count<br><sup>Coders: all"),
        "stacked bar": px.bar(x=["File 1", "File 1", "File 2"], y=COUNTS, color=[joy, "Fear", joy]),
        "pie": px.pie(values=COUNTS, names=names),
        "histogram": px.histogram(x=[21, 28, 28, 35]),
        "heatmap": px.imshow([[1, 0, 2], [0, 3, 1]], x=["File 1", "File 2", "File 3"], y=[joy, "Fear"]),
        "radar": go.Figure(go.Scatterpolar(r=COUNTS + COUNTS[:1], theta=names + names[:1], fill="toself")),
        "matrix": go.Figure(go.Scatter(x=["File 1", "File 2", "File 1"], y=[joy, joy, "Fear"], mode="markers+text",
                                       marker=dict(size=[20, 12, 16], color=["#F2A200", "#F2A200", "#81BEF7"]),
                                       text=["5", "2", "3"])),
        "history": go.Figure(go.Scatter(x=["2026-03-01", "2026-03-04 10:30:00"], y=[joy, "Fear"], mode="markers",
                                        marker=dict(symbol="diamond", size=12))),
        "sunburst": hierarchy_figure(go.Sunburst, joy),
        "treemap": hierarchy_figure(go.Treemap, joy),
        "icicle": hierarchy_figure(go.Icicle, joy),
        "sankey": go.Figure(go.Sankey(node=dict(label=[joy, "Fear", "Case 1", "Case 2"]),
                                      link=dict(source=[0, 0, 1], target=[2, 3, 2], value=[4, 1, 3]))),
    }


def drawn_texts(figure):
    """Texts of a figure once it is drawn: names on the axes, in the legend and inside the chart."""

    FigureCanvasAgg(figure).draw()
    texts = []
    for ax in figure.axes:
        texts += [label.get_text() for label in ax.get_xticklabels() + ax.get_yticklabels()]
        texts += [text.get_text() for text in ax.texts]
        if ax.get_legend() is not None:
            texts += [text.get_text() for text in ax.get_legend().get_texts()]
    return texts


class TestChartPreview(TestCase):

    def test_every_chart_of_the_report_has_a_static_drawing(self):
        for name, plotly_figure in sample_figures().items():
            with self.subTest(chart=name):
                figure = matplotlib_figure(plotly_figure, 6.0, 4.0)
                self.assertIsInstance(figure, Figure)
                drawn = [len(ax.patches) + len(ax.collections) + len(ax.lines) + len(ax.images) for ax in figure.axes]
                self.assertGreater(sum(drawn), 0)

    def test_title_is_drawn_without_html(self):
        figure = matplotlib_figure(sample_figures()["bar"])
        self.assertEqual("Code count\nCoders: all", figure.get_suptitle())

    def test_history_reads_dates_with_and_without_time(self):
        figure = matplotlib_figure(sample_figures()["history"])
        points = figure.axes[0].collections[0].get_offsets()
        self.assertEqual(2, len(points))
        self.assertLess(points[0][0], points[1][0])

    def test_chart_without_a_static_drawing_is_refused(self):
        with self.assertRaises(ValueError):
            matplotlib_figure(go.Figure(go.Box(y=[1, 2, 3])))
        with self.assertRaises(ValueError):
            matplotlib_figure(go.Figure())

    def test_many_codes_ask_for_a_taller_drawing(self):
        few = px.bar(x=COUNTS, y=NAMES, orientation="h")
        names = [f"Code {number}" for number in range(80)]
        many = px.bar(x=list(range(80)), y=names, orientation="h")
        self.assertGreater(preferred_size(many)[1], preferred_size(few)[1])
        self.assertGreater(preferred_size(many)[1], 1000)
        self.assertEqual((0, 0), preferred_size(sample_figures()["pie"]))

    def test_sankey_with_many_nodes_keeps_its_bands(self):
        count = 80
        labels = [f"Code {number}" for number in range(count)] + ["Case 1", "Case 2"]
        targets = [count + number % 2 for number in range(count)]
        values = [1 + number % 3 for number in range(count)]
        figure = matplotlib_figure(go.Figure(go.Sankey(
            node=dict(label=labels), link=dict(source=list(range(count)), target=targets, value=values))))
        ax = figure.axes[0]
        heights = [patch.get_height() for patch in ax.patches if hasattr(patch, "get_height")]
        self.assertEqual(count + 2, len(heights))
        self.assertTrue(all(height > 0 for height in heights))

    def test_long_name_takes_more_lines_where_there_is_room(self):
        for name, plotly_figure in sample_figures(LONG_NAME).items():
            if name == "histogram":
                continue
            with self.subTest(chart=name):
                texts = drawn_texts(matplotlib_figure(plotly_figure, 9.0, 6.0))
                # More of the name than its first line, which holds 38 characters at most
                self.assertTrue(any(" ".join(text.split()).startswith(LONG_NAME[:60]) for text in texts), texts)

    def test_name_is_divided_between_its_words(self):
        word = "x" * 50
        texts = drawn_texts(matplotlib_figure(sample_figures(f"Joy  {word} of all")["bar"], 9.0, 6.0))
        self.assertIn("Joy\n" + word[:37] + "\u2026", texts)
        texts = drawn_texts(matplotlib_figure(sample_figures(f"Joy of all {word[:38]}")["bar"], 9.0, 6.0))
        self.assertIn("Joy of all\n" + word[:38], texts)

    def test_close_names_keep_to_one_line(self):
        names = [f"{LONG_NAME} {number}" for number in range(60)]
        many = px.bar(x=list(range(1, 61)), y=names, orientation="h")
        height = preferred_size(many)[1] / 100
        labels = [text for text in drawn_texts(matplotlib_figure(many, 9.0, height)) if text.startswith("Joy")]
        self.assertEqual(60, len(labels))
        self.assertEqual({LONG_NAME[:37] + "\u2026"}, set(labels))

    def test_names_are_written_again_for_another_size(self):
        figure = matplotlib_figure(sample_figures(LONG_NAME)["bar"], 9.0, 6.0)

        def name_drawn():
            return next(text for text in drawn_texts(figure) if text.startswith("Joy"))

        self.assertEqual(3, len(name_drawn().split("\n")))
        figure.set_size_inches(9.0, 1.4)
        self.assertEqual(LONG_NAME[:37] + "\u2026", name_drawn())
        figure.set_size_inches(9.0, 6.0)
        self.assertEqual(3, len(name_drawn().split("\n")))

    def test_value_stays_after_a_cut_name(self):
        for name in ("treemap", "icicle", "pie", "sankey"):
            with self.subTest(chart=name):
                texts = drawn_texts(matplotlib_figure(sample_figures(LONG_NAME * 2)[name], 5.0, 3.0))
                cut = [text for text in texts if text.startswith("Joy")]
                self.assertEqual(1, len(cut))
                self.assertRegex(cut[0], r"\u2026 \((5|5, 50\.0%)\)$")

    def test_names_in_chinese_are_drawn_with_a_font_that_has_them(self):
        # stand-in for the Chinese font of the system, one that comes with matplotlib
        with patch("qualcoder.cjk_fonts.find_matplotlib_cjk_families", return_value=("DejaVu Serif",)):
            figures = sample_figures("家庭")
            del figures["histogram"]  # It has values, not names
            for name, plotly_figure in figures.items():
                with self.subTest(chart=name):
                    figure = matplotlib_figure(plotly_figure, 6.0, 4.0)
                    FigureCanvasAgg(figure).draw()
                    fonts = [text.get_fontfamily() for text in figure.findobj(Text) if "家庭" in text.get_text()]
                    self.assertTrue(fonts)
                    self.assertTrue(all("DejaVu Serif" in families for families in fonts), fonts)

    def test_dollar_signs_in_names_are_drawn_as_written(self):
        # between two dollar signs matplotlib reads a formula, and this one cannot be read
        figures = sample_figures("Cost $5 \\frac{ and $10")
        del figures["histogram"]  # It has values, not names
        for name, plotly_figure in figures.items():
            with self.subTest(chart=name):
                figure = matplotlib_figure(plotly_figure, 6.0, 4.0)
                FigureCanvasAgg(figure).draw()
                texts = [text for text in figure.findobj(Text) if "$" in text.get_text()]
                self.assertTrue(texts)
                self.assertFalse(any(text.get_parse_math() for text in texts))


class TestChartDataTables(TestCase):

    def test_every_chart_with_values_gives_a_data_table(self):
        for name, plotly_figure in sample_figures().items():
            with self.subTest(chart=name):
                tables = figure_tables(plotly_figure)
                if name == "history":
                    self.assertEqual([], tables)
                    continue
                sheet, headers, rows = tables[0]
                self.assertEqual("Data", sheet)
                self.assertTrue(rows)
                self.assertTrue(all(len(row) == len(headers) for row in rows))

    def test_bars_give_names_and_values(self):
        figure = px.bar(x=COUNTS, y=NAMES, orientation="h", labels={"x": "Count", "y": "Code names"})
        figure.update_traces(marker=dict(color=["#F2A200", "#81BEF7", "#9FF781"]))
        self.assertEqual([("Data", ["Code names", "Count", "Colour"],
                           [["Joy", 5, "#F2A200"], ["Fear", 3, "#81BEF7"], ["Home", 2, "#9FF781"]])],
                         figure_tables(figure))

    def test_stacked_bars_give_a_long_table_and_a_matrix(self):
        figure = px.bar(x=["File 1", "File 1", "File 2"], y=COUNTS, color=["Joy", "Fear", "Joy"],
                        labels={"x": "Files", "y": "Counts", "color": "Codes"})
        data, matrix = figure_tables(figure)
        self.assertEqual(("Data", ["Files", "Codes", "Counts"]), data[:2])
        self.assertCountEqual([["File 1", "Joy", 5], ["File 1", "Fear", 3], ["File 2", "Joy", 2]], data[2])
        self.assertEqual(("Matrix", ["Files", "Joy", "Fear"], [["File 1", 5, 3], ["File 2", 2, 0]]), matrix)

    def test_pie_adds_the_percent_of_each_code(self):
        table = figure_tables(px.pie(values=COUNTS, names=NAMES))[0]
        self.assertEqual(["Code", "Value", "Percent"], table[1])
        self.assertEqual([["Joy", 5, 50], ["Fear", 3, 30], ["Home", 2, 20]], table[2])

    def test_radar_leaves_out_the_point_that_closes_the_outline(self):
        table = figure_tables(sample_figures()["radar"])[0]
        self.assertEqual([["Joy", 5], ["Fear", 3], ["Home", 2]], table[2])

    def test_heatmap_of_codes_by_codes_names_both_columns(self):
        figure = px.imshow([[0, 2], [2, 0]], x=["Joy", "Fear"], y=["Joy", "Fear"],
                           labels=dict(x="Codes", y="Codes", color="Count"))
        data, matrix = figure_tables(figure)
        self.assertEqual(["Codes", "Codes 2", "Count"], data[1])
        self.assertIn(["Joy", "Fear", 2], data[2])
        self.assertEqual(("Matrix", ["Codes", "Joy", "Fear"], [["Joy", 0, 2], ["Fear", 2, 0]]), matrix)

    def test_bubble_matrix_keeps_empty_cells_as_zero_in_the_matrix(self):
        data, matrix = figure_tables(sample_figures()["matrix"])
        self.assertEqual(3, len(data[2]))
        self.assertEqual([["Joy", 20, 12], ["Fear", 16, 0]], matrix[2])

    def test_hierarchy_and_sankey_keep_their_links(self):
        hierarchy = figure_tables(sample_figures()["sunburst"])[0]
        self.assertEqual(["Name", "Parent", "Value"], hierarchy[1])
        self.assertIn(["Joy", "Emotions", 5], hierarchy[2])
        sankey = figure_tables(sample_figures()["sankey"])[0]
        self.assertEqual([["Joy", "Case 1", 4], ["Joy", "Case 2", 1], ["Fear", "Case 1", 3]], sankey[2])

    def test_word_cloud_keeps_the_words_it_shows_with_their_counts(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            (home / ".qualcoder").mkdir()
            (home / ".qualcoder" / "DroidSansMono.ttf").write_bytes(base64.decodebytes(DroidSansMono))
            picture = home / "cloud.png"
            with patch.dict(os.environ, {"HOME": temp, "USERPROFILE": temp}), \
                    patch("qualcoder.simple_wordcloud.webbrowser.open") as browser:
                cloud = Wordcloud(None, "", width=200, height=150, frequencies={"Fear": 2, "Joy": 5},
                                  save_filepath=str(picture), open_in_browser=False)
            self.assertEqual([("Joy", 5), ("Fear", 2)], cloud.shown_words)
            self.assertTrue(picture.exists())
            browser.assert_not_called()

    def test_code_cloud_takes_a_font_that_has_the_characters_of_its_names(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            (home / ".qualcoder").mkdir()
            default_font = home / ".qualcoder" / "DroidSansMono.ttf"
            default_font.write_bytes(base64.decodebytes(DroidSansMono))
            chinese_font = home / "stand_in_for_a_chinese_font.ttf"
            chinese_font.write_bytes(default_font.read_bytes())
            fonts = {}
            with patch.dict(os.environ, {"HOME": temp, "USERPROFILE": temp}), \
                    patch("qualcoder.cjk_fonts.find_cjk_font_path", return_value=chinese_font):
                for name in ("Joy", "家庭"):
                    fonts[name] = Wordcloud(None, "", width=200, height=150, frequencies={name: 2},
                                            save_filepath=str(home / "cloud.png"), open_in_browser=False).font_path
        self.assertEqual({"Joy": str(default_font), "家庭": str(chinese_font)}, fonts)

    def test_chinese_text_is_counted_by_word(self):
        self.assertEqual(["qualcoder", "分析", "访谈", "it's", "home"], Wordcloud.words_of_text("QualCoder分析访谈。It's home"))
        self.assertEqual(["home", "niño"], Wordcloud.words_of_text("Home, niño!"))
        self.assertEqual(["分析", "访谈"], Wordcloud.words_of_text("'分析访谈'"))
        for japanese in ("私は学生です", "ｶﾞｸｾｲ東京大学"):
            self.assertEqual([japanese], Wordcloud.words_of_text(japanese + "。"))

    def test_chinese_text_is_counted_by_run_when_the_segmenter_cannot_be_used(self):
        self.addCleanup(simple_wordcloud._chinese_word_segmenter.cache_clear)
        failures = {"not installed": patch.dict(sys.modules, {"qualcoder.irastats.text": None}),
                    "dictionary missing": patch("qualcoder.irastats.text.tokenize", side_effect=FileNotFoundError)}
        for name, failure in failures.items():
            with self.subTest(failure=name), failure, self.assertLogs("qualcoder.simple_wordcloud", "WARNING") as logs:
                simple_wordcloud._chinese_word_segmenter.cache_clear()
                self.assertEqual(["分析访谈", "home"], Wordcloud.words_of_text("分析访谈。Home"))
                self.assertEqual(["分析访谈"], Wordcloud.words_of_text("分析访谈"))
                self.assertEqual(1, len(logs.records))

    def test_grey_picture_is_drawn_in_greys(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "cloud.png"
            Image.new("L", (40, 30), 0).save(path)
            figure = image_figure(path)
        self.assertEqual("gray", figure.axes[0].images[0].get_cmap().name)
        self.assertEqual((0, 1), figure.axes[0].images[0].get_clim())


class TestChartInBrowser(TestCase):
    """Copy of the chart that goes to the web browser and to the html file."""

    VERY_LONG = LONG_NAME + " and then some more"

    @staticmethod
    def browser_figure(figure):
        return ViewCharts._browser_figure(SimpleNamespace(current_fig=figure,
                                                          _cut_for_browser=ViewCharts._cut_for_browser))

    def test_names_of_a_hierarchy_go_in_short_lines(self):
        parent = "Emotions and other states of mind"
        for trace_class in (go.Sunburst, go.Icicle, go.Treemap):
            with self.subTest(chart=trace_class.__name__):
                figure = go.Figure(trace_class(labels=[parent, LONG_NAME, "Fear"], parents=["", parent, parent],
                                               values=[8, 5, 3], branchvalues="total"))
                trace = self.browser_figure(figure).data[0]
                lines = trace.labels[1].split("<br>")
                self.assertEqual(LONG_NAME, " ".join(lines))
                self.assertLessEqual(max(map(len, lines)), 20)
                self.assertEqual("Fear", trace.labels[2])
                # A treemap shows a name with children in a thin header
                self.assertEqual(trace_class is not go.Treemap, "<br>" in trace.labels[0])
                # Each name stays under its parent, and the chart of the preview as it was
                self.assertEqual((parent, LONG_NAME, "Fear"), trace.ids)
                self.assertEqual(("", parent, parent), trace.parents)
                self.assertEqual((parent, LONG_NAME, "Fear"), figure.data[0].labels)
                self.assertIsNone(figure.data[0].ids)
        trace = self.browser_figure(hierarchy_figure(go.Sunburst, LONG_NAME)).data[0]
        self.assertEqual(("Emotions", "Emotions/Joy", "Emotions/Fear"), trace.ids)
        self.assertIn("<br>", trace.labels[1])

    def test_very_long_names_are_cut_on_the_axes(self):
        cut = self.VERY_LONG[:100] + "\u2026"
        self.assertGreater(len(self.VERY_LONG), 100)
        figure = px.bar(x=[5, 3], y=[self.VERY_LONG, "Fear"], orientation="h")
        shown = self.browser_figure(figure)
        self.assertEqual((self.VERY_LONG, "Fear"), shown.layout.yaxis.tickvals)
        self.assertEqual((cut, "Fear"), shown.layout.yaxis.ticktext)
        self.assertEqual((self.VERY_LONG, "Fear"), tuple(shown.data[0].y))
        self.assertIsNone(shown.layout.xaxis.tickvals)
        self.assertIsNone(figure.layout.yaxis.tickvals)
        self.assertIsNone(self.browser_figure(sample_figures(LONG_NAME[:100])["bar"]).layout.yaxis.tickvals)
        heatmap = px.imshow([[1, 0], [0, 3]], x=[self.VERY_LONG, "Fear"], y=["File 1", "File 2"])
        self.assertEqual((cut, "Fear"), self.browser_figure(heatmap).layout.xaxis.ticktext)
        # A column without values keeps its name
        matrix = sample_figures(self.VERY_LONG)["matrix"]
        matrix.update_xaxes(categoryarray=["File 1", "File 2", "File 3"])
        shown = self.browser_figure(matrix)
        self.assertEqual(("File 1", "File 2", "File 3"), shown.layout.xaxis.categoryarray)
        self.assertIsNone(shown.layout.xaxis.tickvals)
        self.assertEqual((cut, "Fear"), shown.layout.yaxis.ticktext)

    def test_code_names_with_their_colour_square_on_an_axis(self):
        quoted = 'The "home" & <b>garden</b>'
        names = [self.VERY_LONG, quoted, "Fear"]
        figure = px.bar(x=COUNTS, y=names, orientation="h")
        ViewCharts._code_colours_on_axis(SimpleNamespace(_colours_for=lambda codes: ["#F2A200"] * len(codes)),
                                         figure, names)
        square = "<span style='color:#F2A200'>\u25a0</span> "
        # Plotly shows a few html entities, and the one of the double quote is not among them
        self.assertEqual(square + 'The "home" &amp; &lt;b&gt;garden&lt;/b&gt;', figure.layout.yaxis.ticktext[1])
        shown = self.browser_figure(figure)
        self.assertEqual(tuple(names), shown.layout.yaxis.tickvals)
        self.assertEqual((square + self.VERY_LONG[:100] + "\u2026",) + figure.layout.yaxis.ticktext[1:],
                         shown.layout.yaxis.ticktext)

    def test_stored_code_colour_is_read_as_the_rest_of_the_program_reads_it(self):
        readable = {"#F2A200": "#F2A200", "#f2a200": "#f2a200", "#abc": "#aabbcc", "red": "#ff0000",
                    "#80F0E68C": "#f0e68c"}
        for stored, colour in readable.items():
            with self.subTest(stored=stored):
                self.assertEqual(colour, ViewCharts._readable_code_colour(stored))
        for stored in (None, "", "#12", "#F2A20", "notacolour", " #F2A200", 12):
            with self.subTest(stored=stored):
                self.assertEqual("", ViewCharts._readable_code_colour(stored))

    def test_very_long_names_are_cut_in_the_legend(self):
        shown = self.browser_figure(sample_figures(self.VERY_LONG)["stacked bar"])
        self.assertEqual([self.VERY_LONG[:100] + "\u2026", "Fear"], [trace.name for trace in shown.data])
        shown = self.browser_figure(sample_figures(self.VERY_LONG)["pie"])
        self.assertEqual((self.VERY_LONG[:100] + "\u2026", "Fear", "Home"), tuple(shown.data[0].labels))
        # Two names with the same start would become one slice
        alike = px.pie(values=COUNTS, names=[self.VERY_LONG + " 1", self.VERY_LONG + " 2", "Home"])
        self.assertEqual(tuple(alike.data[0].labels), tuple(self.browser_figure(alike).data[0].labels))

    def test_camera_button_gives_a_large_image_named_as_the_chart(self):
        charts = SimpleNamespace(app=SimpleNamespace(project_name="project.qda"),
                                 current_chart_name="Pie_chart_code_count")
        self.assertEqual({"toImageButtonOptions": {"format": "png", "width": 1800, "height": 1200, "scale": 2,
                                                   "filename": "project_Pie_chart_code_count"}},
                         ViewCharts._browser_config(charts))

    def test_browser_and_html_file_get_the_copy_and_the_camera_button(self):
        shown, config = MagicMock(), {"toImageButtonOptions": {}}
        charts = SimpleNamespace(app=None, current_wordcloud_png=None, current_fig=MagicMock(), current_data_csv=None,
                                 current_chart_name="Chart", _browser_figure=lambda: shown,
                                 _browser_config=lambda: config)
        ViewCharts.open_in_browser(charts)
        shown.show.assert_called_once_with(config=config)
        with patch("qualcoder.view_charts.select_file_to_save", return_value="chart.html"), \
                patch("qualcoder.view_charts.Message"):
            ViewCharts.export_html_file(charts)
        shown.write_html.assert_called_once_with("chart.html", config=config)
        charts.current_fig.show.assert_not_called()
        charts.current_fig.write_html.assert_not_called()
        self.assertIn('"toImageButtonOptions"', ViewCharts._browser_html_with_data(
            SimpleNamespace(_browser_config=lambda: config), sample_figures()["history"], "date,code", []))


class TestChartNamesAndRelations(TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_export_names_tell_the_chart_and_its_data(self):
        expected = {("bar", "freq"): "Bar_chart_code_count", ("pie", "chars"): "Pie_chart_code_text_characters",
                    ("treemap", "area"): "Treemap_chart_code_image_area",
                    ("sunburst", "av"): "Sunburst_chart_code_av_segments",
                    ("stacked", "codes_by_cases"): "Stacked_bar_chart_codes_by_cases",
                    ("heatmap", "File"): "Heatmap_codes_by_file",
                    ("heatmap", "Cooccurrence"): "Heatmap_code_cooccurrence",
                    ("matrix", "mx_case_pct"): "Matrix_codes_by_case_percent",
                    ("sankey", "code_file"): "Sankey_chart_codes_by_file",
                    ("timeline", "events"): "Coding_history_events", ("attr_char", "Region"): "Bar_chart_attribute",
                    ("attr_num", "Age"): "Histogram_attribute"}
        for (chart, data), name in expected.items():
            self.assertEqual(name, ViewCharts._chart_export_name(chart, data))

    def test_data_export_writes_the_tables_and_the_description_of_the_chart(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "data.xlsx"
            app = SimpleNamespace(project_name="project.qda")
            tables = [("Data", ["Code", "Count"], [["Joy", 5], ["Bell\x07", 2]]),
                      ("Matrix", ["Codes", "File 1"], [["Joy", 5]])]
            info = [["Chart", "Bar - Code frequency"], ["Selection", "Coders: all"]]
            charts = SimpleNamespace(app=app, current_chart_name="Bar_chart_code_count", current_chart_info=info,
                                     _chart_data_tables=lambda: tables,
                                     _spreadsheet_value=ViewCharts._spreadsheet_value)
            with patch("qualcoder.view_charts.select_file_to_save", return_value=str(path)) as dialog, \
                    patch("qualcoder.view_charts.Message"):
                ViewCharts.export_excel(charts)
            self.assertEqual("Bar_chart_code_count.xlsx", dialog.call_args.args[1])
            workbook = openpyxl.load_workbook(path)
            self.assertEqual(["Data", "Matrix", "Info"], workbook.sheetnames)
            self.assertEqual([("Code", "Count"), ("Joy", 5), ("Bell", 2)], list(workbook["Data"].values))
            self.assertTrue(workbook["Data"]["A1"].font.bold)
            info = dict(workbook["Info"].values)
            self.assertEqual("Bar - Code frequency", info["Chart"])
            self.assertEqual("project.qda", info["Project"])
            self.assertIn("Exported", info)

    def test_matrix_relations_follow_the_code_relations_report(self):
        report = SimpleNamespace(_source_text=lambda fid, pos0, pos1: "",
                                 _add_relation_texts=lambda *args: None)
        positions = [(pos0, pos1) for pos0, pos1 in product(range(0, 7), repeat=2) if pos0 < pos1]
        for (pos0_a, pos1_a), (pos0_b, pos1_b) in product(positions, repeat=2):
            result = DialogReportRelations.relation(report, [1, 1, pos0_a, pos1_a], [1, 2, pos0_b, pos1_b])
            relation, distance = code_relation_type(pos0_a, pos1_a, pos0_b, pos1_b)
            self.assertEqual(result['relation'], relation, (pos0_a, pos1_a, pos0_b, pos1_b))
            if relation == "P":
                self.assertEqual(result['distance'], distance)

    def test_touching_segments_are_proximity_not_overlap(self):
        self.assertEqual(("P", 0), code_relation_type(0, 5, 5, 9))
        self.assertEqual(("E", 0), code_relation_type(2, 6, 2, 6))
        self.assertEqual(("I", 0), code_relation_type(2, 6, 3, 5))
        self.assertEqual(("O", 0), code_relation_type(2, 6, 4, 9))
        self.assertEqual(("P", 3), code_relation_type(8, 9, 2, 5))
