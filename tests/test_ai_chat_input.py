from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Callable
from unittest import TestCase
from unittest.mock import Mock, patch

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtTest import QTest

from qualcoder.ai_agent_prompts import AgentPromptRecord
from qualcoder.ai_chat import DialogAIChat
from qualcoder.ai_llm import CHATGPT_OAUTH_API_BASE, NO_API_KEY_NEEDED
from qualcoder.GUI.ui_main import Ui_MainWindow
from qualcoder.themes import theme_palette


class TestAiChatInput(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.enterContext(patch("builtins._", lambda text: text, create=True))
        app = SimpleNamespace(
            ai_mcp_server=None,
            ai_models=[],
            settings={"font": "Sans Serif", "fontsize": 10, "docfontsize": 11, "treefontsize": 10},
            highlight_color=lambda: "#365eab",
            write_config_ini=Mock(),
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

    def test_chat_list_splitter_remembers_width_and_can_reopen_after_collapse(self):
        splitter = self.chat.chat_splitter
        toggle = self.chat.ui.checkBox_show_chat_list
        app = self.chat.app
        self.assertTrue(toggle.isChecked())
        splitter.moveSplitter(330, 1)
        self.assertEqual(splitter.sizes()[0], 330)
        self.assertEqual(app.settings["ai_chat_list_width"], 330)
        self.assertEqual(app.settings["ai_chat_list_expanded_width"], 330)
        self.wait_for_layout(lambda: app.write_config_ini.called)
        app.write_config_ini.assert_called_once_with(app.settings, app.ai_models)

        splitter.moveSplitter(splitter.getRange(1)[0], 1)
        self.assertEqual(app.settings["ai_chat_list_width"], 0)
        self.assertFalse(toggle.isChecked())
        self.chat.set_sidebar_mode(True)
        self.assertFalse(splitter.isVisible())
        self.chat.set_sidebar_mode(False)
        self.assertEqual(splitter.sizes()[0], 0)
        self.assertTrue(splitter.handle(1).isVisible())

        QTest.mouseClick(toggle, QtCore.Qt.MouseButton.LeftButton)
        self.assertTrue(toggle.isChecked())
        self.assertEqual(splitter.sizes()[0], 330)
        QTest.mouseClick(toggle, QtCore.Qt.MouseButton.LeftButton)
        self.assertFalse(toggle.isChecked())
        self.assertEqual(splitter.sizes()[0], 0)

        splitter.moveSplitter(260, 1)
        self.assertTrue(toggle.isChecked())
        self.assertEqual(splitter.sizes()[0], 260)
        self.assertEqual(app.settings["ai_chat_list_width"], 260)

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
        self.assertFalse(self.chat.ui.widget_chat.findChildren(QtWidgets.QSplitter))
        self.editor.setPlainText("A prompt that wraps across several lines. " * 7)
        self.wait_for_layout(lambda: self.composer.height() > single_line_height)
        self.assertFalse(self.editor.verticalScrollBar().isVisible())

        self.editor.setPlainText("A very long prompt. " * 500)
        screen_limit = self.chat.screen().availableGeometry().height() // 3
        ui = self.chat.ui
        available_height = ui.widget_chat.height() - ui.progressBar_ai.height()
        available_height -= ui.verticalLayout_4.spacing() + ui.chat_composer_contents_layout.spacing()
        available_height -= ui.chat_composer_layout.contentsMargins().top()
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

    def test_composer_aligns_with_chat_column_when_scrollbar_appears(self):
        output = self.chat.ui.scrollArea_ai_output
        origin = QtCore.QPoint()

        for sidebar_mode, width in ((False, 1200), (True, 340)):
            self.chat.set_sidebar_mode(sidebar_mode)
            self.chat.resize(width, 620)
            for scrolls in (False, True, False):
                with self.subTest(sidebar_mode=sidebar_mode, scrolls=scrolls):
                    self.chat.chat_msg_list = (
                        [(index, 1, "ai", "Local model", "A sample response.") for index in range(25)]
                        if scrolls else []
                    )
                    self.chat.update_chat_window(scroll_to_bottom=False)
                    self.wait_for_layout(lambda: output.verticalScrollBar().isVisible() == scrolls)
                    self.qt_app.processEvents()
                    header = self.chat.transcript.labels[0]
                    self.assertEqual(self.composer.mapTo(self.chat, origin).x(), header.mapTo(self.chat, origin).x())
                    self.assertEqual(self.composer.width(), header.width())

    def test_chat_background_matches_theme_with_application_stylesheet(self):
        palette = self.qt_app.palette()
        self.addCleanup(self.qt_app.setPalette, palette)
        self.addCleanup(self.qt_app.setStyleSheet, self.qt_app.styleSheet())
        self.qt_app.setStyleSheet("* { font-size: 10pt; }")
        self.chat.chat_msg_list = [(1, 1, "ai", "Local model", "A sample response.")]
        viewport = self.chat.ui.scrollArea_ai_output.viewport()
        for theme, color in (("original", "#ffffff"), ("dark", "#222222")):
            with self.subTest(theme=theme):
                self.qt_app.setPalette(theme_palette(theme, palette))
                self.chat.app.settings["stylesheet"] = theme
                self.chat.init_styles()
                self.qt_app.processEvents()
                image = self.chat.grab().toImage()
                top_padding = viewport.mapTo(self.chat, QtCore.QPoint(3, 3))
                answer = self.chat.transcript.labels[1]
                beside_answer = answer.mapTo(self.chat, QtCore.QPoint(answer.width() - 3, 9))
                composer_background = self.composer.mapTo(
                    self.chat, QtCore.QPoint(self.composer.width() // 2, self.composer.height() - 10)
                )
                self.assertEqual(color, image.pixelColor(top_padding).name())
                self.assertEqual(color, image.pixelColor(beside_answer).name())
                self.assertEqual(color, image.pixelColor(composer_background).name())

    def test_native_chat_pane_backgrounds_follow_the_light_and_dark_palettes(self):
        palette = self.qt_app.palette()
        self.addCleanup(self.qt_app.setPalette, palette)
        self.addCleanup(self.qt_app.setStyleSheet, self.qt_app.styleSheet())
        self.qt_app.setStyleSheet("* { font-size: 10pt; }")
        self.chat.app.settings["stylesheet"] = "native"
        self.chat.chat_msg_list = [(1, 1, "ai", "Local model", "A sample response.")]
        ui = self.chat.ui
        for dark_mode, window_color, base_color in (
            (False, "#efefef", "#ffffff"),
            (True, "#1e1e1e", "#2b2b2b"),
        ):
            with self.subTest(dark_mode=dark_mode):
                native_palette = QtGui.QPalette(palette)
                native_palette.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(window_color))
                native_palette.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor(base_color))
                self.qt_app.setPalette(native_palette)
                self.chat.init_styles()
                self.chat.ribbon.fit()
                self.qt_app.processEvents()
                image = self.chat.grab().toImage()
                ribbon = ui.groupBox_ai_ribbon
                ribbon_background = ribbon.mapTo(self.chat, QtCore.QPoint(ribbon.width() - 12, 12))
                heading = ui.label_chat_list
                heading_background = heading.mapTo(self.chat, QtCore.QPoint(heading.width() - 4, 4))
                list_background = ui.listView_chats.viewport().mapTo(self.chat, QtCore.QPoint(4, 4))
                viewport_background = ui.scrollArea_ai_output.viewport().mapTo(self.chat, QtCore.QPoint(3, 3))
                answer = self.chat.transcript.labels[1]
                beside_answer = answer.mapTo(self.chat, QtCore.QPoint(answer.width() - 3, 9))
                self.assertEqual(base_color, image.pixelColor(ribbon_background).name())
                self.assertEqual(base_color if dark_mode else window_color, image.pixelColor(heading_background).name())
                self.assertEqual(base_color if dark_mode else window_color, image.pixelColor(list_background).name())
                self.assertEqual(window_color if dark_mode else base_color, image.pixelColor(viewport_background).name())
                self.assertEqual(window_color if dark_mode else base_color, image.pixelColor(beside_answer).name())

    def test_chat_header_shows_localized_date_then_type_and_summary(self):
        self.chat.app.settings["language"] = "de"
        self.chat.chat_list = [(
            1, "Bilder in QualCoder importieren", "agent chat",
            "Anleitung zum Importieren von Bildern in QualCoder.", "2026-12-30 11:15:47", "",
        )]
        with patch("builtins._", lambda text: {"AI Agent Chat": "KI-Agenten-Chat"}.get(text, text)):
            self.chat.update_chat_window()

        header = self.chat.transcript.labels[0].text_document().toPlainText()
        self.assertEqual(
            "Bilder in QualCoder importieren\n"
            "30. Dezember 2026 · KI-Agenten-Chat\n"
            "Anleitung zum Importieren von Bildern in QualCoder.",
            header,
        )

    def test_new_analysis_summaries_are_compact_and_existing_summaries_keep_their_format(self):
        project_dir = self.enterContext(TemporaryDirectory())
        self.addCleanup(self.chat._close_chat_history_connection)
        self.chat.app.project_path = project_dir
        self.chat.init_ai_chat()
        history = self.chat.chat_history_conn
        entries = (
            ("text_analysis", 'Analyzing <a href="quote:1_0_4">Clare</a>.\nPrompt: /Guided-Coding (project)'),
            ("topic_exploration",
             "Explore this topic.\nDescription: Context.\nPrompt: /topic-summary (system)\nMaterial: Whole project."),
            ("code_analysis", "Analyze this code.\nPrompt: /summary (system)\nMaterial: Three documents."),
        )
        for analysis_type, summary in entries:
            with self.subTest(analysis_type=analysis_type):
                history.execute(
                    "INSERT INTO chats(name, analysis_type, summary, date, analysis_prompt) VALUES (?, ?, ?, ?, ?)",
                    ("Existing analysis", analysis_type, summary, "2024-01-01 08:00:00", ""),
                )
                history.commit()
                self.chat.new_chat("New analysis", analysis_type, summary, "")
                self.assertEqual("New analysis", self.chat.chat_list[self.chat.current_chat_idx][1])
                self.chat.update_chat_window()
                header = self.chat.transcript.labels[0]
                expected = QtGui.QTextDocumentFragment.fromHtml(summary.replace("\n", " ")).toPlainText()
                self.assertEqual(expected, header.text_document().toPlainText().splitlines()[-1])
                self.assertNotIn("<b>Prompt:</b>", header.text())
                if analysis_type == "text_analysis":
                    self.assertIn('href="quote:1_0_4"', header.text())

                existing_row = next(
                    row for row, chat in enumerate(self.chat.chat_list)
                    if chat[1] == "Existing analysis" and chat[2] == analysis_type
                )
                self.chat._set_chat_list_current_row(existing_row)
                existing_header = self.chat.transcript.labels[0]
                expected = QtGui.QTextDocumentFragment.fromHtml(summary.replace("\n", "<br />")).toPlainText()
                self.assertTrue(existing_header.text_document().toPlainText().endswith(expected))
                self.assertNotIn("<b>", existing_header.text())
                self.assertEqual(summary, self.chat.chat_list[existing_row][3])

    def test_send_button_and_enter_send_while_shift_enter_adds_a_line(self):
        with patch.object(self.chat, "send_user_question") as send_prompt:
            QTest.keyClick(self.editor, QtCore.Qt.Key.Key_Return, QtCore.Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(self.editor.toPlainText(), "\n")
            send_prompt.assert_not_called()
            QTest.keyClick(self.editor, QtCore.Qt.Key.Key_Return)
            self.assertEqual(send_prompt.call_count, 1)
            QTest.mouseClick(self.chat.ui.pushButton_question, QtCore.Qt.MouseButton.LeftButton)
            self.assertEqual(send_prompt.call_count, 2)

    def test_submitting_the_first_question_creates_and_selects_an_agent_chat(self):
        project_dir = Path(self.enterContext(TemporaryDirectory()))
        self.addCleanup(self.chat._close_chat_history_connection)
        app = self.chat.app
        app.project_name = "Test project"
        app.settings.update(ai_enable="True", codername="Tester")
        app.get_ai_status = Mock(return_value="ready")
        app.ai = SimpleNamespace(start_query=Mock())
        self.enterContext(patch.object(self.chat, "_collect_agent_base_prompt_context", return_value=("Base prompt", set())))
        for submit_with_enter in (True, False):
            with self.subTest(submit_with_enter=submit_with_enter):
                app.project_path = str(project_dir / str(submit_with_enter))
                Path(app.project_path).mkdir()
                self.chat.init_ai_chat()
                history = self.chat.chat_history_conn
                app.ai.start_query.reset_mock()
                self.assertEqual(-1, self.chat.current_chat_idx)
                self.assertTrue(self.editor.isEnabled())
                prompt_menu = self.chat.ui.toolButton_question_options.menu().actions()[0].menu()
                self.assertTrue(prompt_menu.menuAction().isEnabled())
                prompt = AgentPromptRecord("user", "", "Review", "", "", "", False)
                with patch.object(self.chat.agent_prompts_catalog, "list_prompts", return_value=[prompt]):
                    QTest.mouseClick(self.editor.viewport(), QtCore.Qt.MouseButton.LeftButton)
                    QTest.keyClicks(self.editor, "/Rev")
                    self.assertTrue(self.chat._prompt_completion_popup.isVisible())
                    QTest.keyClick(self.editor, QtCore.Qt.Key.Key_Return)
                    self.assertEqual("/Review", self.editor.toPlainText())
                    self.assertFalse(self.chat._prompt_completion_popup.isVisible())
                    self.assertEqual(0, history.execute("SELECT COUNT(*) FROM chats").fetchone()[0])
                    self.editor.clear()

                    prompt_menu.aboutToShow.emit()
                    prompt_action, = prompt_menu.actions()
                    prompt_action.trigger()
                self.assertEqual("/Review ", self.editor.toPlainText())
                self.assertEqual(-1, self.chat.current_chat_idx)
                self.editor.undo()
                QTest.mouseClick(self.editor.viewport(), QtCore.Qt.MouseButton.LeftButton)
                QTest.keyClick(self.editor, QtCore.Qt.Key.Key_Return)
                QTest.keyClicks(self.editor, "What themes recur?")
                self.assertEqual(0, history.execute("SELECT COUNT(*) FROM chats").fetchone()[0])

                if submit_with_enter:
                    QTest.keyClick(self.editor, QtCore.Qt.Key.Key_Return)
                else:
                    QTest.mouseClick(self.chat.ui.pushButton_question, QtCore.Qt.MouseButton.LeftButton)

                self.assertEqual([(1, "agent chat")], history.execute("SELECT id, analysis_type FROM chats").fetchall())
                self.assertEqual(0, self.chat.current_chat_idx)
                self.assertEqual([0], self.chat._selected_chat_rows())
                self.assertEqual("", self.editor.toPlainText())
                self.assertEqual(
                    [(1, "user", "What themes recur?")],
                    history.execute("SELECT chat_id, msg_type, msg_content FROM chat_messages").fetchall(),
                )
                response_job = app.ai.start_query.call_args
                self.assertEqual("chat", response_job.kwargs["scope_type"])
                self.assertEqual("What themes recur?", response_job.args[2][-1].content)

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

    def test_prompt_menu_inserts_a_reference_at_the_caret(self):
        prompts = [
            AgentPromptRecord("user", "", "Review", "", "", "", False),
            AgentPromptRecord("system", "", "text-analysis/Summarize", "", "", "", False),
            AgentPromptRecord("project", "", "text-analysis/Methods/Compare", "", "", "Compare the evidence", False),
        ]
        self.editor.setPlainText("Compare evidence")
        cursor = self.editor.textCursor()
        cursor.setPosition(7)
        self.editor.setTextCursor(cursor)

        with patch.object(self.chat.agent_prompts_catalog, "list_prompts", return_value=prompts):
            options_button = self.chat.ui.toolButton_question_options
            self.assertEqual("Options", options_button.toolTip())
            prompt_action = options_button.menu().actions()[0]
            self.assertEqual("Add prompt", prompt_action.text())
            menu = prompt_action.menu()
            for _opening in range(2):
                menu.aboutToShow.emit()
                prompt_actions = menu.actions()
                self.assertEqual(["Review", "text-analysis"], [action.text() for action in prompt_actions])
                text_actions = prompt_actions[1].menu().actions()
                self.assertEqual(["Summarize", "Methods"], [action.text() for action in text_actions])
                compare_action, = text_actions[1].menu().actions()
                self.assertEqual("Compare", compare_action.text())
                compare_action.trigger()
                self.assertEqual("Compare /text-analysis/Methods/Compare evidence", self.editor.toPlainText())
                self.editor.undo()
                self.assertEqual("Compare evidence", self.editor.toPlainText())

    def test_profile_menu_filters_profiles_and_reconfigures_ai(self):
        app = self.chat.app
        profile = {
            "name": "API profile",
            "api_key": "test-key",
            "large_model": "large",
            "fast_model": "fast",
            "large_model_context_window": "32768",
            "fast_model_context_window": "32768",
        }
        app.ai_models = [
            profile,
            dict(profile, name="Missing key", api_key=" "),
            dict(profile, name="Missing model", fast_model=""),
            dict(profile, name="Local profile", api_base="http://localhost:11434/v1", api_key=NO_API_KEY_NEEDED),
            dict(profile, name="ChatGPT profile", api_base=CHATGPT_OAUTH_API_BASE, api_key=NO_API_KEY_NEEDED),
        ]
        app.ai = Mock()
        app.ai.has_active_runs.return_value = False
        app.ai.get_status.return_value = "ready"
        app.write_config_ini = Mock()
        app.settings.update(ai_enable="True", ai_model_index=0)
        self.chat.current_chat_idx = -1
        self.chat.update_chat_window()
        options_button = self.chat.ui.toolButton_question_options
        self.assertTrue(options_button.isEnabled())
        prompt_action, profile_action = options_button.menu().actions()
        self.assertFalse(prompt_action.isEnabled())
        self.assertEqual("Select AI profile", profile_action.text())
        self.assertIsNone(self.composer.findChild(QtWidgets.QToolButton, "toolButton_ai_profile"))
        menu = profile_action.menu()
        with patch("qualcoder.ai_llm._chatgpt_oauth_provider") as oauth_provider:
            oauth_provider.return_value._read_from_disk.return_value = None
            menu.aboutToShow.emit()
            self.assertEqual(["API profile", "Local profile"], [action.text() for action in menu.actions()])
            self.assertTrue(menu.actions()[0].isChecked())
            menu.actions()[1].trigger()
            oauth_provider.return_value._read_from_disk.return_value = object()
            menu.aboutToShow.emit()
            self.assertEqual("ChatGPT profile", menu.actions()[-1].text())
            self.assertTrue(menu.actions()[1].isChecked())

        self.assertEqual(3, app.settings["ai_model_index"])
        app.ai.init_llm.assert_called_once_with(self.main_window)
        app.write_config_ini.assert_called_once_with(app.settings, app.ai_models)

    def test_permissions_popup_fits_labels_when_the_selector_is_narrow(self):
        permissions = self.chat.ui.comboBox_ai_permissions
        permissions.setItemText(2, "A longer translated permission label")
        self.chat.app.settings["fontsize"] = 16
        self.chat.init_styles()
        permissions.setFixedWidth(80)

        permissions.showPopup()
        self.addCleanup(permissions.hidePopup)
        view = permissions.view()
        self.assertGreater(view.sizeHintForColumn(0), permissions.width())
        self.assertGreaterEqual(view.viewport().width(), view.sizeHintForColumn(0))
        for index in range(permissions.count()):
            self.assertFalse(permissions.itemIcon(index).isNull())

    def test_composer_permissions_use_the_existing_setting(self):
        app = self.chat.app
        app.ai_models = []
        app.write_config_ini = Mock()
        permissions = self.chat.ui.comboBox_ai_permissions
        self.assertIs(permissions.parentWidget(), self.composer)
        self.assertEqual(1, permissions.currentIndex())

        with patch.object(self.chat, "_log_ai_permissions_env_update") as log_change:
            QTest.mouseClick(permissions, QtCore.Qt.MouseButton.LeftButton)
            self.assertTrue(permissions.view().isVisible())
            permissions.hidePopup()
            permissions.setCurrentIndex(0)

        self.assertEqual(0, app.settings["ai_permissions"])
        app.write_config_ini.assert_called_once_with(app.settings, app.ai_models)
        log_change.assert_called_once_with(1, 0)
