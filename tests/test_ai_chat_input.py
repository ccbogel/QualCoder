from types import SimpleNamespace
from typing import Callable
from unittest import TestCase
from unittest.mock import patch

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from qualcoder.ai_chat import DialogAIChat
from qualcoder.GUI.ui_main import Ui_MainWindow


class TestAiChatInput(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.enterContext(patch("builtins._", lambda text: text, create=True))
        app = SimpleNamespace(
            ai_mcp_server=None,
            settings={"font": "Sans Serif", "fontsize": 10, "docfontsize": 11, "treefontsize": 10},
            highlight_color=lambda: "#365eab",
        )
        self.main_window = QtWidgets.QMainWindow()
        self.chat = DialogAIChat(app, QtWidgets.QTextEdit(self.main_window), self.main_window)
        self.chat.ai_busy_timer.stop()
        self.chat.current_chat_idx = 0
        self.chat.chat_list = [(1, "Interview themes", "general chat", "", "", "")]
        self.chat.resize(1200, 620)
        self.chat.show()
        self.chat.update_chat_window()
        self.editor = self.chat.ui.plainTextEdit_question
        self.composer = self.chat.ui.widget_question
        QTest.qWait(25)

    def tearDown(self):
        self.chat.hide()
        self.chat.deleteLater()

    def wait_for_layout(self, condition: Callable[[], bool]) -> None:
        deadline = QtCore.QDeadlineTimer(1500)
        while not condition() and not deadline.hasExpired():
            QTest.qWait(10)
        self.assertTrue(condition())

    def test_sidebar_splitter_can_shrink_chat_below_its_preferred_width(self):
        ui = Ui_MainWindow()
        ui.setupUi(self.main_window)
        ui.sidebar_frame.layout().addWidget(self.chat)
        self.chat.set_sidebar_mode(True)
        ui.tabWidget.setTabVisible(ui.tabWidget.indexOf(ui.tab_ai_agent), False)
        self.main_window.resize(1024, 620)
        self.main_window.show()
        self.addCleanup(self.main_window.close)
        self.qt_app.processEvents()

        splitter = ui.splitter
        left, right = splitter.getRange(1)
        splitter.moveSplitter(left, 1)
        wide_sidebar = ui.sidebar.width()
        splitter.moveSplitter(right, 1)

        self.assertGreater(wide_sidebar - ui.sidebar.width(), 100)
        self.assertLess(ui.sidebar.width(), ui.sidebar.sizeHint().width())
        self.assertEqual(self.main_window.width(), 1024)

    def test_short_prompt_bubble_has_a_minimum_width_in_both_chat_views(self):
        self.chat.chat_msg_list = [
            (1, 1, "user", "Kai", "OK"),
            (2, 1, "user", "Kai", "What evidence supports these findings? " * 8),
            (3, 1, "ai", "Local model", "The interviews support both themes."),
        ]
        self.chat.update_chat_window(scroll_to_bottom=False)
        _, short_prompt, long_prompt, answer = self.chat.transcript.labels
        for sidebar_mode, width in ((False, 1200), (True, 340)):
            with self.subTest(sidebar_mode=sidebar_mode):
                self.chat.set_sidebar_mode(sidebar_mode)
                self.chat.resize(width, 620)
                self.wait_for_layout(
                    lambda: (answer.width() < 340) == sidebar_mode
                    and long_prompt.geometry().right() == answer.geometry().right()
                )
                self.assertEqual(short_prompt.width(), 150)
                self.assertGreater(long_prompt.width(), short_prompt.width())
                self.assertEqual(short_prompt.geometry().right(), answer.geometry().right())
                self.assertEqual(long_prompt.geometry().right(), answer.geometry().right())

    def test_composer_grows_with_wrapped_text_and_shrinks_after_clearing(self):
        single_line_height = self.composer.height()
        self.assertEqual(self.chat.transcript.column_maximum_width, self.composer.width())
        self.assertFalse(self.chat.findChildren(QtWidgets.QSplitter))
        self.editor.setPlainText("A prompt that wraps across several lines. " * 7)
        self.wait_for_layout(lambda: self.composer.height() > single_line_height)
        self.assertFalse(self.editor.verticalScrollBar().isVisible())

        self.editor.setPlainText("A very long prompt. " * 500)
        screen_limit = self.chat.screen().availableGeometry().height() // 3
        ui = self.chat.ui
        available_height = ui.widget_chat.height() - ui.progressBar_ai.height()
        available_height -= ui.verticalLayout_4.spacing() + ui.chat_composer_contents_layout.spacing()
        wide_limit = min(screen_limit, available_height // 2)

        self.wait_for_layout(lambda: wide_limit - 1 <= self.composer.height() <= wide_limit)
        self.assertTrue(self.editor.verticalScrollBar().isVisible())

        self.chat.set_sidebar_mode(True)
        self.chat.resize(340, 360)
        self.wait_for_layout(
            lambda: self.composer.width() < 340
            and single_line_height < self.composer.height() < wide_limit
            and self.chat.ui.scrollArea_ai_output.height() >= self.composer.height() - 2
        )
        self.assertTrue(self.editor.verticalScrollBar().isVisible())
        self.editor.clear()
        self.wait_for_layout(lambda: self.composer.height() == single_line_height)

    def test_send_button_and_enter_send_while_shift_enter_adds_a_line(self):
        with patch.object(self.chat, "send_user_question") as send_prompt:
            QTest.keyClick(self.editor, QtCore.Qt.Key.Key_Return, QtCore.Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(self.editor.toPlainText(), "\n")
            send_prompt.assert_not_called()
            QTest.keyClick(self.editor, QtCore.Qt.Key.Key_Return)
            self.assertEqual(send_prompt.call_count, 1)
            QTest.mouseClick(self.chat.ui.pushButton_question, QtCore.Qt.MouseButton.LeftButton)
            self.assertEqual(send_prompt.call_count, 2)

    def test_prompt_suggestions_stay_above_the_composer_in_the_sidebar(self):
        single_line_height = self.composer.height()
        self.chat.set_sidebar_mode(True)
        self.chat.resize(340, 360)
        self.editor.setPlainText("Read these excerpts and compare themes. " * 30)
        self.chat._show_prompt_completion_popup([
            {"display_text": f"Prompt {index}", "insert_text": f"/prompt-{index}"}
            for index in range(8)
        ])
        popup = self.chat._prompt_completion_popup
        self.wait_for_layout(
            lambda: self.composer.width() < 340
            and self.composer.height() > single_line_height
            and popup.geometry().bottom() < self.composer.mapTo(self.chat, QtCore.QPoint()).y()
        )
        self.assertTrue(popup.isVisible())
        self.assertGreaterEqual(popup.y(), 0)
        self.assertLess(popup.geometry().right(), self.chat.width())
