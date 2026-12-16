import builtins
import os
import random
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

builtins._ = getattr(builtins, "_", lambda s: s)  # gettext is normally installed by the app
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtGui, QtWidgets  # noqa: E402

from qualcoder.text_positions import (EditorPositionMap, LegacyTextPositions, TextPositionMap,  # noqa: E402
                                      apply_legacy_position_changes, coded_text_moves_report,
                                      coded_text_not_at_its_range, database_version_number,
                                      legacy_position_changes, legacy_position_changes_report,
                                      move_coded_text_to_its_place, save_backup_before_position_changes,
                                      unused_journal_name, uses_legacy_positions)

KEEP_ANCHOR = QtGui.QTextCursor.MoveMode.KeepAnchor
# Emoji, mathematical letters, a heart with a variation selector, copyright sign and a family emoji
TEXT = ("Nota \U0001F600 inicial. La variable \U0001D465 crece cuando \U0001D466 baja. ❤️ Fin: "
        "©2026 mundo \U0001F468‍\U0001F469‍\U0001F467 final. Otro mundo \U0001F600 y otro final.")


def qt_range(position_map, text, word, occurrence=0):
    """ Range of a word as the Qt text editor counts it, and its text index. """

    index = -1
    for _count in range(occurrence + 1):
        index = text.find(word, index + 1)
    return position_map.to_qt(index), position_map.to_qt(index + len(word)), index


class TestTextPositionMap(TestCase):

    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_map_agrees_with_the_qt_text_cursor(self):
        random.seed(3)
        alphabet = ["a", "b", " ", "\n", "é", "∑", "\U0001F600", "\U0001D465", "\U00020000", "❤️",
                    "\U0001F468‍\U0001F469", "é"]
        for _count in range(2000):
            text = "".join(random.choice(alphabet) for _char in range(random.randint(0, 60)))
            document = QtGui.QTextDocument()
            document.setPlainText(text)
            position_map = TextPositionMap(text)
            self.assertEqual(position_map.to_qt(len(text)), document.characterCount() - 1)
            start = random.randint(0, len(text))
            end = random.randint(start, len(text))
            cursor = QtGui.QTextCursor(document)
            cursor.setPosition(position_map.to_qt(start))
            cursor.setPosition(position_map.to_qt(end), KEEP_ANCHOR)
            self.assertEqual(cursor.selectedText().replace(" ", "\n"), text[start:end])
            self.assertEqual(position_map.from_qt(cursor.selectionStart()), start)
            self.assertEqual(position_map.from_qt(cursor.selectionEnd()), end)

    def test_position_inside_a_wide_character_gives_its_start(self):
        position_map = TextPositionMap("ab\U0001F600cd")
        self.assertEqual([position_map.from_qt(position) for position in range(7)], [0, 1, 2, 2, 3, 4, 5])
        self.assertEqual([position_map.splits_wide_character(position) for position in range(7)],
                         [False, False, False, True, False, False, False])

    def test_text_without_wide_characters_is_not_converted(self):
        position_map = TextPositionMap("La suma ∑ y la integral ∫, con acentos: áéí")
        self.assertEqual(position_map.wide, [])
        self.assertEqual(position_map.to_qt(17), 17)
        self.assertEqual(position_map.from_qt(17), 17)

    def test_editor_map_follows_the_shown_text(self):
        editor = QtWidgets.QPlainTextEdit("ab\U0001F600cd")
        position_map = EditorPositionMap(editor)
        position_map.refresh()
        self.assertEqual(position_map.to_qt(3), 4)
        editor.setPlainText("\U0001F600\U0001F600 xyz")
        self.assertEqual(position_map.to_qt(2), 4)  # Renewed, as the text length changed
        editor.setPlainText("\U0001F600 xyz\U0001F600")  # Same length, needs the refresh
        position_map.refresh()
        self.assertEqual(position_map.to_qt(1), 2)

    def test_database_version(self):
        self.assertEqual(database_version_number("v20"), 20)
        self.assertEqual(database_version_number(None), 0)
        self.assertTrue(uses_legacy_positions("v20"))
        self.assertTrue(uses_legacy_positions("v5"))
        self.assertTrue(uses_legacy_positions("unknown"))
        self.assertFalse(uses_legacy_positions("v21"))
        self.assertFalse(uses_legacy_positions("v22"))


def master_auto_code_position(text, index):
    """ Start position saved by the auto-code before database v21, with the emoji library. """

    import emoji
    position = index
    for emo in emoji.emoji_list(text):
        if emo['match_end'] < position:
            position += emo['match_end'] - emo['match_start']
    return position


class TestLegacyRanges(TestCase):
    """ Ranges saved before database v21: Qt positions when coded by hand, text positions when
    imported, and positions shifted by the emojis before them when auto-coded. """

    def setUp(self):
        self.legacy = LegacyTextPositions(TEXT)
        self.map = self.legacy.position_map

    def test_range_coded_by_hand_is_converted(self):
        pos0, pos1, index = qt_range(self.map, TEXT, "crece")
        self.assertEqual(self.legacy.stored_range(pos0, pos1, "crece"), (index, index + 5, 'converted'))

    def test_imported_range_is_kept(self):
        index = TEXT.find("baja")
        self.assertEqual(self.legacy.stored_range(index, index + 4, "baja"), (index, index + 4, 'kept'))

    def test_range_before_any_wide_character_is_kept(self):
        self.assertEqual(self.legacy.stored_range(0, 4, "Nota"), (0, 4, 'kept'))

    def test_auto_coded_ranges_are_found_by_replaying_the_earlier_auto_code(self):
        for word in ("inicial", "crece", "baja", "Fin", "mundo", "final", "Otro"):
            index = TEXT.find(word)
            while index != -1:
                saved = master_auto_code_position(TEXT, index)
                self.assertEqual(self.legacy.auto_code_position(index) if self.legacy.emoji_ends else saved, saved)
                self.assertEqual(self.legacy.stored_range(saved, saved + len(word), word)[:2], (index, index + len(word)),
                                 f"{word} at {index}, saved at {saved}")
                index = TEXT.find(word, index + 1)

    def test_auto_coded_range_in_a_file_with_only_basic_plane_emojis(self):
        text = "\u2764\uFE0F Hola \u00A9 mundo \u2705 hola mundo \u2122 fin del mundo."
        legacy = LegacyTextPositions(text)
        self.assertEqual(legacy.position_map.wide, [])
        index = text.find("mundo")
        while index != -1:
            saved = master_auto_code_position(text, index)
            self.assertNotEqual(saved, index)
            self.assertEqual(legacy.stored_range(saved, saved + 5, "mundo"), (index, index + 5, 'relocated'))
            index = text.find("mundo", index + 1)
        self.assertEqual(legacy.stored_range(3, 7, "Hola"), (3, 7, 'kept'))
        # Without coded text nothing tells, and Qt counts this text as Python does
        self.assertEqual(legacy.stored_range(20, 25), (20, 25, 'kept'))

    def test_coded_text_not_in_the_file_reads_as_qt_positions(self):
        pos0, pos1, index = qt_range(self.map, TEXT, "baja")
        self.assertEqual(self.legacy.stored_range(pos0, pos1, "zzzz"), (index, index + 4, 'assumed'))

    def test_coded_text_saved_with_paragraph_separators(self):
        text = "uno \U0001F600\ndos tres\ncuatro"
        legacy = LegacyTextPositions(text)
        start, end = text.find("dos"), text.find("cuatro")
        self.assertEqual(legacy.stored_range(legacy.position_map.to_qt(start), legacy.position_map.to_qt(end),
                                             "dos tres\u2029"), (start, end, 'converted'))

    def test_ranges_coded_by_hand_whose_coded_text_was_saved_again(self):
        """ Edit mode and resizing saved the coded text from the saved range, so it reads as saved. """

        rows = []
        for word in ("inicial", "crece", "baja", "mundo", "final"):
            pos0, pos1, index = qt_range(self.map, TEXT, word)
            rows.append({'cid': 1, 'owner': 'a', 'pos0': pos0, 'pos1': pos1, 'seltext': TEXT[pos0:pos1],
                         'index': index, 'word': word})
        # Without the other ranges of the file nothing is changed
        self.assertEqual(self.legacy.stored_range(rows[1]['pos0'], rows[1]['pos1'], rows[1]['seltext']),
                         (rows[1]['pos0'], rows[1]['pos1'], 'kept'))
        # The last saved range happens to hold a whole word. The other four are clear enough for it too
        self.assertEqual(rows[4]['seltext'], " Otro")
        for row, result in zip(rows, self.legacy.coded_text_ranges(rows)):
            self.assertEqual(result, (row['index'], row['index'] + len(row['word']), 'by hand', row['word']))

    def test_one_range_cutting_words_is_not_enough(self):
        pos0, pos1, index = qt_range(self.map, TEXT, "crece")
        rows = [{'cid': 1, 'owner': 'a', 'pos0': pos0, 'pos1': pos1, 'seltext': TEXT[pos0:pos1]}]
        for word in ("inicial", "baja", "mundo"):
            index = TEXT.find(word)
            rows.append({'cid': 1, 'owner': 'a', 'pos0': index, 'pos1': index + len(word), 'seltext': word})
        for row, result in zip(rows, self.legacy.coded_text_ranges(rows)):
            self.assertEqual(result, (row['pos0'], row['pos1'], 'kept', None))

    def test_imported_ranges_whose_coded_text_was_replaced_by_the_special_function(self):
        """ The special function for emojis saved the coded text as read from Qt positions. """

        rows = []
        for word in ("inicial", "crece", "baja", "mundo", "final"):
            index = TEXT.find(word)
            pos0, pos1 = self.map.from_qt(index), self.map.from_qt(index + len(word))
            rows.append({'cid': 1, 'owner': 'a', 'pos0': index, 'pos1': index + len(word), 'seltext': TEXT[pos0:pos1],
                         'word': word})
            self.assertNotEqual(rows[-1]['seltext'], word)
        for row, result in zip(rows, self.legacy.coded_text_ranges(rows)):
            self.assertEqual(result, (row['pos0'], row['pos1'], 'restored', row['word']))

    def test_auto_coded_ranges_whose_coded_text_was_replaced_by_the_special_function(self):
        """ Shifted auto-coded ranges read where they were shown. Replayed backwards they give the
        same text, the one that was auto-coded. """

        rows = []
        for word in ("mundo", "final"):
            index = TEXT.find(word)
            while index != -1:
                saved = master_auto_code_position(TEXT, index)
                shown = TEXT[self.map.from_qt(saved):self.map.from_qt(saved + len(word))]
                self.assertNotEqual(shown, word)
                rows.append({'cid': 2, 'owner': 'a', 'pos0': saved, 'pos1': saved + len(word), 'seltext': shown,
                             'index': index, 'word': word})
                index = TEXT.find(word, index + 1)
        self.assertEqual(len(rows), 4)
        for row, result in zip(rows, self.legacy.coded_text_ranges(rows)):
            self.assertEqual(result, (row['index'], row['index'] + len(row['word']), 'relocated', row['word']))

    def test_auto_coded_word_that_also_reads_at_its_saved_range(self):
        """ A repeated word can stand where the shifted position of an earlier one points. Those ranges
        follow the range of the code that reads in one place only. """

        text = "\U0001F600\U0001F600\U0001F600\U0001F600 red red red fin."
        legacy = LegacyTextPositions(text)
        rows = []
        for index in (5, 9, 13):
            saved = master_auto_code_position(text, index)
            rows.append({'cid': 1, 'owner': 'a', 'pos0': saved, 'pos1': saved + 3, 'seltext': "red"})
        self.assertEqual([text[row['pos0']:row['pos1']] for row in rows], ["red", "red", "fin"])
        self.assertEqual(legacy.coded_text_ranges(rows),
                         [(5, 8, 'converted', None), (9, 12, 'converted', None), (13, 16, 'converted', None)])

    def test_word_that_reads_in_two_places_among_ranges_of_both_kinds(self):
        """ The ranges that read in one place only do not settle it. Replayed as auto-coded, each range
        gets a place of its own. """

        text = "\u2764\u2764\u2764\u2764 red red red fin."
        legacy = LegacyTextPositions(text)
        rows = [{'cid': 1, 'owner': 'a', 'pos0': 17, 'pos1': 20, 'seltext': "red"},  # Auto-coded, reads only replayed
                {'cid': 1, 'owner': 'a', 'pos0': 5, 'pos1': 8, 'seltext': "red"},  # Text position, reads only as saved
                {'cid': 1, 'owner': 'a', 'pos0': 13, 'pos1': 16, 'seltext': "red"}]  # Reads as saved and replayed
        self.assertEqual(master_auto_code_position(text, 13), 17)
        self.assertEqual(master_auto_code_position(text, 9), 13)
        self.assertEqual(legacy.coded_text_ranges(rows),
                         [(13, 16, 'relocated', None), (5, 8, 'kept', None), (9, 12, 'relocated', "red")])

    def test_ranges_coded_by_hand_in_a_file_that_also_has_text_positions(self):
        """ Ranges of speakers or imports keep words whole as saved. They do not hide the ranges coded
        by hand whose coded text was saved again. """

        rows = []
        for word in ("inicial", "crece", "baja", "mundo"):
            pos0, pos1, index = qt_range(self.map, TEXT, word)
            rows.append({'cid': 1, 'owner': 'a', 'pos0': pos0, 'pos1': pos1, 'seltext': TEXT[pos0:pos1],
                         'expected': (index, index + len(word), 'by hand', word)})
        for word in ("Nota", "variable", "cuando", "Fin", "final", "Otro"):
            index = TEXT.find(word)
            rows.append({'cid': 2, 'owner': 'a', 'pos0': index, 'pos1': index + len(word), 'seltext': word,
                         'expected': (index, index + len(word), 'kept', None)})
        self.assertEqual(self.legacy.coded_text_ranges(rows), [row['expected'] for row in rows])

    def test_one_word_coded_by_hand_at_every_place_is_not_taken_as_auto_coded(self):
        rows = []
        for word in ("mundo", "final"):
            index = TEXT.find(word)
            while index != -1:
                rows.append({'cid': 2, 'owner': 'a', 'pos0': self.map.to_qt(index), 'pos1': self.map.to_qt(index + 5),
                             'seltext': word, 'index': index})
                index = TEXT.find(word, index + 1)
        for row, result in zip(rows, self.legacy.coded_text_ranges(rows)):
            self.assertEqual(result, (row['index'], row['index'] + 5, 'converted', None))

    def test_imported_ranges_are_not_taken_as_coded_by_hand(self):
        rows = []
        for word in ("inicial", "crece", "baja", "mundo", "final"):
            index = TEXT.find(word)
            rows.append({'cid': 1, 'owner': 'a', 'pos0': index, 'pos1': index + len(word), 'seltext': word})
        index = TEXT.find("cuando")
        rows.append({'cid': 1, 'owner': 'a', 'pos0': index + 1, 'pos1': index + 4, 'seltext': "uan"})  # Cuts a word
        for row, result in zip(rows, self.legacy.coded_text_ranges(rows)):
            self.assertEqual(result, (row['pos0'], row['pos1'], 'kept', None))

    def test_ranges_without_coded_text(self):
        # A whole file assigned to a case
        self.assertEqual(self.legacy.stored_range(0, len(TEXT)), (0, len(TEXT), 'kept'))
        self.assertEqual(self.legacy.stored_range(0, self.map.to_qt(len(TEXT)))[:2], (0, len(TEXT)))
        # An annotation made in the text editor
        pos0, pos1, index = qt_range(self.map, TEXT, "Fin")
        self.assertEqual(self.legacy.stored_range(pos0, pos1), (index, index + 3, 'assumed'))
        # An annotation from an import or from PDF coding keeps words whole only as saved
        index = TEXT.find("mundo")
        self.assertEqual(self.legacy.stored_range(index, index + 5), (index, index + 5, 'kept'))
        # Qt positions never fall inside a wide character
        inside = self.map.wide_qt[1] + 1
        self.assertEqual(self.legacy.stored_range(inside, inside + 5), (inside, inside + 5, 'kept'))

    def test_ranges_without_coded_text_follow_the_coded_text_of_the_file(self):
        """ When the word boundaries do not tell, as for a range that holds whole words either way. """

        pos0, pos1, index = qt_range(self.map, TEXT, "final")
        self.assertEqual(TEXT[pos0:pos1], " Otro")
        self.assertEqual(self.legacy.stored_range(pos0, pos1), (index, index + 5, 'assumed'))
        imported = []
        for word in ("inicial", "crece", "baja"):
            start = TEXT.find(word)
            imported.append({'cid': 1, 'owner': 'a', 'pos0': start, 'pos1': start + len(word), 'seltext': word})
        self.legacy.coded_text_ranges(imported)
        self.assertEqual(self.legacy.stored_range(pos0, pos1), (pos0, pos1, 'kept'))

    def test_file_without_emojis_is_never_changed(self):
        legacy = LegacyTextPositions("sin simbolos, solo texto")
        self.assertEqual(legacy.stored_range(2, 5, "zz"), (2, 5, 'kept'))
        self.assertEqual(legacy.stored_range(4, 12, "texto"), (4, 12, 'kept'))

    def test_odd_ranges_are_left_alone(self):
        self.assertEqual(self.legacy.stored_range(-1, 4, "Nota"), (-1, 4, 'kept'))
        self.assertEqual(self.legacy.stored_range(40, 30, "Nota"), (40, 30, 'kept'))
        self.assertEqual(self.legacy.stored_range(None, 30, "Nota"), (None, 30, 'kept'))
        self.assertEqual(self.legacy.stored_range("7", "14", "inicial"), ("7", "14", 'kept'))
        pos0, pos1, index = qt_range(self.map, TEXT, "crece")
        self.assertEqual(self.legacy.stored_range(pos0, pos1, b"crece"), (index, index + 5, 'assumed'))
        rows = [{'cid': 1, 'owner': 'a', 'pos0': 5, 'pos1': None, 'seltext': "Nota"},
                {'cid': 1, 'owner': 'a', 'pos0': 5, 'pos1': 7.5, 'seltext': "Nota"},
                {'cid': None, 'owner': None, 'pos0': "x", 'pos1': 9, 'seltext': b"Nota"}]
        self.assertEqual(self.legacy.coded_text_ranges(rows),
                         [(row['pos0'], row['pos1'], 'kept', None) for row in rows])

    def test_ranges_past_the_end_of_the_text(self):
        text = "\U0001F600 fin"
        legacy = LegacyTextPositions(text)
        # Coded by hand to the end with a broken end position: the coded text tells, the end is the end of the text
        self.assertEqual(legacy.stored_range(3, 600, "fin"), (2, 5, 'converted'))
        # Nothing tells
        self.assertEqual(legacy.stored_range(3, 600), (3, 600, 'kept'))
        self.assertEqual(legacy.stored_range(3, 600, "zzz"), (3, 600, 'kept'))
        self.assertEqual(legacy.coded_text_ranges([{'cid': 1, 'owner': 'a', 'pos0': 900, 'pos1': 2 ** 40, 'seltext': "x"}
                                                   for _ in range(3)]), [(900, 2 ** 40, 'kept', None)] * 3)


class TestLegacyProject(TestCase):
    """ Conversion of a whole project database, as done when a project older than v21 is opened. """

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        cur = self.conn.cursor()
        cur.execute("create table project (databaseversion text, bookmarkfile integer, bookmarkpos integer, "
                    "avbookmarkfile integer, avbookmarktextpos integer)")
        cur.execute("create table source (id integer primary key, name text, fulltext text, av_text_id integer)")
        cur.execute("create table code_text (ctid integer primary key, cid integer, fid integer, seltext text, "
                    "pos0 integer, pos1 integer, owner text, memo text, avid integer, important integer, "
                    "unique(cid,fid,pos0,pos1,owner))")
        cur.execute("create table coded_links (fromtype text, fromid integer, totype text, toid integer)")
        cur.execute("create table annotation (anid integer primary key, fid integer, pos0 integer, pos1 integer, "
                    "owner text, unique(fid,pos0,pos1,owner))")
        cur.execute("create table case_text (id integer primary key, caseid integer, fid integer, pos0 integer, "
                    "pos1 integer)")
        position_map = TextPositionMap(TEXT)
        swap_text = "\U0001F600abcabc"
        cur.execute("insert into source values (1,'emoji.txt',?,null)", [TEXT])
        cur.execute("insert into source values (2,'plain.txt','texto sin nada',null)")
        cur.execute("insert into source values (3,'image.png',null,null)")
        cur.execute("insert into source values (4,'swap.txt',?,null)", [swap_text])
        cur.execute("insert into source values (5,'audio.mp3',null,1)")
        pos0, pos1, self.crece = qt_range(position_map, TEXT, "crece")
        cur.execute("insert into code_text values (1,1,1,'crece',?,?,'a','',null,null)", [pos0, pos1])  # Coded by hand
        self.baja = TEXT.find("baja")
        cur.execute("insert into code_text values (2,1,1,'baja',?,?,'a','',null,null)", [self.baja, self.baja + 4])  # Imported
        self.mundo = TEXT.find("mundo")
        cur.execute("insert into code_text values (3,1,1,'mundo',?,?,'a','',null,null)", [self.mundo + 4, self.mundo + 9])
        pos0, pos1, self.final = qt_range(position_map, TEXT, "final")
        cur.execute("insert into code_text values (4,1,1,'final',?,?,'a','',null,null)", [pos0, pos1])  # Coded by hand
        cur.execute("insert into code_text values (5,1,1,'final',?,?,'a','',null,null)", [self.final, self.final + 5])  # Imported
        cur.execute("insert into code_text values (6,1,2,'texto',0,5,'a','',null,null)")
        # Rows that move into the range another row leaves
        cur.execute("insert into code_text values (7,2,4,'abc',2,5,'a','',null,null)")
        cur.execute("insert into code_text values (8,2,4,'abc',4,7,'a','',null,null)")
        cur.execute("insert into code_text values (9,2,4,'bca',3,6,'a','',null,null)")
        cur.execute("insert into code_text values (10,3,1,'sin posicion',null,null,'a','',null,null)")
        # Broken rows. The negative range is where row 7 would be if rows were moved out of the way by sign
        cur.execute("insert into code_text values (13,2,4,'abc',-3,-6,'a','',null,null)")
        cur.execute("insert into code_text values (14,2,4,?,3,'x','a','',null,null)", [b"abc"])
        cur.execute("insert into code_text values (15,2,4,'abc',2.5,900,'a','',null,null)")
        # Coded by hand where another imported coding is, and it has a memo of its own
        pos0, pos1, self.inicial = qt_range(position_map, TEXT, "inicial")
        cur.execute("insert into code_text values (11,1,1,'inicial',?,?,'a','una nota',null,null)", [pos0, pos1])
        cur.execute("insert into code_text values (12,1,1,'inicial',?,?,'a','',null,null)",
                    [self.inicial, self.inicial + 7])
        # Coded by hand in a file that was edited later: the coded text was saved again from the saved range
        edited = "Uno \U0001F600 dos tres. Cuatro \U0001F600 cinco seis siete."
        edited_map = TextPositionMap(edited)
        cur.execute("insert into source values (6,'edited.txt',?,null)", [edited])
        for ctid, word in ((20, "dos"), (21, "tres"), (22, "cinco"), (23, "seis"), (24, "siete")):
            pos0, pos1, _index = qt_range(edited_map, edited, word)
            cur.execute("insert into code_text values (?,7,6,?,?,?,'a','',null,null)", [ctid, edited[pos0:pos1], pos0, pos1])
        pos0, pos1, self.fin = qt_range(position_map, TEXT, "Fin")
        cur.execute("insert into annotation values (1,1,?,?,'a')", [pos0, pos1])
        cur.execute("insert into case_text values (1,1,1,0,?)", [len(TEXT)])
        pos0, pos1, self.variable = qt_range(position_map, TEXT, "variable")
        cur.execute("insert into case_text values (2,1,1,?,?)", [pos0, pos1])
        self.otro = TEXT.find("Otro")
        cur.execute("insert into project values ('v20',1,?,5,?)",
                    [position_map.to_qt(self.otro), position_map.to_qt(self.otro)])
        self.conn.commit()
        self.changes = legacy_position_changes(cur)
        apply_legacy_position_changes(cur, self.changes)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def coded_text(self, ctid):
        cur = self.conn.cursor()
        cur.execute("select substr(fulltext, pos0 + 1, pos1 - pos0) from code_text join source on source.id=fid "
                    "where ctid=?", [ctid])
        return cur.fetchone()[0]

    def test_only_files_with_emojis_or_wide_characters_are_examined(self):
        self.assertEqual(self.changes['files'], 3)
        cur = self.conn.cursor()
        cur.execute("select pos0, pos1 from code_text where ctid=6")
        self.assertEqual(cur.fetchone(), (0, 5))

    def test_coded_text_points_at_its_text(self):
        self.assertEqual([self.coded_text(ctid) for ctid in (1, 2, 3, 5)], ["crece", "baja", "mundo", "final"])

    def test_no_row_is_deleted(self):
        """ The coding by hand at the place of an imported one is left as it was, and reported. """

        cur = self.conn.cursor()
        cur.execute("select count(*) from code_text")
        self.assertEqual(cur.fetchone()[0], 20)
        position_map = TextPositionMap(TEXT)
        cur.execute("select pos0, pos1, seltext from code_text where ctid=4")
        self.assertEqual(cur.fetchone(), (position_map.to_qt(self.final), position_map.to_qt(self.final + 5), 'final'))
        cur.execute("select pos0, pos1 from code_text where ctid=5")
        self.assertEqual(cur.fetchone(), (self.final, self.final + 5))

    def test_duplicate_with_a_memo_stays_and_is_reported(self):
        cur = self.conn.cursor()
        cur.execute("select pos0, memo from code_text where ctid=11")
        row = cur.fetchone()
        self.assertNotEqual(row[0], self.inicial)
        self.assertEqual(row[1], 'una nota')
        outcomes = {detail['id']: detail['outcome'] for detail in self.changes['details']}
        self.assertEqual(outcomes[3], 'relocated')
        self.assertEqual(outcomes[4], 'duplicate')
        self.assertEqual(outcomes[11], 'duplicate')

    def test_coded_text_saved_again_in_an_edited_file_is_read_as_coded_by_hand(self):
        cur = self.conn.cursor()
        cur.execute("select seltext, substr(fulltext, pos0 + 1, pos1 - pos0) from code_text join source on "
                    "source.id=fid where fid=6 order by ctid")
        self.assertEqual(cur.fetchall(), [(word, word) for word in ("dos", "tres", "cinco", "seis", "siete")])

    def test_rows_that_swap_ranges_keep_the_unique_rule(self):
        self.assertEqual([self.coded_text(ctid) for ctid in (7, 8, 9)], ["abc", "abc", "bca"])

    def test_broken_rows_are_left_as_they_are(self):
        cur = self.conn.cursor()
        cur.execute("select pos0, pos1, seltext from code_text where ctid in (10, 13, 14, 15) order by ctid")
        self.assertEqual(cur.fetchall(), [(None, None, 'sin posicion'), (-3, -6, 'abc'), (3, 'x', b"abc"),
                                          (2.5, 900, 'abc')])

    def test_annotation_case_text_and_bookmarks(self):
        cur = self.conn.cursor()
        cur.execute("select pos0, pos1 from annotation")
        self.assertEqual(cur.fetchone(), (self.fin, self.fin + 3))
        cur.execute("select pos0, pos1 from case_text order by id")
        self.assertEqual(cur.fetchall(), [(0, len(TEXT)), (self.variable, self.variable + 8)])
        cur.execute("select bookmarkpos, avbookmarktextpos from project")
        self.assertEqual(cur.fetchone(), (self.otro, self.otro))

    def test_coded_text_is_stable_on_a_second_run(self):
        self.assertEqual(legacy_position_changes(self.conn.cursor())['code_text'], [])

    def test_report_names_the_rows_to_check(self):
        report = legacy_position_changes_report(self.changes)
        self.assertIn("Coded text segments updated: 9", report)
        self.assertIn("emoji.txt, ctid: 3  mundo", report)
        self.assertIn("emoji.txt, ctid: 4  final", report)
        self.assertIn("emoji.txt, ctid: 11  inicial", report)
        self.assertIn("edited.txt, ctid: 22  cinco", report)


class TestCodedTextNotAtItsRange(TestCase):
    """ Check of a project at v21 where some coded text is not at its saved coded text. """

    PLAIN = "Nuevo inicio. Texto llano con apoyo y nada mas. Otro apoyo."

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.project_path = Path(self.folder.name) / "p.qda"
        self.project_path.mkdir()
        self.conn = sqlite3.connect(self.project_path / "data.qda")
        cur = self.conn.cursor()
        cur.execute("create table source (id integer primary key, name text, fulltext text)")
        cur.execute("create table code_text (ctid integer primary key, cid integer, fid integer, seltext text, "
                    "pos0 integer, pos1 integer, owner text, unique(cid,fid,pos0,pos1,owner))")
        cur.execute("create table annotation (anid integer primary key, fid integer, pos0 integer, pos1 integer, "
                    "owner text, unique(fid,pos0,pos1,owner))")
        cur.execute("create table case_text (id integer primary key, caseid integer, fid integer, pos0 integer, "
                    "pos1 integer)")
        cur.execute("create table journal (jid integer primary key, name text, jentry text, unique(name))")
        cur.execute("insert into source values (1,'emoji.txt',?)", [TEXT])
        cur.execute("insert into source values (2,'plain.txt',?)", [self.PLAIN])
        cur.execute("insert into source values (3,'image.png',null)")
        position_map = TextPositionMap(TEXT)
        self.baja, self.crece, self.final = TEXT.find("baja"), TEXT.find("crece"), TEXT.find("final")
        rows = [(1, 1, 1, "baja", self.baja, self.baja + 4),  # In place
                # Coded with an earlier program
                (2, 1, 1, "crece", position_map.to_qt(self.crece), position_map.to_qt(self.crece + 5)),
                (3, 1, 1, "final", self.final, self.final + 5),  # In place
                (4, 1, 1, "final", position_map.to_qt(self.final), position_map.to_qt(self.final + 5)),  # Same as 3
                (5, 2, 2, "Texto llano", 0, 11),  # The text was moved by an edit that did not move the coding
                (6, 2, 2, "apoyo", 16, 21),  # Two places
                (7, 2, 2, "ya no existe", 25, 37),
                (8, 2, 2, "nada mas", None, None),  # Broken range, the text is in the file once
                (9, 2, 2, "", 3, 9), (10, 2, 2, None, 3, 10)]  # Nothing to check with
        cur.executemany("insert into code_text values (?,?,?,?,?,?,'a')", rows)
        cur.execute("insert into annotation values (1,1,5,9,'a')")
        self.conn.commit()
        self.found = {item['ctid']: item for item in coded_text_not_at_its_range(cur)}

    def tearDown(self):
        self.conn.close()
        self.folder.cleanup()

    def test_segments_in_place_and_without_coded_text_are_not_listed(self):
        self.assertEqual(sorted(self.found), [2, 4, 5, 6, 7, 8])

    def test_segment_coded_with_an_earlier_program(self):
        item = self.found[2]
        self.assertEqual((item['new_pos0'], item['new_pos1'], item['found_as'], item['sure'], item['taken']),
                         (self.crece, self.crece + 5, 'qt', True, False))

    def test_place_taken_by_another_segment_of_the_code(self):
        self.assertTrue(self.found[4]['taken'])

    def test_text_found_by_its_only_place_its_nearest_place_or_not_found(self):
        start = self.PLAIN.find("Texto llano")
        self.assertEqual((self.found[5]['new_pos0'], self.found[5]['found_as'], self.found[5]['sure']),
                         (start, 'only place', False))
        self.assertEqual((self.found[6]['new_pos0'], self.found[6]['found_as'], self.found[6]['sure']),
                         (self.PLAIN.find("apoyo"), 'nearest place', False))
        self.assertEqual((self.found[7]['new_pos0'], self.found[7]['found_as']), (None, None))
        self.assertEqual((self.found[8]['new_pos0'], self.found[8]['found_as']),
                         (self.PLAIN.find("nada mas"), 'only place'))

    def test_only_the_given_files_are_checked(self):
        self.assertEqual([item['ctid'] for item in coded_text_not_at_its_range(self.conn.cursor(), [1])], [2, 4])

    def test_moving_keeps_every_row_and_its_coded_text(self):
        cur = self.conn.cursor()
        before = cur.execute("select ctid, seltext from code_text order by ctid").fetchall()
        to_move = [self.found[2], self.found[5]]
        move_coded_text_to_its_place(cur, to_move)
        self.conn.commit()
        self.assertEqual(cur.execute("select ctid, seltext from code_text order by ctid").fetchall(), before)
        cur.execute("select substr(fulltext, pos0 + 1, pos1 - pos0) from code_text join source on source.id=fid "
                    "where ctid in (2, 5) order by ctid")
        self.assertEqual(cur.fetchall(), [("crece",), ("Texto llano",)])
        self.assertEqual(cur.execute("select pos0, pos1 from code_text where ctid=6").fetchone(), (16, 21))
        self.assertEqual(sorted(item['ctid'] for item in coded_text_not_at_its_range(cur)), [4, 6, 7, 8])
        self.assertIn("emoji.txt, ctid: 2", coded_text_moves_report(to_move))

    def test_journal_name_that_is_taken_gets_a_number(self):
        cur = self.conn.cursor()
        self.assertEqual(unused_journal_name(cur, "Check"), "Check")
        cur.execute("insert into journal (name, jentry) values ('Check', '')")
        cur.execute("insert into journal (name, jentry) values ('Check (2)', '')")
        self.assertEqual(unused_journal_name(cur, "Check"), "Check (3)")

    def test_backup_of_the_same_hour_is_used_only_if_it_holds_the_positions_as_they_are(self):
        saved = []

        def save_backup(suffix):
            backup = Path(self.folder.name) / f"backup{suffix}.qda"
            if not backup.exists():
                backup.mkdir()
                backup_conn = sqlite3.connect(backup / "data.qda")
                self.conn.backup(backup_conn)
                backup_conn.close()
            saved.append(suffix)
            return "", str(backup)

        app = SimpleNamespace(conn=self.conn, save_backup=save_backup, delete_backup_path_name="x")
        _msg, first = save_backup_before_position_changes(app, "_check")
        self.assertEqual((saved, app.delete_backup_path_name), (["_check"], ""))
        self.conn.execute("update code_text set pos0=1, pos1=5 where ctid=1")
        self.conn.commit()
        _msg, second = save_backup_before_position_changes(app, "_check")
        self.assertNotEqual(first, second)
        self.assertEqual(len(saved), 3)
        app.save_backup = lambda suffix: ("", str(Path(self.folder.name) / "missing.qda"))
        with self.assertRaises(OSError):
            save_backup_before_position_changes(app, "_check")


class TestSegmentsAtThePlaceOfAnother(TestCase):
    """ Check of a project at v21 where a word coded with an earlier program was saved at a range
    that reads the same word, so the range looks right and another segment belongs there. """

    # The family emoji shifts Qt positions by 3 and the earlier auto-code by 5
    AUTO_CODED = "\U0001F468\u200D\U0001F469\u200D\U0001F467 x sisi y si z"
    BY_HAND = "\U0001F600\U0001F600\U0001F600 si si y mas"

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        cur = self.conn.cursor()
        cur.execute("create table source (id integer primary key, name text, fulltext text)")
        cur.execute("create table code_text (ctid integer primary key, cid integer, fid integer, seltext text, "
                    "pos0 integer, pos1 integer, owner text, unique(cid,fid,pos0,pos1,owner))")
        cur.execute("create table annotation (anid integer primary key, fid integer, pos0 integer, pos1 integer, "
                    "owner text, unique(fid,pos0,pos1,owner))")
        cur.execute("create table case_text (id integer primary key, caseid integer, fid integer, pos0 integer, "
                    "pos1 integer)")
        cur.execute("insert into source values (1,'auto.txt',?)", [self.AUTO_CODED])
        cur.execute("insert into source values (2,null,?)", [self.BY_HAND])
        rows = [(1, 1, 1, "si", 13, 15), (2, 1, 1, "si", 15, 17), (3, 1, 1, "si", 20, 22),  # Coded at 8, 10 and 15
                (4, 1, 2, "si", 7, 9), (5, 1, 2, "si", 10, 12),  # Coded at 4 and 7
                (6, 2, 2, "si", 7, 9),  # In place, of another code
                (7, 2, 2, "y mas", 13, 18)]  # Coded at 10, the range is past the end of the text
        cur.executemany("insert into code_text values (?,?,?,?,?,?,'a')", rows)
        self.conn.commit()
        self.found = {item['ctid']: item for item in coded_text_not_at_its_range(cur)}

    def tearDown(self):
        self.conn.close()

    def test_range_that_reads_in_two_places_follows_the_ranges_of_its_code_that_read_in_one(self):
        item = self.found[1]
        self.assertEqual((item['new_pos0'], item['found_as'], item['places'], item['sure'], item['taken']),
                         (8, 'auto', 2, False, False))

    def test_segment_that_reads_its_text_at_the_place_of_another_is_listed_to_move_first(self):
        held, item = self.found[2], self.found[3]
        self.assertEqual((held['new_pos0'], held['new_pos1'], held['in_place'], held['sure'], held['taken']),
                         (10, 12, True, False, False))
        self.assertEqual((item['new_pos0'], item['moves_after'], item['taken'], item['sure']), (15, 2, False, False))

    def test_segment_coded_by_hand_at_the_place_of_another(self):
        held, item = self.found[4], self.found[5]
        self.assertEqual((held['new_pos0'], held['in_place'], held['found_as'], held['file']), (4, True, 'qt', ""))
        self.assertEqual((item['new_pos0'], item['moves_after'], item['sure']), (7, 4, False))

    def test_segment_in_place_that_no_other_segment_wants_is_not_listed(self):
        self.assertNotIn(6, self.found)
        self.assertEqual((self.found[7]['new_pos0'], self.found[7]['sure']), (10, True))

    def test_segment_in_place_is_not_listed_if_the_other_place_is_in_use(self):
        cur = self.conn.cursor()
        cur.execute("insert into code_text values (8,1,2,'si',4,6,'a')")
        found = {item['ctid']: item for item in coded_text_not_at_its_range(cur)}
        self.assertNotIn(4, found)
        self.assertEqual((found[5]['taken'], found[5]['moves_after']), (True, None))

    def test_segments_move_together_to_where_they_were_coded(self):
        cur = self.conn.cursor()
        move_coded_text_to_its_place(cur, list(self.found.values()))
        self.conn.commit()
        cur.execute("select ctid, pos0, pos1 from code_text order by ctid")
        self.assertEqual(cur.fetchall(), [(1, 8, 10), (2, 10, 12), (3, 15, 17), (4, 4, 6), (5, 7, 9), (6, 7, 9),
                                          (7, 10, 15)])
        self.assertEqual(coded_text_not_at_its_range(cur), [])

    def test_segment_cannot_move_alone_to_the_place_that_another_holds(self):
        cur = self.conn.cursor()
        with self.assertRaises(sqlite3.IntegrityError):
            move_coded_text_to_its_place(cur, [self.found[3]])
        self.conn.rollback()

