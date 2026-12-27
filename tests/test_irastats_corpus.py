# -*- coding: utf-8 -*-

"""Unit tests for qualcoder.irastats.corpus (pure Python, no GUI)."""

import sqlite3
import unittest

from qualcoder.irastats.corpus import (
    available_variables,
    build_case_segments,
    build_coded_segments,
    build_corpus_segments,
    build_document_segments,
    build_segments,
    project_variables,
    variable_values,
)
from qualcoder.irastats.reinert import build_uci_segments


SCHEMA = """
CREATE TABLE source (id integer primary key, name text, fulltext text, mediapath text);
CREATE TABLE code_name (cid integer primary key, name text);
CREATE TABLE code_text (ctid integer primary key, cid integer, fid integer, seltext text,
                        pos0 integer, pos1 integer, owner text);
CREATE TABLE cases (caseid integer primary key, name text);
CREATE TABLE case_text (id integer primary key, caseid integer, fid integer, pos0 integer, pos1 integer);
CREATE TABLE attribute (attrid integer primary key, name text, attr_type text, value text, id integer);
CREATE TABLE attribute_type (name text primary key, caseOrFile text);
"""


def make_conn():
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    conn.executescript("""
        INSERT INTO source VALUES (1, 'doc1.txt', 'le chat mange. le chien dort.', NULL);
        INSERT INTO source VALUES (2, 'doc2.txt', 'le poisson nage.', 'docs:pdf');
        INSERT INTO code_name VALUES (1, 'alpha'), (2, 'beta');
        INSERT INTO code_text VALUES (1, 1, 1, 'le chat mange', 0, 14, 'bob'),
                                (2, 2, 1, 'le chat mange', 0, 14, 'bob'),
                                (3, 1, 2, 'le poisson', 0, 10, 'bob');
        INSERT INTO cases VALUES (1, 'caseA'), (2, 'caseB');
        INSERT INTO case_text VALUES (1, 1, 1, 0, 20), (2, 2, 1, 0, 20);
        INSERT INTO attribute VALUES (1, 'lang', 'file', 'fr', 1);
        INSERT INTO attribute VALUES (2, 'sexe', 'case', 'F', 1);
        INSERT INTO attribute VALUES (3, 'sexe', 'case', 'M', 2);
        INSERT INTO attribute_type VALUES ('lang', 'file'), ('sexe', 'case'), ('empty', 'case');
    """)
    return conn


class TestBuildCodedSegments(unittest.TestCase):

    def setUp(self):
        self.conn = make_conn()

    def tearDown(self):
        self.conn.close()

    def test_segments_grouped_by_location(self):
        segments = build_coded_segments(self.conn)
        self.assertEqual(len(segments), 2)
        first = segments[0]
        self.assertEqual(first["kind"], "coded")
        self.assertEqual(first["document"], "doc1.txt")
        self.assertEqual(first["text"], "le chat mange")
        self.assertEqual(sorted(first["codes"]), ["alpha", "beta"])
        self.assertEqual(first["variables"]["code"], "alpha + beta")

    def test_case_and_attributes_attached(self):
        segments = build_coded_segments(self.conn)
        first = segments[0]
        self.assertEqual(first["case"], "caseA")
        self.assertEqual(first["variables"]["case"], "caseA")
        self.assertEqual(first["variables"]["file:lang"], "fr")
        self.assertEqual(first["variables"]["case:sexe"], "F")
        # Segment of doc2 is not in any case
        second = segments[1]
        self.assertEqual(second["case"], "")
        self.assertNotIn("case:sexe", second["variables"])

    def test_file_filter(self):
        segments = build_coded_segments(self.conn, file_ids=[2])
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["document"], "doc2.txt")

    def test_code_filter(self):
        segments = build_coded_segments(self.conn, code_ids=[2])
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["codes"], ["beta"])

    def test_case_filter(self):
        # caseA covers doc1 only, so the doc2 segment is excluded
        segments = build_coded_segments(self.conn, case_ids=[1])
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["document"], "doc1.txt")

    def test_case_filter_picks_the_selected_case_attributes(self):
        # doc1 belongs to both caseA and caseB: selecting only caseB must attach
        # caseB and its attributes, not caseA's
        segments = build_coded_segments(self.conn, case_ids=[2])
        self.assertEqual(segments[0]["case"], "caseB")
        self.assertEqual(segments[0]["variables"]["case:sexe"], "M")
        self.assertNotIn("caseA", str(segments[0]["variables"]))
        # without a filter, the first case by caseid wins (caseA)
        segments = build_coded_segments(self.conn)
        self.assertEqual(segments[0]["case"], "caseA")
        self.assertEqual(segments[0]["variables"]["case:sexe"], "F")

    def test_owner_filter(self):
        segments = build_coded_segments(self.conn, owner="nobody")
        self.assertEqual(segments, [])

    def test_owners_filter_excludes_hidden_coders(self):
        self.conn.executescript(
            "INSERT INTO code_text VALUES (4, 1, 1, 'le chien dort', 15, 28, 'eve');")
        self.assertEqual(len(build_coded_segments(self.conn)), 3)
        visible = build_coded_segments(self.conn, owners=["bob"])
        self.assertEqual(len(visible), 2)
        self.assertTrue(all("eve" not in s["codes"] for s in visible))

    def test_overlapping_segments_merged_and_counted_once(self):
        # regression: overlapping coded spans used to be counted several times
        self.conn.executescript(
            "INSERT INTO code_text VALUES (4, 2, 1, 'chat mange. le chien', 3, 20, 'bob');")
        segments = build_coded_segments(self.conn)
        doc1 = [s for s in segments if s["fid"] == 1]
        self.assertEqual(len(doc1), 1)
        self.assertEqual((doc1[0]["pos0"], doc1[0]["pos1"]), (0, 20))
        self.assertEqual(sorted(doc1[0]["codes"]), ["alpha", "beta"])
        # the merged text is the union span of the document, not the first seltext
        self.assertEqual(doc1[0]["text"], "le chat mange. le chien dort."[0:20])
        # non-overlapping segments of the same file stay separate
        self.conn.executescript(
            "INSERT INTO code_text VALUES (5, 1, 1, 'dort', 25, 29, 'bob');")
        segments = build_coded_segments(self.conn)
        doc1 = [s for s in segments if s["fid"] == 1]
        self.assertEqual(len(doc1), 2)

    def test_by_code_keeps_the_overlapping_codes_apart(self):
        # "le chat mange" coded with alpha, "chat mange. le chien" with beta
        self.conn.executescript("""
            DELETE FROM code_text;
            INSERT INTO code_text VALUES (1, 1, 1, 'le chat mange', 0, 13, 'bob'),
                                    (2, 2, 1, 'chat mange. le chien', 3, 23, 'bob'),
                                    (3, 2, 1, 'chien dort', 18, 28, 'ann');""")
        merged = build_coded_segments(self.conn)
        self.assertEqual([(s["variables"]["code"], s["text"]) for s in merged],
                         [("alpha + beta", "le chat mange. le chien dort")])
        by_code = build_coded_segments(self.conn, by_code=True)
        self.assertEqual([(s["variables"]["code"], s["text"]) for s in by_code],
                         [("alpha", "le chat mange"), ("beta", "chat mange. le chien dort")])

    def test_by_case_gives_the_segment_to_each_case(self):
        segments = build_coded_segments(self.conn, file_ids=[1], by_case=True)
        self.assertEqual([(s["case"], s["variables"]["case:sexe"]) for s in segments], [("caseA", "F"), ("caseB", "M")])

    def test_codes_across_two_cases_do_not_hide_the_ones_inside(self):
        # regression: joined with a code that crosses both cases, the text belonged to no case
        self.conn.executescript("""
            UPDATE case_text SET pos0 = 0, pos1 = 15 WHERE id = 1;
            UPDATE case_text SET pos0 = 15, pos1 = 29 WHERE id = 2;
            INSERT INTO code_text VALUES (4, 2, 1, 'mange. le chien', 8, 23, 'bob');""")
        segments = build_coded_segments(self.conn, file_ids=[1], by_case=True)
        self.assertEqual([(s["case"], s["text"]) for s in segments],
                         [("caseA", "le chat mange"), ("", "mange. le chien")])

    def test_each_document_is_read_once(self):
        # regression: the full text was loaded again for every coded segment
        statements = []
        self.conn.executescript("UPDATE code_text SET seltext = NULL;")
        self.conn.set_trace_callback(statements.append)
        build_coded_segments(self.conn, by_code=True)
        self.conn.set_trace_callback(None)
        self.assertEqual(sum("select fulltext" in statement for statement in statements), 2)


class TestBuildCaseSegments(unittest.TestCase):

    def setUp(self):
        self.conn = make_conn()
        self.conn.execute("UPDATE case_text SET pos0 = 15, pos1 = 29 WHERE id = 2")

    def tearDown(self):
        self.conn.close()

    def test_case_texts(self):
        segments = build_case_segments(self.conn, [2])
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["kind"], "case")
        self.assertEqual(segments[0]["text"], "le chien dort.")
        self.assertEqual(segments[0]["variables"]["case"], "caseB")
        self.assertEqual(segments[0]["variables"]["case:sexe"], "M")
        self.assertEqual(segments[0]["variables"]["file:lang"], "fr")

    def test_overlapping_ranges_of_one_case_are_merged(self):
        self.conn.execute("INSERT INTO case_text VALUES (3, 2, 1, 20, 29)")
        self.conn.execute("INSERT INTO case_text VALUES (4, 1, 1, 10, 25)")
        segments = build_case_segments(self.conn, [1, 2])
        self.assertEqual([(s["case"], s["pos0"], s["pos1"]) for s in segments],
                         [("caseA", 0, 25), ("caseB", 15, 29)])
        self.assertEqual(segments[1]["text"], "le chien dort.")

    def test_ranges_of_a_case_in_a_document_make_one_segment(self):
        self.conn.execute("UPDATE case_text SET pos1 = 7 WHERE id = 1")
        self.conn.execute("INSERT INTO case_text VALUES (3, 1, 1, 24, 29)")
        self.assertEqual([s["text"] for s in build_case_segments(self.conn, [1])], ["le chat\ndort."])

    def test_shared_text_is_taken_once_unless_the_cases_are_compared(self):
        self.conn.execute("UPDATE case_text SET pos0 = 0, pos1 = 29")
        self.assertEqual([s["case"] for s in build_case_segments(self.conn)], ["caseA", "caseB"])
        self.assertEqual([s["case"] for s in build_case_segments(self.conn, by_case=False)], ["caseA"])

    def test_file_filter_and_empty_selection(self):
        self.assertEqual(build_case_segments(self.conn, [1, 2], file_ids=[2]), [])
        self.assertEqual(build_case_segments(self.conn, []), [])


class TestBuildCorpusSegments(unittest.TestCase):

    def setUp(self):
        self.conn = make_conn()
        self.conn.execute("UPDATE case_text SET pos0 = 15, pos1 = 29 WHERE id = 2")
        self.conn.execute("UPDATE case_text SET pos1 = 14 WHERE id = 1")

    def tearDown(self):
        self.conn.close()

    def kinds(self, **selection):
        return [(s["kind"], s["text"]) for s in build_corpus_segments(self.conn, **selection)]

    def test_text_of_each_selection(self):
        self.assertEqual(self.kinds(), [("document", "le chat mange. le chien dort."),
                                        ("document", "le poisson nage.")])
        # regression: the whole document came in, with the words of the other cases
        self.assertEqual(self.kinds(case_ids=[2]), [("case", "le chien dort.")])
        self.assertEqual(self.kinds(code_ids=[2]), [("coded", "le chat mange")])

    def test_case_and_code_variables_without_selecting_anything(self):
        by_case = build_corpus_segments(self.conn, variables=("case:sexe",))
        self.assertEqual([(s["variables"]["case:sexe"], s["text"]) for s in by_case],
                         [("F", "le chat mange."), ("M", "le chien dort.")])
        by_code = build_corpus_segments(self.conn, variables=("code",))
        self.assertEqual([s["variables"]["code"] for s in by_code], ["alpha", "beta", "alpha"])

    def test_project_variables(self):
        self.assertEqual(project_variables(self.conn),
                         ["case", "case:empty", "case:sexe", "code", "document", "file:lang"])


class TestBuildDocumentSegments(unittest.TestCase):

    def setUp(self):
        self.conn = make_conn()

    def tearDown(self):
        self.conn.close()

    def test_documents(self):
        segments = build_document_segments(self.conn)
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0]["kind"], "document")
        self.assertEqual(segments[0]["text"], "le chat mange. le chien dort.")
        self.assertEqual(segments[0]["variables"]["file:lang"], "fr")

    def test_documents_without_text_are_left_out(self):
        self.conn.execute("INSERT INTO source VALUES (3, 'scan.pdf', '', 'docs:scan.pdf')")
        self.conn.execute("INSERT INTO source VALUES (4, 'blank.txt', ' \n', NULL)")
        self.assertEqual([s["document"] for s in build_document_segments(self.conn)], ["doc1.txt", "doc2.txt"])

    def test_decomposed_accents_and_soft_hyphens(self):
        # regression: "migracio" and "n" were two words, as the accent came in its own character
        self.conn.execute("UPDATE source SET fulltext = ? WHERE id = 1", ["La migracio\u0301n for\u00adzada"])
        self.conn.execute("UPDATE code_text SET seltext = 'migracio\u0301n', pos0 = 3, pos1 = 13 WHERE fid = 1")
        self.conn.execute("UPDATE case_text SET pos1 = 13")
        self.assertEqual(build_document_segments(self.conn, file_ids=[1])[0]["text"], "La migración forzada")
        self.assertEqual(build_coded_segments(self.conn, file_ids=[1])[0]["text"], "migración")
        self.assertEqual(build_case_segments(self.conn, [1])[0]["text"], "La migración")

    def test_cases_that_share_a_document(self):
        self.assertEqual(self.cases_of_first_document(), [("caseA", False), ("caseB", False)])
        # older versions linked whole files one character short
        self.conn.execute("UPDATE case_text SET pos1 = 28 WHERE id = 2")
        self.assertEqual(self.cases_of_first_document(), [("caseA", False), ("caseB", True)])
        uci = build_uci_segments(build_document_segments(self.conn, file_ids=[1]))
        self.assertEqual([[case["case:sexe"] for case in s["cases"]] for s in uci], [["M"]])
        taken_once = build_case_segments(self.conn, file_ids=[1], by_case=False)
        self.assertEqual([[case["case"] for case in s["cases"]] for s in taken_once], [["caseA", "caseB"], ["caseB"]])

    def cases_of_first_document(self):
        return [(case["case"], case["whole"]) for case in build_document_segments(self.conn, file_ids=[1])[0]["cases"]]

    def test_documents_file_filter(self):
        segments = build_document_segments(self.conn, file_ids=[2])
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["document"], "doc2.txt")

    def test_documents_case_filter_and_case_variables(self):
        # regression: the case filter had no effect on whole documents and case
        # attributes were not offered as variables
        segments = build_document_segments(self.conn, case_ids=[1])
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["document"], "doc1.txt")
        self.assertEqual(segments[0]["case"], "caseA")
        self.assertEqual(segments[0]["variables"]["case"], "caseA")
        self.assertEqual(segments[0]["variables"]["case:sexe"], "F")
        self.assertIn("case:sexe", available_variables(segments))

    def test_case_attached_when_it_is_the_only_one(self):
        self.assertEqual(build_document_segments(self.conn)[0]["case"], "")  # caseA and caseB share doc1
        self.conn.execute("DELETE FROM case_text WHERE id = 2")
        segment = build_document_segments(self.conn)[0]
        self.assertEqual((segment["case"], segment["variables"]["case:sexe"]), ("caseA", "F"))

    def test_build_segments_include_documents(self):
        coded = build_segments(self.conn)
        self.assertEqual(len(coded), 2)
        all_segments = build_segments(self.conn, include_documents=True)
        self.assertEqual(len(all_segments), 4)
        self.assertEqual({s["kind"] for s in all_segments}, {"coded", "document"})


class TestVariables(unittest.TestCase):

    def setUp(self):
        self.conn = make_conn()

    def tearDown(self):
        self.conn.close()

    def test_variable_values(self):
        segments = build_coded_segments(self.conn)
        self.assertEqual(variable_values(segments, "document"), ["doc1.txt", "doc2.txt"])
        self.assertEqual(variable_values(segments, "code"), ["alpha + beta", "alpha"])
        self.assertEqual(variable_values(segments, "missing"), ["", ""])

    def test_available_variables(self):
        segments = build_coded_segments(self.conn)
        self.assertEqual(available_variables(segments), ["case", "case:sexe", "code", "document", "file:lang"])


if __name__ == "__main__":
    unittest.main()
