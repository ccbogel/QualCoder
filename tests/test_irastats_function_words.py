# -*- coding: utf-8 -*-

"""Unit tests for the function words of the lexicometry and the supplementary forms (no GUI)."""

import os
import tempfile
import unittest

from qualcoder.irastats.descstats import descendant_statistics, frequency_rows
from qualcoder.irastats.function_words import FUNCTION_WORDS, load_function_words
from qualcoder.irastats.lexicon import build_lexical_table
from qualcoder.irastats.text import segment_forms, segment_tokens


class TestFunctionWords(unittest.TestCase):

    def test_spanish_list_keeps_content_words_out(self):
        for word in ("trabajo", "trabajar", "tiempo", "país", "días", "empleo", "estado", "vía"):
            self.assertNotIn(word, FUNCTION_WORDS["es"])
        for word in ("el", "de", "que", "haber", "fue", "estaba", "nosotros", "no"):
            self.assertIn(word, FUNCTION_WORDS["es"])

    def test_every_listed_language(self):
        for language in ("es", "fr", "en", "pt", "it", "de"):
            self.assertGreater(len(FUNCTION_WORDS[language]), 100)
        self.assertIn("的", load_function_words("zh"))  # no list of its own: the general one
        self.assertEqual(load_function_words("xx"), set())

    def test_custom_file_and_extra_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "extra.txt")
            with open(path, "w", encoding="utf-8") as file_:
                file_.write("entonces  # filler\n\nbueno\n")
            words = load_function_words("es", extra_words=["Pues"], custom_path=path)
        self.assertTrue({"entonces", "bueno", "pues", "el"} <= words)

    def test_pronouns_contractions_and_auxiliaries_of_each_language(self):
        words = {"es": "nada uno éste muchos vos", "fr": "rien chacun beaucoup est-à-dire",
                 "en": "something there others", "pt": "dele neste disso tudo tem pra",
                 "it": "ciò qualche qualcosa niente durante",
                 "de": "nichts kann viele dies beiden da"}
        for language, listed in words.items():
            self.assertEqual(set(listed.split()) - FUNCTION_WORDS[language], set(), language)

    def test_compounds_of_function_words(self):
        # regression: the questions of every interview in French made "est-ce" an active form
        forms = segment_forms("Est-ce que l'enfant a-t-il peur du porte-monnaie, lui-même ?", language="fr",
                              stopwords=load_function_words("fr"))
        self.assertEqual([form for form, is_function in forms if not is_function], ["enfant", "peur", "porte-monnaie"])

    def test_plural_of_a_content_word_is_not_a_function_word(self):
        # regression: with stemming, "seres humanos" was lost together with the verb "ser"
        cases = {"es": ("Ser migrantes no quita ser seres humanos", {"seres"}),
                 "fr": ("Être libre, les êtres humains", {"êtres"}),
                 "en": ("Being free, human beings", {"beings"})}
        for language, (text, kept) in cases.items():
            segment = {"text": text, "variables": {}}
            table = build_lexical_table([segment], language=language, stem=True, function_words="supplementary")
            self.assertLessEqual(kept, set(table.active_forms), language)
            words = segment_tokens(text, language=language, stopwords=load_function_words(language), stem=True)
            self.assertLessEqual(kept, set(words), language)
        # singular and plural stay together, although their stem is a function word (cos'è)
        words = segment_tokens("Una cosa, due cose", language="it", stopwords=load_function_words("it"), stem=True)
        self.assertEqual(words, ["cosa", "due", "cosa"])

    def test_elision_pieces_are_function_words(self):
        # the tokenizer splits elisions at the apostrophe; the pieces must not become active forms
        cases = {"fr": ("L'homme n'est pas là, c'est jusqu'à demain", {"homme", "là", "demain"}),
                 "en": ("I don't think it's John's car", {"think", "john", "car"}),
                 "it": ("dell'acqua e l'anno", {"acqua", "anno"})}
        for language, (text, active) in cases.items():
            forms = segment_forms(text, language=language, stopwords=load_function_words(language))
            self.assertEqual({form for form, is_function in forms if not is_function}, active, language)


SEGMENTS = [
    {"text": "El trabajo en la obra. Trabajamos de noche en la obra.", "variables": {"g": "a"}},
    {"text": "La familia espera en la casa. La familia manda fotos.", "variables": {"g": "b"}},
]


class TestSupplementaryForms(unittest.TestCase):

    def test_function_words_counted_but_not_active(self):
        removed = build_lexical_table(SEGMENTS, language="es")
        kept = build_lexical_table(SEGMENTS, language="es", function_words="supplementary")
        self.assertEqual(descendant_statistics(kept)["total_occurrences"], 21)  # every word of the texts
        self.assertGreater(21, descendant_statistics(removed)["total_occurrences"])
        self.assertIn("la", kept.supplementary_forms)
        self.assertNotIn("la", kept.active_forms)
        # "trabajo" is a content word, so it stays active (the general list drops it)
        self.assertIn("trabajo", kept.active_forms)
        self.assertNotIn("trabajo", removed.forms)

    def test_frequency_rows_with_type(self):
        table = build_lexical_table(SEGMENTS, language="es", function_words="supplementary")
        types = {row[0]: row[3] for row in frequency_rows(descendant_statistics(table), with_type=True)}
        self.assertEqual(types["la"], "supplementary")
        self.assertEqual(types["familia"], "active")


if __name__ == "__main__":
    unittest.main()
