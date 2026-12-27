# -*- coding: utf-8 -*-

"""Unit tests for qualcoder.irastats.concordance (no GUI)."""

import unittest

from qualcoder.irastats.concordance import concordance, concordance_rows, find_matches
from qualcoder.irastats.errors import AnalysisCancelled


def make_segments():
    return [
        {"text": "Le chat dort sur le canape. Le chat mange.", "document": "doc1", "case": "",
         "codes": ["a"], "variables": {"code": "a"}},
        {"text": "Les chats jouent dehors. Un chien aboie.", "document": "doc2", "case": "c1",
         "codes": ["b"], "variables": {"code": "b"}},
    ]


class TestFindMatches(unittest.TestCase):

    def test_whole_token_only(self):
        matches = find_matches("Le chat dort. Les chats.", "chat")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0][2], "chat")

    def test_case_insensitive_by_default(self):
        self.assertEqual(len(find_matches("Le Chat dort", "chat")), 1)
        self.assertEqual(len(find_matches("Le Chat dort", "chat", ignore_case=False)), 0)

    def test_phrase(self):
        matches = find_matches("le chat dort bien, le chat dort", "chat dort")
        self.assertEqual(len(matches), 2)

    def test_regex(self):
        matches = find_matches("chat chut chien", r"ch[a-z]t", regex=True)
        self.assertEqual([m[2] for m in matches], ["chat", "chut"])

    def test_invalid_regex_raises(self):
        with self.assertRaises(ValueError):
            find_matches("texte", "([", regex=True)

    def test_numbers(self):
        # regression: the number was dropped from the query, so any article matched
        text = "El artículo 27 y el artículo 123, desde 2020."
        self.assertEqual([m[2] for m in find_matches(text, "artículo 27")], ["artículo 27"])
        self.assertEqual([m[2] for m in find_matches(text, "2020")], ["2020"])

    def test_apostrophes(self):
        text = "Je vois l\u2019homme. I don't know. Aujourd\u2019hui."
        for query in ("homme", "l'homme", "don\u2019t", "aujourd'hui"):
            self.assertEqual(len(find_matches(text, query)), 1, query)

    def test_chinese_without_spaces(self):
        self.assertEqual([m[2] for m in find_matches("我们的社区养老服务", "社区")], ["社区"])

    def test_empty_query(self):
        self.assertEqual(find_matches("texte", ""), [])


class TestConcordance(unittest.TestCase):

    def setUp(self):
        self.segments = make_segments()

    def test_hits_with_context(self):
        hits = concordance(self.segments, "chat", context=2)
        self.assertEqual(len(hits), 2)  # "chats" in doc2 is not matched
        hit = hits[0]
        self.assertEqual(hit["match"], "chat")
        self.assertEqual(hit["left"], "Le")
        self.assertEqual(hit["right"], "dort sur")
        self.assertEqual(hit["document"], "doc1")
        self.assertEqual(hit["codes"], ["a"])
        hit2 = hits[1]
        self.assertEqual(hit2["left"], "canape. Le")  # as written in the text
        self.assertEqual(hit2["right"], "mange")

    def test_context_zero(self):
        hits = concordance(self.segments, "mange", context=0)
        self.assertEqual(hits[0]["left"], "")
        self.assertEqual(hits[0]["right"], "")

    def test_case_insensitive(self):
        hits = concordance([{"text": "CHAT dort", "document": "d", "variables": {}}], "chat")
        self.assertEqual(len(hits), 1)
        hits = concordance([{"text": "CHAT dort", "document": "d", "variables": {}}], "chat",
                           ignore_case=False)
        self.assertEqual(hits, [])

    def test_regex_hits(self):
        hits = concordance(self.segments, r"chats?", regex=True)
        self.assertEqual(len(hits), 3)

    def test_regex_inside_a_word(self):
        # regression: the word was repeated in the left context and the next one was missing on the right
        text = "Sigue trabajando mucho y buscando"
        hits = concordance([{"text": text, "document": "d", "variables": {}}], r"ando\b", context=1, regex=True)
        self.assertEqual([(h["left"], h["match"], h["right"]) for h in hits],
                         [("Sigue", "trabajando", "mucho"), ("y", "buscando", "")])

    def test_regex_without_words(self):
        hits = concordance([{"text": "Pues... no sé", "document": "d", "variables": {}}], r"\.\.\.", regex=True)
        self.assertEqual([(h["left"], h["match"], h["right"]) for h in hits], [("Pues", "...", "no sé")])

    def test_sort_left_from_the_word_next_to_the_match(self):
        segments = [{"text": "a casa. b mi casa. c la casa", "document": "d", "variables": {}}]
        hits = concordance(segments, "casa", context=2, sort="left")
        self.assertEqual([h["left"] for h in hits], ["a", "c la", "b mi"])

    def test_zero_width_regex_matches_skipped(self):
        # "x*" matches the empty string at every position: those hits carry no
        # token and must be skipped instead of producing bogus contexts
        hits = concordance([{"text": "abc def", "document": "d", "variables": {}}], r"x*", regex=True)
        self.assertEqual(hits, [])

    def test_sort_right_kwic(self):
        segments = [{"text": "x alpha beta y beta gamma z alpha", "document": "d", "variables": {}}]
        hits = concordance(segments, "beta", context=2, sort="right")
        rights = [h["right"] for h in hits]
        self.assertEqual(rights, ["gamma z", "y beta"])

    def test_sort_match(self):
        segments = [{"text": "bbb aaa bbb", "document": "d", "variables": {}}]
        hits = concordance(segments, r"a+", regex=True, sort="match")
        self.assertEqual([h["match"] for h in hits], ["aaa"])

    def test_decomposed_accents_in_the_query(self):
        segments = [{"text": "la migración forzada"}]
        for regex in (False, True):
            hits = concordance(segments, "migracio\u0301n", regex=regex)
            self.assertEqual([hit["match"] for hit in hits], ["migración"])

    def test_max_results(self):
        hits = concordance(self.segments, r"chats?", regex=True, max_results=2)
        self.assertEqual(len(hits), 2)

    def test_invalid_sort(self):
        with self.assertRaises(ValueError):
            concordance(self.segments, "chat", sort="sideways")

    def test_cancel(self):
        with self.assertRaises(AnalysisCancelled):
            concordance(self.segments, "chat", cancel_check=lambda: True)

    def test_rows(self):
        hits = concordance(self.segments, r"chats?", regex=True, context=1)
        rows = concordance_rows(hits)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0][0], "doc1")
        self.assertEqual(rows[0][3], "chat")
        self.assertEqual(rows[2][0], "doc2")
        self.assertEqual(rows[2][1], "c1")
        self.assertEqual(rows[2][3], "chats")


if __name__ == "__main__":
    unittest.main()
