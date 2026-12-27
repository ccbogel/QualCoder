"""Regression tests for model-facing strings under a translated UI."""

import json
from types import MethodType, SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from qualcoder.ai_chat import DialogAIChat
from qualcoder.ai_mcp_server import AiMcpServer
from qualcoder.ai_search_dialog import DialogAiSearch


class TestAiCommunicationLanguage(TestCase):
    def setUp(self) -> None:
        for module in ("ai_chat", "ai_search_dialog", "ai_mcp_server"):
            translator = patch(f"qualcoder.{module}._", lambda text: "[translated]" + text, create=True)
            translator.start()
            self.addCleanup(translator.stop)
        self.chat = MagicMock()

    def test_bootstrap_and_persistent_prompt_strings_are_english(self) -> None:
        prompt = SimpleNamespace(name="code-analysis/test", content="", is_internal=False)
        self.chat._format_code_analysis_selection_scope.return_value = ""
        for code_names, expected_scope in ((["A"], "one selected code"), (["A", "B"], "2 selected codes")):
            with self.subTest(code_names=code_names):
                self.chat._selected_code_names.return_value = code_names
                DialogAIChat._code_analysis_bootstrap_contract(self.chat, "A", "", prompt, [1, 2])
                context = self.chat._load_internal_prompt_text.call_args.args[1]
                self.assertEqual("(no memo provided)", context["MEMO_TEXT"])
                self.assertEqual(expected_scope, context["CODE_SCOPE_TEXT"])

        DialogAIChat._topic_exploration_bootstrap_contract(self.chat, "A", "", prompt)
        context = self.chat._load_internal_prompt_text.call_args.args[1]
        self.assertEqual("(no description provided)", context["DESCRIPTION_TEXT"])

        message = DialogAIChat._build_persistent_agent_prompt_message(self.chat, prompt)
        self.assertTrue(message.endswith("(empty prompt)"))
        self.assertNotIn("[translated]", message)

    def test_filter_summary_is_translated_only_for_display(self) -> None:
        for method_name in ("_topic_exploration_filter_summary", "_code_analysis_filter_summary"):
            setattr(self.chat, method_name, MethodType(getattr(DialogAIChat, method_name), self.chat))
        self.chat._selected_source_names.return_value = ["Interview"]
        self.chat._selected_sources.return_value = [(7, "Interview")]
        self.chat._selected_cases.return_value = []
        self.chat._selected_code_names.return_value = ["Theme"]
        self.chat._format_code_analysis_selection_scope.return_value = ""
        filter_info = {"custom_coder_filter": True, "selected_case_names": ["Case A"],
                       "has_attribute_filter": True}
        displayed = self.chat._code_analysis_filter_summary([7], ["Coder A"], filter_info)
        self.assertIn("[translated]", displayed)

        model_context = DialogAIChat._code_analysis_scope_env_update(
            self.chat, "Theme", "", [1], ["Coder A"], [7], filter_info
        )
        self.assertIn("Selected coding scope: Coders: Coder A; Explicit file filter, case(s): Case A, "
                      "attribute filter; documents (1): Interview", model_context)
        self.assertNotIn("[translated]", model_context)

    def test_search_context_labels_and_truncation_are_english(self) -> None:
        search = MagicMock()
        root, descendant = MagicMock(), MagicMock()
        root.toolTip.return_value = "Root memo"
        descendant.toolTip.return_value = "Child memo"
        search._tree_item_scope_type.side_effect = lambda item: "category" if item is root else "code"
        search._tree_item_path.side_effect = lambda item: "Theme" if item is root else "Theme / Child"
        search._iter_descendant_tree_items.return_value = [descendant, MagicMock()]
        with patch("qualcoder.ai_search_dialog.AI_SEARCH_SCOPE_DESCENDANT_LIMIT", 1):
            context = DialogAiSearch._build_search_scope_context(search, root, True)
        self.assertIn("Category: Theme", context)
        self.assertIn("Memo: Root memo", context)
        self.assertIn("Code: Theme / Child", context)
        self.assertIn("1 additional items were omitted.", context)
        self.assertNotIn("[translated]", context)

        root.toolTip.return_value = "Memo " * 200
        with patch("qualcoder.ai_search_dialog.AI_SEARCH_SCOPE_CHAR_LIMIT", 250):
            context = DialogAiSearch._build_search_scope_context(search, root, True)
        self.assertIn("Search context was truncated at 250 characters", context)
        self.assertLessEqual(len(context), 250)
        self.assertNotIn("[translated]", context)

        context = DialogAiSearch._format_selected_code_memos(search, [
            {"type": "category", "path": "Theme", "memo": "Root memo"},
            {"type": "code", "path": "Child", "memo": "Child memo"},
        ])
        self.assertEqual("1. Category: Theme\nMemo: Root memo\n2. Code: Child\nMemo: Child memo", context)

    def test_mcp_errors_are_english(self) -> None:
        for response, expected in (
            (None, "Invalid MCP response."),
            ({"error": {}}, "Unknown MCP error."),
            ({"result": {"isError": True}}, "Tool execution failed."),
        ):
            with self.subTest(response=response):
                failure = DialogAIChat._summarize_mcp_failure(self.chat, "tools/call", {}, response)
                self.assertEqual(expected, failure["message"])
        compact = DialogAIChat._compact_mcp_result_content(self.chat, "tools/call", {}, None)
        self.assertEqual("Invalid MCP response.", json.loads(compact.removeprefix("MCP result:\n"))["error"]["message"])

    def test_delete_preview_warnings_are_english(self) -> None:
        server = MagicMock()
        server._build_category_tree_impact.return_value = {"counts": {"non_ai_codings": 2}}
        server._build_code_impact.return_value = {"counts": {"non_ai_codings": 2}}
        for method, params, prefix in (
            (AiMcpServer._tool_preview_delete_category, {"catid": 1}, "Deleting this category"),
            (AiMcpServer._tool_preview_delete_code, {"cid": 1}, "Deleting this code"),
        ):
            with self.subTest(method=method.__name__):
                warnings = method(server, params)["warnings"]
                self.assertTrue(warnings[0].startswith(prefix))
                self.assertEqual("Warning: 2 affected coding(s) are not owned by 'AI Agent'.", warnings[1])

    def test_unresolved_reference_is_localized_only_when_rendered(self) -> None:
        stored_reference = DialogAIChat._resolve_ref_quote_to_anchor(self.chat, "", [])
        stored_text = "(unknown reference) quoted verbatim. " + stored_reference
        self.chat._prompt_reference_placeholders_for_text.side_effect = lambda text, **kwargs: (text, {})
        rendered_html = DialogAIChat._render_markdown_with_prompt_refs(self.chat, stored_text, style_role="ai")
        self.assertIn("(unknown reference) quoted verbatim.", rendered_html)
        self.assertIn("[translated](unknown reference)", rendered_html)
        self.chat._history_base_prompt_keys.return_value = set()
        self.chat._history_replay_metadata.return_value = (-1, {})
        rows = [(1, 1, "ai", "agent", stored_text)]
        messages = DialogAIChat._history_rows_to_ai_messages(self.chat, rows)
        self.assertEqual("(unknown reference) quoted verbatim. (unknown reference)", messages[0].content)
