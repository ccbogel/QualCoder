from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QSignalSpy

from qualcoder.ai_chat import DialogAIChat
from qualcoder.ai_chat_transcript import ChatTranscript
from qualcoder.ai_ui import ai_chat_signal_emitter


class TestAiChatTranscript(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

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
