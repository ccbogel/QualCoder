# -*- coding: utf-8 -*-

"""
This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Authors: Colin Curtain C, Kai Dröge, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder-org.github.io
https://qualcoder.org/

Text positions of coded text, annotations and case text.
Stored positions count characters as Python and SQLite do. Qt counts UTF-16 units, so a
character outside the basic plane, as an emoji or a mathematical letter, takes two Qt positions.
Positions are converted only where they are read from, or given to, a Qt text cursor.
"""

from bisect import bisect_left
import datetime
import logging
from pathlib import Path
import re
import sqlite3

logger = logging.getLogger(__name__)

WIDE_CHARACTER = re.compile('[\U00010000-\U0010ffff]')
WIDE_CHARACTER_GLOB = '*[\U00010000-\U0010ffff]*'  # For sqlite: fulltext glob ?
# Emojis and symbols shown as emojis, in the basic plane and above. More than the emoji list holds
EMOJI_CHARACTERS = ('\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u21aa\u231a-\u23ff\u24c2\u25aa-\u25fe\u2600-\u27bf'
                    '\u2934\u2935\u2b05-\u2b55\u3030\u303d\u3297\u3299\u200d\ufe0f\u20e3\U0001f000-\U0001faff'
                    '\U000e0020-\U000e007f')
# Characters in a row that can make emojis, with the digit or sign of a keycap emoji
EMOJI_RUN = re.compile(f'(?:[#*0-9](?=\ufe0f?\u20e3)|[{EMOJI_CHARACTERS}])+')
EMOJI_CHARACTER_GLOB = f'*[{EMOJI_CHARACTERS}]*'  # For sqlite: fulltext glob ?
# Characters that the emoji library 2.16.0 lists as emojis, to count them when the library cannot be used.
# Those of the basic plane are the same since 1.7.0. The first ones are also listed with a variation selector
EMOJIS_WITH_SELECTOR = (
    '\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u2199\u21a9\u21aa\u2328\u23cf\u23ed-\u23ef\u23f1\u23f2\u23f8-\u23fa'
    '\u24c2\u25aa\u25ab\u25b6\u25c0\u25fb\u25fc\u2600-\u2604\u260e\u2611\u2618\u261d\u2620\u2622\u2623\u2626\u262a'
    '\u262e\u262f\u2638-\u263a\u2640\u2642\u265f\u2660\u2663\u2665\u2666\u2668\u267b\u267e\u2692\u2694-\u2697\u2699'
    '\u269b\u269c\u26a0\u26a7\u26b0\u26b1\u26c8\u26cf\u26d1\u26d3\u26e9\u26f0\u26f1\u26f4\u26f7-\u26f9\u2702\u2708'
    '\u2709\u270c\u270d\u270f\u2712\u2714\u2716\u271d\u2721\u2733\u2734\u2744\u2747\u2763\u2764\u27a1\u2934\u2935'
    '\u2b05-\u2b07\u3030\u303d\u3297\u3299\U0001f170\U0001f171\U0001f17e\U0001f17f\U0001f202\U0001f237\U0001f321'
    '\U0001f324-\U0001f32c\U0001f336\U0001f37d\U0001f396\U0001f397\U0001f399-\U0001f39b\U0001f39e\U0001f39f'
    '\U0001f3cb-\U0001f3ce\U0001f3d4-\U0001f3df\U0001f3f3\U0001f3f5\U0001f3f7\U0001f43f\U0001f441\U0001f4fd\U0001f549'
    '\U0001f54a\U0001f56f\U0001f570\U0001f573-\U0001f579\U0001f587\U0001f58a-\U0001f58d\U0001f590\U0001f5a5\U0001f5a8'
    '\U0001f5b1\U0001f5b2\U0001f5bc\U0001f5c2-\U0001f5c4\U0001f5d1-\U0001f5d3\U0001f5dc-\U0001f5de\U0001f5e1'
    '\U0001f5e3\U0001f5e8\U0001f5ef\U0001f5f3\U0001f5fa\U0001f6cb\U0001f6cd-\U0001f6cf\U0001f6e0-\U0001f6e5\U0001f6e9'
    '\U0001f6f0\U0001f6f3')
EMOJIS_WITHOUT_SELECTOR = (
    '\u231a\u231b\u23e9-\u23ec\u23f0\u23f3\u25fd\u25fe\u2614\u2615\u2648-\u2653\u267f\u2693\u26a1\u26aa\u26ab\u26bd'
    '\u26be\u26c4\u26c5\u26ce\u26d4\u26ea\u26f2\u26f3\u26f5\u26fa\u26fd\u2705\u270a\u270b\u2728\u274c\u274e'
    '\u2753-\u2755\u2757\u2795-\u2797\u27b0\u27bf\u2b1b\u2b1c\u2b50\u2b55\U0001f004\U0001f0cf\U0001f18e'
    '\U0001f191-\U0001f19a\U0001f201\U0001f21a\U0001f22f\U0001f232-\U0001f236\U0001f238-\U0001f23a\U0001f250'
    '\U0001f251\U0001f300-\U0001f320\U0001f32d-\U0001f335\U0001f337-\U0001f37c\U0001f37e-\U0001f393'
    '\U0001f3a0-\U0001f3ca\U0001f3cf-\U0001f3d3\U0001f3e0-\U0001f3f0\U0001f3f4\U0001f3f8-\U0001f43e\U0001f440'
    '\U0001f442-\U0001f4fc\U0001f4ff-\U0001f53d\U0001f54b-\U0001f54e\U0001f550-\U0001f567\U0001f57a\U0001f595'
    '\U0001f596\U0001f5a4\U0001f5fb-\U0001f64f\U0001f680-\U0001f6c5\U0001f6cc\U0001f6d0-\U0001f6d2'
    '\U0001f6d5-\U0001f6d9\U0001f6dc-\U0001f6df\U0001f6eb\U0001f6ec\U0001f6f4-\U0001f6fc\U0001f7e0-\U0001f7eb'
    '\U0001f7f0\U0001f90c-\U0001f93a\U0001f93c-\U0001f945\U0001f947-\U0001f9ff\U0001fa70-\U0001fa7c'
    '\U0001fa80-\U0001fac6\U0001fac8\U0001facc-\U0001fadd\U0001fadf-\U0001faeb\U0001faef-\U0001fafa')
EMOJI_PART = f'(?:[{EMOJIS_WITH_SELECTOR}]\ufe0f?|[{EMOJIS_WITHOUT_SELECTOR}])[\U0001f3fb-\U0001f3ff]?'
# One emoji as the library lists it: a keycap, a flag, a flag of tags, or characters joined by zero width joiners
EMOJI_AS_LISTED = re.compile('[#*0-9]\ufe0f?\u20e3|[\U0001f1e6-\U0001f1ff]{2}|\U0001f3f4[\U000e0020-\U000e007f]+'
                             f'|{EMOJI_PART}(?:\u200d{EMOJI_PART})*')
AUTO_CODE_TOLERANCE = 3  # Characters
CLEAR_VOTES = 3  # Ranges that tell, and how many times those that tell the opposite, for clear evidence
CLEAR_VOTES_RATIO = 5
SOME_VOTES_RATIO = 10
FIRST_DATABASE_VERSION_WITH_TEXT_INDEX_POSITIONS = 21
MAXIMUM_REPORTED_ROWS = 200


class TextPositionMap:
    """ Convert between stored text positions and Qt document positions of one text. """

    def __init__(self, text=""):
        self.wide = []
        self.wide_qt = []
        self.set_text(text)

    def set_text(self, text):
        """ Find the characters that take two Qt positions. """

        self.wide = [match.start() for match in WIDE_CHARACTER.finditer(text)]
        self.wide_qt = [index + count for count, index in enumerate(self.wide)]

    def to_qt(self, index):
        """ Qt document position of a text index. """

        return index + bisect_left(self.wide, index)

    def from_qt(self, position):
        """ Text index of a Qt document position. A position inside a wide character gives its start. """

        return position - bisect_left(self.wide_qt, position)

    def splits_wide_character(self, position):
        """ True if a Qt document position falls between the two units of a wide character. """

        found = bisect_left(self.wide_qt, position - 1)
        return found < len(self.wide_qt) and self.wide_qt[found] == position - 1


class EditorPositionMap(TextPositionMap):
    """ Position map of the text shown in a text edit. """

    def __init__(self, text_edit):
        super().__init__()
        self.text_edit = text_edit
        self.document = text_edit.document()
        self.character_count = 1  # Empty document

    def refresh(self):
        """ Read the shown text again. Call after the text is replaced or edited: a change that
        keeps the length, as two letters replaced by one emoji, is not noticed otherwise. """

        self.document = self.text_edit.document()
        self.character_count = self.document.characterCount()
        self.set_text(self.text_edit.toPlainText())

    def _refresh_if_length_changed(self):
        if self.document.characterCount() != self.character_count:
            self.refresh()

    def to_qt(self, index):
        self._refresh_if_length_changed()
        return super().to_qt(index)

    def from_qt(self, position):
        self._refresh_if_length_changed()
        return super().from_qt(position)


def database_version_number(database_version):
    """ Number of a database version as stored in the project table, as 'v21'. Zero if not readable.
    Text after the number is left out, so a version as 'v22.1' is not taken as saved before v21. """

    match = re.match(r'\s*[vV]?(\d+)', str(database_version))
    return int(match.group(1)) if match else 0


def uses_legacy_positions(database_version):
    """ True for a project saved before v21, where Qt positions and text positions were mixed. """

    return database_version_number(database_version) < FIRST_DATABASE_VERSION_WITH_TEXT_INDEX_POSITIONS


class LegacyTextPositions:
    """ Stored ranges for the ranges of one text saved before database v21.
    Then, positions taken from the text editor were Qt positions. Positions from imports, PDF coding
    and speaker coding were text positions. Auto-coding added the length of the emojis before the text.
    The coded text saved with a range tells which of these was used. """

    def __init__(self, text):
        self.text = text
        self.position_map = TextPositionMap(text)
        self.emoji_ends = None  # Filled when a range needs the earlier auto-code replayed
        self.emoji_length_sums = None
        self.emojis_counted_without_library = False
        # Set by weigh_word_boundaries
        self.coded_by_hand_likely = False
        self.coded_by_hand_clear = False
        self.coded_text_replaced_likely = False
        self.coded_text_replaced_clear = False
        self.text_positions_likely = False  # Set by coded_text_ranges

    def _find_emojis(self):
        """ End and length of each emoji, as the earlier auto-code found them. """

        try:
            import emoji  # The library that auto-code used. Imported only for projects saved before v21
            found = []
            for run in EMOJI_RUN.finditer(self.text):  # The library is slow on a whole text
                found += [(run.start() + emo['match_end'], emo['match_end'] - emo['match_start'])
                          for emo in emoji.emoji_list(run.group())]
        except Exception:  # Missing, or changed so that it fails. The update goes on with the table kept here
            logger.warning("The emoji library could not be used, emojis are counted with the table of text_positions",
                           exc_info=True)
            self.emojis_counted_without_library = True
            found = [(match.end(), match.end() - match.start()) for match in EMOJI_AS_LISTED.finditer(self.text)]
        self.emoji_ends = [end for end, _length in found]
        self.emoji_length_sums = [0]
        for _end, length in found:
            self.emoji_length_sums.append(self.emoji_length_sums[-1] + length)

    def auto_code_position(self, index):
        """ Start position that the auto-code before database v21 saved for text found at index.
        It added the length of each emoji that ended before the position, as the position grew. """

        count = bisect_left(self.emoji_ends, index)
        position = index + self.emoji_length_sums[count]
        while count < len(self.emoji_ends) and self.emoji_ends[count] < position:
            position += self.emoji_length_sums[count + 1] - self.emoji_length_sums[count]
            count += 1
        return position

    def _auto_coded_start(self, saved_pos0, wanted):
        """ Text index of the coded text whose earlier auto-code position is saved_pos0, or None.
        A position a few characters away is accepted, as the emoji list changes between versions. """

        if self.emoji_ends is None:
            self._find_emojis()
        largest_shift = self.emoji_length_sums[bisect_left(self.emoji_ends, saved_pos0)]
        # If nothing is found, a few characters before too: the emoji list could be longer when it was saved
        for characters_before in (0, AUTO_CODE_TOLERANCE):
            best_start = None
            best_difference = AUTO_CODE_TOLERANCE + 1
            start = self.text.find(wanted, max(0, saved_pos0 - largest_shift - characters_before))
            while start != -1 and start < saved_pos0:
                difference = abs(self.auto_code_position(start) - saved_pos0)
                if difference == 0:
                    return start
                if difference < best_difference:
                    best_start, best_difference = start, difference
                start = self.text.find(wanted, start + 1)
            if best_start is not None:
                return best_start
        return None

    def _auto_coded_index(self, saved_pos0):
        """ Text index whose earlier auto-code position is exactly saved_pos0, or None.
        The auto-code position grows with the index, so there is one index at most. """

        if self.emoji_ends is None:
            self._find_emojis()
        low = saved_pos0 - self.emoji_length_sums[bisect_left(self.emoji_ends, saved_pos0)]
        high = saved_pos0
        while low < high:
            middle = (low + high) // 2
            if self.auto_code_position(middle) < saved_pos0:
                low = middle + 1
            else:
                high = middle
        return low if low >= 0 and self.auto_code_position(low) == saved_pos0 else None

    def _word_cuts(self, pos0, pos1):
        """ How many ends of a range fall inside a word. """

        cuts = 0
        for position in (pos0, pos1):
            if 0 < position < len(self.text) and self.text[position - 1].isalnum() and self.text[position].isalnum():
                cuts += 1
        return cuts

    def _reading_and_vote(self, pos0, pos1, seltext):
        """ How the coded text reads, and what the word boundaries say about a range.
        Returns:
            reading : 'saved' if the coded text is at the saved range only, 'qt' if it is there
                only when the range is read as Qt positions, else None
            vote : 'qt' if only the Qt reading keeps words whole, 'saved' if only the saved range
                does, 'both' if both do, else 'unclear'. None without a reading
        """

        if not isinstance(pos0, int) or not isinstance(pos1, int) or not isinstance(seltext, str) \
                or seltext == "" or pos0 < 0 or pos1 < pos0:
            return None, None
        qt_pos0, qt_pos1 = self.position_map.from_qt(pos0), self.position_map.from_qt(pos1)
        if (qt_pos0, qt_pos1) == (pos0, pos1):
            return None, None
        wanted = seltext.replace('\u2029', '\n')
        reads_as_saved = self.text[pos0:pos1] == wanted
        reads_as_qt = self.text[qt_pos0:qt_pos1] == wanted
        if reads_as_saved == reads_as_qt:
            return None, None
        saved_cuts, qt_cuts = self._word_cuts(pos0, pos1), self._word_cuts(qt_pos0, qt_pos1)
        vote = 'unclear'
        if saved_cuts > 0 and qt_cuts == 0:
            vote = 'qt'
        if saved_cuts == 0 and qt_cuts > 0:
            vote = 'saved'
        if saved_cuts == 0 and qt_cuts == 0:
            vote = 'both'
        return 'saved' if reads_as_saved else 'qt', vote

    def _places_of_coded_text(self, pos0, pos1, seltext):
        """ Text index where the coded text is, for each reading of a saved range that finds it:
        'saved', 'qt' for Qt positions, 'auto' for the earlier auto-code position. """

        places = {}
        if not isinstance(pos0, int) or not isinstance(pos1, int) or not isinstance(seltext, str) \
                or seltext == "" or pos0 < 0 or pos1 < pos0:
            return places
        wanted = seltext.replace('\u2029', '\n')
        if self.text[pos0:pos1] == wanted:
            places['saved'] = pos0
        qt_pos0, qt_pos1 = self.position_map.from_qt(pos0), self.position_map.from_qt(pos1)
        if self.text[qt_pos0:qt_pos1] == wanted:
            places['qt'] = qt_pos0
        start = self._auto_coded_index(pos0)
        if start is not None and pos1 - pos0 == len(wanted) and self.text[start:start + len(wanted)] == wanted:
            places['auto'] = start
        return places

    def _settle_ranges_that_read_in_two_places(self, rows, results, all_from_editor):
        """ A range can read its coded text where it was saved and also where another reading puts
        it, as with a word coded at every place. It follows the ranges of the code with that coded
        text that read in one place only. If those fit Qt positions and the earlier auto-code alike,
        it is taken as auto-coded. Without them, it is read as Qt positions if the other ranges of
        the file were.
        Args:
            rows : List of dictionaries with cid, owner, pos0, pos1, seltext
            results : List of (pos0, pos1, outcome, seltext), changed in place
            all_from_editor : True if the coded text tells Qt positions and no text positions
        Returns:
            Set of the row numbers settled by other ranges
        """

        settled = set()
        groups = {}
        for number, row in enumerate(rows):
            places = self._places_of_coded_text(row['pos0'], row['pos1'], row['seltext'])
            if places:
                groups.setdefault((row['cid'], row['owner'], row['seltext']), []).append((number, places))
        for members in groups.values():
            support = {'saved': 0, 'qt': 0, 'auto': 0}
            in_two_places = []
            for number, places in members:
                if len(set(places.values())) > 1:
                    in_two_places.append((number, places))
                elif len(places) < 3:  # With the three readings in one place the range tells nothing
                    for reading in places:
                        support[reading] += 1
            for number, places in in_two_places:
                place_support = {}
                for reading, place in places.items():
                    place_support[place] = max(place_support.get(place, 0), support[reading])
                best = max(place_support.values())
                chosen = [place for place, count in place_support.items() if count == best]
                if best > 0 and len(chosen) == 1:
                    place = chosen[0]
                    settled.add(number)
                elif best > 0 and set(chosen) == {places.get('qt'), places.get('auto')} \
                        and places.get('saved') not in chosen:
                    place = places['auto']
                    settled.add(number)
                elif best == 0 and all_from_editor and 'saved' in places and 'qt' in places:
                    place = places['qt']
                else:
                    continue
                if place == results[number][0]:
                    continue
                outcome = 'relocated'
                if place == places.get('saved'):
                    outcome = 'kept'
                elif place == places.get('qt'):
                    outcome = 'converted'
                length = len(rows[number]['seltext'])
                results[number] = (place, place + length, outcome, None)
        return settled

    def weigh_word_boundaries(self, ranges):
        """ Find if the coded text of the file was saved again, so it does not tell how a range was saved.
        Editing the text or resizing a coding saved it from the saved range, also for ranges coded by
        hand. The special function for emojis saved it as read from Qt positions, also for text positions.
        Coding keeps words whole, so many ranges that keep words whole only in the other reading tell.
        Call before stored_range.
        Args:
            ranges : List of (pos0, pos1, seltext) of all the coded text of the file
        """

        votes = {'saved': [], 'qt': []}
        for pos0, pos1, seltext in ranges:
            reading, vote = self._reading_and_vote(pos0, pos1, seltext)
            if reading is not None:
                votes[reading].append(vote)
        by_hand, as_saved = votes['saved'].count('qt'), votes['saved'].count('saved')
        cut_in_both = votes['saved'].count('unclear')
        # At least half of the ranges that read as saved. In a file that also has text positions, a
        # tenth of them and a third of those that cut words as saved, as imports seldom keep words
        # whole only when read as Qt positions
        self.coded_by_hand_likely = (by_hand > as_saved and 2 * by_hand >= len(votes['saved'])) \
            or (by_hand >= CLEAR_VOTES and SOME_VOTES_RATIO * by_hand >= len(votes['saved'])
                and 2 * by_hand >= cut_in_both)
        self.coded_by_hand_clear = by_hand >= CLEAR_VOTES and by_hand >= CLEAR_VOTES_RATIO * as_saved
        replaced, as_qt = votes['qt'].count('saved'), votes['qt'].count('qt')
        # At least a tenth of the ranges that read as Qt positions, as coding by hand seldom cuts words
        self.coded_text_replaced_likely = replaced >= 2 and SOME_VOTES_RATIO * replaced >= len(votes['qt'])
        self.coded_text_replaced_clear = replaced >= CLEAR_VOTES and replaced >= CLEAR_VOTES_RATIO * as_qt

    def stored_range(self, pos0, pos1, seltext=None):
        """ Stored range of a range saved before database v21.
        Args:
            pos0, pos1 : Integers, range as saved
            seltext : String or None, coded text as saved. Annotations and case text have none
        Returns:
            pos0, pos1, outcome : outcome is
                'kept', 'converted' : the coded text tells
                'relocated' : found by replaying the earlier auto-code
                'by hand' : read as Qt positions by the word boundaries, see weigh_word_boundaries
                'restored' : kept by the word boundaries, see weigh_word_boundaries
                'assumed' : read as Qt positions, nothing tells
        """

        text = self.text
        if not isinstance(pos0, int) or not isinstance(pos1, int) or pos0 < 0 or pos1 < pos0:
            return pos0, pos1, 'kept'
        if not isinstance(seltext, str):
            seltext = None
        qt_pos0, qt_pos1 = self.position_map.from_qt(pos0), self.position_map.from_qt(pos1)
        # Without coded text to tell, a range past the end of the text also as Qt positions is left as it is
        differs_as_qt = (qt_pos0, qt_pos1) != (pos0, pos1) and qt_pos1 <= len(text)
        if seltext:
            wanted = seltext.replace('\u2029', '\n')
            reading, vote = self._reading_and_vote(pos0, pos1, seltext)
            if text[pos0:pos1] == wanted:
                if reading == 'saved' and ((self.coded_by_hand_likely and vote == 'qt')
                                           or (self.coded_by_hand_clear and vote == 'both')):
                    return qt_pos0, min(qt_pos1, len(text)), 'by hand'
                return pos0, pos1, 'kept'
            if reading == 'qt':
                if (self.coded_text_replaced_likely and vote == 'saved') \
                        or (self.coded_text_replaced_clear and vote == 'both'):
                    return pos0, pos1, 'restored'
                return qt_pos0, min(qt_pos1, len(text)), 'converted'
            start = self._auto_coded_start(pos0, wanted)
            if start is not None:
                return start, start + len(wanted), 'relocated'
            if differs_as_qt:
                return qt_pos0, qt_pos1, 'assumed'
            return pos0, pos1, 'kept'
        if not differs_as_qt:
            return pos0, pos1, 'kept'
        if pos0 == 0 and len(text) - 1 <= pos1 <= len(text):  # All the text, as a file assigned to a case
            return pos0, pos1, 'kept'
        if pos1 <= len(text) and (self.position_map.splits_wide_character(pos0)
                                  or self.position_map.splits_wide_character(pos1)):
            return pos0, pos1, 'kept'
        saved_cuts, qt_cuts = self._word_cuts(pos0, pos1), self._word_cuts(qt_pos0, qt_pos1)
        if pos1 <= len(text) and saved_cuts == 0 and qt_cuts > 0:
            return pos0, pos1, 'kept'
        if pos1 <= len(text) and saved_cuts == qt_cuts and self.text_positions_likely:
            return pos0, pos1, 'kept'
        return qt_pos0, qt_pos1, 'assumed'

    def coded_text_ranges(self, rows):
        """ Stored ranges of all the coded text of the file. Call before stored_range for the
        annotations and case text of the file, that follow what most of the coded text tells.
        Args:
            rows : List of dictionaries with cid, owner, pos0, pos1, seltext
        Returns:
            List of (pos0, pos1, outcome, seltext), one for each row. seltext is the coded text
            to save, or None to keep it
        """

        results, replayed = self._ranges_and_replayed_ranges(rows, ())
        if replayed:
            # The replayed ranges tell nothing about how the other ranges were saved
            results, replayed = self._ranges_and_replayed_ranges(rows, set(replayed))
        for number, result in replayed.items():
            results[number] = result
        return results

    def _ranges_and_replayed_ranges(self, rows, not_weighed):
        """ Stored range of each row, and the ranges found by replaying the earlier auto-code backwards.
        The special function for emojis and the text edit mode replaced the coded text of shifted
        auto-coded ranges. Replaying the auto-code backwards gives one place for each. They are taken
        there when that gives whole words and the same text for three ranges of the code, or for two
        if one cuts words where it is. A range that reads that text in place counts.
        Args:
            rows : List of dictionaries with cid, owner, pos0, pos1, seltext
            not_weighed : Row numbers left out when weighing the word boundaries
        Returns:
            List of (pos0, pos1, outcome, seltext), one for each row
            Dictionary of row number: (pos0, pos1, 'relocated', seltext)
        """

        self.weigh_word_boundaries([(row['pos0'], row['pos1'], row['seltext'])
                                    for number, row in enumerate(rows) if number not in not_weighed])
        results = []
        from_editor = 0
        from_text = 0
        for row in rows:
            pos0, pos1, outcome = self.stored_range(row['pos0'], row['pos1'], row['seltext'])
            new_seltext = None
            if outcome in ('by hand', 'restored') or (outcome == 'assumed' and not row['seltext']):
                new_seltext = self.text[pos0:pos1]
            results.append((pos0, pos1, outcome, new_seltext))
            reading, vote = self._reading_and_vote(row['pos0'], row['pos1'], row['seltext'])
            if outcome in ('converted', 'by hand'):
                from_editor += 1
            elif outcome == 'restored' or (outcome == 'kept' and reading == 'saved'
                                           and (vote == 'saved' or not self.coded_by_hand_likely)):
                from_text += 1
        self.text_positions_likely = from_text > from_editor
        settled = self._settle_ranges_that_read_in_two_places(rows, results, from_editor > 0 and from_text == 0)
        ranges_in_place = {}  # (cid, owner, text): ranges that read their text and keep words whole
        for row, (pos0, pos1, outcome, _new_seltext) in zip(rows, results):
            if outcome != 'assumed' and isinstance(pos0, int) and isinstance(pos1, int) \
                    and self._word_cuts(pos0, pos1) == 0:
                key = (row['cid'], row['owner'], self.text[pos0:pos1])
                ranges_in_place[key] = ranges_in_place.get(key, 0) + 1
        candidates = {}
        for number, row in enumerate(rows):
            pos0, pos1, outcome, _new_seltext = results[number]
            if outcome not in ('kept', 'converted', 'restored', 'assumed') or number in settled \
                    or not isinstance(row['pos0'], int) or not isinstance(row['pos1'], int) \
                    or row['pos1'] <= row['pos0']:
                continue
            # A range past the end of the text is not sound where it is either
            cuts_words = pos1 > len(self.text) or self._word_cuts(pos0, pos1) > 0
            start = self._auto_coded_index(row['pos0'])
            if start is None or start == pos0:
                continue
            end = start + row['pos1'] - row['pos0']
            if end <= len(self.text) and self._word_cuts(start, end) == 0:
                key = (row['cid'], row['owner'], self.text[start:end])
                candidates.setdefault(key, []).append((number, start, end, cuts_words))
        replayed = {}
        for key, found in candidates.items():
            ranges_agreeing = len(found) + ranges_in_place.get(key, 0)
            if ranges_agreeing >= 3 or (ranges_agreeing == 2 and any(cuts_words for *_place, cuts_words in found)):
                for number, start, end, _cuts_words in found:
                    replayed[number] = (start, end, 'relocated', key[2])
        return results, replayed


def _drop_changes_that_duplicate(changes, unchanged_keys):
    """ Keep in place the rows whose new range is already used, as the table rows must stay unique.
    Args:
        changes : List of dictionaries with id, key (old unique key) and new_key
        unchanged_keys : Set of unique keys of the rows that do not change
    Returns:
        changes to apply, changes left in place
    """

    left_in_place = []
    while True:
        used = set(unchanged_keys)
        accepted = []
        rejected = []
        for change in changes:
            if change['new_key'] in used:
                rejected.append(change)
                continue
            used.add(change['new_key'])
            accepted.append(change)
        if not rejected:
            return accepted, left_in_place
        left_in_place += rejected
        unchanged_keys = set(unchanged_keys) | {change['key'] for change in rejected}
        changes = accepted


def legacy_position_changes(cur):
    """ Work out the stored ranges for a project saved before database v21. Reads only.
    Args:
        cur : Cursor of the project database
    Returns:
        Dictionary with code_text, annotation, case_text: lists of (pos0, pos1, id) to update,
        seltext: list of (seltext, ctid) to update,
        bookmark, av_bookmark: new bookmarkpos and avbookmarktextpos or None, details: list of
        dictionaries of the rows that could not be confirmed by their coded text or were left
        where they were, files: number of files with emojis or wide characters,
        emojis_counted_without_library: True if the earlier auto-code was replayed without the emoji library
    No row is deleted. A row whose new range is taken by another row of the same code is left as it is.
    """

    result = {'code_text': [], 'seltext': [], 'annotation': [], 'case_text': [], 'bookmark': None,
              'av_bookmark': None, 'details': [], 'files': 0, 'emojis_counted_without_library': False}
    cur.execute("select id, name from source where fulltext glob ? or fulltext glob ?",
                [WIDE_CHARACTER_GLOB, EMOJI_CHARACTER_GLOB])
    files = cur.fetchall()
    result['files'] = len(files)
    cur.execute("select bookmarkfile, bookmarkpos from project")
    bookmark = cur.fetchone()
    cur.execute("select source.av_text_id, avbookmarktextpos from project join source on source.id=avbookmarkfile")
    av_bookmark = cur.fetchone()
    for fid, name in files:
        cur.execute("select fulltext from source where id=?", [fid])
        legacy = LegacyTextPositions(cur.fetchone()[0])
        position_map = legacy.position_map
        if bookmark is not None and bookmark[0] == fid and isinstance(bookmark[1], int):
            new_bookmark = position_map.from_qt(bookmark[1])
            if new_bookmark != bookmark[1]:
                result['bookmark'] = new_bookmark
        if av_bookmark is not None and av_bookmark[0] == fid and isinstance(av_bookmark[1], int):
            new_bookmark = position_map.from_qt(av_bookmark[1])
            if new_bookmark != av_bookmark[1]:
                result['av_bookmark'] = new_bookmark

        cur.execute("select ctid, cid, pos0, pos1, seltext, owner from code_text where fid=? order by pos0, ctid",
                    [fid])
        coded = [dict(zip(('ctid', 'cid', 'pos0', 'pos1', 'seltext', 'owner'), row)) for row in cur.fetchall()]
        changes = []
        unchanged_keys = set()
        for row, (new_pos0, new_pos1, outcome, new_seltext) in zip(coded, legacy.coded_text_ranges(coded)):
            if new_seltext is not None and new_seltext != row['seltext']:
                result['seltext'].append((new_seltext, row['ctid']))
                if outcome == 'restored':
                    result['details'].append({'id': row['ctid'], 'table': 'code_text', 'file': name,
                                              'outcome': outcome, 'text': new_seltext})
            if (new_pos0, new_pos1) == (row['pos0'], row['pos1']):
                unchanged_keys.add((row['cid'], row['pos0'], row['pos1'], row['owner']))
                continue
            coded_text = new_seltext or row['seltext']
            changes.append({'id': row['ctid'], 'key': (row['cid'], row['pos0'], row['pos1'], row['owner']),
                            'new_key': (row['cid'], new_pos0, new_pos1, row['owner']), 'table': 'code_text',
                            'file': name, 'outcome': outcome,
                            'text': coded_text if isinstance(coded_text, str) else ""})
        changes, left_in_place = _drop_changes_that_duplicate(changes, unchanged_keys)
        result['code_text'] += [(change['new_key'][1], change['new_key'][2], change['id']) for change in changes]
        result['details'] += [change for change in changes
                              if change['outcome'] in ('relocated', 'by hand', 'assumed')]
        duplicate_ids = {change['id'] for change in left_in_place}
        result['seltext'] = [update for update in result['seltext'] if update[1] not in duplicate_ids]
        for change in left_in_place:
            change['outcome'] = 'duplicate'
        result['details'] += left_in_place

        cur.execute("select anid, pos0, pos1, owner from annotation where fid=? order by pos0, anid", [fid])
        changes = []
        unchanged_keys = set()
        for anid, pos0, pos1, owner in cur.fetchall():
            new_pos0, new_pos1, outcome = legacy.stored_range(pos0, pos1)
            if (new_pos0, new_pos1) == (pos0, pos1):
                unchanged_keys.add((pos0, pos1, owner))
                continue
            changes.append({'id': anid, 'key': (pos0, pos1, owner), 'new_key': (new_pos0, new_pos1, owner),
                            'table': 'annotation', 'file': name, 'outcome': outcome, 'text': ""})
        changes, left_in_place = _drop_changes_that_duplicate(changes, unchanged_keys)
        result['annotation'] += [(change['new_key'][0], change['new_key'][1], change['id']) for change in changes]
        for change in left_in_place:
            change['outcome'] = 'duplicate'
        result['details'] += left_in_place

        cur.execute("select id, pos0, pos1 from case_text where fid=?", [fid])
        for id_, pos0, pos1 in cur.fetchall():
            new_pos0, new_pos1, outcome = legacy.stored_range(pos0, pos1)
            if (new_pos0, new_pos1) != (pos0, pos1):
                result['case_text'].append((new_pos0, new_pos1, id_))
        if legacy.emojis_counted_without_library:
            result['emojis_counted_without_library'] = True
    return result


def apply_legacy_position_changes(cur, changes):
    """ Write the ranges from legacy_position_changes. The caller commits.
    Rows are first moved out of the way, as a row can take the unique range that another row leaves. """

    for table, id_column in (('code_text', 'ctid'), ('annotation', 'anid')):
        cur.execute(f"select ifnull(min(min(pos0, pos1)), 0) from {table} where typeof(pos0)='integer' "
                    "and typeof(pos1)='integer'")
        below_all = min(cur.fetchone()[0], 0) - 1
        cur.executemany(f"update {table} set pos0=?-{id_column}, pos1=?-{id_column} where {id_column}=?",
                        [(below_all, below_all, row[2]) for row in changes[table]])
        cur.executemany(f"update {table} set pos0=?, pos1=? where {id_column}=?", changes[table])
    cur.executemany("update code_text set seltext=? where ctid=?", changes['seltext'])
    cur.executemany("update case_text set pos0=?, pos1=? where id=?", changes['case_text'])
    if changes['bookmark'] is not None:
        cur.execute("update project set bookmarkpos=?", [changes['bookmark']])
    if changes['av_bookmark'] is not None:
        cur.execute("update project set avbookmarktextpos=?", [changes['av_bookmark']])


def emojis_counted_without_library_note():
    """ Text for the user when the earlier auto-code was replayed without the emoji library. """

    return _("The emoji library could not be used, so auto-coded segments after emojis were placed with the "
             "emoji table kept in QualCoder. Please check the auto-coded segments of the files with emojis.")


def legacy_position_changes_report(changes):
    """ Text for the user about the changes from legacy_position_changes. """

    lines = [_("Text positions were updated so that emojis and other special characters no longer shift "
               "coded text, annotations and case text."),
             _("Files with these characters: ") + str(changes['files']),
             _("Coded text segments updated: ") + str(len(changes['code_text'])),
             _("Annotations updated: ") + str(len(changes['annotation'])),
             _("Case text assignments updated: ") + str(len(changes['case_text'])),
             _("Coded text read again from its segment: ") + str(len(changes['seltext']))]
    if changes['emojis_counted_without_library']:
        lines += ["", emojis_counted_without_library_note()]
    outcome_titles = (('relocated', _("Auto-coded segments found again by their coded text, please check:")),
                      ('by hand', _("Segments read as coded by hand, as the saved range cut words, please check:")),
                      ('restored', _("Segments kept in place with their coded text read again, please check:")),
                      ('assumed', _("Segments with coded text that is not in the file, please check:")),
                      ('duplicate', _("Not updated, the same coding is already at that place, please check:")))
    for outcome, title in outcome_titles:
        details = [detail for detail in changes['details'] if detail['outcome'] == outcome]
        if not details:
            continue
        lines += ["", title]
        for detail in details[:MAXIMUM_REPORTED_ROWS]:
            id_name = 'ctid' if detail['table'] == 'code_text' else 'anid'
            text = detail['text'].replace('\u2029', ' ').replace('\n', ' ')
            lines.append(f"{detail['file']}, {id_name}: {detail['id']}  {text[:60]}")
        if len(details) > MAXIMUM_REPORTED_ROWS:
            lines.append(_("and more, not listed: ") + str(len(details) - MAXIMUM_REPORTED_ROWS))
    return "\n".join(lines)


# --- coded text that is not at its saved coded text --- 2026-12-15
def coded_text_not_at_its_range(cur, file_ids=None):
    """ Coded text segments whose saved coded text is not the text of their range, as after coding
    with a QualCoder earlier than database v21, and the place where that text is. Reads only.
    Annotations and case text have no saved text, so they cannot be checked.
    Args:
        cur : Cursor of the project database
        file_ids : List of source ids, or None for all files
    Returns:
        List of dictionaries with ctid, cid, owner, fid, file, pos0, pos1, seltext, text_in_place,
        new_pos0, new_pos1 : the place of the saved coded text, or None if it is not in the file
        found_as : 'qt' read as Qt positions, 'auto' as the earlier auto-code, 'only place',
            'nearest place' or None
        sure : True if it reads as saved by an earlier QualCoder, in one place only. A place found by
            searching the text is not sure, as an earlier edit mode could save the coded text again
        taken : True if a segment of the same code and coder that stays is at that place
        moves_after : ctid of the listed segment that is at that place now and has to move too, or None
        in_place : True if the range reads its coded text, but an earlier QualCoder would have saved
            there a segment coded elsewhere, and another listed segment belongs at that range
        places : Number of places where it reads as saved by an earlier QualCoder
    """

    cur.execute("select distinct fid from code_text")
    coded_file_ids = [row[0] for row in cur.fetchall() if file_ids is None or row[0] in file_ids]
    found = []
    for fid in coded_file_ids:
        cur.execute("select name, fulltext from source where id=?", [fid])
        source = cur.fetchone()
        if source is None or not isinstance(source[1], str):
            continue
        cur.execute("select ctid, cid, pos0, pos1, seltext, owner from code_text where fid=? order by pos0, ctid",
                    [fid])
        found += _segments_not_at_their_coded_text(fid, source[0], source[1], cur.fetchall())
    return found


def _segments_not_at_their_coded_text(fid, name, text, rows):
    """ The items of coded_text_not_at_its_range for the code_text rows of one file. """

    legacy = []  # Made when the first range needs it

    def places_of_coded_text(pos0, pos1, seltext):
        if not legacy:
            legacy.append(LegacyTextPositions(text))
        places = legacy[0]._places_of_coded_text(pos0, pos1, seltext)
        places.pop('saved', None)
        return places

    def new_item(ctid, cid, pos0, pos1, seltext, owner, sound_range):
        return {'ctid': ctid, 'cid': cid, 'owner': owner, 'fid': fid, 'file': "" if name is None else str(name),
                'pos0': pos0, 'pos1': pos1, 'seltext': seltext, 'text_in_place': text[pos0:pos1] if sound_range else "",
                'new_pos0': None, 'new_pos1': None, 'found_as': None, 'sure': False, 'taken': False,
                'moves_after': None, 'in_place': False, 'places': 0}

    items = {}  # ctid: item
    earlier_places = {}  # ctid: places read as an earlier QualCoder saved them
    for ctid, cid, pos0, pos1, seltext, owner in rows:
        if not isinstance(seltext, str) or seltext == "":
            continue
        wanted = seltext.replace('\u2029', '\n')
        sound_range = isinstance(pos0, int) and isinstance(pos1, int) and 0 <= pos0 <= pos1
        if sound_range and text[pos0:pos1] == wanted:
            continue
        item = new_item(ctid, cid, pos0, pos1, seltext, owner, sound_range)
        place = None
        places = places_of_coded_text(pos0, pos1, seltext) if sound_range else {}
        if places:
            earlier_places[ctid] = places
            item['found_as'] = 'qt' if 'qt' in places else 'auto'
            place = places[item['found_as']]
            item['places'] = len(set(places.values()))
            item['sure'] = item['places'] == 1
        if place is None:
            place = text.find(wanted)
            if place != -1 and text.find(wanted, place + 1) == -1:
                item['found_as'] = 'only place'
            elif place != -1:
                item['found_as'] = 'nearest place'
                anchor = pos0 if sound_range else 0
                before, after = text.rfind(wanted, 0, anchor + len(wanted)), text.find(wanted, anchor)
                place = before if after == -1 or (before != -1 and anchor - before <= after - anchor) else after
        if place is not None and place != -1:
            item['new_pos0'], item['new_pos1'] = place, place + len(wanted)
        items[ctid] = item
    if not items:
        return []
    # A range that reads in two places follows the ranges of its code and coded text that read in one.
    # Without them it is taken as auto-coded if the code has that coded text more than once in the file
    readings_of_group = {}
    for ctid, places in earlier_places.items():
        if len(places) == 1:
            group = (items[ctid]['cid'], items[ctid]['owner'], items[ctid]['seltext'])
            readings_of_group.setdefault(group, set()).update(places)
    group_sizes = {}
    for _ctid, cid, _pos0, _pos1, seltext, owner in rows:
        if isinstance(seltext, str):
            group_sizes[(cid, owner, seltext)] = group_sizes.get((cid, owner, seltext), 0) + 1
    for ctid, places in earlier_places.items():
        item = items[ctid]
        if item['sure']:
            continue
        group = (item['cid'], item['owner'], item['seltext'])
        readings = readings_of_group.get(group, set())
        if readings == {'auto'} or (len(readings) != 1 and group_sizes[group] > 1):
            item['found_as'] = 'auto'
            item['new_pos0'], item['new_pos1'] = places['auto'], places['auto'] + item['new_pos1'] - item['new_pos0']
    holders = {(cid, pos0, pos1, owner): ctid for ctid, cid, pos0, pos1, _seltext, owner in rows}
    rows_by_ctid = {row[0]: row for row in rows}
    # A segment at the place of a listed one reads its text by chance if it reads elsewhere as that one does
    to_follow = [item for item in items.values() if item['found_as'] in ('qt', 'auto')]
    while to_follow:
        item = to_follow.pop()
        holder = holders.get((item['cid'], item['new_pos0'], item['new_pos1'], item['owner']))
        if holder is None or holder in items:
            continue
        ctid, cid, pos0, pos1, seltext, owner = rows_by_ctid[holder]
        places = places_of_coded_text(pos0, pos1, seltext)
        # The readings that put the listed segment at its place, the earlier auto-code first
        readings = [reading for reading in ('auto', 'qt') if places.get(reading) not in (None, pos0)
                    and earlier_places[item['ctid']].get(reading) == item['new_pos0']]
        if not readings:
            continue
        place = places[readings[0]]
        held = new_item(ctid, cid, pos0, pos1, seltext, owner, True)
        held.update({'new_pos0': place, 'new_pos1': place + pos1 - pos0, 'in_place': True, 'places': 1,
                     'found_as': 'qt' if places.get('qt') == place else 'auto'})
        items[ctid] = held
        earlier_places[ctid] = places
        to_follow.append(held)
    sure_alone = {ctid: item['sure'] for ctid, item in items.items()}
    dropped = True
    while dropped:
        _settle_which_segments_can_move(items, holders, sure_alone)
        # A segment that reads its text where it is and cannot move is not listed
        stays = [ctid for ctid, item in items.items() if item['in_place'] and item['taken']]
        dropped = len(stays) > 0
        for ctid in stays:
            del items[ctid]
    order = {row[0]: number for number, row in enumerate(rows)}
    return sorted(items.values(), key=lambda item: order[item['ctid']])


def _settle_which_segments_can_move(items, holders, sure_alone):
    """ Set taken, moves_after and sure of the items, by the segments that are at their places now.
    Args:
        items : Dictionary of ctid: item of coded_text_not_at_its_range, of one file
        holders : Dictionary of (cid, pos0, pos1, owner): ctid, of the ranges of the file as saved
        sure_alone : Dictionary of ctid: True if the place of the item is sure, leaving other segments aside
    """

    claimed = set()
    for ctid, item in sorted(items.items(), key=lambda entry: not sure_alone[entry[0]]):
        item['taken'], item['moves_after'], item['sure'] = False, None, sure_alone[ctid]
        if item['new_pos0'] is None:
            continue
        new_range = (item['cid'], item['new_pos0'], item['new_pos1'], item['owner'])
        holder = holders.get(new_range)
        if new_range in claimed or (holder is not None and holder not in items):
            item['taken'] = True
        elif holder is not None:
            item['moves_after'] = holder
        claimed.add(new_range)
    changed = True
    while changed:
        changed = False
        for item in items.values():
            if item['moves_after'] is None:
                continue
            other = items[item['moves_after']]
            if other['taken'] or other['new_pos0'] is None:
                item['taken'], item['moves_after'], changed = True, None, True
            elif item['sure'] and not other['sure']:
                item['sure'], changed = False, True


def move_coded_text_to_its_place(cur, items):
    """ Write the new ranges of items from coded_text_not_at_its_range. The caller commits.
    The saved coded text is not changed and no row is deleted. """

    apply_legacy_position_changes(cur, {
        'code_text': [(item['new_pos0'], item['new_pos1'], item['ctid']) for item in items], 'seltext': [],
        'annotation': [], 'case_text': [], 'bookmark': None, 'av_bookmark': None})


def coded_text_moves_report(items):
    """ Text for the journal about the items moved by move_coded_text_to_its_place. """

    lines = [_("Coded text segments moved to their saved coded text: ") + str(len(items))]
    for item in items[:MAXIMUM_REPORTED_ROWS]:
        text = item['seltext'].replace('\u2029', ' ').replace('\n', ' ')
        lines.append(f"{item['file']}, ctid: {item['ctid']}  {item['pos0']}-{item['pos1']} > "
                     f"{item['new_pos0']}-{item['new_pos1']}  {text[:60]}")
    if len(items) > MAXIMUM_REPORTED_ROWS:
        lines.append(_("and more, not listed: ") + str(len(items) - MAXIMUM_REPORTED_ROWS))
    return "\n".join(lines)


def report_journal_name(cur, title, date_time):
    """ Name for a journal entry that holds a report: an underscore first, to tell it from the journals
    of the user, then the title and the date. Only the characters that the Journals dialog accepts,
    and a number at the end if the name is taken, as journal names are unique. """

    name = re.sub(r"[^\w -]", "_", f"_{title} {date_time.strftime('%Y-%m-%d %H%M%S')}")
    unused_name = name
    number = 1
    while cur.execute("select 1 from journal where name=?", [unused_name]).fetchone() is not None:
        number += 1
        unused_name = f"{name}_{number}"
    return unused_name


def _backup_holds_the_positions(backup_path, cur):
    """ True if the project backup has the coded text, annotation and case text ranges as they are now. """

    database_path = Path(backup_path) / "data.qda"
    if not database_path.is_file():
        return False
    queries = ("select ctid, pos0, pos1, seltext from code_text order by ctid",
               "select anid, pos0, pos1 from annotation order by anid",
               "select id, pos0, pos1 from case_text order by id")
    try:
        backup_conn = sqlite3.connect(database_path)
        try:
            backup_cur = backup_conn.cursor()
            for query in queries:
                if backup_cur.execute(query).fetchall() != cur.execute(query).fetchall():
                    return False
        finally:
            backup_conn.close()
    except sqlite3.Error:
        return False
    return True


def save_backup_before_position_changes(app, suffix):
    """ Save a project backup that is kept when the project closes, before positions are changed.
    A backup of the same hour is used only if it holds the positions as they are now.
    Args:
        app : App object
        suffix : String, end of the backup name
    Returns:
        msg, backup_path
    Raises:
        OSError if the backup could not be saved
    """

    msg, backup_path = app.save_backup(suffix)
    if not _backup_holds_the_positions(backup_path, app.conn.cursor()):
        minutes_seconds = datetime.datetime.now().strftime("%M%S")
        msg, backup_path = app.save_backup(f"{suffix}_{minutes_seconds}")
        if not _backup_holds_the_positions(backup_path, app.conn.cursor()):
            raise OSError(_("The backup before the update could not be saved."))
    app.delete_backup_path_name = ""  # Keep this backup when the project closes
    return msg, backup_path
