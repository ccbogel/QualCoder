import json
from types import MethodType
from unittest import TestCase
from unittest.mock import MagicMock, patch

from qualcoder.ai_chat import DialogAIChat


class TestAiAgentCallLimits(TestCase):
    """Exercise bulk case linking and the remaining execution limits."""

    def setUp(self) -> None:
        translation = patch('qualcoder.ai_chat._', lambda text: text, create=True)
        translation.start()
        self.addCleanup(translation.stop)

        self.chat = MagicMock()
        self.chat.app.ai.is_current_run_canceled.return_value = False
        self.chat.app.ai._exception_summary.side_effect = str
        self.chat._begin_ai_change_set.return_value = ''
        self.chat._mcp_base_system_prompt.return_value = ''
        self.chat._build_mcp_combined_system_prompt.side_effect = lambda text: text
        self.chat._mcp_planner_system_prompt.return_value = 'Plan'
        self.chat._mcp_reflection_system_prompt.return_value = 'Reflect'
        self.chat._compact_mcp_result_content.return_value = '{}'
        self.chat._normalize_progress_note.side_effect = lambda text, **kwargs: text
        self.chat._short_reflection_note.return_value = ''
        self.chat._mcp_final_answer_system_prompt.return_value = 'Final'
        for method_name in (
            '_parse_mcp_planner_response', '_parse_mcp_reflection_response',
            '_planner_output_missing_calls', '_normalize_mcp_calls',
            '_merge_mcp_call_lists', '_split_mcp_call_queue', '_mcp_call_key',
            '_json_bool', '_execute_validated_mcp_call', '_validate_mcp_call_params',
            '_summarize_mcp_failure',
            '_empty_methodology_gate', '_normalize_methodology_decision', '_extract_methodology_gate',
            '_merge_methodology_gate', '_is_methodology_gate_blocking', '_snapshot_methodology_gate',
            '_methodology_gate_prompt_block', '_mcp_final_answer_phase_prompts',
        ):
            setattr(self.chat, method_name, MethodType(getattr(DialogAIChat, method_name), self.chat))
        self.executed_file_ids = []
        self.round_sizes = []
        self.chat._run_mcp_request.side_effect = self._run_request

    def _run_request(self, method: str, params: dict) -> tuple[dict, dict]:
        if method == 'tools/call':
            self.executed_file_ids.append(params['arguments']['fid'])
        return {}, {'result': {}}

    def _run_links(self, document_count: int) -> dict:
        """Run a planned queue against simulated successful tool responses.

        Args:
            document_count: Number of whole-document case links to request.
        """
        calls = [
            {
                'method': 'tools/call',
                'params': {
                    'name': 'cases_link_text_to_case',
                    'arguments': {'caseid': 1, 'fid': file_id, 'full_document': True},
                },
            }
            for file_id in range(1, document_count + 1)
        ]

        def invoke(messages: list, schema_name: str, **kwargs) -> dict:
            if schema_name == 'mcp_planner_control':
                return {'action': 'call_mcp', 'calls': calls}
            self.assertEqual('mcp_reflection_control', schema_name)
            self.round_sizes.append(len(self.executed_file_ids) - sum(self.round_sizes))
            self.assertEqual(len(self.executed_file_ids) < document_count, kwargs['has_deferred_calls'])
            if len(self.executed_file_ids) == document_count:
                return {'action': 'final_answer'}
            return {'action': 'call_mcp', 'continue_deferred_calls': True}

        self.chat._invoke_json_llm_with_step_timeout.side_effect = invoke
        result = DialogAIChat._mcp_general_chat_worker(self.chat, [], 0)
        self.assertNotIn('error', result)
        return result

    @staticmethod
    def _agent_state(result: dict) -> dict:
        return next(
            json.loads(message['msg_content'])
            for message in result['tool_messages']
            if message['msg_type'] == 'agent_state'
        )

    def test_seventy_case_links_finish_in_one_turn(self) -> None:
        result = self._run_links(70)

        self.assertEqual(list(range(1, 71)), self.executed_file_ids)
        self.assertEqual([12, 12, 12, 12, 12, 10], self.round_sizes)
        self.assertEqual(73, self.chat._run_mcp_request.call_count)
        state = self._agent_state(result)
        self.assertEqual('final_answer', state['stop_reason'])
        self.assertEqual([], state['pending_calls'])

    def test_eight_rounds_cap_execution_at_ninety_six_calls(self) -> None:
        result = self._run_links(100)

        self.assertEqual(list(range(1, 97)), self.executed_file_ids)
        self.assertEqual([12] * 8, self.round_sizes)
        self.assertEqual(99, self.chat._run_mcp_request.call_count)
        state = self._agent_state(result)
        self.assertEqual('max_reflection_rounds_reached', state['stop_reason'])
        self.assertEqual(
            [97, 98, 99, 100],
            [call['params']['arguments']['fid'] for call in state['pending_calls']],
        )

    def test_cancellation_still_stops_a_large_queue(self) -> None:
        self.chat.app.ai.is_current_run_canceled.side_effect = lambda: len(self.executed_file_ids) >= 45

        result = self._run_links(70)

        self.assertTrue(result['canceled'])
        self.assertEqual(list(range(1, 46)), self.executed_file_ids)
        self.assertEqual([], result['stream_messages'])

    def test_blocking_plan_reaches_the_final_answer_prompt(self) -> None:
        note = 'Clarify the scope before proceeding.'
        self.chat._invoke_json_llm_with_step_timeout.return_value = {
            'action': 'final_answer',
            'methodology_decision': 'reframe_and_ask',
            'methodology_note': note,
        }

        result = DialogAIChat._mcp_general_chat_worker(self.chat, [], 0)

        self.assertNotIn('error', result)
        self.assertEqual(3, self.chat._run_mcp_request.call_count)
        state = self._agent_state(result)
        self.assertEqual('methodology_reframe_and_ask', state['stop_reason'])
        self.assertEqual({'decision': 'reframe_and_ask', 'note': note}, state['methodology_gate'])
        final_prompt = result['stream_messages'][-1].content
        self.assertIn('Methodology gate result: reframe_and_ask.', final_prompt)
        self.assertIn(note, final_prompt)

    def test_caveat_survives_a_later_allow_decision(self) -> None:
        note = 'The material covers only one case.'
        self.chat._invoke_json_llm_with_step_timeout.side_effect = [
            {
                'action': 'call_mcp',
                'calls': [{'method': 'resources/read', 'params': {'uri': 'qualcoder://documents'}}],
                'methodology_decision': 'allow_with_caveat',
                'methodology_note': note,
            },
            {'action': 'final_answer', 'methodology_decision': 'allow'},
        ]

        result = DialogAIChat._mcp_general_chat_worker(self.chat, [], 0)

        self.assertNotIn('error', result)
        self.assertEqual(4, self.chat._run_mcp_request.call_count)
        state = self._agent_state(result)
        self.assertEqual({'decision': 'allow_with_caveat', 'note': note}, state['methodology_gate'])
        final_prompt = result['stream_messages'][-1].content
        self.assertIn('Methodology gate result: allow_with_caveat.', final_prompt)
        self.assertIn(note, final_prompt)

    def test_replanner_question_pauses_both_workers(self) -> None:
        question = 'Should I include the remaining interviews?'
        context = 'The current evidence covers only the first interview.'
        read_call = {'method': 'resources/read', 'params': {'uri': 'qualcoder://search/bm25?query=topic'}}
        follow_up = {'method': 'resources/read', 'params': {'uri': 'qualcoder://search/bm25?query=scope'}}
        self.chat._topic_exploration_bootstrap_contract.return_value = 'Explore the topic'
        self.chat._mcp_topic_exploration_planner_system_prompt.return_value = 'Plan a search'
        self.chat._constrain_search_uri_to_material_scope.side_effect = lambda uri, *_: uri

        for worker, extra_args in (
            (DialogAIChat._mcp_general_chat_worker, ()),
            (DialogAIChat._mcp_topic_exploration_worker, ({'topic_name': 'Topic'},)),
        ):
            with self.subTest(worker=worker.__name__):
                self.chat._run_mcp_request.reset_mock()
                invoke = self.chat._invoke_json_llm_with_step_timeout
                invoke.reset_mock()
                invoke.side_effect = [
                    {'action': 'call_mcp', 'calls': [read_call]},
                    {'action': 'call_mcp', 'continue_deferred_calls': True},
                    {
                        'action': 'ask_user',
                        'user_decision_required': True,
                        'decision_question': question,
                        'decision_context': context,
                        'proposed_next_calls': [follow_up],
                    },
                ]

                result = worker(self.chat, [], 0, *extra_args)

                self.assertNotIn('error', result)
                self.assertEqual('mcp_replanner_control', invoke.call_args.kwargs['schema_name'])
                self.assertEqual(question, result['direct_ai_message'])
                self.assertEqual([], result['stream_messages'])
                self.assertEqual(4, self.chat._run_mcp_request.call_count)
                state = self._agent_state(result)
                self.assertEqual('awaiting_user_decision', state['stop_reason'])
                self.assertEqual([], state['pending_calls'])
                self.assertEqual({
                    'phase': 'planning',
                    'question': question,
                    'context': context,
                    'proposed_next_calls': [follow_up],
                }, state['pending_user_decision'])

    def test_analysis_workers_prepend_new_calls_to_the_deferred_queue(self) -> None:
        self.chat.app.ai.large_llm_context_window = 8192
        self.chat._distribute_integer_budget.return_value = [100]
        self.chat._code_analysis_segments_uri.return_value = 'qualcoder://codes/segments/1'
        self.chat._text_analysis_document_uri.return_value = 'qualcoder://documents/text/1'
        self.chat._constrain_search_uri_to_material_scope.side_effect = lambda uri, *_: uri
        self.chat._code_analysis_bootstrap_contract.return_value = 'Analyze the code'
        self.chat._text_analysis_bootstrap_contract.return_value = 'Analyze the text'
        calls = [
            {'method': 'resources/read', 'params': {'uri': f'qualcoder://documents/text/{doc_id}'}}
            for doc_id in range(2, 6)
        ]
        for worker, spec in (
            (DialogAIChat._mcp_code_analysis_worker, {'code_ids': [1]}),
            (DialogAIChat._mcp_text_analysis_worker, {'doc_id': 1, 'text_length': 10}),
        ):
            with self.subTest(worker=worker.__name__), patch('qualcoder.ai_chat.AI_AGENT_MAX_CALLS_PER_ROUND', 2):
                self.chat._run_mcp_request.reset_mock()
                invoke = self.chat._invoke_json_llm_with_step_timeout
                invoke.reset_mock()
                invoke.side_effect = [
                    {'action': 'call_mcp', 'revised_calls': calls[:3]},
                    {'action': 'call_mcp', 'revised_calls': calls[3:], 'continue_deferred_calls': True},
                    {'action': 'final_answer'},
                ]

                result = worker(self.chat, [], 0, spec)

                self.assertNotIn('error', result)
                self.assertEqual([False, True, False], [step.kwargs['has_deferred_calls'] for step in invoke.call_args_list])
                requests = self.chat._run_mcp_request.call_args_list[-4:]
                self.assertEqual([calls[i]['params'] for i in (0, 1, 3, 2)], [request.args[1] for request in requests])
                self.assertEqual('final_answer', self._agent_state(result)['stop_reason'])
