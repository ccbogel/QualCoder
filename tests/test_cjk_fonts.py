"""Tests for cross-platform CJK font fallback (Pillow/WordCloud and Matplotlib)."""

import io
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock
import warnings

import matplotlib
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
import networkx as nx
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from qualcoder.cjk_fonts import (
    _MATPLOTLIB_CJK_FAMILIES,
    apply_cjk_font_fallback_to_texts,
    contains_cjk,
    find_cjk_font_path,
    find_matplotlib_cjk_families,
    matplotlib_cjk_font_context,
    resolve_font_path,
)
from qualcoder.irastats.ca import correspondence_analysis, lexical_table_by_variable, plot_ca
from qualcoder.irastats.lexicon import build_lexical_table
from qualcoder.irastats.reinert import draw_dendrogram
from qualcoder.irastats.similarity import (
    build_graph,
    cooccurrence,
    draw_similarity_graph,
    similarity_matrix,
)
from qualcoder.topic_model import plot_topic_distribution, plot_topic_sizes


def _render_rgba_and_png(fig: Figure) -> tuple[np.ndarray, bytes, list[str]]:
    """Render *fig* with Agg and return (rgba_array, png_bytes, missing_glyph_warnings)."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        canvas = FigureCanvasAgg(fig)
        canvas.draw()
        rgba = np.asarray(canvas.buffer_rgba()).copy()
        buf = io.BytesIO()
        canvas.print_png(buf)
    missing = [
        str(w.message) for w in caught if "missing from font" in str(w.message).lower()
    ]
    return rgba, buf.getvalue(), missing


class TestCjkFonts(unittest.TestCase):
    def test_contains_cjk_detection(self):
        self.assertTrue(contains_cjk("社区养老服务"))
        self.assertTrue(contains_cjk("QualCoder 日本語"))
        self.assertTrue(contains_cjk("한국어 테스트"))
        self.assertFalse(contains_cjk("Qualitative data analysis 123"))
        self.assertFalse(contains_cjk(""))
        self.assertFalse(contains_cjk(None))

    def test_resolve_font_path_preserves_default_for_latin(self):
        default = Path("/tmp/DroidSansMono.ttf")
        self.assertEqual(resolve_font_path("Plain English text", default), default)

    def test_resolve_font_path_finds_usable_cjk_font_when_available(self):
        default = Path("/tmp/DroidSansMono.ttf")
        cjk_font = find_cjk_font_path()
        if cjk_font is None:
            self.skipTest("No system CJK TrueType/OpenType font installed")
        resolved = resolve_font_path("社区治理 养老服务", default)
        self.assertEqual(resolved, cjk_font)
        # Verify Pillow can actually load and draw Chinese text without raising
        font = ImageFont.truetype(str(resolved), size=20)
        img = Image.new("RGB", (200, 60), "white")
        draw = ImageDraw.Draw(img)
        bbox = draw.textbbox((10, 10), "居民参与", font=font)
        self.assertGreater(bbox[2], bbox[0])
        draw.text((10, 10), "居民参与", font=font, fill="black")

    def test_cjk_family_catalog_includes_chinese_japanese_korean(self):
        for expected in (
            "Noto Sans CJK SC",
            "Noto Sans CJK JP",
            "Noto Sans CJK KR",
            "Microsoft YaHei",
            "Yu Gothic",
            "Malgun Gothic",
            "PingFang SC",
            "Hiragino Sans",
            "Apple SD Gothic Neo",
        ):
            self.assertIn(expected, _MATPLOTLIB_CJK_FAMILIES)

    def test_find_matplotlib_cjk_families_selects_one_per_script_on_windows_like_env(self):
        from matplotlib import font_manager

        fake_fonts = [
            SimpleNamespace(name=n)
            for n in (
                "DejaVu Sans",
                "SimHei",
                "Microsoft YaHei",
                "Meiryo",
                "Yu Gothic",
                "Malgun Gothic",
            )
        ]
        find_matplotlib_cjk_families.cache_clear()
        try:
            with mock.patch.object(font_manager.fontManager, "ttflist", fake_fonts):
                families = find_matplotlib_cjk_families()
            self.assertEqual(families, ("Microsoft YaHei", "Yu Gothic", "Malgun Gothic"))
        finally:
            find_matplotlib_cjk_families.cache_clear()

    def test_english_charts_pixel_identical_including_negative_ticks(self):
        if not find_matplotlib_cjk_families():
            self.skipTest("No system CJK font available for matplotlib")

        segments = [
            {"text": "community care elder service citizen participation", "variables": {"group": "Alpha"}},
            {"text": "community dining nurse citizen feedback council", "variables": {"group": "Beta"}},
            {"text": "elder nursing volunteer digital class service", "variables": {"group": "Gamma"}},
        ]
        table = build_lexical_table(segments, min_freq=1, stopwords=set())
        row_labels, col_labels, mat = lexical_table_by_variable(table, "group")
        ca_res = correspondence_analysis(mat, row_labels=row_labels, col_labels=col_labels)

        # Render with CJK fallback active vs disabled (baseline)
        fig_with = plot_ca(ca_res)
        with mock.patch("qualcoder.cjk_fonts.find_matplotlib_cjk_families", return_value=()):
            fig_baseline = plot_ca(ca_res)

        rgba_with, png_with, warn_with = _render_rgba_and_png(fig_with)
        rgba_base, png_base, warn_base = _render_rgba_and_png(fig_baseline)

        self.assertEqual(warn_with, [])
        self.assertEqual(warn_base, [])
        # Confirm the chart actually exercises negative axis ticks with Unicode minus (U+2212)
        ax = fig_with.axes[0]
        self.assertLess(ax.get_xlim()[0], 0)
        self.assertLess(ax.get_ylim()[0], 0)
        tick_texts = [t.get_text() for t in (*ax.get_xticklabels(), *ax.get_yticklabels())]
        self.assertTrue(any("\u2212" in t for t in tick_texts), f"Expected Unicode minus ticks, got {tick_texts}")
        # Pixel-for-pixel and byte-for-byte identical on pure English chart
        self.assertTrue(np.array_equal(rgba_with, rgba_base))
        self.assertEqual(png_with, png_base)

        # Similarity graph (NetworkX labels) must also be pixel-identical on English nodes
        labels, cooc, doc_freq, freq = cooccurrence(table, min_freq=1)
        sim = similarity_matrix(labels, cooc, doc_freq, len(segments), method="jaccard")
        sim_graph = build_graph(labels, sim, freq, threshold=0.1)

        fig_sim_with = draw_similarity_graph(sim_graph, seed=42)
        with mock.patch("qualcoder.cjk_fonts.find_matplotlib_cjk_families", return_value=()):
            fig_sim_base = draw_similarity_graph(sim_graph, seed=42)

        sim_rgba_with, sim_png_with, sim_warn_with = _render_rgba_and_png(fig_sim_with)
        sim_rgba_base, sim_png_base, sim_warn_base = _render_rgba_and_png(fig_sim_base)
        self.assertEqual(sim_warn_with, [])
        self.assertEqual(sim_warn_base, [])
        self.assertTrue(np.array_equal(sim_rgba_with, sim_rgba_base))
        self.assertEqual(sim_png_with, sim_png_base)

    def test_cjk_chinese_japanese_korean_and_mixed_render_without_missing_glyphs(self):
        cjk_families = find_matplotlib_cjk_families()
        if not cjk_families:
            self.skipTest("No system CJK font available for matplotlib")

        segments = [
            {"text": "社区 养老 日本語 テスト 한글 분석 service", "variables": {"组别": "甲组"}},
            {"text": "社区 食堂 介護 調査 한국어 연구 council", "variables": {"组别": "乙组"}},
            {"text": "养老 志愿 福祉 評価 한글 서비스 digital", "variables": {"组别": "丙组"}},
        ]
        table = build_lexical_table(segments, min_freq=1, stopwords=set())
        row_labels, col_labels, mat = lexical_table_by_variable(table, "组别")
        ca_res = correspondence_analysis(mat, row_labels=row_labels, col_labels=col_labels)
        fig_ca = plot_ca(ca_res)

        labels, cooc, doc_freq, freq = cooccurrence(table, min_freq=1)
        sim = similarity_matrix(labels, cooc, doc_freq, len(segments), method="jaccard")
        sim_graph = build_graph(labels, sim, freq, threshold=0.1)
        fig_sim = draw_similarity_graph(sim_graph)

        with matplotlib_cjk_font_context():
            fig_mixed = Figure(figsize=(7, 4))
            ax = fig_mixed.add_subplot(111)
            ax.bar(["社区养老", "日本語テスト", "한글 테스트", "Mixed -0.6"], [3, 4, 2, 5])
            ax.set_title("中/日/韩 Mixed Title: 社区 日本語 한글 (−0.6)", fontweight="bold")
            ax.set_ylabel("文档数 / 件数 / 건수")
            fig_mixed.tight_layout()

        for fig in (fig_ca, fig_sim, fig_mixed):
            _rgba, png_bytes, missing = _render_rgba_and_png(fig)
            self.assertGreater(len(png_bytes), 1000)
            self.assertEqual(missing, [])

    def test_networkx_normal_and_bold_labels_preserve_primary_font(self):
        cjk_families = find_matplotlib_cjk_families()
        if not cjk_families:
            self.skipTest("No system CJK font available for matplotlib")

        g = nx.Graph()
        g.add_edge("社区养老", "日本語")
        g.add_edge("日本語", "한글")
        g.add_edge("한글", "Latin")
        pos = nx.spring_layout(g, seed=7)

        for weight in ("normal", "bold"):
            fig = Figure(figsize=(6, 4))
            ax = fig.add_subplot(111)
            texts = nx.draw_networkx_labels(
                g, pos, ax=ax, font_size=10, font_family="sans-serif", font_weight=weight
            )
            apply_cjk_font_fallback_to_texts(texts)

            for artist in texts.values():
                families = artist.get_fontfamily()
                self.assertEqual(families[0], "sans-serif")
                for fam in cjk_families:
                    self.assertIn(fam, families[1:])
                self.assertEqual(artist.get_fontweight(), weight)

            _rgba, png_bytes, missing = _render_rgba_and_png(fig)
            self.assertGreater(len(png_bytes), 1000)
            self.assertEqual(missing, [])

    def test_custom_user_font_settings_preserved_and_restored(self):
        cjk_families = find_matplotlib_cjk_families()
        if not cjk_families:
            self.skipTest("No system CJK font available for matplotlib")

        custom_sans = ["CustomSansFallbackTest", "DejaVu Sans"]
        with matplotlib.rc_context(
            {
                "font.family": ["serif"],
                "font.sans-serif": custom_sans,
                "axes.unicode_minus": False,
            }
        ):
            with matplotlib_cjk_font_context():
                active_family = list(matplotlib.rcParams["font.family"])
                self.assertEqual(active_family[0], "serif")
                for fam in cjk_families:
                    self.assertIn(fam, active_family[1:])
                # font.sans-serif and axes.unicode_minus must remain untouched
                self.assertEqual(list(matplotlib.rcParams["font.sans-serif"]), custom_sans)
                self.assertFalse(matplotlib.rcParams["axes.unicode_minus"])

            # Everything restored cleanly on exit
            self.assertEqual(list(matplotlib.rcParams["font.family"]), ["serif"])
            self.assertEqual(list(matplotlib.rcParams["font.sans-serif"]), custom_sans)
            self.assertFalse(matplotlib.rcParams["axes.unicode_minus"])

    def test_global_rcparams_unchanged_after_plotting(self):
        before_family = list(matplotlib.rcParams["font.family"])
        before_sans = list(matplotlib.rcParams["font.sans-serif"])
        before_minus = matplotlib.rcParams["axes.unicode_minus"]

        segments = [
            {"text": "社区 养老 服务 居民", "variables": {"组别": "甲组"}},
            {"text": "社区 食堂 照护 居民", "variables": {"组别": "乙组"}},
            {"text": "养老 护理 志愿 服务", "variables": {"组别": "丙组"}},
        ]
        table = build_lexical_table(segments, min_freq=1, stopwords=set())
        row_labels, col_labels, mat = lexical_table_by_variable(table, "组别")
        ca_res = correspondence_analysis(mat, row_labels=row_labels, col_labels=col_labels)
        fig_ca = plot_ca(ca_res)

        labels, cooc, doc_freq, freq = cooccurrence(table, min_freq=1)
        sim = similarity_matrix(labels, cooc, doc_freq, len(segments), method="jaccard")
        sim_graph = build_graph(labels, sim, freq, threshold=0.1)
        fig_sim = draw_similarity_graph(sim_graph)

        fig_topics = plot_topic_sizes({"n_topics": 2, "topics": [{"topic": 0, "size": 5}, {"topic": 1, "size": 3}]})
        fig_dist = plot_topic_distribution(["甲组", "乙组"], [0, 1], np.array([[2, 3], [1, 2]]))
        dendro_result = {
            "tree": {
                "indices": [0, 1],
                "chi2": 12.5,
                "children": [
                    {"indices": [0], "chi2": 0.0, "children": None},
                    {"indices": [1], "chi2": 0.0, "children": None},
                ],
            },
            "classes": [
                {"id": 1, "size": 1, "uci_indices": [0], "profile": [{"forme": "社区养老", "valeur": 4.2}]},
                {"id": 2, "size": 1, "uci_indices": [1], "profile": [{"forme": "日本語テスト", "valeur": 3.8}]},
            ],
        }
        fig_dendro = draw_dendrogram(dendro_result)

        for fig in (fig_ca, fig_sim, fig_topics, fig_dist, fig_dendro):
            _render_rgba_and_png(fig)

        self.assertEqual(list(matplotlib.rcParams["font.family"]), before_family)
        self.assertEqual(list(matplotlib.rcParams["font.sans-serif"]), before_sans)
        self.assertEqual(matplotlib.rcParams["axes.unicode_minus"], before_minus)


if __name__ == "__main__":
    unittest.main()
