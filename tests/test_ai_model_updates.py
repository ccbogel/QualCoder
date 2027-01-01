import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from qualcoder.ai_llm import (
    get_default_ai_models,
    get_obsolete_ai_models,
    update_ai_models,
)
from qualcoder.app import App


def _find_model(models: list[dict[str, str]], name: str) -> dict[str, str] | None:
    """Return a named AI profile from a model list.

    Args:
        models: AI profiles to search.
        name: Exact profile name.
    """

    return next((model for model in models if model['name'] == name), None)


class TestAiModelUpdates(TestCase):
    """Regression tests for default and obsolete AI profile updates."""

    def setUp(self):
        self.default_models = get_default_ai_models()
        self.obsolete_models = get_obsolete_ai_models()

    def test_obsolete_history_is_unique_and_excludes_current_defaults(self):
        """Historical snapshots contain no duplicate or current profile definitions."""

        obsolete_snapshots = {tuple(sorted(model.items())) for model in self.obsolete_models}
        current_snapshots = {tuple(sorted(model.items())) for model in self.default_models}

        self.assertEqual(len(self.obsolete_models), len(obsolete_snapshots))
        self.assertTrue(obsolete_snapshots.isdisjoint(current_snapshots))

    def test_gpt_35_era_profiles_are_in_obsolete_history(self):
        """The earliest configurable profiles using GPT-3.5 are retained as snapshots."""

        gpt_35_profiles = [
            model for model in self.obsolete_models
            if model['fast_model'] == 'gpt-3.5-turbo'
        ]

        self.assertEqual(4, len(gpt_35_profiles))
        self.assertEqual(
            {'OpenAI_GPT4', 'OpenAI_GPT4-turbo', 'OpenAI_GPT4o'},
            {model['name'] for model in gpt_35_profiles},
        )

    def test_unchanged_obsolete_profile_is_removed(self):
        """An unselected obsolete default is removed and the selection remains stable."""

        obsolete_model = copy.deepcopy(_find_model(self.obsolete_models, 'OpenAI GPT5.5 reasoning'))
        selected_model = copy.deepcopy(_find_model(self.default_models, 'Mistral Large 4'))

        models, current_index, _ = update_ai_models([obsolete_model, selected_model], 1)

        self.assertIsNone(_find_model(models, 'OpenAI GPT5.5 reasoning'))
        self.assertIsNotNone(_find_model(models, 'OpenAI GPT-6.3 Astra'))
        self.assertEqual('Mistral Large 4', models[current_index]['name'])

    def test_customized_obsolete_profile_is_preserved(self):
        """A stored API key protects a retired profile from removal."""

        obsolete_model = copy.deepcopy(_find_model(self.obsolete_models, 'OpenAI GPT5.5 reasoning'))
        obsolete_model['api_key'] = 'user-api-key'
        selected_model = copy.deepcopy(_find_model(self.default_models, 'Mistral Large 4'))

        models, current_index, _ = update_ai_models([obsolete_model, selected_model], 1)

        preserved_model = _find_model(models, 'OpenAI GPT5.5 reasoning')
        self.assertIsNotNone(preserved_model)
        self.assertEqual('user-api-key', preserved_model['api_key'])
        self.assertEqual('Mistral Large 4', models[current_index]['name'])

    def test_selected_unconfigured_profile_is_removed(self):
        selected_model = copy.deepcopy(_find_model(self.obsolete_models, 'OpenAI GPT5.5 reasoning'))
        other_model = copy.deepcopy(_find_model(self.default_models, 'Mistral Large 4'))

        models, current_index, offer = update_ai_models([other_model, selected_model], 1)

        self.assertIsNone(_find_model(models, selected_model['name']))
        self.assertEqual(-1, current_index)
        self.assertIsNone(offer)

    def test_unseen_upgrade_offer_survives_model_list_reload(self):
        """An unseen offer remains available after newly added profiles were persisted."""

        selected_model = copy.deepcopy(_find_model(self.obsolete_models, 'OpenAI GPT5.5 reasoning'))
        selected_model['api_key'] = 'test-key'
        settings = {}

        models, current_index, first_offer = update_ai_models([selected_model], 0, settings)
        _, _, reloaded_offer = update_ai_models(copy.deepcopy(models), current_index, settings)

        expected_offer = {
            'current_model_name': 'OpenAI GPT5.5 reasoning',
            'suggested_model_name': 'OpenAI GPT-6.3 Astra',
        }
        self.assertEqual(expected_offer, first_offer)
        self.assertEqual(expected_offer, reloaded_offer)

    def test_active_oauth_profile_is_offered_while_api_profiles_are_prefilled(self):
        names = ('OpenAI GPT5.6 reasoning', 'OpenAI GPT5.6 no reasoning',
                 'Google Gemini 3.6 Flash', 'OpenAI_ChatGPT_Login GPT5.6')
        profiles = [copy.deepcopy(_find_model(self.obsolete_models, name)) for name in names]
        for model, api_key in zip(profiles[:3], ('high-key', 'low-key', 'gemini-key')):
            model['api_key'] = api_key
        settings = {}
        with patch('qualcoder.ai_llm._has_saved_chatgpt_login', return_value=True):
            models, index, offer = update_ai_models(profiles, 3, settings)
            self.assertEqual(names[3], models[index]['name'])
            self.assertEqual('OpenAI_ChatGPT_Login GPT-6.3 Astra', offer['suggested_model_name'])
            for name, api_key in (
                ('OpenAI GPT-6.3 Astra', 'high-key'),
                ('OpenAI GPT-6.2 Sol', 'high-key'),
                ('Google Gemini Carbon', 'gemini-key'),
            ):
                self.assertEqual(api_key, _find_model(models, name)['api_key'])
            self.assertEqual('low-key', _find_model(models, names[1])['api_key'])

            # Selecting an older profile later cannot queue a release offer.
            old_google = next(i for i, model in enumerate(models) if model['name'] == names[2])
            _, _, later_offer = update_ai_models(models, old_google, settings)
            self.assertIsNone(later_offer)

    def test_loading_retired_oauth_profile_does_not_load_ai_runtime(self):
        previous = _find_model(self.obsolete_models, 'OpenAI_ChatGPT_Login GPT5.6')
        with TemporaryDirectory() as directory:
            config_home = Path(directory)
            app = App.__new__(App)
            app.confighome = directory
            app.configpath = config_home / 'config.ini'
            settings = app.default_settings
            settings.update(ai_enable='False', ai_model_index=0)

            with patch('qualcoder.ai_llm.Path.home', return_value=config_home), \
                    patch('qualcoder.ai_llm.load_ai_runtime_dependencies') as load_dependencies:
                app.write_config_ini(settings, [previous])
                loaded_settings, models = app.load_settings()
                self.assertIsNone(_find_model(models, previous['name']))
                self.assertEqual(-1, loaded_settings['ai_model_index'])

                store_path = config_home / '.langchain' / 'chatgpt-auth.json'
                store_path.parent.mkdir()
                store_path.touch()
                app.write_config_ini(settings, [previous])
                loaded_settings, models = app.load_settings()
                self.assertEqual(previous['name'], models[loaded_settings['ai_model_index']]['name'])
                self.assertEqual(
                    'OpenAI_ChatGPT_Login GPT-6.3 Astra',
                    app.pending_ai_model_upgrade_offer['suggested_model_name'],
                )
                load_dependencies.assert_not_called()

    def test_provider_credentials_are_not_copied_from_custom_endpoint(self):
        old_profile = copy.deepcopy(_find_model(self.obsolete_models, 'OpenAI GPT5.6 reasoning'))
        old_profile.update(api_base='https://custom.example/v1', api_key='custom-key')

        models, index, offer = update_ai_models([old_profile], 0, {})

        self.assertEqual(old_profile, models[index])
        self.assertEqual('', _find_model(models, 'OpenAI GPT-6.3 Astra')['api_key'])
        self.assertEqual('', _find_model(models, 'OpenAI GPT-6.2 Sol')['api_key'])
        self.assertIsNone(offer)

    def test_existing_new_profile_key_is_preserved(self):
        previous = copy.deepcopy(_find_model(self.obsolete_models, 'Google Gemini 3.6 Flash'))
        updated = copy.deepcopy(_find_model(self.default_models, 'Google Gemini Carbon'))
        previous['api_key'] = 'old-key'
        updated['api_key'] = 'new-key'

        models, _, _ = update_ai_models([previous, updated], 0, {})

        self.assertEqual('new-key', _find_model(models, updated['name'])['api_key'])

    def test_combined_astra_uses_the_selected_predecessors_key(self):
        high = _find_model(self.obsolete_models, 'OpenAI GPT5.6 reasoning')
        low = _find_model(self.obsolete_models, 'OpenAI GPT5.6 no reasoning')
        high['api_key'] = 'high-key'
        low['api_key'] = 'low-key'

        models, index, offer = update_ai_models([high, low], 1, {})

        self.assertEqual('low-key', models[index]['api_key'])
        self.assertEqual('OpenAI GPT-6.3 Astra', offer['suggested_model_name'])
        self.assertEqual('low-key', _find_model(models, 'OpenAI GPT-6.3 Astra')['api_key'])
        self.assertEqual('high-key', _find_model(models, high['name'])['api_key'])

    def test_unconfigured_openrouter_default_updates_in_place_without_an_offer(self):
        previous = _find_model(self.obsolete_models, 'OpenRouter')

        models, index, offer = update_ai_models([previous], 0, {})

        self.assertIsNone(offer)
        updated = models[index]
        self.assertEqual([updated], [model for model in models if model['name'].startswith('OpenRouter')])
        self.assertEqual('openrouter/free', updated['large_model'])
        self.assertEqual('128000', updated['large_model_context_window'])
        self.assertEqual('', updated['api_key'])

    def test_configured_openrouter_profile_keeps_its_models(self):
        previous = _find_model(self.obsolete_models, 'OpenRouter')
        previous['api_key'] = 'openrouter-key'
        original = previous.copy()

        models, index, offer = update_ai_models([previous], 0, {})

        self.assertIsNone(offer)
        updated = models[index]
        self.assertEqual(original, {field: updated[field] for field in original})
        self.assertEqual([updated], [model for model in models if model['name'].startswith('OpenRouter')])

    def test_unconfigured_ragarenn_updates_the_default_endpoint_and_context_windows(self):
        previous = _find_model(self.obsolete_models, 'Ragarenn')

        models, index, offer = update_ai_models([previous], 0, {})

        self.assertIsNone(offer)
        updated = models[index]
        self.assertEqual('https://ragarenn.univ-rennes.fr/gateway/v1', updated['api_base'])
        self.assertEqual('128000', updated['large_model_context_window'])
        self.assertEqual('128000', updated['fast_model_context_window'])
        self.assertEqual('', updated['api_key'])

    def test_configured_ragarenn_profile_keeps_its_endpoint_and_models(self):
        previous = _find_model(self.obsolete_models, 'Ragarenn')
        previous['api_key'] = 'ragarenn-key'
        original = previous.copy()

        models, index, offer = update_ai_models([previous], 0, {})

        self.assertIsNone(offer)
        self.assertEqual(original, {field: models[index][field] for field in original})

    def test_loading_config_persists_migration_even_when_ai_is_disabled(self):
        previous = copy.deepcopy(_find_model(self.obsolete_models, 'Google Gemini 3.6 Flash'))
        previous['api_key'] = 'old-key'
        with TemporaryDirectory() as directory:
            app = App.__new__(App)
            app.confighome = directory
            app.configpath = Path(directory) / 'config.ini'
            settings = app.default_settings
            settings.update(ai_enable='False', ai_model_index=0)
            app.write_config_ini(settings, [previous])

            app.load_settings()
            saved_settings, saved_models = app._load_config_ini()

            carbon = _find_model(saved_models, 'Google Gemini Carbon')
            self.assertEqual('old-key', carbon['api_key'])
            self.assertEqual('low', carbon['fast_reasoning_effort'])
            self.assertTrue(all(model['temperature'] == model['top_p'] == 'none' for model in saved_models))
            self.assertEqual(previous['name'], saved_models[saved_settings['ai_model_index']]['name'])
            self.assertEqual('Google Gemini Carbon', app.pending_ai_model_upgrade_offer['suggested_model_name'])
            self.assertFalse(app._ai_config_migrated)

    def test_earlier_historical_profile_is_removed(self):
        """An unchanged profile from an earlier model generation is removed."""

        obsolete_model = copy.deepcopy(_find_model(self.obsolete_models, 'OpenAI GPT5.2 reasoning'))
        selected_model = copy.deepcopy(_find_model(self.default_models, 'Mistral Large 4'))

        models, current_index, _ = update_ai_models([obsolete_model, selected_model], 1)

        self.assertIsNone(_find_model(models, 'OpenAI GPT5.2 reasoning'))
        self.assertEqual('Mistral Large 4', models[current_index]['name'])
