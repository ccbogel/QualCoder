# -*- coding: utf-8 -*-

"""Unit tests for qualcoder.irastats.ca (no GUI; matplotlib Figure without backend)."""

import unittest

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg

from qualcoder.irastats.ca import (
    chart_label,
    ca_coordinate_rows,
    correspondence_analysis,
    indicator_matrix,
    lexical_table_by_variable,
    mca_modality_rows,
    multiple_correspondence_analysis,
    plot_ca,
    plot_mca,
)
from qualcoder.irastats.errors import AnalysisCancelled
from qualcoder.irastats.lexicon import build_lexical_table


class TestCorrespondenceAnalysis(unittest.TestCase):

    def test_symmetric_2x2(self):
        # [[10, 5], [5, 10]]: chi2 = 10/3, N = 30, inertia = chi2/N = 1/9
        result = correspondence_analysis(np.array([[10, 5], [5, 10]]),
                                         row_labels=["r1", "r2"], col_labels=["c1", "c2"])
        self.assertAlmostEqual(result["inertia"], (10 / 3) / 30)
        self.assertAlmostEqual(result["eigenvalues"][0], (10 / 3) / 30)
        self.assertAlmostEqual(result["percent"][0], 100.0)
        # the two rows are symmetric on opposite sides of axis 1 (SVD sign is arbitrary)
        self.assertAlmostEqual(result["row_coords"][0, 0], -result["row_coords"][1, 0])
        self.assertAlmostEqual(abs(result["row_coords"][0, 0]), 1 / 3)
        # all inertia on axis 1 -> cos2 = 1
        self.assertAlmostEqual(result["row_cos2"][0, 0], 1.0)
        self.assertAlmostEqual(result["row_contrib"][0, 0], 0.5)

    def test_inertia_equals_chi2_over_n(self):
        M = np.array([[4, 1, 0], [1, 3, 2], [0, 2, 5]])
        result = correspondence_analysis(M)
        n = M.sum()
        row = M.sum(axis=1)
        col = M.sum(axis=0)
        expected = 0.0
        for i in range(3):
            for j in range(3):
                exp = row[i] * col[j] / n
                expected += (M[i, j] - exp) ** 2 / exp
        expected /= n
        self.assertAlmostEqual(result["inertia"], expected)
        self.assertAlmostEqual(result["eigenvalues"].sum(), expected)
        # at most min(n,m)-1 = 2 non-zero eigenvalues
        self.assertLessEqual(np.count_nonzero(result["eigenvalues"] > 1e-12), 2)

    def test_zero_rows_dropped(self):
        result = correspondence_analysis(np.array([[0, 0], [3, 4]]), row_labels=["empty", "full"])
        self.assertEqual(result["row_labels"], ["full"])

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            correspondence_analysis(np.zeros((2, 2)))

    def test_coordinate_rows(self):
        result = correspondence_analysis(np.array([[10, 5], [5, 10]]), row_labels=["r1", "r2"])
        rows = ca_coordinate_rows(result, n_axes=1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0], "r1")
        self.assertEqual(rows[0][1], 15)

    def test_plot_single_column_no_indexerror(self):
        # a 1-column table has a single axis; plotting axes (0, 1) must not raise
        result = correspondence_analysis(np.array([[5], [3], [1]]), row_labels=["a", "b", "c"],
                                         col_labels=["only"])
        fig = plot_ca(result, axes=(0, 1))
        self.assertEqual(len(fig.axes), 1)

    def test_plot(self):
        result = correspondence_analysis(np.array([[10, 5], [5, 10]]), row_labels=["r1", "r2"],
                                         col_labels=["c1", "c2"])
        fig = plot_ca(result, axes=(0, 1), top_forms=10)
        self.assertEqual(len(fig.axes), 1)

    def test_two_categories_have_a_single_axis(self):
        # regression: a second axis made of rounding residues put every point on a line
        result = correspondence_analysis(np.array([[10, 5], [5, 10], [1, 7]]), row_labels=["a", "b", "c"],
                                         col_labels=["x", "y"])
        self.assertEqual(result["row_coords"].shape, (3, 1))
        self.assertEqual(len(result["eigenvalues"]), 1)
        axes = plot_ca(result).axes[0]
        self.assertEqual(list(axes.get_yticks()), [])

    def test_first_axes_only(self):
        rng = np.random.default_rng(0)
        table = rng.poisson(0.3, size=(260, 230)) + rng.poisson(1, size=(260, 1)) * (rng.random((260, 230)) < 0.2)
        some = correspondence_analysis(table, n_axes=5)
        every = correspondence_analysis(table)
        self.assertEqual(some["row_coords"].shape[1], 5)
        self.assertAlmostEqual(some["inertia"], every["inertia"])
        for key in ("eigenvalues", "percent", "cumulative"):
            np.testing.assert_allclose(some[key], every[key][:5], atol=1e-7)
        for key in ("row_contrib", "col_contrib", "row_cos2", "col_cos2"):
            np.testing.assert_allclose(some[key], every[key][:, :5], atol=1e-5)
        np.testing.assert_allclose(abs(some["col_coords"]), abs(every["col_coords"][:, :5]), atol=1e-4)

    def test_first_axes_of_repeated_segments(self):
        # regression: with a few different segments, the axes were wrong
        table = np.repeat(np.random.default_rng(0).random((290, 20)) < 0.1, 20, axis=1)
        np.testing.assert_allclose(correspondence_analysis(table, n_axes=10)["eigenvalues"],
                                   correspondence_analysis(table)["eigenvalues"][:10], atol=1e-7)


class TestChartLabels(unittest.TestCase):

    def test_money_ranges_are_drawn_as_written(self):
        # regression: matplotlib read "$5,000 a $10,000" as a formula, and could not draw "$_a_b$"
        labels = ["$5,000 a $10,000", "$_a_b$"]
        figure = plot_ca(correspondence_analysis(np.array([[3, 1], [1, 4], [2, 2]]), col_labels=labels))
        FigureCanvasAgg(figure).draw()
        self.assertLessEqual({chart_label(label) for label in labels},
                             {text.get_text() for text in figure.axes[0].texts})


class TestLexicalTableByVariable(unittest.TestCase):

    def test_segments_without_value_are_left_out(self):
        segments = [{"text": "chat", "variables": {"v": "a"}}, {"text": "chien", "variables": {"v": ""}},
                    {"text": "chat", "variables": {}}]
        _rows, col_labels, matrix = lexical_table_by_variable(build_lexical_table(segments), "v")
        self.assertEqual(col_labels, ["a"])
        self.assertEqual(matrix.sum(), 1)

    def test_aggregation(self):
        segments = [
            {"text": "chat chien", "variables": {"code": "a"}},
            {"text": "chat", "variables": {"code": "a"}},
            {"text": "poisson", "variables": {"code": "b"}},
        ]
        table = build_lexical_table(segments)
        row_labels, col_labels, matrix = lexical_table_by_variable(table, "code")
        self.assertEqual(col_labels, ["a", "b"])
        self.assertEqual(sorted(row_labels), ["chat", "chien", "poisson"])
        dense = matrix.toarray()
        idx = {label: i for i, label in enumerate(row_labels)}
        self.assertEqual(dense[idx["chat"], 0], 2)
        self.assertEqual(dense[idx["chat"], 1], 0)
        self.assertEqual(dense[idx["poisson"], 1], 1)
        # CA runs on the aggregated matrix; inertia = chi2 of the table / N
        result = correspondence_analysis(matrix, row_labels=row_labels, col_labels=col_labels)
        self.assertEqual(result["col_labels"], ["a", "b"])
        n = dense.sum()
        row = dense.sum(axis=1)
        col = dense.sum(axis=0)
        expected = 0.0
        for i in range(dense.shape[0]):
            for j in range(dense.shape[1]):
                exp = row[i] * col[j] / n
                expected += (dense[i, j] - exp) ** 2 / exp
        self.assertAlmostEqual(result["inertia"], expected / n)


class TestIndicatorMatrix(unittest.TestCase):

    def test_shape_and_labels(self):
        segments = [
            {"text": "a", "document": "d1", "variables": {"sexe": "F", "ville": "Paris"}},
            {"text": "b", "document": "d2", "variables": {"sexe": "M", "ville": "Lyon"}},
            {"text": "c", "document": "d3", "variables": {"sexe": "F", "ville": ""}},
        ]
        row_labels, col_labels, matrix, col_variable = indicator_matrix(segments, ["sexe", "ville"])
        self.assertEqual(row_labels, ["d1", "d2", "d3"])
        self.assertEqual(col_labels, ["sexe=F", "sexe=M", "ville=Lyon", "ville=Paris"])
        self.assertEqual(col_variable, ["sexe", "sexe", "ville", "ville"])
        dense = matrix.toarray()
        # each segment has one 1 per non-empty variable
        self.assertEqual(dense[0].sum(), 2)
        self.assertEqual(dense[1].sum(), 2)
        self.assertEqual(dense[2].sum(), 1)
        self.assertEqual(dense[2, col_labels.index("sexe=F")], 1)

    def test_min_count_filters_rare_modalities(self):
        segments = [{"text": "t", "document": f"d{i}", "variables": {"v": "rare" if i == 0 else "common"}}
                    for i in range(4)]
        _, col_labels, matrix, _ = indicator_matrix(segments, ["v"], min_count=2)
        self.assertEqual(col_labels, ["v=common"])
        self.assertEqual(matrix.toarray().sum(), 3)


class TestMultipleCorrespondenceAnalysis(unittest.TestCase):

    def make_segments(self):
        # two perfectly associated binary variables
        data = [("F", "Paris"), ("F", "Paris"), ("M", "Lyon"), ("M", "Lyon")]
        return [{"text": f"t{i}", "document": f"d{i}", "variables": {"sexe": s, "ville": v}}
                for i, (s, v) in enumerate(data)]

    def test_perfect_association_single_axis(self):
        result = multiple_correspondence_analysis(self.make_segments(), ["sexe", "ville"])
        # 4 modalities, Q = 2 variables: total inertia of the indicator CA is (m-Q)/Q
        self.assertAlmostEqual(result["inertia"], (4 - 2) / 2)
        # all inertia on the first axis (perfect association), as in prince
        self.assertAlmostEqual(result["eigenvalues"][0], 1.0)
        self.assertAlmostEqual(result["percent"][0], 100.0)
        self.assertEqual(result["n_variables"], 2)
        self.assertEqual(result["col_labels"], ["sexe=F", "sexe=M", "ville=Lyon", "ville=Paris"])
        self.assertEqual(result["col_variable"], ["sexe", "sexe", "ville", "ville"])
        self.assertEqual(len(result["individual_labels"]), 4)

    def test_modalities_opposed_on_first_axis(self):
        result = multiple_correspondence_analysis(self.make_segments(), ["sexe", "ville"])
        labels = result["col_labels"]
        f_sexe = result["col_coords"][labels.index("sexe=F"), 0]
        m_sexe = result["col_coords"][labels.index("sexe=M"), 0]
        self.assertAlmostEqual(f_sexe, -m_sexe)
        # identical variables project on the same point
        f_ville = result["col_coords"][labels.index("ville=Paris"), 0]
        self.assertAlmostEqual(f_sexe, f_ville)

    def test_inertia_formula_general(self):
        # 3 binary variables: m = 6 modalities, Q = 3 -> inertia = (m - Q) / Q = 1
        data = [("a", "x", "u"), ("a", "x", "v"), ("b", "y", "u"), ("b", "y", "v"), ("b", "y", "v")]
        segments = [{"text": f"t{i}", "document": f"d{i}",
                     "variables": {"v1": a, "v2": b, "v3": c}} for i, (a, b, c) in enumerate(data)]
        result = multiple_correspondence_analysis(segments, ["v1", "v2", "v3"])
        m = len(result["col_labels"])
        self.assertEqual(m, 6)
        self.assertAlmostEqual(result["inertia"], (m - 3) / 3)
        self.assertAlmostEqual(result["eigenvalues"].sum(), result["inertia"])

    def test_modality_rows(self):
        result = multiple_correspondence_analysis(self.make_segments(), ["sexe", "ville"])
        rows = mca_modality_rows(result, n_axes=1)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0][0], "sexe=F")
        self.assertEqual(rows[0][1], "sexe")
        self.assertEqual(rows[0][2], 2)  # freq of the modality

    def test_cancel(self):
        with self.assertRaises(AnalysisCancelled):
            multiple_correspondence_analysis(self.make_segments(), ["sexe", "ville"], cancel_check=lambda: True)

    def test_no_variable_raises(self):
        with self.assertRaises(ValueError):
            multiple_correspondence_analysis(self.make_segments(), [])

    def test_plot(self):
        result = multiple_correspondence_analysis(self.make_segments(), ["sexe", "ville"])
        fig = plot_mca(result, axes=(0, 1))
        self.assertEqual(len(fig.axes), 1)


if __name__ == "__main__":
    unittest.main()
