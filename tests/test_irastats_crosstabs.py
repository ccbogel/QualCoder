# -*- coding: utf-8 -*-

"""Unit tests for qualcoder.irastats.crosstabs (no GUI)."""

import unittest

import numpy as np
from scipy.stats import chi2 as chi2_dist

from qualcoder.irastats.crosstabs import (
    chi2_test,
    contingency_table,
    crosstab,
    crosstab_rows,
    frequency_table,
    frequency_table_rows,
    is_paired_2x2,
    mcnemar_test,
)


def make_segments():
    # 6 segments: sexe x ville
    data = [
        ("F", "Paris"), ("F", "Paris"), ("F", "Lyon"),
        ("M", "Paris"), ("M", "Lyon"), ("M", "Lyon"),
    ]
    return [{"text": f"texte {i}", "document": f"doc{i}", "case": "",
             "variables": {"sexe": sexe, "ville": ville}}
            for i, (sexe, ville) in enumerate(data)]


class TestFrequencyTable(unittest.TestCase):

    def test_counts_and_percentages(self):
        table = frequency_table(make_segments(), "sexe")
        self.assertEqual(len(table), 2)
        by_mod = {row["modalite"]: row for row in table}
        self.assertEqual(by_mod["F"]["effectif"], 3)
        self.assertEqual(by_mod["M"]["effectif"], 3)
        self.assertAlmostEqual(by_mod["F"]["pourcentage"], 50.0)

    def test_sorted_by_count_then_alpha(self):
        segments = [{"text": "t", "variables": {"v": v}} for v in ["b", "a", "a", "c", "a"]]
        table = frequency_table(segments, "v")
        self.assertEqual([row["modalite"] for row in table], ["a", "b", "c"])

    def test_empty_values_skipped(self):
        segments = [{"text": "t", "variables": {"v": ""}}, {"text": "t", "variables": {"v": "x"}}]
        table = frequency_table(segments, "v")
        self.assertEqual([row["modalite"] for row in table], ["x"])

    def test_rows(self):
        rows = frequency_table_rows(frequency_table(make_segments(), "ville"))
        self.assertEqual(rows[0], ["Lyon", 3, 50.0])


class TestContingencyTable(unittest.TestCase):

    def test_matrix(self):
        row_labels, col_labels, matrix = contingency_table(make_segments(), "sexe", "ville")
        self.assertEqual(row_labels, ["F", "M"])
        self.assertEqual(col_labels, ["Lyon", "Paris"])
        self.assertEqual(matrix.tolist(), [[1, 2], [2, 1]])


class TestChi2Test(unittest.TestCase):

    def test_known_value(self):
        # [[10, 5], [5, 10]]: chi2 = 10/3, df = 1
        result = chi2_test(np.array([[10, 5], [5, 10]]))
        self.assertAlmostEqual(result["chi2"], 10 / 3)
        self.assertEqual(result["df"], 1)
        self.assertAlmostEqual(result["p"], chi2_dist.sf(10 / 3, df=1))
        self.assertEqual(result["n"], 30)
        self.assertAlmostEqual(result["cramers_v"], np.sqrt((10 / 3) / 30))

    def test_no_correction_by_default(self):
        # with Yates correction a 2x2 table would give a smaller chi2
        result = chi2_test(np.array([[10, 5], [5, 10]]), correction=True)
        self.assertLess(result["chi2"], 10 / 3)

    def test_independence(self):
        result = chi2_test(np.array([[5, 5], [5, 5]]))
        self.assertAlmostEqual(result["chi2"], 0.0)
        self.assertAlmostEqual(result["p"], 1.0)

    def test_degenerate(self):
        result = chi2_test(np.array([[3, 4]]))
        self.assertEqual(result["p"], 1.0)
        self.assertEqual(result["df"], 0)
        result = chi2_test(np.zeros((2, 2)))
        self.assertEqual(result["chi2"], 0.0)

    def test_zero_rows_and_cols_dropped(self):
        # [[0, 0], [1, 2]]: the zero row must not make scipy raise; the test
        # falls back to the degenerate result (fewer than 2 usable columns)
        result = chi2_test(np.array([[0, 0], [1, 2]]))
        self.assertEqual(result["p"], 1.0)
        self.assertEqual(result["df"], 0)
        # [[0, 2], [1, 3]]: zero cell but no zero row/col sum -> valid test
        result = chi2_test(np.array([[0, 2], [1, 3]]))
        self.assertEqual(result["df"], 1)
        self.assertGreater(result["chi2"], 0.0)


class TestMcNemar(unittest.TestCase):

    def test_without_correction(self):
        # [[8, 2], [5, 5]]: discordant b=2, c=5 -> chi2 = 9/7
        result = mcnemar_test(np.array([[8, 2], [5, 5]]), correction=False)
        self.assertAlmostEqual(result["chi2"], 9 / 7)
        self.assertAlmostEqual(result["p"], chi2_dist.sf(9 / 7, df=1))
        self.assertEqual(result["n_pairs"], 7)

    def test_with_correction(self):
        result = mcnemar_test(np.array([[8, 2], [5, 5]]), correction=True)
        self.assertAlmostEqual(result["chi2"], (abs(2 - 5) - 1) ** 2 / 7)

    def test_no_discordant_pairs(self):
        result = mcnemar_test(np.array([[8, 0], [0, 5]]))
        self.assertEqual(result["chi2"], 0.0)
        self.assertEqual(result["p"], 1.0)

    def test_requires_2x2(self):
        with self.assertRaises(ValueError):
            mcnemar_test(np.array([[1, 2, 3], [4, 5, 6]]))


class TestCrosstab(unittest.TestCase):

    def test_full_result(self):
        result = crosstab(make_segments(), "sexe", "ville")
        self.assertEqual(result["total"], 6)
        self.assertEqual(result["row_totals"].tolist(), [3, 3])
        self.assertEqual(result["col_totals"].tolist(), [3, 3])
        self.assertAlmostEqual(result["cell_percent"][0, 0], 100 * 1 / 6)
        self.assertAlmostEqual(result["row_percent"][0, 0], 100 / 3)
        self.assertAlmostEqual(result["col_percent"][0, 0], 100 / 3)
        self.assertIn("chi2", result)
        # [[1, 2], [2, 1]]: chi2 = N*(ad-bc)^2/((a+b)(c+d)(a+c)(b+d)) = 6*9/81 = 2/3
        self.assertAlmostEqual(result["chi2"]["chi2"], 2 / 3)

    def test_rows_layout(self):
        rows = crosstab_rows(crosstab(make_segments(), "sexe", "ville"))
        self.assertEqual(rows[0], ["", "Lyon", "Paris", "total"])
        self.assertEqual(rows[1], ["F", 1, 2, 3])
        self.assertEqual(rows[3], ["total", 3, 3, 6])
        self.assertEqual(rows[4][0], "chi2")
        self.assertEqual(rows[6][0], "p")


class TestPairedTable(unittest.TestCase):

    def test_same_two_categories(self):
        segments = [{"text": "t", "variables": {"before": b, "after": a, "sexe": s}}
                    for b, a, s in (("no", "yes", "F"), ("yes", "yes", "M"), ("no", "no", "F"))]
        self.assertTrue(is_paired_2x2(crosstab(segments, "before", "after")))
        self.assertFalse(is_paired_2x2(crosstab(segments, "before", "sexe")))


if __name__ == "__main__":
    unittest.main()
