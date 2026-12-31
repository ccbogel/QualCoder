from collections import Counter
import sqlite3
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtTest import QSignalSpy, QTest

from qualcoder.ai_chat import DialogAIChat
from qualcoder.ai_chat_transcript import ChatMessageLabel, ChatTranscript
from qualcoder.ai_ui import ai_chat_signal_emitter


class TestAiChatTranscript(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    @staticmethod
    def text_point(label: ChatMessageLabel, offset: int) -> QtCore.QPoint:
        """Find a position on the first line of a test message."""

        doc = label.text_document()
        block = doc.firstBlock()
        top = doc.documentLayout().blockBoundingRect(block).top()
        line = block.layout().lineAt(0)
        x, _ = line.cursorToX(offset)
        return label.contentsRect().topLeft() + QtCore.QPoint(round(x), round(top + line.y() + line.height() / 2))

    @staticmethod
    def send_drag_event(label: ChatMessageLabel, event_type: QtCore.QEvent.Type,
                        target: QtCore.QPoint) -> None:
        """Deliver a move or release to the label holding the mouse grab."""

        left = QtCore.Qt.MouseButton.LeftButton
        no_button = QtCore.Qt.MouseButton.NoButton
        button, buttons = (left, no_button) if event_type == QtCore.QEvent.Type.MouseButtonRelease else (no_button, left)
        event = QtGui.QMouseEvent(
            event_type, QtCore.QPointF(label.mapFromGlobal(target)), QtCore.QPointF(target),
            button, buttons, QtCore.Qt.KeyboardModifier.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(label, event)

    def test_dragging_across_messages_selects_and_copies_in_both_directions(self):
        host = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(host)
        transcript = ChatTranscript(host)
        layout.addWidget(transcript)
        messages = [
            ("user", "Alpha question"),
            ("ai", '<a href="quote:3_8_10">Source link</a>'),
            ("ai", "Closing answer"),
        ]
        transcript.set_messages(1, messages)
        host.resize(640, 350)
        host.show()
        self.addCleanup(host.close)
        self.qt_app.processEvents()
        first, middle, last = transcript.labels
        links = QSignalSpy(transcript.link_activated)
        first_point = self.text_point(first, 6)
        last_point = self.text_point(last, 7)
        unselected = middle.grab().toImage()

        for start, start_point, end, end_point in (
            (first, first_point, last, last_point),
            (last, last_point, first, first_point),
        ):
            with self.subTest(role=start.property("chatRole")):
                QTest.mousePress(start, QtCore.Qt.MouseButton.LeftButton, pos=start_point)
                target = end.mapToGlobal(end_point)
                self.send_drag_event(start, QtCore.QEvent.Type.MouseMove, target)
                self.send_drag_event(start, QtCore.QEvent.Type.MouseButtonRelease, target)

                self.assertEqual(["question", "Source link", "Closing"],
                                 [label.selectedText() for label in transcript.labels])
                self.assertNotEqual(unselected, middle.grab().toImage())
                QTest.keySequence(start, QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Copy))
                self.assertEqual("question\n\nSource link\n\nClosing", self.qt_app.clipboard().text())

        transcript.set_messages(1, [*messages[:2], ("ai", "Closing answer with more text")])
        self.assertEqual("question\n\nSource link\n\nClosing", transcript.selected_text())
        link_point = self.text_point(middle, 3)
        QTest.mousePress(middle, QtCore.Qt.MouseButton.LeftButton, pos=link_point)
        target = last.mapToGlobal(last_point)
        self.send_drag_event(middle, QtCore.QEvent.Type.MouseMove, target)
        self.send_drag_event(middle, QtCore.QEvent.Type.MouseButtonRelease, target)
        self.assertEqual([], list(links))
        QTest.mouseClick(middle, QtCore.Qt.MouseButton.LeftButton, pos=link_point)
        self.assertEqual([["quote:3_8_10"]], list(links))
        self.assertEqual("", transcript.selected_text())

    def test_dragging_near_the_viewport_edge_scrolls_and_extends_the_selection(self):
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        transcript = ChatTranscript(scroll.viewport(), scroll_area=scroll)
        scroll.setWidget(transcript)
        transcript.set_messages(1, [("ai", f"Message {idx}") for idx in range(30)])
        scroll.resize(400, 180)
        scroll.show()
        self.addCleanup(scroll.close)
        self.qt_app.processEvents()
        first = transcript.labels[0]
        QTest.mousePress(first, QtCore.Qt.MouseButton.LeftButton, pos=self.text_point(first, 0))
        edge = scroll.viewport().mapToGlobal(QtCore.QPoint(100, scroll.viewport().height() + 10))
        scrolled = QSignalSpy(scroll.verticalScrollBar().valueChanged)
        self.send_drag_event(first, QtCore.QEvent.Type.MouseMove, edge)
        self.assertTrue(scrolled.wait(1000))
        self.send_drag_event(first, QtCore.QEvent.Type.MouseButtonRelease, edge)
        self.assertGreater(scroll.verticalScrollBar().value(), 0)
        self.assertIn("Message 1", transcript.selected_text())
        self.assertFalse(transcript._scroll_timer.isActive())

    def test_keyboard_and_shift_click_extend_selection_across_messages(self):
        host = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(host)
        transcript = ChatTranscript(host)
        layout.addWidget(transcript)
        transcript.set_messages(1, [("ai", "Alpha"), ("ai", "Bravo"), ("ai", "Charlie")])
        first, second, third = transcript.labels
        for label in transcript.labels:
            label.setFont(QtGui.QFont("Courier New", 12))
        host.resize(400, 250)
        host.show()
        self.addCleanup(host.close)
        self.qt_app.processEvents()
        key = QtGui.QKeySequence.StandardKey

        QTest.mouseClick(first, QtCore.Qt.MouseButton.LeftButton, pos=self.text_point(first, 4))
        for _ in range(3):
            QTest.keySequence(first, QtGui.QKeySequence(key.SelectNextChar))
        self.assertEqual("a\n\nB", transcript.selected_text())
        QTest.keySequence(first, QtGui.QKeySequence(key.SelectPreviousChar))
        self.assertEqual("a\n\n", transcript.selected_text())

        QTest.mouseClick(first, QtCore.Qt.MouseButton.LeftButton, pos=self.text_point(first, 2))
        QTest.keySequence(first, QtGui.QKeySequence(key.SelectNextLine))
        self.assertEqual("pha\n\nBr", transcript.selected_text())
        QTest.keySequence(first, QtGui.QKeySequence(key.SelectNextLine))
        self.assertEqual("pha\n\nBravo\n\nCh", transcript.selected_text())

        QTest.mouseClick(third, QtCore.Qt.MouseButton.LeftButton, pos=self.text_point(third, 3))
        QTest.mouseClick(second, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.ShiftModifier,
                         self.text_point(second, 2))
        self.assertEqual("avo\n\nCha", transcript.selected_text())
        QTest.keySequence(second, QtGui.QKeySequence(key.SelectAll))
        self.assertEqual("Alpha\n\nBravo\n\nCharlie", transcript.selected_text())

    def test_context_menu_select_all_highlights_every_message_in_the_same_color(self):
        app = SimpleNamespace(
            ai=None, ai_mcp_server=None,
            settings={"font": "Sans Serif", "fontsize": 10, "docfontsize": 11, "treefontsize": 10},
            highlight_color=lambda: "#365eab",
        )
        self.enterContext(patch("builtins._", lambda text: text, create=True))
        main_window = QtWidgets.QMainWindow()
        chat = DialogAIChat(app, QtWidgets.QTextEdit(main_window), main_window)
        self.addCleanup(chat.deleteLater)
        chat.ai_busy_timer.stop()
        palette = chat.palette()
        selection_color = QtGui.QColor("#b31585")
        role = QtGui.QPalette.ColorRole.Highlight
        palette.setColor(QtGui.QPalette.ColorGroup.Active, role, selection_color)
        palette.setColor(QtGui.QPalette.ColorGroup.Inactive, role, QtGui.QColor("#73f288"))
        chat.setPalette(palette)
        chat.init_styles()
        chat.transcript.set_messages(1, [("header", "Chat title"), ("user", "Question"), ("ai", "Answer")])
        chat.resize(640, 420)
        chat.show()
        self.addCleanup(chat.hide)
        self.qt_app.processEvents()

        _, question, answer = chat.transcript.labels
        question.setFocus()
        key = QtGui.QKeySequence.StandardKey

        def trigger_select_all(menu, _position):
            action = next(item for item in menu.actions() if item.shortcut() == QtGui.QKeySequence(key.SelectAll))
            action.trigger()

        point = self.text_point(question, 0)
        event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, point, question.mapToGlobal(point))
        with patch.object(QtWidgets.QMenu, "exec", new=trigger_select_all):
            QtWidgets.QApplication.sendEvent(question, event)

        self.assertEqual("Chat title\n\nQuestion\n\nAnswer", chat.transcript.selected_text())
        for label in (question, answer):
            pixels = label.grab().toImage()
            colors = Counter(
                pixels.pixelColor(x, y).name() for y in range(pixels.height()) for x in range(pixels.width())
            )
            self.assertTrue(colors[selection_color.name()], (label.property("chatRole"), colors.most_common(5)))
        QTest.keySequence(question, QtGui.QKeySequence(key.Copy))
        self.assertEqual("Chat title\n\nQuestion\n\nAnswer", self.qt_app.clipboard().text())

    def test_copy_preserves_basic_formatting_across_selected_messages(self):
        host = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(host)
        transcript = ChatTranscript(host)
        layout.addWidget(transcript)
        transcript.set_messages(1, [
            ("user", "<p>Ignore <strong>Bold 😀</strong> <em>Italic</em></p>"),
            ("ai", "<ul><li>Bullet</li></ul><ol start='3'><li>First</li><li>Second</li></ol>"),
            ("ai", "<p>Ending ignored</p>"),
        ])
        first, middle, last = transcript.labels
        host.resize(640, 350)
        host.show()
        self.addCleanup(host.close)
        self.qt_app.processEvents()
        copy_key = QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Copy)

        first.setSelection(7, 7)
        QTest.keySequence(first, copy_key)
        clipboard = self.qt_app.clipboard()
        self.assertEqual("Bold 😀", clipboard.text())
        self.assertTrue(clipboard.mimeData().hasHtml())

        QTest.mouseClick(first, QtCore.Qt.MouseButton.LeftButton, pos=self.text_point(first, 7))
        QTest.mouseClick(last, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.ShiftModifier,
                         self.text_point(last, 6))

        def trigger_copy(menu, _position):
            next(action for action in menu.actions() if action.shortcut() == copy_key).trigger()

        point = self.text_point(middle, 0)
        event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, point, middle.mapToGlobal(point))
        with patch.object(QtWidgets.QMenu, "exec", new=trigger_copy):
            QtWidgets.QApplication.sendEvent(middle, event)

        self.assertEqual("Bold 😀 Italic\n\nBullet\nFirst\nSecond\n\nEnding", clipboard.text())
        copied = QtGui.QTextDocument()
        copied.setHtml(clipboard.mimeData().html())
        self.assertNotIn("Ignore", copied.toPlainText())
        self.assertNotIn("ignored", copied.toPlainText())
        self.assertEqual(QtGui.QFont.Weight.Bold, copied.find("Bold").charFormat().fontWeight())
        self.assertTrue(copied.find("Italic").charFormat().fontItalic())
        bullet_list = copied.find("Bullet").block().textList()
        numbered_list = copied.find("First").block().textList()
        self.assertEqual(QtGui.QTextListFormat.Style.ListDisc, bullet_list.format().style())
        self.assertEqual(QtGui.QTextListFormat.Style.ListDecimal, numbered_list.format().style())
        self.assertEqual(2, numbered_list.count())
        self.assertIsNone(copied.find("Ending").block().textList())

    def test_streaming_reuses_labels_without_changing_earlier_messages(self):
        host = QtWidgets.QWidget()
        transcript = ChatTranscript(host)
        history = ("user", "<p>What themes recur?</p>")
        transcript.set_messages(1, [history, ("ai", "<p>Analyzing…</p>")])
        prompt, response = transcript.labels
        prompt.setSelection(0, 4)

        updated_response = '<p>See <a href="quote:3_8_10">the interview</a>.</p>'
        transcript.set_messages(1, [history, ("ai", updated_response)])

        self.assertIs(transcript.labels[0], prompt)
        self.assertIs(transcript.labels[1], response)
        self.assertEqual(prompt.selectedText(), "What")
        self.assertEqual(transcript.html_content(), history[1] + updated_response)
        links = QSignalSpy(transcript.link_activated)
        response.linkActivated.emit("quote:3_8_10")
        self.assertEqual(list(links), [["quote:3_8_10"]])

        transcript.set_messages(2, [history])
        self.assertIsNot(transcript.labels[0], prompt)

    def test_chat_search_filters_results_and_reveals_the_selected_occurrence(self):
        app = SimpleNamespace(
            ai=None,
            ai_mcp_server=None,
            settings={"font": "Sans Serif", "fontsize": 10, "docfontsize": 11, "treefontsize": 10},
            highlight_color=lambda: "#365eab",
        )
        self.enterContext(patch("builtins._", lambda text: text, create=True))
        main_window = QtWidgets.QMainWindow()
        chat = DialogAIChat(app, QtWidgets.QTextEdit(main_window), main_window)
        self.addCleanup(chat.deleteLater)
        self.addCleanup(chat.hide)
        chat.ai_busy_timer.stop()
        chat.chat_history_conn = sqlite3.connect(":memory:")
        self.addCleanup(chat.chat_history_conn.close)
        chat.chat_history_conn.executescript(
            "CREATE TABLE chats (id, name, analysis_type, summary, date, analysis_prompt);"
            "INSERT INTO chats VALUES (1, 'Word', 'general chat', '', '2026-01-03', ''),"
            " (2, 'A word', 'general chat', '', '2026-01-02', ''),"
            " (3, 'Elsewhere', 'general chat', '', '2026-01-01', '');"
            "CREATE TABLE chat_messages (id, chat_id, msg_type, msg_author, msg_content);"
        )
        message = "Word words word.\n\n" + "A line with context.\n\n" * 50 + "😀 **word** here."
        chat.chat_history_conn.executemany("INSERT INTO chat_messages VALUES (?, ?, ?, ?, ?)", [
            (1, 1, "user", "User", message),
            (2, 1, "ai", "Agent", "Another word."),
            (3, 3, "user", "User", "word in another chat"),
        ])
        chat.fill_chat_list()
        chat._set_chat_list_current_row(0)
        chat.resize(620, 420)
        chat.show()
        self.qt_app.processEvents()
        scrollbar = chat.ui.scrollArea_ai_output.verticalScrollBar()
        scrollbar.setValue(0)
        original_html = chat.transcript.html_content()
        title_matches = []

        def use_search_dialog(dialog):
            dialog.show()
            results = dialog.findChild(QtWidgets.QTreeWidget, "treeWidget_results")
            dialog.findChild(QtWidgets.QLineEdit, "lineEdit_query").setText("word")
            search_button = dialog.findChild(QtWidgets.QPushButton, "pushButton_search")
            search_button.click()
            self.assertEqual(results.topLevelItemCount(), 6)
            self.assertEqual([results.topLevelItem(i).text(0) for i in range(6)], ["Word", "", "", "", "", ""])
            title_matches.append(results.topLevelItem(0).data(0, QtCore.Qt.ItemDataRole.UserRole))
            dialog.findChild(QtWidgets.QCheckBox, "checkBox_whole_words").setChecked(True)
            self.assertEqual(results.topLevelItemCount(), 5)
            dialog.findChild(QtWidgets.QCheckBox, "checkBox_match_case").setChecked(True)
            self.assertEqual(results.topLevelItemCount(), 3)
            all_chats = dialog.findChild(QtWidgets.QCheckBox, "checkBox_all_chats")
            all_chats.setChecked(True)
            self.assertEqual(results.topLevelItemCount(), 5)
            self.assertEqual([results.topLevelItem(i).text(0) for i in range(5)], ["Word", "", "", "A word", "Elsewhere"])
            self.assertIn("<b>word</b>", results.topLevelItem(0).toolTip(1))
            self.assertTrue(results.topLevelItem(3).text(1).startswith("Chat title"))
            title_matches.append(results.topLevelItem(3).data(0, QtCore.Qt.ItemDataRole.UserRole))
            self.assertEqual(results.topLevelItem(0).icon(0).cacheKey(),
                             chat.chat_list_model.item(0).icon().cacheKey())
            self.assertTrue(results.topLevelItem(1).icon(0).isNull())
            match_case = dialog.findChild(QtWidgets.QCheckBox, "checkBox_match_case")
            match_case.setChecked(False)
            self.assertEqual(results.topLevelItemCount(), 7)
            self.assertTrue(results.topLevelItem(0).text(1).startswith("Chat title"))
            self.assertEqual(results.topLevelItem(1).text(0), "")
            results.grab()  # Exercise the rich-text delegate.

            match_case.setChecked(True)
            all_chats.setChecked(False)
            results.setCurrentItem(results.topLevelItem(1))
            return QtWidgets.QDialog.DialogCode.Accepted

        with patch.object(QtWidgets.QDialog, "exec", new=use_search_dialog):
            chat.search_chat()
        self.qt_app.processEvents()

        self.assertGreater(scrollbar.value(), 0)
        document = chat.transcript.labels[chat._transcript_message_rows[1]].text_document()
        first_hit = document.find("word", 0, QtGui.QTextDocument.FindFlag.FindCaseSensitively
                                  | QtGui.QTextDocument.FindFlag.FindWholeWords)
        last_hit = document.find("word", first_hit)
        self.assertEqual(first_hit.charFormat().background().style(), QtCore.Qt.BrushStyle.NoBrush)
        self.assertEqual(last_hit.charFormat().background().color(),
                         chat.transcript.palette().color(QtGui.QPalette.ColorRole.Highlight))
        self.assertEqual(chat.transcript.html_content(), original_html)
        position = scrollbar.value()
        chat._open_chat_match(title_matches[0])
        self.qt_app.processEvents()
        self.assertEqual(scrollbar.value(), position)
        document = chat.transcript.labels[chat._transcript_message_rows[1]].text_document()
        self.assertEqual(document.find("word", first_hit.position()).charFormat().background().style(),
                         QtCore.Qt.BrushStyle.NoBrush)
        chat._open_chat_match(title_matches[1])
        self.assertEqual(chat.current_chat_idx, 1)
        self.assertNotIn("here.", chat.transcript.html_content())

    def test_narrow_transcript_wraps_long_prompt_in_a_right_aligned_bubble(self):
        host = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(host)
        transcript = ChatTranscript(host)
        layout.addWidget(transcript)
        transcript.set_messages(1, [
            ("user", "<p>" + "What themes recur across the interviews? " * 7 + "</p>"),
            ("ai", "<p>Two themes recur.</p>"),
        ])
        host.resize(320, 500)
        host.show()
        self.qt_app.processEvents()

        prompt, response = transcript.labels
        self.assertGreater(prompt.x(), response.x())
        self.assertEqual(prompt.geometry().right(), response.geometry().right())
        self.assertGreaterEqual(prompt.height(), prompt.heightForWidth(prompt.width()))
        self.assertTrue(prompt.textInteractionFlags() & QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        host.close()

    def test_header_divider_matches_the_text_column_at_wide_and_narrow_widths(self):
        host = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(host)
        transcript = ChatTranscript(host)
        layout.addWidget(transcript)
        transcript.set_messages(1, [("header", "<h1>Interview themes</h1>"), ("ai", "<p>Two themes recur.</p>")])
        host.show()
        self.addCleanup(host.close)

        divider = transcript.findChild(QtWidgets.QFrame, "chatHeaderDivider")
        header, answer = transcript.labels
        for width in (1200, 340):
            with self.subTest(width=width):
                host.resize(width, 420)
                self.qt_app.processEvents()
                self.assertEqual(divider.width(), header.width())
                self.assertLess(divider.width(), transcript.width())
                self.assertEqual(divider.mapTo(transcript, QtCore.QPoint()).x(),
                                 header.mapTo(transcript, QtCore.QPoint()).x())
                self.assertEqual(header.width(), answer.width())
                self.assertLessEqual(answer.width(), transcript.column_maximum_width)
                self.assertLess(
                    header.mapTo(transcript, header.rect().bottomLeft()).y(),
                    divider.mapTo(transcript, divider.rect().topLeft()).y(),
                )

        transcript.set_messages(None, [("placeholder", "<p>Start a new chat.</p>")])
        self.assertFalse(divider.isVisible())

    def test_streaming_follows_the_bottom_as_the_scroll_range_changes(self):
        stream = SimpleNamespace(text="Opening sentence.", get_streaming_output=lambda run_id: stream.text)
        app = SimpleNamespace(
            ai=stream,
            ai_mcp_server=None,
            settings={"font": "Sans Serif", "fontsize": 10, "docfontsize": 11, "treefontsize": 10},
            highlight_color=lambda: "#365eab",
        )
        self.enterContext(patch("builtins._", lambda text: text, create=True))
        main_window = QtWidgets.QMainWindow()
        chat = DialogAIChat(app, QtWidgets.QTextEdit(main_window), main_window)
        self.addCleanup(chat.deleteLater)
        chat.ai_busy_timer.stop()
        self.enterContext(patch.object(chat, "replace_references", side_effect=lambda text, **kwargs: text))
        chat.current_chat_idx = 0
        chat.current_streaming_chat_idx = 0
        chat.current_streaming_run_id = "run"
        chat.chat_list = [(1, "Interview themes", "general chat", "", "", "")]
        chat.chat_msg_list = [(1, 1, "user", "Kai", "What did the interviews show?")]
        chat.set_sidebar_mode(True)
        chat.resize(340, 420)
        chat.show()
        self.addCleanup(chat.hide)
        chat.update_chat_window()
        self.qt_app.processEvents()

        scrollbar = chat.ui.scrollArea_ai_output.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        range_updates = []
        scrollbar.rangeChanged.connect(lambda minimum, maximum: range_updates.append((scrollbar.value(), maximum)))

        def append_streamed_text():
            range_changed = QSignalSpy(scrollbar.rangeChanged)
            stream.text += " Additional interview findings." * 100
            chat.ai_stream_render_pending = True
            chat._flush_stream_render()
            if not range_changed:
                self.assertTrue(range_changed.wait(1000))

        append_streamed_text()
        self.assertTrue(range_updates)
        self.assertTrue(all(value == maximum for value, maximum in range_updates))

        reading_position = scrollbar.maximum() // 2
        scrollbar.setValue(reading_position)
        range_updates.clear()
        append_streamed_text()
        self.assertTrue(range_updates)
        self.assertEqual(reading_position, scrollbar.value())

        scrollbar.setValue(scrollbar.maximum())
        range_updates.clear()
        append_streamed_text()
        self.assertTrue(range_updates)
        self.assertTrue(all(value == maximum for value, maximum in range_updates))

    def test_streaming_refreshes_only_when_the_preview_changes(self):
        stream = SimpleNamespace(text='', get_streaming_output=lambda run_id: stream.text)
        app = SimpleNamespace(
            ai=stream,
            ai_mcp_server=None,
            settings={"font": "Sans Serif", "fontsize": 10, "docfontsize": 11, "treefontsize": 10},
            highlight_color=lambda: "#365eab",
        )
        self.enterContext(patch("builtins._", lambda text: text, create=True))
        main_window = QtWidgets.QMainWindow()
        chat = DialogAIChat(app, QtWidgets.QTextEdit(main_window), main_window)
        self.addCleanup(chat.deleteLater)
        chat.ai_busy_timer.stop()
        chat.current_chat_idx = 0
        chat.current_streaming_chat_idx = 0
        chat.current_streaming_run_id = 'run'
        chat.chat_list = [(1, 'Interview themes', 'agent chat', '', '', '')]
        chat.chat_msg_list = [(1, 1, 'agent_status', 'agent', 'Collecting evidence')]

        with (
            patch.object(chat, 'update_chat_window', wraps=chat.update_chat_window) as render,
            patch.object(chat.agent_prompts_catalog, 'list_prompts', return_value=[]) as catalog,
            patch.object(chat, '_collect_ref_candidates', return_value=[]) as candidates,
            patch.object(chat, '_resolve_ref_quote_to_anchor', return_value='<a href="quote:1_0_4">Source</a>'),
        ):
            for chunk in ('', '<think>first', ' more hidden text', '</think>Answer {REF: a quote}'):
                stream.text += chunk
                chat.ai_streaming_callback(chunk)
                self.assertEqual(bool(chunk), chat.ai_stream_render_pending)
                chat.ai_stream_render_timer.stop()
                chat._flush_stream_render()

            self.assertEqual(2, render.call_count)
            self.assertIn('Thinking...', render.call_args_list[0].kwargs['stream_preview'])
            self.assertIn('Answer (source reference)', chat.transcript.html_content())
            catalog.assert_not_called()
            candidates.assert_not_called()

            self.assertIn('href="quote:1_0_4"', chat.replace_references('Answer {REF: a quote}'))
            candidates.assert_called_once()
            ai_chat_signal_emitter.promptLibraryChanged.emit()
            catalog.assert_called_once()

    def test_agent_work_folds_when_answer_starts_and_stays_open_after_a_click(self):
        self.enterContext(patch("builtins._", lambda text: text, create=True))
        app = SimpleNamespace(
            ai=SimpleNamespace(has_active_runs=lambda *_args: True),
            ai_mcp_server=None,
            settings={"font": "Sans Serif", "fontsize": 10, "docfontsize": 11, "treefontsize": 10},
            highlight_color=lambda: "#365eab",
        )
        main_window = QtWidgets.QMainWindow()
        chat = DialogAIChat(app, QtWidgets.QTextEdit(main_window), main_window)
        self.addCleanup(chat.deleteLater)
        self.addCleanup(chat.hide)
        chat.ai_busy_timer.stop()
        chat.current_chat_idx = 0
        chat.chat_list = [(1, "Interview themes", "agent chat", "", "", "")]
        chat.chat_msg_list = [
            (1, 1, "agent_status", "Agent", "Collecting evidence"),
            (2, 1, "prompt", "Agent", "An internal prompt"),
            (3, 1, "agent_status", "Agent", '{"text": "Checking sources"}'),
        ]
        chat.resize(1000, 620)
        chat.show()
        chat.update_chat_window(stream_preview="Thinking...", focus_input=False)
        transcript = chat.transcript
        work = transcript.labels[1]
        self.assertIn("Collecting evidence", work.text())
        self.assertIn("Checking sources", work.text())
        self.assertNotIn("chat-work:", work.text())

        chat.update_chat_window(stream_preview="The sources", focus_input=False)
        self.assertIs(work, transcript.labels[1])
        self.assertNotIn("Collecting evidence", work.text())
        self.assertIn("Work steps (2)", work.text())
        self.assertNotIn("AI Agent", transcript.labels[2].text())
        self.assertIn("Collecting evidence", transcript.html_content())
        self.qt_app.processEvents()

        marker = work.text_document().find("Work steps")
        hit = transcript._point_for_caret((1, marker.selectionStart() + 2))
        QTest.mouseClick(work, QtCore.Qt.MouseButton.LeftButton, pos=work.mapFromGlobal(hit))
        self.assertIn("Collecting evidence", work.text())
        chat.update_chat_window(stream_preview="The sources agree.", focus_input=False)
        self.assertIn("Collecting evidence", work.text())

        chat.chat_msg_list.append((4, 1, "ai", "Agent", "The sources agree."))
        chat.update_chat_window(stream_preview="", focus_input=False)
        self.assertIn("Collecting evidence", work.text())
        self.assertEqual(2, chat._transcript_message_rows[4])
        self.assertNotIn("AI Agent", transcript.labels[2].text())
        self.assertEqual(1, transcript.html_content().count("AI Agent ("))

        chat.current_chat_idx = -1
        chat.update_chat_window(focus_input=False)
        chat.current_chat_idx = 0
        chat.update_chat_window(stream_preview="", focus_input=False)
        self.assertNotIn("Collecting evidence", transcript.labels[1].text())

        chat.chat_msg_list.extend([
            (5, 1, "agent_status", "Agent", "Checking the next source"),
            (6, 1, "info", "", "Analysis interrupted"),
        ])
        chat.update_chat_window(stream_preview="", focus_input=False)
        self.assertNotIn("Checking the next source", transcript.labels[3].text())
        self.assertIn("Analysis interrupted", transcript.labels[4].text())
