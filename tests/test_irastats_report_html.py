# -*- coding: utf-8 -*-

"""Unit tests for qualcoder.irastats.report_html (no GUI)."""

import unittest

from qualcoder.irastats.descstats import descendant_statistics
from qualcoder.irastats.lexicon import build_lexical_table
from qualcoder.irastats.report_html import (
    descstats_html,
    specificites_html,
    statistics_html,
)
from qualcoder.irastats.specificites import specificities


def make_stats():
    segments = [
        {"text": "pomme pomme", "variables": {"code": "a"}},
        {"text": "pomme", "variables": {"code": "a"}},
        {"text": "poire poire poire", "variables": {"code": "b"}},
    ]
    table = build_lexical_table(segments)
    stats = descendant_statistics(table, variable="code")
    results = specificities(table, "code")
    return table, stats, results


class TestReportHtml(unittest.TestCase):

    def test_descstats_html_has_definitions_and_category(self):
        _, stats, _ = make_stats()
        html = descstats_html(stats, variable="code")
        self.assertIn("Definitions", html)
        self.assertIn("Category", html)
        self.assertNotIn("Modality", html)

    def test_specificites_html_uses_category(self):
        table, _, results = make_stats()
        html = specificites_html(results, variable="code")
        self.assertIn("Category", html)
        self.assertNotIn("Modality", html)

    def test_statistics_html_combines_both_reports(self):
        _, stats, results = make_stats()
        html = statistics_html(stats, results, variable="code", p_threshold=0.05)
        # one single page containing both sections
        self.assertEqual(html.count("<html>"), 1)
        self.assertEqual(html.count("<h1>"), 1)
        self.assertIn("Text statistics", html)
        self.assertIn("Specificities (chi-square)", html)

    def test_statistics_html_without_variable(self):
        _, stats, _ = make_stats()
        html = statistics_html(stats, None, variable=None)
        self.assertIn("Text statistics", html)
        self.assertIn("Select a partition variable", html)
        self.assertNotIn("Specificities (chi-square)", html)


class TestScreenReport(unittest.TestCase):

    def test_variable_without_significant_forms(self):
        # regression: the report asked for a variable that was already selected
        _, stats, _ = make_stats()
        html = statistics_html(stats, [], variable="code")
        self.assertIn("No form reaches the probability threshold", html)
        self.assertNotIn("Select a partition variable", html)

    def test_method_in_the_report(self):
        table, stats, _ = make_stats()
        results = specificities(table, "code", p_threshold=None, method="hypergeometric")
        html = statistics_html(stats, results, variable="code", p_threshold=1.0, method="hypergeometric")
        self.assertIn("hypergeometric (Lafon)", html)
        self.assertNotIn("Specificities (chi-square)", html)

    def test_rows_shown_on_the_screen(self):
        segments = [{"text": " ".join(f"w{i}" for i in range(50)), "variables": {}}]
        stats = descendant_statistics(build_lexical_table(segments, language="xx"))
        html = statistics_html(stats, max_rows=10)
        self.assertEqual(html.count("<td>1</td>"), 20)  # 10 frequencies and 10 hapax
        self.assertIn("First 10 of 50 rows", html)
        self.assertNotIn("First 10", statistics_html(stats))

    def test_headers_are_readable_on_a_dark_background(self):
        _, stats, results = make_stats()
        self.assertIn("th{background:#ddd;color:#000;}", statistics_html(stats, results, variable="code"))
        self.assertNotEqual(statistics_html(stats, dark=True), statistics_html(stats))


if __name__ == "__main__":
    unittest.main()
