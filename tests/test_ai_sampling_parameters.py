from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from qualcoder.ai_llm import AiLLM, CHATGPT_OAUTH_API_BASE, get_obsolete_ai_models, update_ai_models


class TestAiSamplingParameters(TestCase):
    """Check optional profile-only sampling values and migration."""

    def test_legacy_overrides_apply_only_to_existing_compatible_profiles(self):
        old_profile = next(model for model in get_obsolete_ai_models()
                           if model['name'] == 'OpenAI GPT4.1')
        old_profile.update(api_key='test-key', temperature='0.4')
        settings = {'ai_temperature': '0.5', 'ai_top_p': '0,7'}

        models, index, _ = update_ai_models([old_profile], 0, settings)

        self.assertEqual('0.4', models[index]['temperature'])
        self.assertEqual('0.7', models[index]['top_p'])
        self.assertNotIn('ai_temperature', settings)
        self.assertNotIn('ai_top_p', settings)
        astra = next(model for model in models if model['name'] == 'OpenAI GPT-6.3 Astra')
        self.assertEqual('none', astra['top_p'])
        self.assertEqual('none', astra['temperature'])

    def test_api_setup_applies_only_valid_and_supported_overrides(self):
        for api_base, large_model, effort, options, expected_large, expected_fast in (
            ('', 'gpt-4.1', 'default', {}, {}, {}),
            ('', 'gpt-4.1', 'default', {'temperature': 'none', 'top_p': 'none'}, {}, {}),
            ('', 'gpt-4.1', 'default', {'temperature': '0', 'top_p': '0,7'},
             {'temperature': 0.0, 'top_p': 0.7}, {'temperature': 0.0, 'top_p': 0.7}),
            ('', 'gpt-4.1', 'default', {'temperature': 'nan', 'top_p': '1.1'}, {}, {}),
            ('', 'gpt-6.3-astra', 'xhigh', {'temperature': '0.5'}, {}, {'temperature': 0.5}),
            (CHATGPT_OAUTH_API_BASE, 'gpt-6.3-astra', 'medium', {'temperature': '0.5', 'top_p': '1'}, {}, {}),
        ):
            with self.subTest(api_base=api_base, large_model=large_model, options=options):
                service = AiLLM.__new__(AiLLM)
                service.app = SimpleNamespace(settings={'ai_enable': 'True', 'ai_model_index': 0}, ai_models=[{
                    'large_model': large_model, 'large_model_context_window': '4096',
                    'fast_model': 'gpt-6-luna', 'fast_model_context_window': '4096',
                    'api_base': api_base, 'api_key': 'test-key', 'reasoning_effort': effort,
                    'fast_reasoning_effort': 'none',
                    **options,
                }])
                service.parent_text_edit = MagicMock()
                service.sources_vectorstore = MagicMock()
                service.sources_vectorstore.is_open.return_value = True
                service.sources_vectorstore.ai_worker_running.return_value = False
                service._migrate_legacy_prompts_for_current_scope = MagicMock()
                with patch('qualcoder.ai_llm._', side_effect=lambda text: text, create=True):
                    service.init_llm(SimpleNamespace())
                self.assertEqual('True', service.app.settings['ai_enable'])
                for params, expected in ((service._large_llm_params, expected_large),
                                         (service._fast_llm_params, expected_fast)):
                    self.assertEqual(expected, {name: params[name] for name in ('temperature', 'top_p')
                                                if name in params})
                self.assertEqual('none', service._fast_llm_params['reasoning_effort'])
                if effort != 'default':
                    self.assertEqual(effort, service._large_llm_params['reasoning_effort'])
