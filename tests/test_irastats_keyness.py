# -*- coding: utf-8 -*-

"""Unit tests for qualcoder.irastats.keyness (no GUI)."""

import unittest

from qualcoder.irastats.errors import AnalysisCancelled
from qualcoder.irastats.keyness import (
    MEASURES,
    keyness,
    keyness_rows,
    lr_statistic,
    reinert_keyness,
)
from qualcoder.irastats.lexicon import build_lexical_table
from qualcoder.irastats.reinert import build_uci_segments, reinert_from_segments


def make_table():
    segments = [
        {"text": "pomme pomme pomme", "variables": {"code": "a"}},
        {"text": "pomme pomme", "variables": {"code": "a"}},
        {"text": "poire poire poire poire", "variables": {"code": "b"}},
        {"text": "poire", "variables": {"code": "b"}},
    ]
    return build_lexical_table(segments)


class TestLrStatistic(unittest.TestCase):

    def test_perfect_association(self):
        # [[3, 0], [0, 3]]: G^2 = 2 * (3 ln(3/1.5) + 3 ln(3/1.5)) = 12 ln 2
        self.assertAlmostEqual(lr_statistic(3, 0, 0, 3), 12 * 0.6931471805599453)

    def test_independence(self):
        self.assertAlmostEqual(lr_statistic(1, 1, 1, 1), 0.0)

    def test_degenerate(self):
        self.assertEqual(lr_statistic(0, 0, 0, 0), 0.0)
        self.assertEqual(lr_statistic(5, 0, 0, 0), 0.0)


class TestKeyness(unittest.TestCase):

    def setUp(self):
        self.table = make_table()

    def test_measures_accepted(self):
        self.assertEqual(set(MEASURES), {"chi2", "lr", "frequency", "docprop"})
        for measure in MEASURES:
            result = keyness(self.table, "code", measure=measure)
            self.assertEqual(result["measure"], measure)
            self.assertEqual(len(result["groups"]), 2)

    def test_unknown_measure_raises(self):
        with self.assertRaises(ValueError):
            keyness(self.table, "code", measure="pmi")

    def test_chi2_values(self):
        result = keyness(self.table, "code", measure="chi2", max_p=None)
        rows = {g["modalite"]: {r["forme"]: r for r in g["rows"]} for g in result["groups"]}
        # pomme: a=5 in "a", b=0, c=0, d=5 (poire x5 in "b"), N=10
        # chi2 = 10 * (5*5)^2 / (5*5*5*5) = 10
        self.assertAlmostEqual(rows["a"]["pomme"]["valeur"], 10.0)
        self.assertEqual(rows["a"]["pomme"]["signe"], 1)
        self.assertIsNotNone(rows["a"]["pomme"]["p"])
        self.assertEqual(rows["b"]["pomme"]["signe"], -1)
        self.assertEqual(rows["b"]["poire"]["signe"], 1)

    def test_lr_positive_and_p(self):
        result = keyness(self.table, "code", measure="lr", max_p=None)
        rows = {g["modalite"]: {r["forme"]: r for r in g["rows"]} for g in result["groups"]}
        self.assertGreater(rows["a"]["pomme"]["valeur"], 0)
        self.assertIsNotNone(rows["a"]["pomme"]["p"])

    def test_frequency_measure(self):
        result = keyness(self.table, "code", measure="frequency")
        rows = {g["modalite"]: {r["forme"]: r for r in g["rows"]} for g in result["groups"]}
        self.assertEqual(rows["a"]["pomme"]["valeur"], 5.0)
        self.assertIsNone(rows["a"]["pomme"]["p"])

    def test_docprop_measure(self):
        result = keyness(self.table, "code", measure="docprop")
        rows = {g["modalite"]: {r["forme"]: r for r in g["rows"]} for g in result["groups"]}
        # pomme in all 2 segments of "a" (p_in = 1) and in 0 of "b" (p_out = 0)
        self.assertAlmostEqual(rows["a"]["pomme"]["valeur"], 1.0)
        self.assertEqual(rows["a"]["pomme"]["signe"], 1)
        self.assertAlmostEqual(rows["b"]["pomme"]["valeur"], -1.0)

    def test_max_p_filter(self):
        # chi2 = 9 -> p ~ 0.0027 <= 0.05 kept; with max_p = 0.001 all dropped
        result = keyness(self.table, "code", measure="chi2", max_p=0.001)
        self.assertTrue(all(not g["rows"] for g in result["groups"]))
        result = keyness(self.table, "code", measure="chi2", max_p=0.05)
        self.assertTrue(any(g["rows"] for g in result["groups"]))

    def test_n_terms_and_negative(self):
        segments = [{"text": " ".join(["alpha"] * (i + 1) + ["beta"] * (5 - i)),
                     "variables": {"code": "a" if i % 2 == 0 else "b"}} for i in range(6)]
        table = build_lexical_table(segments)
        result = keyness(table, "code", measure="chi2", n_terms=1, show_negative=True, max_p=None)
        for group in result["groups"]:
            pos = [r for r in group["rows"] if r["signe"] > 0]
            neg = [r for r in group["rows"] if r["signe"] < 0]
            self.assertLessEqual(len(pos), 1)
            self.assertLessEqual(len(neg), 1)
        result_no_neg = keyness(table, "code", measure="chi2", n_terms=1, show_negative=False, max_p=None)
        for group in result_no_neg["groups"]:
            self.assertTrue(all(r["signe"] >= 0 for r in group["rows"]))

    def test_strongest_negative_forms_first(self):
        # regression: the least under-represented forms were shown first
        rng_counts = {"uno": (30, 1), "dos": (20, 5), "tres": (12, 9), "cuatro": (2, 40), "cinco": (1, 9)}
        segments = [{"text": " ".join(f"{word} " * count for word, count in zip(rng_counts, counts)),
                     "variables": {"code": code}} for code, counts in zip("ab", zip(*rng_counts.values()))]
        table = build_lexical_table(segments, language="xx")
        for measure in ("chi2", "lr"):
            group = keyness(table, "code", measure=measure, max_p=None)["groups"][1]
            negative = [r["valeur"] for r in group["rows"] if r["signe"] < 0]
            self.assertGreaterEqual(len(negative), 2)
            self.assertEqual(negative, sorted(negative, reverse=True))
            self.assertEqual(next(r["forme"] for r in group["rows"] if r["signe"] < 0), "uno")

    def test_rows_layout(self):
        result = keyness(self.table, "code", measure="chi2", max_p=None)
        rows = keyness_rows(result)
        self.assertEqual(len(rows), sum(len(g["rows"]) for g in result["groups"]))
        self.assertEqual(len(rows[0]), 6)  # modalite, forme, frequence, valeur, signe, p

    def test_cancel(self):
        with self.assertRaises(AnalysisCancelled):
            keyness(self.table, "code", cancel_check=lambda: True)


class TestReinertKeyness(unittest.TestCase):

    def test_classes_keyness(self):
        # two well separated vocabularies -> the Reinert classification should
        # find 2 classes and the keyness should attribute the right forms
        texts = (["chat chien animal felin" ] * 8) + (["voiture moteur route" ] * 8)
        segments = [{"text": t, "variables": {}} for t in texts]
        uci_segments = build_uci_segments(segments, size=10)
        table = build_lexical_table(uci_segments, min_freq=2)
        result = reinert_from_segments(segments, size=10, min_freq=2, max_classes=2)
        self.assertGreaterEqual(result["n_classes"], 2)
        key = reinert_keyness(table, result, measure="chi2", max_p=None)
        self.assertEqual(key["variable"], "classe")
        self.assertEqual([g["modalite"] for g in key["groups"]], ["Class 1", "Class 2"])
        all_rows = [r for g in key["groups"] for r in g["rows"] if r["signe"] > 0]
        forms = {r["forme"] for r in all_rows}
        self.assertTrue({"chat", "voiture"} & forms)
        # signs are consistent: over-represented rows are signed +1
        for g in key["groups"]:
            for r in g["rows"]:
                self.assertIn(r["signe"], (-1, 0, 1))
                if r["signe"] > 0:
                    self.assertGreaterEqual(r["valeur"], 0)

    def test_mismatched_result_raises(self):
        table = make_table()
        with self.assertRaises(ValueError):
            reinert_keyness(table, {"class_of_uci": [1, 2, 3]})


class TestReinertKeynessUnclassified(unittest.TestCase):

    def test_unclassified_units_are_left_out(self):
        segments = [{"text": text, "variables": {}} for text in ("chat chien", "chat chien", "voiture route",
                                                                 "voiture route", "chat voiture")]
        table = build_lexical_table(segments, language="xx")
        key = reinert_keyness(table, {"class_of_uci": [1, 1, 2, 2, 0]}, max_p=None)
        self.assertEqual([(g["modalite"], g["n_segments"]) for g in key["groups"]], [("Class 1", 2), ("Class 2", 2)])
        self.assertEqual({r["forme"]: r["frequence"] for r in key["groups"][0]["rows"]}["chat"], 2)


if __name__ == "__main__":
    unittest.main()
